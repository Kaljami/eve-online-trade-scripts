"""All web apps behind one WSGI server.

- ``/appraisal``: multi-station appraisal of pasted items
- ``/contracts``: browser for contracts found by the contract scan job
- ``/hauling``: region-to-region hauling finder

Run ``python -m eve_trade.web`` locally, or ``gunicorn eve_trade.web:app`` in Docker.
Each app can also run alone, for example ``python -m eve_trade.web.contracts``.
"""
from flask import Flask, render_template_string
from werkzeug.middleware.dispatcher import DispatcherMiddleware

from eve_trade.web import appraisal, contracts, hauling

APPS = {
    "/appraisal": ("Appraisal", "Find the best station to buy or sell a list of items", appraisal.app),
    "/contracts": ("Contracts", "Browse contracts found by the contract scanner", contracts.app),
    "/hauling": ("Hauling", "Find profitable hauls between regions", hauling.create_app()),
}

LANDING_PAGE = """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>EVE trade tools</title>
<style>body{font-family:sans-serif;max-width:40rem;margin:3rem auto;background:#111;color:#ddd}
a{color:#6af}li{margin:.75rem 0}</style></head>
<body><h1>EVE trade tools</h1><ul>
{% for prefix, (title, description, _) in apps.items() %}
<li><a href="{{ request.script_root }}{{ prefix }}/">{{ title }}</a>: {{ description }}</li>
{% endfor %}
</ul></body></html>"""

landing = Flask(__name__)


@landing.get("/")
def index():
    return render_template_string(LANDING_PAGE, apps=APPS)


@landing.get("/healthz")
def healthz():
    return {"status": "ok"}


app = DispatcherMiddleware(landing, {prefix: wsgi_app for prefix, (_, _, wsgi_app) in APPS.items()})
