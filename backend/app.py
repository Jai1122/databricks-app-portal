"""FastAPI entry point — the equivalent of your Spring Boot application + controllers."""
import os
from collections import deque

from databricks.sdk.errors import DatabricksError
from databricks.sql.exc import Error as SqlError
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from agents import router as agents_router
from auth import get_user_token
from common import parse_name
from db import run_many, run_query

app = FastAPI(title="Data Observability Portal")
app.include_router(agents_router)        # /api/agents/... (Agents part of the portal)

# Spike-only feasibility routes (branch spike/genie-framework); off unless explicitly enabled
if os.getenv("SPIKE_ROUTES_ENABLED", "false").lower() == "true":
    from spike_routes import router as spike_router
    app.include_router(spike_router)


# ----------------------------------------------------------------------
# Error handling (≈ @ControllerAdvice)
# ----------------------------------------------------------------------
@app.exception_handler(SqlError)
def sql_error(_: Request, exc: SqlError):
    """Turn warehouse errors (e.g. no permission) into a readable 502 instead of a crash."""
    return JSONResponse(status_code=502, content={"detail": f"Query failed: {exc}"})


@app.exception_handler(DatabricksError)
def databricks_error(_: Request, exc: DatabricksError):
    """Databricks REST API errors (Genie etc.) that the code didn't handle explicitly."""
    return JSONResponse(status_code=502, content={"detail": f"Databricks API error: {exc}"})


# ----------------------------------------------------------------------
# Identity
# ----------------------------------------------------------------------
@app.get("/api/me")
def me(request: Request, token: str = Depends(get_user_token)):
    """Proves which identity Unity Catalog sees."""
    rows = run_query("SELECT current_user() AS sql_user", token)
    return {
        "header_email": request.headers.get("x-forwarded-email"),  # set by the proxy when deployed
        "sql_user": rows[0]["sql_user"],                          # what Unity Catalog thinks
    }


# ----------------------------------------------------------------------
# Catalog screen — information_schema (filtered per user)
# ----------------------------------------------------------------------
CATALOG_SQL = """
SELECT
  t.table_catalog AS catalog,
  t.table_schema  AS schema,
  t.table_name    AS name,
  t.table_type    AS type,
  t.table_owner   AS owner,
  t.comment       AS description,
  array_join(collect_list(concat(tt.tag_name, '=', tt.tag_value)), ', ') AS tags
FROM system.information_schema.tables t
LEFT JOIN system.information_schema.table_tags tt
  ON  tt.catalog_name = t.table_catalog
  AND tt.schema_name  = t.table_schema
  AND tt.table_name   = t.table_name
WHERE t.table_catalog NOT IN ('system', 'samples')   -- hide built-in catalogs
  AND t.table_schema <> 'information_schema'
  AND t.table_schema <> 'portal_admin'               -- the portal's own internal tables
  AND t.table_name NOT LIKE '%\\_profile\\_metrics'   -- hide data-profiling output tables;
  AND t.table_name NOT LIKE '%\\_drift\\_metrics'     -- they appear under Quality instead
GROUP BY ALL
ORDER BY catalog, schema, name
"""


@app.get("/api/catalog")
def catalog(token: str = Depends(get_user_token)):
    return run_query(CATALOG_SQL, token)


# ----------------------------------------------------------------------
# Schema contract — columns, types, nullability, PII, constraints
# ----------------------------------------------------------------------
COLUMNS_SQL = """
SELECT
  c.ordinal_position       AS position,
  c.column_name            AS name,
  c.full_data_type         AS type,
  c.is_nullable = 'YES'    AS nullable,
  c.comment                AS description,
  max(CASE WHEN ct.tag_name = 'pii' THEN ct.tag_value END) AS pii
FROM system.information_schema.columns c
LEFT JOIN system.information_schema.column_tags ct
  ON  ct.catalog_name = c.table_catalog AND ct.schema_name = c.table_schema
  AND ct.table_name   = c.table_name    AND ct.column_name = c.column_name
WHERE c.table_catalog = :cat AND c.table_schema = :sch AND c.table_name = :tbl
GROUP BY ALL
ORDER BY position
"""

CONSTRAINTS_SQL = """
SELECT
  tc.constraint_name AS name,
  tc.constraint_type AS type,
  array_join(collect_list(kcu.column_name), ', ') AS columns
FROM system.information_schema.table_constraints tc
JOIN system.information_schema.key_column_usage kcu
  ON  kcu.constraint_catalog = tc.constraint_catalog
  AND kcu.constraint_schema  = tc.constraint_schema
  AND kcu.constraint_name    = tc.constraint_name
WHERE tc.table_catalog = :cat AND tc.table_schema = :sch AND tc.table_name = :tbl
GROUP BY ALL
"""


@app.get("/api/schema")
def schema_contract(name: str, token: str = Depends(get_user_token)):
    cat, sch, tbl = parse_name(name)
    p = {"cat": cat, "sch": sch, "tbl": tbl}
    columns, constraints = run_many(token, (COLUMNS_SQL, p), (CONSTRAINTS_SQL, p))
    if not columns:
        # Either it doesn't exist, or this user can't see it — same answer either way
        raise HTTPException(404, f"{name} not found or not accessible")
    return {"name": name, "columns": columns, "constraints": constraints}


# ----------------------------------------------------------------------
# Lineage — system.access tables (NOT filtered per user: see gap #1)
# ----------------------------------------------------------------------
EDGES_SQL = """
SELECT DISTINCT source_table_full_name AS src, target_table_full_name AS tgt
FROM system.access.table_lineage
WHERE source_table_full_name IS NOT NULL
  AND target_table_full_name IS NOT NULL
  AND event_time >= current_date() - INTERVAL 90 DAYS
"""

COLUMN_LINEAGE_SQL = """
SELECT DISTINCT target_column_name AS column, source_table_full_name AS source_table,
       source_column_name AS source_column
FROM system.access.column_lineage
WHERE target_table_full_name = :name
  AND event_time >= current_date() - INTERVAL 90 DAYS
ORDER BY column, source_table
"""


def walk(start: str, edges: list[dict], direction: str) -> list[dict]:
    """Breadth-first walk of the lineage graph. Each table appears once, at its nearest hop."""
    step_from, step_to = ("tgt", "src") if direction == "upstream" else ("src", "tgt")
    seen, out, queue = {start}, [], deque([(start, 0)])
    while queue:
        node, hops = queue.popleft()
        for e in edges:
            nxt = e[step_to]
            if e[step_from] == node and nxt not in seen:
                seen.add(nxt)
                out.append({"table": nxt, "hops": hops + 1, "via": node})
                queue.append((nxt, hops + 1))
    return out


@app.get("/api/lineage")
def lineage(name: str, token: str = Depends(get_user_token)):
    parse_name(name)
    # Demo-sized: loads all edges once, then walks in Python.
    # At client scale, filter edges in SQL or walk level-by-level.
    edges, columns = run_many(token, (EDGES_SQL, None), (COLUMN_LINEAGE_SQL, {"name": name}))
    return {
        "name": name,
        "upstream": walk(name, edges, "upstream"),
        "downstream": walk(name, edges, "downstream"),   # = impact
        "column_lineage": columns,
    }


# ----------------------------------------------------------------------
# Data quality — output of Databricks data profiling (a Delta table)
# ----------------------------------------------------------------------
QUALITY_SQL = """
WITH latest AS (
  SELECT max(window.end) AS w FROM IDENTIFIER(:mt) WHERE log_type = 'INPUT'
)
SELECT column_name, data_type, count, num_nulls,
       round(percent_null, 2)     AS percent_null,
       distinct_count,
       round(percent_distinct, 2) AS percent_distinct,
       min, max, round(avg, 2)    AS avg,
       window.end                 AS profiled_at
FROM IDENTIFIER(:mt), latest
WHERE log_type = 'INPUT' AND slice_key IS NULL AND window.end = latest.w
ORDER BY column_name
"""


@app.get("/api/quality")
def quality(name: str, token: str = Depends(get_user_token)):
    parse_name(name)
    try:
        # IDENTIFIER() lets us parameterise a table name safely
        rows = run_query(QUALITY_SQL, token, {"mt": f"{name}_profile_metrics"})
    except SqlError as e:
        if "TABLE_OR_VIEW_NOT_FOUND" in str(e):
            return {"name": name, "enabled": False}
        raise
    table_row = next((r for r in rows if r["column_name"] == ":table"), None)
    return {
        "name": name,
        "enabled": True,
        "profiled_at": rows[0]["profiled_at"] if rows else None,
        "row_count": table_row["count"] if table_row else None,
        "columns": [r for r in rows if r["column_name"] != ":table"],
    }


# Serve the React build (frontend `npm run build` writes to ./static).
# Mounted last so /api/* routes take priority.
if os.path.isdir("static"):
    app.mount("/", StaticFiles(directory="static", html=True), name="static")
