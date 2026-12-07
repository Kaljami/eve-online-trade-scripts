import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from eve_trade.esi.assets import holdings
from eve_trade.hauling.calculation import Order
from eve_trade.hauling.market import History
from eve_trade.jobs import asset_watch

STATION = asset_watch.JITA_4_4


def order(type_id, price, is_buy=True, station=STATION):
    return Order(type_id, station, asset_watch.THE_FORGE, is_buy, price, 100, 1, 30000142)


class AssetWatchTest(unittest.TestCase):
    def test_holdings_sum_stacks_and_skip_blueprint_copies(self):
        assets = [
            {"type_id": 34, "quantity": 10},
            {"type_id": 34, "quantity": 5},
            {"type_id": 999, "quantity": 1, "is_blueprint_copy": True},
        ]
        self.assertEqual(holdings(assets), {34: 15})

    def test_best_bid_ignores_sell_orders_and_other_stations(self):
        orders = [order(34, 5), order(34, 7), order(34, 9, is_buy=False), order(34, 20, station=1)]
        self.assertEqual(asset_watch.best_bids(orders, STATION), {34: 7})

    def test_opportunities_need_both_premium_and_value(self):
        owned = {1: 100, 2: 100, 3: 1, 4: 100}
        bids = {1: 120, 2: 105, 3: 1000, 4: 200}
        averages = {1: 100, 2: 100, 3: 100}  # 4 has no trade history
        found = asset_watch.find_opportunities(owned, bids, averages, threshold_pct=15, min_value=5000)
        self.assertEqual([item.type_id for item in found], [1])
        self.assertAlmostEqual(found[0].premium_pct, 20)
        self.assertEqual(found[0].value, 12000)

    def test_alerts_are_not_repeated_until_the_repeat_window_passes(self):
        bids = [order(34, 150)]
        session = MagicMock()
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(asset_watch, "ALERT_STATE_FILE", Path(directory) / "alerts.json"), \
                patch.object(asset_watch, "session_files", return_value=["char.json"]), \
                patch.object(asset_watch, "reuse_oauth_session", return_value=session), \
                patch.object(asset_watch, "get_character_id", return_value=7), \
                patch.object(asset_watch, "get_character", return_value="Pilot"), \
                patch.object(asset_watch, "character_assets", return_value=[{"type_id": 34, "quantity": 10}]), \
                patch.object(asset_watch, "env", return_value="https://discord.invalid/webhook"), \
                patch.object(asset_watch, "env_float", side_effect=lambda name, default: {
                    "ASSET_WATCH_MIN_VALUE": 100}.get(name, default)), \
                patch.object(asset_watch, "Market") as market, \
                patch.object(asset_watch.discord_notify, "send") as send, \
                patch.object(asset_watch.time, "time", return_value=1000):
            market.return_value.orders.return_value = bids
            market.return_value.history.return_value = {(asset_watch.THE_FORGE, 34): History(1, 100, 100)}
            market.return_value.names.return_value = {34: "Tritanium"}
            asset_watch.run()
            asset_watch.run()
            self.assertEqual(send.call_count, 1)
            self.assertIn("Tritanium", send.call_args.kwargs["embed"].fields[0].name)

            asset_watch.time.time.return_value = 1000 + 25 * 3600
            asset_watch.run()
            self.assertEqual(send.call_count, 2)


if __name__ == "__main__":
    unittest.main()
