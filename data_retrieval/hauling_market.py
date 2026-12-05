import json
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from threading import Lock, local
from time import monotonic
from typing import Callable, Generic, TypeVar

import requests

from data_processing.hauling import Order
from data_retrieval.hauling_sde import ITEM_CACHE

ESI = "https://esi.evetech.net/latest"
WORKERS = 8
CACHE_TTL_SECONDS = 15 * 60

K = TypeVar("K")
V = TypeVar("V")


class _MarketCache(Generic[K, V]):
    def __init__(self, maxsize: int) -> None:
        self._entries: OrderedDict[K, tuple[float, V]] = OrderedDict()
        self._maxsize = maxsize
        self._lock = Lock()

    def get(self, key: K) -> V | None:
        with self._lock:
            entry = self._entries.get(key)
            if entry is not None:
                expires, value = entry
                if monotonic() < expires:
                    return value
                del self._entries[key]
        return None

    def put(self, key: K, value: V) -> None:
        with self._lock:
            now = monotonic()
            while self._entries and next(iter(self._entries.values()))[0] <= now:
                self._entries.popitem(last=False)
            self._entries.pop(key, None)
            self._entries[key] = (now + CACHE_TTL_SECONDS, value)
            if len(self._entries) > self._maxsize:
                self._entries.popitem(last=False)


class MarketError(Exception):
    pass


@dataclass(frozen=True)
class History:
    daily_volume: float
    weighted_price: float
    weighted_price_14d: float


def summarize_history(history: list[dict], today: date, days: int) -> History:
    start = (today - timedelta(days=days)).isoformat()
    start_14d = (today - timedelta(days=14)).isoformat()
    end = today.isoformat()
    units = turnover = units_14d = turnover_14d = 0
    for row in history:
        if start <= row["date"] < end:
            units += row["volume"]
            turnover += row["volume"] * row["average"]
        if start_14d <= row["date"] < end:
            units_14d += row["volume"]
            turnover_14d += row["volume"] * row["average"]
    return History(
        units / days, turnover / units if units else 0,
        turnover_14d / units_14d if units_14d else 0,
    )


class Market:
    def __init__(self) -> None:
        self._threads = local()
        self._order_cache = _MarketCache[tuple[int, int | None], tuple[Order, ...]](128)
        self._history_cache = _MarketCache[tuple[int, int, date, int], History](32768)

    def _request(
        self, path: str, *, params: dict | None = None, ids: list[int] | None = None,
        missing_ok: bool = False,
    ) -> tuple[list, int]:
        if not hasattr(self._threads, "session"):
            self._threads.session = requests.Session()
        session = self._threads.session
        try:
            if ids is None:
                response = session.get(ESI + path, params=params, timeout=(5, 25))
            else:
                response = session.post(ESI + path, json=ids, timeout=(5, 25))
            if missing_ok and response.status_code == 404:
                return [], 1
            response.raise_for_status()
            payload = response.json()
            pages = int(response.headers.get("X-Pages", 1))
        except requests.HTTPError as error:
            status = error.response.status_code if error.response is not None else "unknown"
            hint = " Try again after the ESI rate limit resets." if status in (420, 429) else ""
            raise MarketError(f"ESI returned HTTP {status} for {path}.{hint}") from error
        except (requests.RequestException, ValueError) as error:
            raise MarketError(f"Could not load a valid ESI response for {path}.") from error
        if not isinstance(payload, list) or pages < 1:
            raise MarketError(f"Unexpected ESI response for {path}.")
        return payload, pages

    @lru_cache(maxsize=1)
    def regions(self) -> dict[int, str]:
        ids, _ = self._request("/universe/regions/")
        # Public station markets are in known-space regions, not wormhole or special space.
        return self.names([region_id for region_id in ids if 10000000 < region_id < 11000000])

    def names(self, ids: list[int]) -> dict[int, str]:
        names = {}
        for start in range(0, len(ids), 1000):
            rows, _ = self._request("/universe/names/", ids=ids[start:start + 1000])
            names.update((row["id"], row["name"]) for row in rows)
        return names

    def orders(
        self, region_id: int, type_id: int | None = None,
        progress: Callable[[int, int], None] | None = None,
    ) -> tuple[Order, ...]:
        key = (region_id, type_id)
        book = self._order_cache.get(key)
        if book is None:
            book = self._orders(region_id, type_id, progress)
            self._order_cache.put(key, book)
        return book

    def _orders(
        self, region_id: int, type_id: int | None,
        progress: Callable[[int, int], None] | None,
    ) -> tuple[Order, ...]:
        path = f"/markets/{region_id}/orders/"

        def page(number: int) -> tuple[list, int]:
            params: dict[str, str | int] = {"page": number, "order_type": "all"}
            if type_id is not None:
                params["type_id"] = type_id
            return self._request(path, params=params)

        def add(rows: list[dict]) -> None:
            for row in rows:
                station = row["location_id"]
                if 60000000 <= station < 64000000:
                    orders[row["order_id"]] = Order(
                        row["type_id"], station, region_id, row["is_buy_order"],
                        row["price"], row["volume_remain"], row["min_volume"], row["system_id"],
                    )

        orders: dict[int, Order] = {}
        rows, pages = page(1)
        add(rows)
        if progress:
            progress(1, pages)
        if pages > 1:
            with ThreadPoolExecutor(max_workers=WORKERS) as pool:
                for start in range(2, pages + 1, WORKERS * 2):
                    for number, (rows, page_count) in enumerate(
                        pool.map(page, range(start, min(start + WORKERS * 2, pages + 1))), start
                    ):
                        if page_count != pages:
                            raise MarketError(
                                f"The order book for region {region_id} changed while loading. Retry the scan."
                            )
                        add(rows)
                        if progress:
                            progress(number, pages)
        return tuple(orders.values())

    def history(
        self, keys: set[tuple[int, int]], days: int,
        progress: Callable[[int, int], None] | None = None,
    ) -> dict[tuple[int, int], History]:
        today = datetime.now(timezone.utc).date()
        pairs = sorted(keys)

        def daily(key: tuple[int, int]) -> History:
            return self._history(*key, today, days)

        volumes = {}
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            # Bound queued requests so ESI failures don't start thousands of additional calls.
            for start in range(0, len(pairs), WORKERS * 2):
                batch = pairs[start:start + WORKERS * 2]
                for key, value in zip(batch, pool.map(daily, batch)):
                    volumes[key] = value
                    if progress:
                        progress(len(volumes), len(pairs))
        return volumes

    def _history(self, region_id: int, type_id: int, today: date, days: int) -> History:
        key = (region_id, type_id, today, days)
        summary = self._history_cache.get(key)
        if summary is None:
            rows, _ = self._request(
                f"/markets/{region_id}/history/", params={"type_id": type_id}, missing_ok=True
            )
            summary = summarize_history(rows, today, days)
            self._history_cache.put(key, summary)
        return summary


@lru_cache(maxsize=1)
def item_data() -> tuple[dict[int, str], dict[int, float]]:
    try:
        with ITEM_CACHE.open(encoding="utf-8") as file:
            items = json.load(file)
        if not isinstance(items, dict) or not items:
            raise ValueError("Expected a non-empty item mapping.")
        names, volumes = {}, {}
        for key, (name, volume) in items.items():
            type_id = int(key)
            names[type_id], volumes[type_id] = name, volume
    except (OSError, TypeError, ValueError) as error:
        raise MarketError(
            "Item metadata could not be loaded. Run python -m data_retrieval.hauling_sde "
            "from the repository root to download the official SDE."
        ) from error
    return names, volumes
