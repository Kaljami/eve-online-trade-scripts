# Market hauling website

From the repository root, run:

```shell
python -m eve_trade.hauling.sde
python -m eve_trade.web
```

Open [http://127.0.0.1:5000/hauling/](http://127.0.0.1:5000/hauling/) (in Docker it is
`/hauling/` on the web container's port). The first command downloads
the [latest official CCP JSONL export](https://developers.eveonline.com/docs/services/static-data/)
(about 100 MB) and keeps English item names and cargo volumes in
`cache/hauling_items.json`, plus system security and stargate connections in
`cache/hauling_navigation.json`. Rerun it after game updates and restart the app to
pick up the new data. The hauling website does not use the older files in
`static/`. It uses Flask, Requests and public ESI data; it does not need
EVE login, Redis, or MySQL.

- The region picker shows Empire, null-sec, and special regions together,
  with **Select all** for each group or the entire list. An optional item name
  or type ID narrows a scan. Region choices, scan options, and result filters
  are saved in the current browser; scan results are not.
- **Fill existing buy orders** matches progressively more expensive source sell
  orders against progressively lower destination bids, accounting for remaining
  quantities, minimum fills, and configured resale costs. Only orders posted
  at the destination station count; remote in-range buy orders and player-owned
  structures are excluded. Pick at least two regions to compare distinct
  stations within and across those regions.
- **List a new sell order** uses one or more source regions and a separate
  trade hub: **Jita** (default), Amarr, Dodixie, Hek, or Rens. The hub's region
  does not have to be a source region. Listings are placed at the hub's main
  trade station (for example, Jita IV - Moon 4 - Caldari Navy Assembly Plant)
  and priced at the lowest competing ask anywhere in the hub system. Quantity
  is capped by average regional daily trade volume over the selected number of
  completed UTC days (including zero-trade days). ESI does not provide
  station-level history. As a price sanity check, listings at ten times the
  recent volume-weighted regional price or higher are skipped. Neither regional
  demand nor current asking prices guarantee a sale.
- Results default to **profitable units ÷ packaged m³ per unit**, with net profit
  breaking ties. After the scan, change the sort or filter by maximum total
  cargo and minimum total net profit (ISK) without fetching market data again.
  The table widens with the browser window instead of scrolling sideways;
  totals of one million or more are abbreviated, with the exact value on hover.
  The cargo filter excludes oversized rows; it does not resize hauls. Rows are
  independent estimates and may use the same orders.
- Buy cost, gross sale, and net profit show haul totals and amounts per unit.
  The gross sale uses the lowest competing ask in the hub system for new
  listings, or the matched bid prices for buy-order fills.
  The highest buy price is the best existing buy order
  posted at the destination station, before fees; it may not be fillable for
  the haul quantity and is shown as a dash when there is no buy order.
- **vs 14-day avg** compares the gross sale price per unit with the destination
  region's volume-weighted average price over the last 14 completed UTC days.
  ESI provides regional, not station-level, history. The comparison is independent
  of the selected demand-history period, and shows a dash if no trades were
  recorded. Values beyond ±100% are shown as ≥+100% or ≤-100%; hover over a
  capped value for the actual difference.
- The buy and sell locations show system security in green (high-sec), orange
  (low-sec), or red (null-sec). **Jumps** counts the shortest route through
  public stargates, including zero for stations in the same system. A dash
  indicates unknown systems or no stargate route. The route can take shortcuts
  through low- or null-sec; it does not use player structures or wormholes.

Cold scans across several large regions, especially sell-order scans that need
history, can take several minutes. The server caches regional order books and
market history summaries in memory for up to 15 minutes after each successful
fetch. Repeat scans reuse matching data (the same region and item filter for
orders, and the same region, item, and history window for history). Restarting
the server clears the cache. Start with an item filter if you want to check
the setup quickly. The progress bar shows the current scan stage; it is
indeterminate while matching or preparing results and resets for each stage.
