"""S11 — aggregate audit check (no row data): which Genie actions were logged today, and whether by the current user.
Usage:  python s11_audit.py [--since 2026-12-19T09:00:00Z]
"""
import argparse
import json

from common import config

ap = argparse.ArgumentParser()
ap.add_argument("--since", help="ISO timestamp (UTC); default = start of yesterday")
args = ap.parse_args()
cfg = config.load()
w = config.client(cfg)
me = w.current_user.me().user_name


def query(statement: str, params: list[dict]):
    r = w.api_client.do("POST", "/api/2.0/sql/statements", body={
        "warehouse_id": cfg.warehouse_id, "statement": statement, "parameters": params, "wait_timeout": "50s"})
    if r["status"]["state"] != "SUCCEEDED":
        return {"state": r["status"]["state"], "error": (r["status"].get("error") or {}).get("message", "")[:300]}
    cols = [c["name"] for c in r["manifest"]["schema"]["columns"]]
    return [dict(zip(cols, row)) for row in r.get("result", {}).get("data_array", [])]


since_filter = "event_time >= :since" if args.since else "event_date >= current_date() - INTERVAL 1 DAYS"
params = [{"name": "svc", "value": "aibiGenie"}, {"name": "me", "value": me}]
if args.since:
    params.append({"name": "since", "value": args.since, "type": "TIMESTAMP"})
genie = query(f"SELECT action_name, user_identity.email = :me AS by_current_user, count(*) AS n, "
              f"max(event_time) AS last_seen FROM system.access.audit "
              f"WHERE service_name = :svc AND {since_filter} GROUP BY ALL ORDER BY last_seen", params)
acl = query("SELECT service_name, action_name, count(*) AS n FROM system.access.audit "
            "WHERE event_date >= current_date() - INTERVAL 1 DAYS AND action_name = :a GROUP BY ALL",
            [{"name": "a", "value": "changeWorkspaceAcl"}])
print(json.dumps({"genie_actions": genie, "acl_changes": acl}, indent=2, default=str))
