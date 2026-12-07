from collections import defaultdict
from dataclasses import dataclass, replace
from math import floor, isclose
from typing import Iterable, Iterator


@dataclass(frozen=True)
class Order:
    type_id: int
    station_id: int
    region_id: int
    is_buy: bool
    price: float
    units: int
    minimum: int
    system_id: int


@dataclass(frozen=True)
class Candidate:
    source: list[Order]
    destination: list[Order]
    unit_volume: float


@dataclass(frozen=True)
class Haul:
    units: int
    cargo: float
    score: float
    cost: float
    gross_revenue: float
    net_revenue: float
    profit: float
    margin: float
    profit_density: float


def profitable(
    ask: float, bid: float, volume: float, net: float, margin: float, density: float
) -> bool:
    profit = bid * net - ask
    required = max(margin * ask, density * volume)
    return profit > 0 and (profit >= required or isclose(profit, required, rel_tol=1e-10))


def find_candidates(
    orders: Iterable[Order], volumes: dict[int, float], mode: str,
    net: float, margin: float, density: float, *,
    source_regions: set[int] | None = None, destination_system: int | None = None,
    destination_station: int | None = None,
) -> Iterator[Candidate]:
    asks: dict[int, dict[int, list[Order]]] = defaultdict(lambda: defaultdict(list))
    bids: dict[int, dict[int, list[Order]]] = defaultdict(lambda: defaultdict(list))
    for order in orders:
        if order.type_id in volumes and order.units > 0 and order.price > 0:
            (bids if order.is_buy else asks)[order.type_id][order.station_id].append(order)

    destinations = bids if mode == "buy" else asks
    for type_id in asks.keys() & destinations.keys():
        sources = asks[type_id]
        targets = destinations[type_id]
        if source_regions is not None:
            sources = {station: book for station, book in sources.items() if book[0].region_id in source_regions}
        if destination_system is not None:
            targets = {station: book for station, book in targets.items() if book[0].system_id == destination_system}
        if mode == "sell" and destination_station is not None and targets:
            # A new listing at the hub competes with the cheapest ask anywhere in the hub system.
            lowest = min((order for book in targets.values() for order in book), key=lambda order: order.price)
            targets = {destination_station: [replace(lowest, station_id=destination_station)]}
        if not sources or not targets:
            continue
        volume = volumes[type_id]
        for book in sources.values():
            book.sort(key=lambda order: order.price)
        if mode == "buy":
            for book in targets.values():
                book.sort(key=lambda order: (-order.price, order.minimum))
        cheapest = min(book[0].price for book in sources.values())
        for target_id, target in targets.items():
            if mode == "sell":
                target = [min(target, key=lambda order: order.price)]
            if not profitable(cheapest, target[0].price, volume, net, margin, density):
                continue
            for source_id, source in sources.items():
                if source_id != target_id and profitable(
                    source[0].price, target[0].price, volume, net, margin, density
                ):
                    yield Candidate(source, target, volume)


def calculate_haul(
    candidate: Candidate, mode: str, net: float, margin: float, density: float,
    daily_volume: float = 0,
) -> Haul | None:
    source = candidate.source
    volume = candidate.unit_volume
    units = 0
    cost = gross_revenue = 0.0
    index, remaining = 0, source[0].units
    if mode == "sell":
        supply = candidate.destination[0]
        demand = [(supply.price, floor(daily_volume), 1)]
    else:
        demand = [
            (order.price, order.units, min(order.minimum, order.units))
            for order in candidate.destination
        ]
    for price, limit, minimum in demand:
        if index == len(source) or not profitable(
            source[index].price, price, volume, net, margin, density
        ):
            break
        next_index, next_remaining = index, remaining
        filled = 0
        spent = 0.0
        while filled < limit and next_index < len(source):
            ask = source[next_index].price
            if not profitable(ask, price, volume, net, margin, density):
                break
            take = min(limit - filled, next_remaining)
            filled += take
            spent += take * ask
            next_remaining -= take
            if not next_remaining:
                next_index += 1
                if next_index < len(source):
                    next_remaining = source[next_index].units
        if filled >= minimum:
            index, remaining = next_index, next_remaining
            units += filled
            cost += spent
            gross_revenue += filled * price

    if not units:
        return None
    cargo = round(units * volume, 8)
    revenue = gross_revenue * net
    profit = revenue - cost
    return Haul(units, cargo, units / volume, cost, gross_revenue, revenue, profit, profit / cost, profit / cargo)
