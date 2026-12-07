# eve-online-trade-scripts

## Contract scanner Docker app

The root Docker Compose stack runs the contract scanner and its web browser, with
MariaDB (contract and static-data databases), Redis, automatic static-data setup,
scheduled scans, and persistent storage. No Python installation, EVE login, or
manually downloaded SDE files are needed on the host.

See **[Docker and Unraid installation](containerization/contract-scanner/README.md)**
for setup, configuration, updates, backups, and troubleshooting.

This deployment uses public Jita and PLEX markets, not authenticated private
structure orders. The other scripts below retain their standalone workflows;
InfluxDB and Grafana are not required by the contract scanner.

This is my fork of the original (abandoned) project by tomdml: https://github.com/tomdml/eve-online-trade-scanner

Original features (updated for current API version):
- Login with EVE Online account
- Market order update helper
- Cross-region trade calculator 

Features added:
- Saving login sessions
- Station trade calculator
- Automatic static data import from Fuzzworks dumps
- Contract scraper with configurable Discord notifications for profitable contracts (contracts_data.py)
    - Saves the contracts in MySQL database
    - Contract browser script for browser UI. Allows seeing expired and deleted contracts. 
- Ore and module reprocessing calculator 
- Stats collector script (pull_statistics.py)
    - Reads through character and/or corporation API data and saves a snapshot in MySQL and Influxdb 
    - Can be visualized in Grafana to track:
    - Net worth total and per character/corp
    - Asset value
    - Industry jobs
    - Outstanding and completed contracts
    - Mining amount (ISK)
    - Rats killed by type and bounty
- Multi-location appraisal tool (multi_appraisal.py)
    - Appraises the list of items at multiple different trade hubs and shows which is the cheapest for each item and total. 


## Market hauling website

From the repository root, run:

```shell
python -m data_retrieval.hauling_sde
python hauling_browser.py
```

Open [http://127.0.0.1:15004/](http://127.0.0.1:15004/). The first command downloads
the [latest official CCP JSONL export](https://developers.eveonline.com/docs/services/static-data/)
(about 100 MB) and keeps English item names and cargo volumes in
`cache/hauling_items.json`, plus system security and stargate connections in
`cache/hauling_navigation.json`. Rerun it after game updates and restart the app to
pick up the new data. The hauling website does not use the older files in
`static/`; the legacy tools are unchanged. The website uses Flask and Requests
from [requirements.txt](requirements.txt) and public ESI data; it does not need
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

## Probably outdated how-to-use
1. clone the repo
2. create a venv, activate and run pip install -r requirements.txt
3. register a new application in https://developers.eveonline.com/. (Enable API access and select all scopes for now since the project evolves alot.) Set the callback url to https://localhost/callback/. Add the Client ID and Secret key to a file as shown below. 
4. create .env file in the root of this repo and fill in the database and API details in the format shown below
5. download invVolumes.csv from latest fuzzworks dump and place it in static/
6. download eve SDE and place typeIDs.yaml in static/ (https://developers.eveonline.com/resource)
7. run python static/loader.py (will take a while to go through the 130mb file)
8. run main.py and add a character. Once logged in through the browser, copy the url (when you see the localhost, address not reachable) and paste it into terminal, press enter. To switch character, use the "Cycle SSO characters" function 
maybe create some empty folders when encountering a file or folder not found error, I probably forgot something. 

Tools: 
1. Find profitable items to haul between trade hubs, selectable buy or sell orders
2. Find good items for station trading in one location
3. Update current market orders quickly. Press V to open the next item to be updated on the market in-game, right click - modify order, CTRL+V to paste in the new lowest price. Only supports Jita at the moment. 


## .env setup 
Create a file in the root directory for the project and call it .env (no extension)
Copy the below lines and fill in your database settings. Influxdb is only needed for stats collection. Redis is used for caching market prices. If redis cannot be reached, caches will be saved on disk as pickles (slower).
```
influxdb_host = ''
influxdb_port = ''
influxdb_database = ''
influxdb_username = ''
influxdb_password = ''

EVE_CLIENT_ID = ''
EVE_CLIENT_SECRET = ''

stats_mysql_user = ''
stats_mysql_password = ''
stats_mysql_host = ''
stats_mysql_database = ''

mysql_user = ''
mysql_password = ''
mysql_host = ''
mysql_database = ''
mysql_database_fuzzworks = ''

redis_host = ''

discord_webhook_url = ''
discord_contract_notification_tag_id = ''
discord_sender_name = ''
discord_sender_icon_url = ''

ceo_character_ids = []
default_character_session_file = ''
```

To do for usability:
- Database table setup script
- Include Grafana dashboard 