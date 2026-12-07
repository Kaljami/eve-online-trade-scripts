"""Send Discord webhook messages using the shared sender name and avatar settings."""
from functools import lru_cache

import discord
import requests

from eve_trade.config import env

discord.VoiceClient.warn_nacl = False  # Webhooks never use voice; silence the PyNaCl warning.


@lru_cache(maxsize=None)
def http_session() -> requests.Session:
    # Reusing one connection avoids a new DNS + TLS handshake per message, which is slow on some hosts.
    return requests.Session()


def send(webhook_url: str, *, content: str | None = None, embed: discord.Embed | None = None,
         session: requests.Session | None = None) -> None:
    """Send a message and/or embed. SyncWebhook waits out Discord rate limits instead of dropping messages."""
    webhook = discord.SyncWebhook.from_url(webhook_url, session=session or http_session())
    message = {"username": env("discord_sender_name"), "avatar_url": env("discord_sender_icon_url")}
    if content is not None:
        message["content"] = content
    if embed is not None:
        message["embed"] = embed
    webhook.send(**message)
