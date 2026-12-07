"""Command line entry point for the scheduled jobs.

Examples::

    python -m eve_trade.jobs contract-scan                 # one run, for cron
    python -m eve_trade.jobs contract-scan --loop 600      # run every 10 minutes, for Docker
    python -m eve_trade.jobs statistics --retries 3        # retry a failed run up to 3 times
"""
import argparse
import logging
from logging.handlers import RotatingFileHandler
import os
import signal
import subprocess
import sys
import threading

from eve_trade.config import ensure_data_directories
from eve_trade.jobs import JOBS, job_function


def configure_logging(job: str) -> None:
    os.makedirs("logs", exist_ok=True)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s",
        handlers=[
            RotatingFileHandler(f"logs/{job}.log", maxBytes=10 * 1024 * 1024, backupCount=3),
            logging.StreamHandler(),
        ],
    )


def run_once(job: str, refresh_static: bool = False) -> None:
    function = job_function(job)
    if job == "setup":
        function(refresh=refresh_static)
    elif job == "update-caches":
        function(force=True)
    else:
        function()


def run_with_retries(job: str, retries: int, retry_delay: float, stopping: threading.Event, attempt) -> int:
    """Call ``attempt()`` until it returns exit code 0, at most ``retries + 1`` times."""
    for number in range(retries + 1):
        returncode = attempt()
        if returncode == 0 or stopping.is_set():
            return returncode
        if number < retries:
            logging.warning("%s failed with exit code %s; retrying in %s seconds", job, returncode, retry_delay)
            stopping.wait(retry_delay)
    return returncode


def run_loop(job: str, interval: float, retries: int, retry_delay: float, once: bool = False) -> None:
    """Run the job in a fresh child process every ``interval`` seconds until SIGTERM or SIGINT.

    Each run gets a new process so memory and module-level state never leak between runs.
    A failed run is logged and the loop continues, like cron would.
    With ``once``, a failed run raises instead, so the caller can see the error.
    """
    if interval < 1:
        raise ValueError("The loop interval must be at least 1 second")
    stopping = threading.Event()
    process = None

    def stop(signum, frame):
        stopping.set()
        if process is not None and process.poll() is None:
            process.terminate()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    def attempt() -> int:
        nonlocal process
        logging.info("Starting %s", job)
        process = subprocess.Popen([sys.executable, "-m", "eve_trade.jobs", job])
        if stopping.is_set() and process.poll() is None:
            process.terminate()
        return process.wait()

    while not stopping.is_set():
        returncode = run_with_retries(job, retries, retry_delay, stopping, attempt)
        if stopping.is_set():
            return
        if returncode:
            if once:
                raise RuntimeError(f"{job} failed with exit code {returncode}")
            logging.error("%s failed with exit code %s", job, returncode)
        else:
            logging.info("%s complete", job)
        if once:
            return
        logging.info("Next %s run in %s seconds", job, interval)
        stopping.wait(interval)


def parse_arguments(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m eve_trade.jobs", description="Run a scheduled job.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="jobs:\n" + "\n".join(f"  {name:<15} {description}" for name, (_, _, description) in JOBS.items()),
    )
    parser.add_argument("job", choices=JOBS, metavar="job")
    parser.add_argument("--loop", type=float, metavar="SECONDS", help="repeat every SECONDS until stopped")
    parser.add_argument("--retries", type=int, default=0, help="retry a failed run this many times (default 0)")
    parser.add_argument("--retry-delay", type=float, default=10, metavar="SECONDS", help="wait between retries (default 10)")
    parser.add_argument("--refresh-static", action="store_true", help="setup: download static data again")
    return parser.parse_args(argv)


def main(argv=None) -> None:
    arguments = parse_arguments(argv)
    configure_logging(arguments.job)
    ensure_data_directories()
    if arguments.loop:
        run_loop(arguments.job, arguments.loop, arguments.retries, arguments.retry_delay)
        return

    def attempt() -> int:
        try:
            run_once(arguments.job, arguments.refresh_static)
            return 0
        except Exception:
            logging.exception("%s failed", arguments.job)
            return 1

    sys.exit(run_with_retries(arguments.job, arguments.retries, arguments.retry_delay, threading.Event(), attempt))


if __name__ == "__main__":
    main()
