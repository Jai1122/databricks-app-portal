"""Spike configuration: everything comes from environment variables (no hardcoded workspace values)."""
import os
import re
from dataclasses import dataclass

from databricks.sdk import WorkspaceClient

IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")
TABLE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*$")
PREFIX = "spike-gf-"


def _csv(name: str) -> list[str]:
    return [v.strip() for v in os.getenv(name, "").split(",") if v.strip()]


@dataclass(frozen=True)
class SpikeConfig:
    profile: str
    warehouse_id: str
    tables: list[str]
    no_access_table: str | None
    test_group: str | None
    platform_group: str | None
    second_user: str | None
    lakebase_endpoint: str | None


def load() -> SpikeConfig:
    tables = _csv("SPIKE_TABLES") or ["samples.nyctaxi.trips"]
    for t in tables:
        if not TABLE_RE.match(t):
            raise SystemExit(f"Invalid table name in SPIKE_TABLES: {t}")
    profile = os.getenv("DATABRICKS_CONFIG_PROFILE")
    warehouse = os.getenv("SPIKE_WAREHOUSE_ID")
    if not profile or not warehouse:
        raise SystemExit("Set DATABRICKS_CONFIG_PROFILE and SPIKE_WAREHOUSE_ID")
    return SpikeConfig(
        profile=profile,
        warehouse_id=warehouse,
        tables=tables,
        no_access_table=os.getenv("SPIKE_NO_ACCESS_TABLE") or None,
        test_group=os.getenv("SPIKE_TEST_GROUP") or None,
        platform_group=os.getenv("SPIKE_PLATFORM_GROUP") or None,
        second_user=os.getenv("SPIKE_SECOND_USER") or None,
        lakebase_endpoint=os.getenv("SPIKE_LAKEBASE_ENDPOINT") or None,
    )


def client(cfg: SpikeConfig) -> WorkspaceClient:
    return WorkspaceClient(profile=cfg.profile)
