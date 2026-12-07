"""Single place for reading configuration.

Values come from environment variables, optionally loaded from a ``.env`` file in
the working directory. Existing environment variables always win, so Docker
Compose settings override ``.env``. Data directories (``cache``, ``static``,
``logs``, ``sessions`` ...) are relative to the working directory, which is the
repository root locally and ``/app`` in Docker.
"""
from functools import lru_cache
import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIRECTORIES = ("cache", "static", "logs", "exports", "sessions", "sessions_stats")


@lru_cache(maxsize=None)
def load_env() -> None:
    load_dotenv()


def env(name: str, default: str | None = None) -> str | None:
    load_env()
    return os.getenv(name, default)


def env_float(name: str, default: float) -> float:
    value = env(name)
    return default if value in (None, "") else float(value)


def env_int(name: str, default: int) -> int:
    value = env(name)
    return default if value in (None, "") else int(value)


def env_flag(name: str, default: bool = False) -> bool:
    value = env(name)
    if value in (None, ""):
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def env_list(name: str) -> list[str]:
    value = env(name) or ""
    return [item.strip() for item in value.split(",") if item.strip()]


def ensure_data_directories(names=DATA_DIRECTORIES) -> None:
    for name in names:
        Path(name).mkdir(parents=True, exist_ok=True)
