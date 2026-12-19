"""Create two small SYNTHETIC tables (orders, customer) with the TPC-H column names the spike definitions use.
Only needed when the `samples` catalog is not available. All values are generated here — no real data.

Usage:  SPIKE_SYNTH_SCHEMA=<catalog>.<schema> python setup_synthetic_tables.py [--drop]
Then set SPIKE_TABLES=<catalog>.<schema>.orders,<catalog>.<schema>.customer
"""
import os
import re
import sys

from databricks.sdk import WorkspaceClient

target = os.getenv("SPIKE_SYNTH_SCHEMA", "")
if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*$", target):
    raise SystemExit("Set SPIKE_SYNTH_SCHEMA=<catalog>.<schema> (letters, digits, underscores)")
cat, sch = target.split(".")
q = lambda *parts: ".".join(f"`{p}`" for p in parts)  # noqa: E731 - identifiers validated above
w = WorkspaceClient(profile=os.environ["DATABRICKS_CONFIG_PROFILE"])
wh = os.environ["SPIKE_WAREHOUSE_ID"]


def run(sql: str, params: list | None = None):
    r = w.statement_execution.execute_statement(warehouse_id=wh, statement=sql, parameters=params, wait_timeout="50s")
    if r.status.state.value != "SUCCEEDED":
        raise SystemExit(f"Failed: {r.status.state.value} {r.status.error.message if r.status.error else ''}")


if "--drop" in sys.argv:
    run(f"DROP TABLE IF EXISTS {q(cat, sch, 'orders')}")
    run(f"DROP TABLE IF EXISTS {q(cat, sch, 'customer')}")
    print("dropped")
    raise SystemExit(0)

run(f"CREATE TABLE IF NOT EXISTS {q(cat, sch, 'customer')} "
    "(c_custkey BIGINT, c_name STRING, c_mktsegment STRING) COMMENT 'Synthetic data for the Genie framework spike'")
run(f"CREATE TABLE IF NOT EXISTS {q(cat, sch, 'orders')} "
    "(o_orderkey BIGINT, o_custkey BIGINT, o_orderstatus STRING, o_totalprice DECIMAL(12,2), "
    "o_orderdate DATE, o_orderpriority STRING) COMMENT 'Synthetic data for the Genie framework spike'")
run(f"INSERT INTO {q(cat, sch, 'customer')} VALUES "
    "(1,'Customer A','BUILDING'),(2,'Customer B','AUTOMOBILE'),(3,'Customer C','MACHINERY'),(4,'Customer D','BUILDING')")
run(f"INSERT INTO {q(cat, sch, 'orders')} VALUES "
    "(10,1,'F',120.50,DATE'1995-01-03','1-URGENT'),(11,1,'O',99.99,DATE'1996-02-10','2-HIGH'),"
    "(12,2,'F',310.00,DATE'1995-06-21','3-MEDIUM'),(13,3,'P',45.25,DATE'1997-11-05','1-URGENT'),"
    "(14,4,'F',78.10,DATE'1995-09-14','5-LOW')")
print(f"created {cat}.{sch}.orders and {cat}.{sch}.customer")
