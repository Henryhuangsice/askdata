"""Offline DuckDB copies of each domain warehouse (离线数仓副本)."""
from __future__ import annotations

from functools import cache
from pathlib import Path

import duckdb

from app.eval.duckdb_loader import load_mysql_script

ROOT = Path(__file__).parents[2]


def _ecommerce(con):
    load_mysql_script(con, ROOT / "deploy" / "mysql" / "10_dw_ecommerce.sql")


def _medical(con):
    from app.datagen import medical
    medical.build().load_duckdb(con)


def _finance(con):
    from app.datagen import finance
    finance.build().load_duckdb(con)


LOADERS = {"ecommerce": _ecommerce, "medical": _medical, "finance": _finance}


@cache
def domain_duckdb(domain: str) -> "duckdb.DuckDBPyConnection":
    if domain not in LOADERS:
        raise KeyError(f"no offline dataset for domain {domain!r}")
    con = duckdb.connect(":memory:")
    LOADERS[domain](con)
    return con
