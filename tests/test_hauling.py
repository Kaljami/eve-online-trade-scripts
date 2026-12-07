from datetime import date, datetime, timezone
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from eve_trade.hauling.calculation import Order, calculate_haul, find_candidates
from eve_trade.hauling.navigation import Navigation
from eve_trade.hauling.market import History, Market, MarketError, item_data, summarize_history
from eve_trade.hauling.sde import navigation_data, refresh_items
from eve_trade.web.hauling import create_app


def order(station, region, price, units, *, buy=False, minimum=1, type_id=34, system_id=0):
    return Order(type_id, station, region, buy, price, units, minimum, system_id)


class FixtureMarket(Market):
    def __init__(self):
        self.requested_regions = []
        self.history_calls = []
        self.books = {
            1: (
                order(101, 1, 10, 5, system_id=11),
                order(101, 1, 14, 6, system_id=11),
                order(101, 1, 18, 30, system_id=11),
                order(101, 1, 1, 2, type_id=35, system_id=11),
            ),
            2: (
                order(201, 2, 20, 6, buy=True, system_id=22),
                order(201, 2, 16, 20, buy=True, system_id=22),
                order(201, 2, 20, 5),
                order(202, 2, 200, 1),
            ),
            3: (order(301, 3, 10, 2, buy=True, type_id=35, system_id=33),),
        }

    def regions(self):
        return {1: "One", 2: "Two", 3: "Three"}

    def orders(self, region_id, type_id=None, progress=None):
        self.requested_regions.append(region_id)
        if progress:
            progress(1, 1)
        return tuple(o for o in self.books[region_id] if type_id is None or o.type_id == type_id)

    def history(self, keys, days, progress=None):
        self.history_calls.append((keys, days))
        if progress and keys:
            progress(len(keys), len(keys))
        return {key: History(7.5, 15, 15) for key in keys}

    def names(self, ids):
        return {key: f"Fixture station {key}" for key in ids}


class HaulingTest(TestCase):
    def setUp(self):
        navigation = Navigation({11: 0.45, 22: 0.01, 33: -0.02}, [(11, 22), (22, 33)])
        mock = patch("eve_trade.web.hauling.navigation_data", return_value=navigation)
        self.addCleanup(mock.stop)
        self.mock_navigation = mock.start()

    def test_stream_reports_real_stages_and_returns_unchanged_results(self):
        market = FixtureMarket()
        client = create_app(market).test_client()
        request = {"regions": [1, 2, 3], "mode": "buy", "Minimum ISK/m3": 0, "Resale costs": 0}
        with patch("eve_trade.web.hauling.item_data", return_value=({34: "Ore", 35: "Module"}, {34: 2, 35: 0.1})):
            expected = client.post("/api/hauls", json=request).get_json()["results"]
            response = client.post("/api/hauls/stream", json=request, buffered=True)
        self.assertEqual(response.status_code, 200)
        events = [json.loads(line) for line in response.get_data(as_text=True).splitlines()]
        messages = [event["message"] for event in events if event["type"] == "progress"]
        self.assertTrue(any("region 3 of 3" in message for message in messages))
        self.assertTrue(any("market history" in message for message in messages))
        self.assertIn("Calculating shortest stargate routes.", messages)
        self.assertEqual(events[-1], {"type": "result", "results": expected})

    def test_navigation_counts_shortest_directed_routes_and_handles_missing_paths(self):
        navigation = Navigation(
            {1: 0.4499, 2: 0.45, 3: 0, 4: -0.24},
            [(1, 2), (2, 3), (3, 2), (1, 3)],
        )
        self.assertEqual(
            navigation.jumps({(1, 3), (2, 3), (3, 3), (4, 3), (99, 99)}),
            {(1, 3): 1, (2, 3): 1, (3, 3): 0},
        )
        self.assertEqual(navigation.jumps({(3, 1), (1, 2)}), {(1, 2): 1})
        self.assertEqual(navigation.security(1), {"value": "0.4", "category": "low"})
        self.assertEqual(navigation.security(2), {"value": "0.5", "category": "high"})
        self.assertEqual(navigation.security(3), {"value": "0.0", "category": "null"})
        self.assertEqual(navigation.security(4), {"value": "-0.2", "category": "null"})

    def test_missing_navigation_cache_is_reported_without_hiding_market_results(self):
        self.mock_navigation.side_effect = FileNotFoundError("missing navigation cache")
        with patch("eve_trade.web.hauling.item_data", return_value=({34: "Ore"}, {34: 2})):
            response = create_app(FixtureMarket()).test_client().post("/api/hauls", json={
                "regions": [1, 2], "mode": "buy", "Minimum ISK/m3": 0, "Resale costs": 0,
            })
        payload = response.get_json()
        self.assertIn("python -m eve_trade.hauling.sde", payload["navigation_warning"])
        row, = payload["results"]
        self.assertIsNone(row["jumps"])
        self.assertIsNone(row["source_security"])

    def test_stream_reports_validation_and_upstream_errors(self):
        market = FixtureMarket()
        client = create_app(market).test_client()
        invalid = client.post("/api/hauls/stream", json={"regions": [1], "mode": "buy"}, buffered=True)
        invalid_events = [json.loads(line) for line in invalid.get_data(as_text=True).splitlines()]
        self.assertEqual(invalid_events[-1]["type"], "error")
        self.assertIn("two", invalid_events[-1]["error"])
        with (
            patch("eve_trade.web.hauling.item_data", return_value=({34: "Ore"}, {34: 2})),
            patch.object(market, "orders", side_effect=MarketError("ESI unavailable")),
        ):
            failure = client.post("/api/hauls/stream", json={"regions": [1, 2], "mode": "buy"}, buffered=True)
        events = [json.loads(line) for line in failure.get_data(as_text=True).splitlines()]
        self.assertEqual(events[-1], {"type": "error", "error": "ESI unavailable"})

    def test_market_order_and_history_progress_counts(self):
        market = Market()
        pages = []
        with patch.object(market, "_request", return_value=([], 3)):
            market.orders(1, progress=lambda completed, total: pages.append((completed, total)))
        self.assertEqual(pages, [(1, 3), (2, 3), (3, 3)])
        history = []
        with patch.object(market, "_history", return_value=History(7.5, 15, 15)):
            market.history({(1, 34), (2, 34)}, 14, progress=lambda done, total: history.append((done, total)))
        self.assertEqual(history, [(1, 2), (2, 2)])

    def test_market_orders_reuse_broad_scan_until_each_book_expires(self):
        market = Market()
        regions = range(1, 21)
        with (
            patch("eve_trade.hauling.market.monotonic", return_value=899) as clock,
            patch.object(market, "_request", return_value=([], 1)) as request,
        ):
            for region in regions:
                market.orders(region)
            clock.return_value = 1798.9
            for region in regions:
                self.assertEqual(market.orders(region), ())
            self.assertEqual(request.call_count, 20)
            market.orders(1, type_id=34)
            self.assertEqual(request.call_count, 21)
            clock.return_value = 1799
            market.orders(1)
            market.orders(1, type_id=34)
            self.assertEqual(request.call_count, 22)

    def test_market_history_reuses_completed_fetches_for_fifteen_minutes(self):
        market = Market()
        pair = (1, 34)
        progress = []
        with (
            patch("eve_trade.hauling.market.monotonic", return_value=899) as clock,
            patch("eve_trade.hauling.market.datetime") as utc_clock,
            patch.object(market, "_request", side_effect=[MarketError("Unavailable"), ([], 1), ([], 1)]) as request,
        ):
            utc_clock.now.return_value = datetime(2026, 1, 1, tzinfo=timezone.utc)
            with self.assertRaisesRegex(MarketError, "Unavailable"):
                market.history({pair}, 14)
            expected = market.history({pair}, 14)
            clock.return_value = 1798.9
            cached = market.history({pair}, 14, progress=lambda done, total: progress.append((done, total)))
            self.assertEqual(cached, expected)
            self.assertEqual(progress, [(1, 1)])
            self.assertEqual(request.call_count, 2)
            clock.return_value = 1799
            self.assertEqual(market.history({pair}, 14), expected)
            self.assertEqual(request.call_count, 3)

    def test_official_sde_refresh_preserves_packaged_and_fractional_volumes(self):
        archive = BytesIO()
        with ZipFile(archive, "w") as sde:
            sde.writestr("types.jsonl", "\n".join([
                '{"_key":587,"name":{"en":"Rifter"},"volume":27289,"packagedVolume":2500}',
                '{"_key":34,"name":{"en":"Tritanium"},"volume":0.01}',
                '{"_key":0,"name":{"en":"No cargo volume"},"volume":0}',
            ]))
            sde.writestr("mapSolarSystems.jsonl", '{"_key":11,"securityStatus":0.45}\n{"_key":22,"securityStatus":0}')
            sde.writestr("mapStargates.jsonl", '{"solarSystemID":11,"destination":{"solarSystemID":22}}')
        with TemporaryDirectory() as temp:
            cache = Path(temp) / "items.json"
            nav_cache = Path(temp) / "nav.json"
            with patch("eve_trade.hauling.sde.requests.get") as get:
                get.return_value.__enter__.return_value.iter_content.return_value = [archive.getvalue()]
                self.assertEqual(refresh_items(cache, map_destination=nav_cache), 2)
            navigation_data.cache_clear()
            self.addCleanup(navigation_data.cache_clear)
            with patch("eve_trade.hauling.sde.NAVIGATION_CACHE", nav_cache):
                nav = navigation_data()
                self.assertEqual(nav.jumps({(11, 22), (22, 11)}), {(11, 22): 1})
                self.assertEqual(nav.security(22), {"value": "0.0", "category": "null"})
            item_data.cache_clear()
            self.addCleanup(item_data.cache_clear)
            with patch("eve_trade.hauling.market.ITEM_CACHE", cache):
                self.assertEqual(item_data(), ({587: "Rifter", 34: "Tritanium"}, {587: 2500, 34: 0.01}))

    def test_missing_official_cache_reports_refresh_command(self):
        with TemporaryDirectory() as temp:
            item_data.cache_clear()
            self.addCleanup(item_data.cache_clear)
            with patch("eve_trade.hauling.market.ITEM_CACHE", Path(temp) / "missing.json"):
                with self.assertRaisesRegex(MarketError, r"python -m eve_trade\.hauling\.sde"):
                    item_data()

    def test_buy_orders_account_for_depth_and_price_at_each_tier(self):
        market = FixtureMarket()
        client = create_app(market).test_client()
        with patch("eve_trade.web.hauling.item_data", return_value=({34: "Ore", 35: "Module"}, {34: 2, 35: 0.1})):
            response = client.post("/api/hauls", json={
                "regions": [1, 2, 3], "mode": "buy", "Minimum ISK/m3": 0, "Resale costs": 0
            })
        self.assertEqual(response.status_code, 200)
        rows = response.get_json()["results"]
        self.assertEqual(market.requested_regions, [1, 2, 3])
        self.assertEqual(market.history_calls, [({(2, 34), (3, 35)}, 14)])
        self.assertEqual([row["score"] for row in rows], [20, 5.5])
        first, second = rows
        self.assertEqual((first["jumps"], second["jumps"]), (2, 1))
        self.assertEqual(second["source_security"], {"value": "0.5", "category": "high"})
        self.assertEqual(second["destination_security"], {"value": "0.1", "category": "low"})
        self.assertEqual((first["destination_region"], first["profit"]), ("Three", 18))
        self.assertEqual((second["units"], second["demand"], second["cargo"]), (11, 26, 22))
        self.assertEqual((second["cost"], second["net_revenue"], second["profit"]), (134, 200, 66))
        self.assertEqual((second["gross_revenue"], second["highest_buy"]), (200, 20))
        self.assertAlmostEqual(first["price_difference_14d"], -100 / 3)
        self.assertAlmostEqual(second["price_difference_14d"], 100 * (200 / 11 / 15 - 1))

    def test_buy_price_comparison_handles_absent_and_high_history(self):
        market = FixtureMarket()
        client = create_app(market).test_client()
        with (
            patch("eve_trade.web.hauling.item_data", return_value=({34: "Ore", 35: "Module"}, {34: 2, 35: 0.1})),
            patch.object(market, "history", return_value={
                (2, 34): History(0, 0, 0),
                (3, 35): History(1, 2, 2),
            }),
        ):
            response = client.post("/api/hauls", json={
                "regions": [1, 2, 3], "mode": "buy", "Minimum ISK/m3": 0, "Resale costs": 0,
            })
        self.assertEqual(response.status_code, 200)
        rows = {row["type_id"]: row for row in response.get_json()["results"]}
        self.assertIsNone(rows[34]["price_difference_14d"])
        self.assertEqual(rows[35]["price_difference_14d"], 400)

    def test_buy_history_failure_is_reported(self):
        market = FixtureMarket()
        with (
            patch("eve_trade.web.hauling.item_data", return_value=({34: "Ore"}, {34: 2})),
            patch.object(market, "history", side_effect=MarketError("History unavailable")),
        ):
            response = create_app(market).test_client().post("/api/hauls", json={
                "regions": [1, 2], "mode": "buy", "Minimum ISK/m3": 0, "Resale costs": 0,
            })
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.get_json()["error"], "History unavailable")

    def test_unfillable_minimum_does_not_consume_supply(self):
        orders = [
            order(101, 1, 10, 5),
            order(201, 2, 20, 20, buy=True, minimum=6),
            order(201, 2, 18, 4, buy=True),
            order(101, 1, 50, 5, buy=True),
        ]
        candidates = list(find_candidates(orders, {34: 0.1}, "buy", 1, 0, 0))
        self.assertEqual(len(candidates), 1)
        result = calculate_haul(candidates[0], "buy", 1, 0, 0)
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual((result.units, result.cargo, result.profit), (4, 0.4, 32))

    def test_listing_prices_hub_station_at_lowest_ask_in_hub_system(self):
        market = FixtureMarket()
        domain, amarr, hub = 10000043, 30002187, 60008494
        market.books[domain] = (
            order(hub, domain, 50, 100, system_id=amarr),
            order(201, domain, 20, 5, system_id=amarr),
            order(202, domain, 200, 1, system_id=amarr),
            order(203, domain, 11, 10, system_id=30002188),
        )
        client = create_app(market).test_client()

        def seven_day_history(keys, days):
            market.history_calls.append((keys, days))
            return {key: History(7.5, 15, 10) for key in keys}

        with (
            patch.object(market, "regions", return_value={1: "One", 3: "Three", domain: "Domain"}),
            patch.object(market, "history", side_effect=seven_day_history),
            patch("eve_trade.web.hauling.item_data", return_value=({34: "Ore"}, {34: 2})),
        ):
            response = client.post("/api/hauls", json={
                "regions": [1, 3], "destination_system": amarr, "mode": "sell", "item": "ore",
                "Minimum ISK/m3": 0, "Resale costs": 5, "History days": 7,
            })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(market.history_calls, [({(domain, 34)}, 7)])
        row, = response.get_json()["results"]
        self.assertEqual((row["source_id"], row["destination_id"]), (101, hub))
        self.assertEqual((row["demand"], row["units"], row["cargo"]), (7.5, 7, 14))
        self.assertEqual((row["cost"], row["net_revenue"], row["profit"]), (78, 133, 55))
        self.assertEqual((row["gross_revenue"], row["highest_buy"]), (140, None))
        self.assertEqual(row["price_difference_14d"], 100)

    def test_listing_shows_highest_buy_at_hub_station(self):
        market = FixtureMarket()
        forge, jita, hub = 10000002, 30000142, 60003760
        market.books[forge] = (
            order(hub, forge, 22, 10, system_id=jita),
            order(401, forge, 20, 10, system_id=jita),
            order(hub, forge, 15, 2, buy=True, system_id=jita),
            order(hub, forge, 17, 1, buy=True, minimum=10, system_id=jita),
            order(403, forge, 100, 1, buy=True, system_id=jita),
            order(hub, forge, 200, 1, buy=True, type_id=35, system_id=jita),
        )
        with (
            patch.object(market, "regions", return_value={1: "One", forge: "The Forge"}),
            patch("eve_trade.web.hauling.item_data", return_value=({34: "Ore"}, {34: 2})),
        ):
            response = create_app(market).test_client().post("/api/hauls", json={
                "regions": [1], "mode": "sell", "Minimum ISK/m3": 0, "Resale costs": 5,
            })
        self.assertEqual(response.status_code, 200)
        row, = response.get_json()["results"]
        self.assertEqual((row["destination_id"], row["highest_buy"]), (hub, 17))
        self.assertEqual((row["gross_revenue"], row["net_revenue"]), (140, 133))

    def test_listing_defaults_to_jita_and_does_not_buy_in_the_forge_unless_selected(self):
        market = FixtureMarket()
        forge = 10000002
        market.books[forge] = (
            order(401, forge, 1, 100, system_id=30000144),
            order(60003760, forge, 18, 5, system_id=30000142),
        )
        with (
            patch.object(market, "regions", return_value={1: "One", forge: "The Forge"}),
            patch("eve_trade.web.hauling.item_data", return_value=({34: "Ore"}, {34: 2})),
        ):
            client = create_app(market).test_client()
            response = client.post("/api/hauls", json={
                "regions": [1], "mode": "sell", "Minimum ISK/m3": 0, "Resale costs": 0,
            })
            invalid = client.post("/api/hauls", json={
                "regions": [1], "mode": "sell", "destination_system": forge,
            })
        self.assertEqual(response.status_code, 200)
        row, = response.get_json()["results"]
        self.assertEqual((row["source_id"], row["destination_id"], row["destination_region"]), (101, 60003760, "The Forge"))
        self.assertEqual(market.requested_regions, [1, forge])
        self.assertEqual(market.history_calls, [({(forge, 34)}, 14)])
        self.assertEqual(invalid.status_code, 400)

    def test_history_averages_completed_days_including_days_without_trades(self):
        history = summarize_history([
            {"date": "2026-11-05", "volume": 4, "average": 2},
            {"date": "2026-11-04", "volume": 1000, "average": 999},
            {"date": "2026-11-16", "volume": 4, "average": 10},
            {"date": "2026-11-18", "volume": 8, "average": 16},
            {"date": "2026-11-19", "volume": 1000, "average": 999},
        ], date(2026, 11, 19), 3)
        self.assertEqual(history, History(4, 14, 11))

    def test_invalid_regions_and_upstream_failure_do_not_look_like_empty_scans(self):
        market = FixtureMarket()
        client = create_app(market).test_client()
        invalid = client.post("/api/hauls", json={"regions": [1, 99], "mode": "buy"})
        self.assertEqual(invalid.status_code, 400)
        with (
            patch("eve_trade.web.hauling.item_data", return_value=({34: "Ore"}, {34: 2})),
            patch.object(market, "orders", side_effect=MarketError("ESI unavailable")),
        ):
            failure = client.post("/api/hauls", json={"regions": [1, 2], "mode": "buy"})
        self.assertEqual(failure.status_code, 502)
        self.assertEqual(failure.get_json(), {"error": "ESI unavailable"})
