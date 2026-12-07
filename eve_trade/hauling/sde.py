import json
from functools import lru_cache
from math import isfinite
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Iterable
from zipfile import BadZipFile, ZipFile

import requests

from eve_trade.config import PROJECT_ROOT
from eve_trade.hauling.navigation import Navigation

SDE_URL = "https://developers.eveonline.com/static-data/eve-online-static-data-latest-jsonl.zip"
ITEM_CACHE = PROJECT_ROOT / "cache" / "hauling_items.json"
NAVIGATION_CACHE = ITEM_CACHE.with_name("hauling_navigation.json")


def parse_types(lines: Iterable[bytes]) -> dict[int, tuple[str, float]]:
    items = {}
    for line in lines:
        row = json.loads(line)
        name = row.get("name", {}).get("en")
        volume = row.get("packagedVolume") or row.get("volume")
        if name and type(volume) in (int, float) and isfinite(volume) and volume > 0:
            items[row["_key"]] = (name, volume)
    if not items:
        raise ValueError("The SDE contains no English item names with positive cargo volumes.")
    return items


def parse_map(systems: Iterable[bytes], stargates: Iterable[bytes]) -> dict:
    security = {}
    for line in systems:
        row = json.loads(line)
        security[row["_key"]] = row["securityStatus"]
    gates = []
    for line in stargates:
        row = json.loads(line)
        gates.append((row["solarSystemID"], row["destination"]["solarSystemID"]))
    if not security or not gates:
        raise ValueError("The SDE contains no usable system or stargate data.")
    return {"security": security, "gates": gates}


@lru_cache(maxsize=1)
def navigation_data() -> Navigation:
    with NAVIGATION_CACHE.open(encoding="utf-8") as file:
        data = json.load(file)
    return Navigation({int(key): value for key, value in data["security"].items()}, data["gates"])


def refresh_items(destination: Path = ITEM_CACHE, *, map_destination: Path | None = None) -> int:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as temp:
        archive = Path(temp) / "sde.zip"
        with requests.get(SDE_URL, stream=True, timeout=(10, 60)) as response:
            response.raise_for_status()
            with archive.open("wb") as file:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    file.write(chunk)
        with ZipFile(archive) as sde:
            with sde.open("types.jsonl") as lines:
                items = parse_types(lines)
            if map_destination is not None:
                with sde.open("mapSolarSystems.jsonl") as systems, sde.open("mapStargates.jsonl") as stargates:
                    navigation = parse_map(systems, stargates)
                generated_map = Path(temp) / "navigation.json"
                with generated_map.open("w", encoding="utf-8") as file:
                    json.dump(navigation, file, separators=(",", ":"))
                generated_map.replace(map_destination)
        generated = Path(temp) / destination.name
        with generated.open("w", encoding="utf-8") as file:
            json.dump(items, file, ensure_ascii=False, separators=(",", ":"))
        generated.replace(destination)
    return len(items)


if __name__ == "__main__":
    print("Downloading the latest official EVE Online JSONL SDE...", flush=True)
    try:
        count = refresh_items(map_destination=NAVIGATION_CACHE)
    except (requests.RequestException, OSError, BadZipFile, ValueError, KeyError) as error:
        raise SystemExit(f"Could not refresh hauling static data: {error}") from error
    print(f"Cached {count:,} items in {ITEM_CACHE}")
    print(f"Cached system security and stargate routes in {NAVIGATION_CACHE}")
