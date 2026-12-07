"""Run all web apps with the development server: ``python -m eve_trade.web [--port 5000]``."""
import argparse

from werkzeug.serving import run_simple

from eve_trade.web import app


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="python -m eve_trade.web", description="Run the EVE trade web apps.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--debug", action="store_true", help="reload on code changes and show tracebacks")
    arguments = parser.parse_args(argv)
    run_simple(arguments.host, arguments.port, app, use_reloader=arguments.debug,
               use_debugger=arguments.debug, threaded=True)


if __name__ == "__main__":
    main()
