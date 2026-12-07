# eve-online-trade-scripts

EVE Online market tools in one Python package, `eve_trade`. It contains three kinds of
programs that share the same configuration, database, cache and ESI code:

| Kind | Run with | Where |
| --- | --- | --- |
| Ad-hoc CLI tools (regional trade calculator, fast order update, SSO login) | `python -m eve_trade` (or `run.bat`) | local virtual environment |
| Web apps: appraisal, contract browser, hauling finder | `python -m eve_trade.web` | Docker (`web` service) or locally |
| Scheduled jobs: contract scan, statistics, asset watch, ... | `python -m eve_trade.jobs <job>` | Docker (one service per job) or cron |

This is my fork of the original (abandoned) project by tomdml:
https://github.com/tomdml/eve-online-trade-scanner

## Layout

```
eve_trade/
  config.py  db.py  cache.py     shared settings (.env), database engines, Redis/pickle cache
  esi/                           SSO login and authenticated character reads
  market/  sde/  contracts/      market prices, static data, contract status
  hauling/  industry/            domain logic used by the web apps and jobs
  notify/                        Discord webhook sender
  cli/                           interactive menu (python -m eve_trade)
  web/                           Flask apps mounted under one server (python -m eve_trade.web)
  jobs/                          scheduled jobs and their runner (python -m eve_trade.jobs)
docker/                          Dockerfile, SQL init scripts, contract ignore list
docs/                            Docker/Unraid guide, hauling app details
tests/                           pytest suite
```

Programs read and write data relative to the repository root (`/app` in Docker):
`cache/`, `static/`, `logs/`, `exports/`, `sessions/` and `sessions_stats/`. These
folders are created on start and are not committed. Put personal notebooks and
experiments in `scratch/`, which is also ignored.

## Local setup (CLI and development)

```shell
python -m venv venv
venv\Scripts\activate            # Linux/macOS: source venv/bin/activate
pip install -r requirements.txt  # editable install with all extras, including pytest
```

1. Register an application at https://developers.eveonline.com/ with the callback
   URL `https://localhost/callback/` and the scopes the tools need (all scopes is simplest).
2. Create a `.env` file in the repository root with the settings below that you need.
3. Run `python -m eve_trade` and choose "Log in new character". Paste the
   `https://localhost/callback/...` URL from the browser into the terminal.

Run the tests with `python -m pytest`. They use mocks and SQLite and never call ESI
or Discord.

## Web apps

`python -m eve_trade.web` serves all apps on http://127.0.0.1:5000/ with a landing page:

- `/appraisal/`: paste items and find the cheapest trade hub for each.
- `/contracts/`: browse contracts saved by the `contract-scan` job, including expired ones.
- `/hauling/`: find profitable hauls between regions. Run `python -m eve_trade.hauling.sde`
  once first; see [docs/hauling.md](docs/hauling.md).

## Scheduled jobs

```shell
python -m eve_trade.jobs --help                    # list jobs
python -m eve_trade.jobs contract-scan             # one run (cron)
python -m eve_trade.jobs contract-scan --loop 600  # repeat every 10 minutes (Docker)
python -m eve_trade.jobs statistics --retries 3    # retry a failed run up to 3 times
```

| Job | What it does |
| --- | --- |
| `contract-scan` | Scans public contracts, saves them to MySQL and posts bargains to Discord |
| `statistics` | Snapshots net worth, assets, industry, contracts, mining and bounties per character/corporation into MySQL and InfluxDB (for Grafana) |
| `asset-watch` | Posts to Discord when items you own can be sold to a buy order well above their recent average price |
| `update-caches` | Refreshes the cached market prices immediately |
| `setup` | Creates the database schema and imports static data (Docker first start) |
| `network-check` | Times DNS and HTTPS to ESI and Discord |
| `import-sde` | Imports the full Fuzzwork SDE MySQL dump |

Each run logs to `logs/<job>.log` and the console. With `--loop`, every run is a fresh
child process, and a failed run is logged without stopping the loop. To add a job, write
a module in `eve_trade/jobs/` with a `run()` function and add it to `JOBS` in
[eve_trade/jobs/\_\_init\_\_.py](eve_trade/jobs/__init__.py).

`statistics` and `asset-watch` use every SSO session file in `sessions_stats/`. Copy the
`sessions/session_data_*.json` files of the characters to track there.

## Docker

```shell
cp docker.env.example docker.env   # then set the two database passwords
docker compose --env-file docker.env up -d --build
docker compose --env-file docker.env --profile personal up -d   # also statistics and asset-watch
```

This starts MariaDB, Redis, the `setup` job, the contract scanner and the web apps on
port 5003. See [docs/docker.md](docs/docker.md) for Unraid, settings, backups and
upgrading from the old contract-scanner stack.

## Settings (`.env`)

Environment variables override `.env`. Redis caches market prices; if it cannot be
reached, caches are written to `cache/*.pkl` instead (slower).

| Variable | Used by |
| --- | --- |
| `EVE_CLIENT_ID`, `EVE_CLIENT_SECRET` | SSO login (CLI, statistics, asset-watch) |
| `default_character_session_file` | Session file in `sessions_stats/` for authenticated price updates |
| `mysql_host`, `mysql_user`, `mysql_password`, `mysql_database`, `mysql_database_fuzzworks` | Contracts database and Fuzzwork static data |
| `stats_mysql_host`, `stats_mysql_user`, `stats_mysql_password`, `stats_mysql_database` | statistics |
| `influxdb_host`, `influxdb_port`, `influxdb_database` | statistics |
| `redis_host` | Price cache |
| `discord_webhook_url`, `discord_contract_notification_tag_id`, `discord_sender_name`, `discord_sender_icon_url` | Discord messages |
| `SCANNER_REGIONS`, `MINIMUM_PROFIT_PERCENTAGE`, `GOOD_PROFIT_PERCENTAGE`, `MINIMUM_PROFIT_ABSOLUTE`, `GOOD_PROFIT_ABSOLUTE`, `CONTRACT_SCANNER_PUBLIC_MARKETS`, `ignore_list_path` | contract-scan |
| `ASSET_WATCH_THRESHOLD_PCT` (15), `ASSET_WATCH_MIN_VALUE` (100000000), `ASSET_WATCH_HISTORY_DAYS` (30), `ASSET_WATCH_REPEAT_HOURS` (24), `ASSET_WATCH_REGION_ID` (The Forge), `ASSET_WATCH_STATION_ID` (Jita 4-4), `ASSET_WATCH_SESSIONS` (all), `ASSET_WATCH_WEBHOOK_URL` (`discord_webhook_url`) | asset-watch |

CLI preferences (hubs, order types, history days) live in `settings.yaml` and can be
edited from the CLI's Settings menu.
