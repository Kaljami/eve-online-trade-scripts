"""Scheduled jobs. Run one with ``python -m eve_trade.jobs <name>``; see ``--help`` for the list."""
from importlib import import_module

# Job name -> (module, function, description). Modules are imported only when their job runs.
JOBS = {
    "contract-scan": ("eve_trade.jobs.contract_scan", "run", "Scan public contracts and notify Discord about bargains"),
    "statistics": ("eve_trade.jobs.statistics", "main", "Record character and corporation statistics"),
    "asset-watch": ("eve_trade.jobs.asset_watch", "run", "Notify when owned items are worth selling"),
    "update-caches": ("eve_trade.market.orders", "update_caches", "Refresh cached market prices now"),
    "setup": ("eve_trade.jobs.scanner_setup", "setup", "Create the database schema and import static data"),
    "network-check": ("eve_trade.jobs.scanner_setup", "network_check", "Check DNS and HTTPS access to ESI and Discord"),
    "import-sde": ("eve_trade.sde.fuzzworks_import", "main", "Import the full Fuzzwork SDE MySQL dump"),
}


def job_function(name: str):
    module, function, _ = JOBS[name]
    return getattr(import_module(module), function)
