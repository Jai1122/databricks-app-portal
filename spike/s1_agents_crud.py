"""S1 — Genie Agents API CRUD as a user (local U2M OAuth)."""
import json
import time

from databricks.sdk.errors import DatabricksError

from common import config, genie
from common.definitions import minimal_definition
from common.ids import new_id

cfg = config.load()
w = config.client(cfg)
R = {}

# 1. create
t0 = time.time()
created = genie.create(w, genie.display_name("s1"), cfg.warehouse_id, minimal_definition(cfg.tables))
aid = genie.agent_id(created)
R["1_create"] = {"latency_s": round(time.time() - t0, 2), "fields": sorted(created), "name_format": created["name"].split("/")[0] + "/<id>",
                 "id_len": len(aid), "effective_parent_path_kind": "user home" if "/Users/" in created.get("effective_parent_path", "") else created.get("effective_parent_path"),
                 "has_etag": "etag" in created}
etag0 = created.get("etag")

# 2. get
got = genie.get(w, aid)
R["2_get"] = {"fields": sorted(got), "definition_returned": "definition" in got, "etag_equal_to_create": got.get("etag") == etag0}

# 3. list (basic / full) + visibility lag
for view in ("GENIE_AGENT_VIEW_BASIC", "GENIE_AGENT_VIEW_FULL"):
    t0, found, fields = time.time(), False, []
    while time.time() - t0 < 120:
        items = genie.list_all(w, view)
        hit = [a for a in items if genie.agent_id(a) == aid]
        if hit:
            found, fields = True, sorted(hit[0])
            break
        time.sleep(5)
    R[f"3_list_{view}"] = {"found": found, "seconds_to_appear": round(time.time() - t0, 1), "fields": fields}

# 4. metadata-only update
u1 = genie.update(w, aid, {"description": "updated description"}, "description")
R["4_update_description"] = {"etag_changed": u1.get("etag") != etag0, "update_time_changed": u1.get("update_time") != got.get("update_time")}
etag_after_meta = u1.get("etag")

# 5. definition update with current etag
d = genie.get(w, aid)["definition"]
d["config"]["sample_questions"].append({"id": new_id(), "question": "What is the latest date?"})
u2 = genie.update(w, aid, {"definition": d}, "definition", etag=etag_after_meta)
R["5_update_definition"] = {"ok": True, "etag_changed": u2.get("etag") != etag_after_meta}

# 6. stale etag
try:
    genie.update(w, aid, {"description": "should fail"}, "description", etag=etag0 if etag0 != u2.get("etag") else "0" * 8)
    R["6_stale_etag"] = {"rejected": False, "note": "metadata-only update with stale etag accepted"}
except DatabricksError as e:
    R["6_stale_etag"] = {"rejected": True, **genie.err(e)}
try:
    d2 = genie.get(w, aid)["definition"]
    genie.update(w, aid, {"definition": d2}, "definition", etag=etag_after_meta)
    R["6b_stale_etag_definition"] = {"rejected": False}
except DatabricksError as e:
    R["6b_stale_etag_definition"] = {"rejected": True, **genie.err(e)}

# 7. SDK parity
sdk_agent = w.genie_agents.get_genie_agent(name=f"agents/{aid}")
R["7_sdk_parity"] = {"sdk_etag_equals_rest": sdk_agent.etag == genie.get(w, aid).get("etag"),
                     "sdk_definition_type": type(sdk_agent.definition).__name__}

# 8. delete + reuse id
cur = genie.get(w, aid)
genie.delete(w, aid, etag=cur.get("etag"))
try:
    genie.get(w, aid)
    R["8_get_after_delete"] = {"still_found": True}
except DatabricksError as e:
    R["8_get_after_delete"] = genie.err(e)
try:
    again = genie.create(w, genie.display_name("s1-reuse"), cfg.warehouse_id, minimal_definition(cfg.tables), genie_agent_id=aid)
    R["8_reuse_trashed_id"] = {"accepted": True}
    genie.delete(w, genie.agent_id(again))
except DatabricksError as e:
    R["8_reuse_trashed_id"] = genie.err(e)

# extra: caller-chosen id
cid = new_id()
try:
    c = genie.create(w, genie.display_name("s1-chosen-id"), cfg.warehouse_id, minimal_definition(cfg.tables), genie_agent_id=cid)
    R["extra_caller_chosen_id"] = {"accepted": True, "id_matches": genie.agent_id(c) == cid}
    genie.delete(w, cid)
except DatabricksError as e:
    R["extra_caller_chosen_id"] = genie.err(e)

print(json.dumps(R, indent=2))
