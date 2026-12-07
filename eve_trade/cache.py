"""Pickled values cached in Redis, mirrored to ``cache/<key>.pkl`` as a fallback."""
import logging
import os
import pickle

import redis

from eve_trade.config import env

CACHE_DIRECTORY = "cache"


def redis_connection() -> redis.Redis:
    return redis.Redis(host=env("redis_host"), port=6379, db=0)


def _pickle_path(key: str) -> str:
    return os.path.join(CACHE_DIRECTORY, f"{key}.pkl")


def save(key: str, value) -> None:
    os.makedirs(CACHE_DIRECTORY, exist_ok=True)
    try:
        redis_connection().set(key, pickle.dumps(value))
    except Exception as error:
        logging.warning("Could not save %s to Redis (%s); saving only as pickle", key, error)
    with open(_pickle_path(key), "wb") as file:
        pickle.dump(value, file)


def load(key: str):
    try:
        cached = redis_connection().get(key)
    except Exception as error:
        logging.warning("Could not read %s from Redis (%s); using pickle", key, error)
        cached = None
    if cached:
        return pickle.loads(cached)
    with open(_pickle_path(key), "rb") as file:
        return pickle.load(file)
