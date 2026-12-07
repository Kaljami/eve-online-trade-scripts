from dataclasses import asdict
import json
from math import isfinite
from pathlib import Path
from queue import Queue
from threading import Event, Lock, Thread
from time import monotonic

from flask import Flask, Response, jsonify, render_template, request

from eve_trade.hauling.calculation import calculate_haul, find_candidates
from eve_trade.hauling.market import Market, MarketError, item_data
from eve_trade.hauling.sde import navigation_data

JITA = 30000142
TRADE_HUBS = {
    JITA: ("Jita", 10000002, 60003760),
    30002187: ("Amarr", 10000043, 60008494),
    30002659: ("Dodixie", 10000032, 60011866),
    30002053: ("Hek", 10000042, 60005686),
    30002510: ("Rens", 10000030, 60004588),
}
EMPIRE_REGIONS = {
    10000001, 10000002, 10000016, 10000020, 10000028, 10000030, 10000032,
    10000033, 10000036, 10000037, 10000038, 10000042, 10000043, 10000044,
    10000048, 10000049, 10000052, 10000054, 10000064, 10000065, 10000067,
    10000068, 10000069,
}
SPECIAL_REGIONS = {10000070, 10001000, 10001004}  # Pochven, Yasna Zakh, and Exordium


def region_group(region_id: int) -> str:
    if region_id in EMPIRE_REGIONS:
        return "empire"
    if region_id in SPECIAL_REGIONS:
        return "special"
    return "null-sec"


def number(data: dict, key: str, default: float, maximum: float) -> float:
    value = data.get(key, default)
    if type(value) not in (int, float) or not 0 <= value <= maximum or not isfinite(value):
        raise ValueError(f"{key} must be a number between 0 and {maximum}.")
    return value


def create_app(market: Market | None = None) -> Flask:
    web_directory = Path(__file__).parent
    app = Flask(
        __name__, template_folder=web_directory / "templates" / "hauling",
        static_folder=web_directory / "static" / "hauling", static_url_path="/static",
    )
    app.config["MAX_CONTENT_LENGTH"] = 16_384
    market = market if market is not None else Market()
    scan_lock = Lock()

    @app.errorhandler(MarketError)
    def market_error(error: MarketError):
        app.logger.warning("Hauling market request failed: %s", error)
        return jsonify(error=str(error)), 502

    @app.get("/")
    def index():
        return render_template("hauling.html", trade_hubs=TRADE_HUBS, default_destination=JITA)

    @app.get("/api/regions")
    def regions():
        return jsonify([
            {"id": region_id, "name": name, "group": region_group(region_id)}
            for region_id, name in sorted(market.regions().items(), key=lambda entry: entry[1])
        ])

    @app.post("/api/hauls")
    def hauls():
        return calculate(request.get_json(silent=True))

    def calculate(data, report=None):
        def notify(stage, message, completed=None, total=None):
            if report is not None:
                report(stage, message, completed, total)

        notify("setup", "Validating the scan and loading item data.")
        if not isinstance(data, dict):
            return jsonify(error="Expected a scan request in JSON."), 400
        selected = data.get("regions")
        if not isinstance(selected, list) or not all(type(region_id) is int for region_id in selected):
            return jsonify(error="Select valid regions from the list."), 400
        selected = list(dict.fromkeys(selected))
        mode = data.get("mode")
        if mode not in ("buy", "sell"):
            return jsonify(error="Choose buy orders or sell orders."), 400
        if mode == "buy" and len(selected) < 2:
            return jsonify(error="Select at least two different regions."), 400
        if mode == "sell" and not selected:
            return jsonify(error="Select at least one source region."), 400
        destination = data.get("destination_system", JITA) if mode == "sell" else None
        destination_region = None
        destination_station = None
        if mode == "sell":
            if type(destination) is not int or destination not in TRADE_HUBS:
                return jsonify(error="Select a valid sell-order trade hub."), 400
            _, destination_region, destination_station = TRADE_HUBS[destination]
        query = data.get("item", "")
        if not isinstance(query, str) or len(query) > 100:
            return jsonify(error="Enter an item name or type ID of at most 100 characters."), 400
        try:
            margin = number(data, "Minimum margin", 10, 100000) / 100
            density = number(data, "Minimum ISK/m3", 1000, 1_000_000_000_000)
            fees = number(data, "Resale costs", 5.75 if mode == "sell" else 2.25, 99) / 100
            days = number(data, "History days", 14, 90)
            if days < 1 or days != int(days):
                raise ValueError("History days must be a whole number between 1 and 90.")
        except ValueError as error:
            return jsonify(error=str(error)), 400

        region_names = market.regions()
        if any(region_id not in region_names for region_id in selected):
            return jsonify(error="Select valid regions from the list."), 400
        if destination_region is not None and destination_region not in region_names:
            raise MarketError("The region for the selected trade hub is unavailable from ESI.")
        if not scan_lock.acquire(blocking=False):
            return jsonify(error="A market scan is already running. Try again when it finishes."), 429
        try:
            names, volumes = item_data()
            query = query.strip().casefold()
            if query:
                volumes = {
                    key: volume for key, volume in volumes.items()
                    if query == str(key) or (not query.isdecimal() and query in names.get(key, "").casefold())
                }
            if not volumes:
                return jsonify(results=[])
            type_id = next(iter(volumes)) if len(volumes) == 1 else None
            scan_regions = selected
            if destination_region is not None and destination_region not in selected:
                scan_regions = [*selected, destination_region]

            def load_orders():
                count = len(scan_regions)
                for index, region in enumerate(scan_regions):
                    name = region_names[region]
                    notify("orders", f"Loading {name} orders (region {index + 1} of {count}).", index, count)
                    if report is None:
                        book = market.orders(region, type_id)
                    else:
                        def page_progress(completed, total):
                            notify(
                                "orders",
                                f"Loading {name} orders (region {index + 1} of {count}, page {completed} of {total}).",
                                index + completed / total, count,
                            )

                        book = market.orders(region, type_id, progress=page_progress)
                    yield from book
                    notify("orders", f"Loaded {name} orders (region {index + 1} of {count}).", index + 1, count)
                notify("matching", "Matching orders and finding profitable routes.")

            orders = load_orders()
            highest_buys = {}

            def record_buy_prices():
                for order in orders:
                    if order.is_buy and order.type_id in volumes and order.units > 0 and order.price > 0:
                        key = (order.type_id, order.station_id)
                        highest_buys[key] = max(highest_buys.get(key, 0), order.price)
                    yield order

            net = 1 - fees
            candidates = find_candidates(
                record_buy_prices(), volumes, mode, net, margin, density,
                source_regions=set(selected) if destination is not None else None,
                destination_system=destination,
                destination_station=destination_station,
            )
            history = {}
            candidate_count = None
            if mode == "sell":
                listing_candidates = list(candidates)
                candidates = iter(listing_candidates)
                candidate_count = len(listing_candidates)
                keys = {(c.destination[0].region_id, c.destination[0].type_id) for c in listing_candidates}

                def history_progress(completed, total):
                    notify("history", f"Loading market history: {completed:,} of {total:,} items.", completed, total)

                notify("history", f"Loading market history for {len(keys):,} items.", 0, len(keys))
                if report is None:
                    history = market.history(keys, int(days))
                else:
                    history = market.history(keys, int(days), progress=history_progress)

            results = []
            stations = set()
            system_pairs = []
            if candidate_count is not None:
                notify("calculating", "Calculating profitable hauls.", 0, candidate_count)
            for candidate_index, candidate in enumerate(candidates, 1):
                if candidate_count is None and candidate_index == 1:
                    notify("calculating", "Calculating profitable hauls.")
                if candidate_count and (candidate_index % 250 == 0 or candidate_index == candidate_count):
                    notify(
                        "calculating", f"Calculating hauls: {candidate_index:,} of {candidate_count:,}.",
                        candidate_index, candidate_count,
                    )
                source, dest = candidate.source[0], candidate.destination[0]
                daily = 0.0
                if mode == "sell":
                    recent = history[(dest.region_id, dest.type_id)]
                    if dest.price >= 10 * recent.weighted_price:
                        continue
                    daily = recent.daily_volume
                result = calculate_haul(candidate, mode, net, margin, density, daily)
                if result is None:
                    continue
                stations.update((source.station_id, dest.station_id))
                system_pairs.append((source.system_id, dest.system_id))
                results.append({
                    **asdict(result),
                    "item": names.get(source.type_id, f"Type {source.type_id}"),
                    "type_id": source.type_id,
                    "source_id": source.station_id,
                    "destination_id": dest.station_id,
                    "destination_region_id": dest.region_id,
                    "source_region": region_names[source.region_id],
                    "destination_region": region_names[dest.region_id],
                    "highest_buy": highest_buys.get((dest.type_id, dest.station_id)),
                    "unit_volume": candidate.unit_volume,
                    "demand": daily if mode == "sell" else sum(o.units for o in candidate.destination),
                })
            if mode == "buy" and results:
                keys = {(row["destination_region_id"], row["type_id"]) for row in results}

                def history_progress(completed, total):
                    notify("history", f"Loading market history: {completed:,} of {total:,} items.", completed, total)

                notify("history", f"Loading market history for {len(keys):,} items.", 0, len(keys))
                if report is None:
                    history = market.history(keys, 14)
                else:
                    history = market.history(keys, 14, progress=history_progress)
            navigation = None
            payload = {"results": results}
            if results:
                notify("routing", "Calculating shortest stargate routes.")
                try:
                    navigation = navigation_data()
                except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
                    app.logger.warning("Hauling navigation data unavailable: %s", error)
                    payload["navigation_warning"] = (
                        "System security and jump counts are unavailable. "
                        "Run python -m eve_trade.hauling.sde and restart the server."
                    )
            distances = navigation.jumps(set(system_pairs)) if navigation else {}
            notify("finishing", "Preparing results and resolving station names.")
            for row in results:
                average = history[(row["destination_region_id"], row["type_id"])].weighted_price_14d
                row["price_difference_14d"] = (
                    100 * (row["gross_revenue"] / row["units"] / average - 1)
                    if average > 0 else None
                )
            locations = market.names(sorted(stations)) if stations else {}
            for row, (source_system, destination_system) in zip(results, system_pairs):
                row["source"] = locations.get(row["source_id"], f"Station {row['source_id']}")
                row["destination"] = locations.get(row["destination_id"], f"Station {row['destination_id']}")
                row["source_security"] = navigation.security(source_system) if navigation else None
                row["destination_security"] = navigation.security(destination_system) if navigation else None
                row["jumps"] = distances.get((source_system, destination_system))
            results.sort(key=lambda row: (
                -row["score"], -row["profit"], row["type_id"], row["source_id"], row["destination_id"]
            ))
            return jsonify(payload)
        finally:
            scan_lock.release()

    @app.post("/api/hauls/stream")
    def hauls_stream():
        data = request.get_json(silent=True)
        events = Queue()
        disconnected = Event()

        class ScanDisconnected(Exception):
            pass

        def run():
            last_stage = None
            last_time = 0.0

            def report(stage, message, completed, total):
                nonlocal last_stage, last_time
                if disconnected.is_set():
                    raise ScanDisconnected()
                now = monotonic()
                if stage != last_stage or now - last_time >= 0.1 or (total and completed == total):
                    events.put({"type": "progress", "message": message, "completed": completed, "total": total})
                    last_stage, last_time = stage, now

            with app.app_context():
                try:
                    response = app.make_response(calculate(data, report))
                    payload = response.get_json()
                    if response.status_code >= 400:
                        events.put({"type": "error", "error": payload["error"]})
                    else:
                        events.put({"type": "result", **payload})
                except ScanDisconnected:
                    pass
                except MarketError as error:
                    app.logger.warning("Hauling market request failed: %s", error)
                    events.put({"type": "error", "error": str(error)})
                except Exception:
                    app.logger.exception("Hauling scan failed")
                    events.put({"type": "error", "error": "The scan failed unexpectedly. Check the server log."})

        def generate():
            Thread(target=run, daemon=True).start()
            try:
                while True:
                    event = events.get()
                    yield json.dumps(event, ensure_ascii=False) + "\n"
                    if event["type"] in ("result", "error"):
                        return
            finally:
                disconnected.set()

        return Response(
            generate(), mimetype="application/x-ndjson",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    return app


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=15004)
