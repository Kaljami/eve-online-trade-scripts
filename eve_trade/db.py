"""Database engines, created lazily and shared per process."""
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.engine import URL, Engine

from eve_trade.config import env

# Database name -> environment variables for (user, password, host, database)
DATABASES = {
    "main": ("mysql_user", "mysql_password", "mysql_host", "mysql_database"),
    "fuzz": ("mysql_user", "mysql_password", "mysql_host", "mysql_database_fuzzworks"),
    "stats": ("stats_mysql_user", "stats_mysql_password", "stats_mysql_host", "stats_mysql_database"),
}


def credentials(name: str = "main") -> dict:
    user, password, host, database = (env(key) for key in DATABASES[name])
    return {"user": user, "password": password, "host": host, "database": database}


@lru_cache(maxsize=None)
def get_engine(name: str = "main") -> Engine:
    settings = credentials(name)
    return create_engine(URL.create(
        "mysql+pymysql", username=settings["user"], password=settings["password"],
        host=settings["host"], database=settings["database"],
    ), pool_pre_ping=True)


def db_connection(fuzz: bool = False) -> Engine:
    return get_engine("fuzz" if fuzz else "main")


def mysql_connect(name: str = "main"):
    import mysql.connector

    return mysql.connector.connect(**credentials(name))
