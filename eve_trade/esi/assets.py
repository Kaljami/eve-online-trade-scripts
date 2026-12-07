"""Authenticated ESI reads of a character's assets."""
ESI = "https://esi.evetech.net/latest"


def character_assets(session, character_id: int) -> list[dict]:
    """Return every asset row for a character, reading all pages. Needs the esi-assets.read_assets.v1 scope."""
    url = f"{ESI}/characters/{character_id}/assets/"
    rows, page, pages = [], 1, 1
    while page <= pages:
        response = session.get(url, params={"page": page}, timeout=(10, 60))
        response.raise_for_status()
        rows.extend(response.json())
        pages = int(response.headers.get("X-Pages", 1))
        page += 1
    return rows


def holdings(assets: list[dict]) -> dict[int, int]:
    """Total quantity per type, skipping blueprint copies because they cannot be sold on the market."""
    totals: dict[int, int] = {}
    for asset in assets:
        if asset.get("is_blueprint_copy"):
            continue
        totals[asset["type_id"]] = totals.get(asset["type_id"], 0) + asset["quantity"]
    return totals
