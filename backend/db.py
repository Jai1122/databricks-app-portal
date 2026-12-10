"""Data access helper — the equivalent of Spring's JdbcTemplate.

Opens a connection to the SQL warehouse *with the token you pass in*,
so Unity Catalog checks permissions for whoever owns that token.
"""
import os

from databricks import sql

from auth import cfg

WAREHOUSE_ID = os.environ["DATABRICKS_WAREHOUSE_ID"]
HOSTNAME = cfg.host.replace("https://", "").rstrip("/")


def _connect(token: str):
    return sql.connect(
        server_hostname=HOSTNAME,
        http_path=f"/sql/1.0/warehouses/{WAREHOUSE_ID}",
        access_token=token,
    )


def _fetch(cur, query: str, params: dict | None) -> list[dict]:
    cur.execute(query, params or {})
    columns = [c[0] for c in cur.description]
    return [dict(zip(columns, row)) for row in cur.fetchall()]


def run_query(query: str, token: str, params: dict | None = None) -> list[dict]:
    """Run SQL as the owner of `token` and return rows as a list of dicts.

    Use named parameters for user input, never string formatting:
        run_query("SELECT ... WHERE table_name = :name", token, {"name": "orders"})
    """
    with _connect(token) as conn, conn.cursor() as cur:
        return _fetch(cur, query, params)


def run_many(token: str, *queries: tuple[str, dict | None]) -> list[list[dict]]:
    """Run several queries on ONE connection (opening a connection is the slow part)."""
    with _connect(token) as conn, conn.cursor() as cur:
        return [_fetch(cur, q, p) for q, p in queries]
