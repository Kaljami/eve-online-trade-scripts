"""Alert when owned items can be sold for well above their recent average price.

For every SSO token in sessions_stats/, the job totals the character's assets per type and
compares the best buy order at the watched station (an instant sale) with the volume-weighted
average price over the last ASSET_WATCH_HISTORY_DAYS. Stacks that are worth at least
ASSET_WATCH_MIN_VALUE and priced at least ASSET_WATCH_THRESHOLD_PCT above average are posted
to Discord. The same character/item is not repeated within ASSET_WATCH_REPEAT_HOURS.
"""
import json
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path

import discord

from eve_trade.config import env, env_float, env_int, env_list
from eve_trade.esi.assets import character_assets, holdings
from eve_trade.esi.auth import get_character, get_character_id, reuse_oauth_session
from eve_trade.hauling.market import History, Market
from eve_trade.notify import discord as discord_notify

SESSIONS_DIRECTORY = Path("sessions_stats")
ALERT_STATE_FILE = Path("cache") / "asset_watch_alerts.json"
JITA_4_4 = 60003760
THE_FORGE = 10000002


@dataclass(frozen=True)
class Opportunity:
    type_id: int
    quantity: int
    price: float
    average: float

    @property
    def premium_pct(self) -> float:
        return (self.price / self.average - 1) * 100

    @property
    def value(self) -> float:
        return self.price * self.quantity


def best_bids(orders, station_id: int) -> dict[int, float]:
    """Highest buy order per type at one station."""
    bids: dict[int, float] = {}
    for order in orders:
        if order.is_buy and order.station_id == station_id and order.price > bids.get(order.type_id, 0):
            bids[order.type_id] = order.price
    return bids


def valuable_types(owned: dict[int, int], bids: dict[int, float], min_value: float) -> set[int]:
    """Types whose stack is worth enough at the current bid to be worth a history lookup."""
    return {type_id for type_id, quantity in owned.items() if bids.get(type_id, 0) * quantity >= min_value}


def find_opportunities(
    owned: dict[int, int], bids: dict[int, float], averages: dict[int, float],
    threshold_pct: float, min_value: float,
) -> list[Opportunity]:
    """Stacks worth at least ``min_value`` whose bid beats the average by ``threshold_pct``, most valuable first."""
    found = []
    for type_id, quantity in owned.items():
        price, average = bids.get(type_id, 0), averages.get(type_id, 0)
        if price <= 0 or average <= 0:
            continue
        opportunity = Opportunity(type_id, quantity, price, average)
        if opportunity.value >= min_value and opportunity.premium_pct >= threshold_pct:
            found.append(opportunity)
    return sorted(found, key=lambda item: item.value, reverse=True)


def load_alert_state(now: float, repeat_seconds: float) -> dict[str, float]:
    try:
        state = json.loads(ALERT_STATE_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    return {key: sent for key, sent in state.items() if now - sent < repeat_seconds}


def save_alert_state(state: dict[str, float]) -> None:
    ALERT_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    ALERT_STATE_FILE.write_text(json.dumps(state), encoding="utf-8")


def alert_embed(character: str, opportunities: list[Opportunity], names: dict[int, str], days: int) -> discord.Embed:
    embed = discord.Embed(
        title=f"Good time to sell: {character}",
        description=f"Best Jita buy order compared with the {days}-day average price.",
        color=discord.Color.green(),
    )
    for item in opportunities[:25]:  # Discord allows at most 25 fields per embed.
        embed.add_field(
            name=names.get(item.type_id, str(item.type_id)),
            value=(f"{item.quantity:,} × {item.price:,.2f} ISK = {item.value:,.0f} ISK\n"
                   f"{item.premium_pct:+.1f}% vs average {item.average:,.2f} ISK"),
            inline=False,
        )
    return embed


def session_files() -> list[str]:
    wanted = set(env_list("ASSET_WATCH_SESSIONS"))
    if not SESSIONS_DIRECTORY.is_dir():
        return []
    files = sorted(name for name in os.listdir(SESSIONS_DIRECTORY) if name.endswith(".json"))
    return [name for name in files if not wanted or name in wanted]


def run() -> None:
    webhook_url = env("ASSET_WATCH_WEBHOOK_URL") or env("discord_webhook_url")
    region_id = env_int("ASSET_WATCH_REGION_ID", THE_FORGE)
    station_id = env_int("ASSET_WATCH_STATION_ID", JITA_4_4)
    days = env_int("ASSET_WATCH_HISTORY_DAYS", 30)
    threshold_pct = env_float("ASSET_WATCH_THRESHOLD_PCT", 15)
    min_value = env_float("ASSET_WATCH_MIN_VALUE", 100_000_000)
    repeat_seconds = env_float("ASSET_WATCH_REPEAT_HOURS", 24) * 3600

    files = session_files()
    if not files:
        logging.warning("No SSO sessions found in %s; nothing to check", SESSIONS_DIRECTORY)
        return

    market = Market()
    logging.info("Loading the order book for region %s", region_id)
    bids = best_bids(market.orders(region_id), station_id)
    now = time.time()
    sent = load_alert_state(now, repeat_seconds)

    for session_file in files:
        sso_session = reuse_oauth_session(session_file)
        if not sso_session:
            logging.error("Could not log in with %s; skipping", session_file)
            continue
        character_id, character = get_character_id(sso_session), get_character(sso_session)
        owned = holdings(character_assets(sso_session, character_id))
        candidates = valuable_types(owned, bids, min_value)
        logging.info("%s owns %d types, %d worth checking", character, len(owned), len(candidates))

        history: dict[tuple[int, int], History] = market.history({(region_id, t) for t in candidates}, days)
        averages = {type_id: summary.weighted_price for (_, type_id), summary in history.items()}
        opportunities = [
            item for item in find_opportunities(owned, bids, averages, threshold_pct, min_value)
            if f"{character_id}:{item.type_id}" not in sent
        ]
        if not opportunities:
            continue

        names = market.names([item.type_id for item in opportunities])
        for item in opportunities:
            logging.info("%s: %s at %+.1f%% (%.0f ISK)", character, names.get(item.type_id),
                         item.premium_pct, item.value)
        if webhook_url:
            discord_notify.send(webhook_url, embed=alert_embed(character, opportunities, names, days))
        else:
            logging.warning("No ASSET_WATCH_WEBHOOK_URL or discord_webhook_url set; alerts were only logged")
        sent.update({f"{character_id}:{item.type_id}": now for item in opportunities})
        save_alert_state(sent)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run()
