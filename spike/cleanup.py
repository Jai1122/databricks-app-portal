"""Trash every Genie agent named spike-gf-* that the current user created. Nothing else is touched."""
import json

from databricks.sdk.errors import DatabricksError

from common import config, genie
from common.config import PREFIX

cfg = config.load()
w = config.client(cfg)
me = w.current_user.me().user_name
deleted, skipped = [], []
for a in genie.list_all(w, "GENIE_AGENT_VIEW_FULL"):
    if not a["display_name"].startswith(PREFIX):
        continue
    aid = genie.agent_id(a)
    try:
        acl = w.api_client.do("GET", f"/api/2.0/permissions/genie/{aid}")
        owner = any(e.get("user_name") == me and any(p["permission_level"] == "CAN_MANAGE" and not p.get("inherited")
                                                     for p in e["all_permissions"])
                    for e in acl["access_control_list"])
        created_by_me = (a.get("effective_parent_path") or "").startswith(f"/Users/{me}") or owner
        if not created_by_me:
            skipped.append(a["display_name"])
            continue
        genie.delete(w, aid)
        deleted.append(a["display_name"])
    except DatabricksError as e:
        skipped.append(f"{a['display_name']}: {genie.err(e)['error_code']}")
print(json.dumps({"deleted": deleted, "skipped": skipped}, indent=2))
