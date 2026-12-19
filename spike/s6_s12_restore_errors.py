"""S6 — restore an earlier version (API-only parts; the UI-edit step is in s3_s6_ui.py).
S12 — validation and error mapping."""
import copy
import json
import time

from databricks.sdk.errors import DatabricksError

from common import config, genie
from common.canonical import definition_hash
from common.definitions import minimal_definition, rich_definition
from common.ids import new_id

cfg = config.load()
w = config.client(cfg)
R, cleanup = {}, []
ORDERS = next(t for t in cfg.tables if t.endswith(".orders"))
MISSING = ORDERS.rsplit(".", 1)[0] + ".zz_table_does_not_exist"

# ---------------- S6
v1 = rich_definition(cfg.tables)
a = genie.create(w, genie.display_name("s6"), cfg.warehouse_id, v1, description="v1 description")
aid = genie.agent_id(a)
cleanup.append(aid)
h1 = definition_hash(genie.get(w, aid)["definition"])

cur = genie.get(w, aid)
v2 = copy.deepcopy(cur["definition"])
v2["instructions"]["text_instruction"]["content"] += "\nV2 extra rule."
v2["config"]["sample_questions"].append({"id": new_id(), "question": "V2 question?"})
v2["benchmarks"]["questions"].insert(0, {"id": new_id(), "question": "V2 benchmark", "answer": [
    {"format": "GENIE_AGENT_BENCHMARK_ANSWER_FORMAT_SQL", "content": "SELECT 1"}]})
genie.update(w, aid, {"definition": v2, "display_name": a["display_name"] + "-v2", "description": "v2 description"},
             "definition,display_name,description", etag=cur["etag"])
after_v2 = genie.get(w, aid)
R["S6_2_v2_applied"] = {"hash_differs_from_v1": definition_hash(after_v2["definition"]) != h1}

# restore v1 (definition + display_name + description in one PATCH)
genie.update(w, aid, {"definition": v1, "display_name": a["display_name"], "description": "v1 description"},
             "definition,display_name,description", etag=after_v2["etag"])
restored = genie.get(w, aid)
R["S6_4_restore_v1"] = {"definition_hash_equals_v1": definition_hash(restored["definition"]) == h1,
                        "display_name_restored": restored["display_name"] == a["display_name"],
                        "description_restored": restored.get("description") == "v1 description"}

# stale etag restore
try:
    genie.update(w, aid, {"definition": v2}, "definition", etag=after_v2["etag"])
    R["S6_5_stale_etag_restore"] = {"rejected": False}
except DatabricksError as e:
    still = genie.get(w, aid)
    R["S6_5_stale_etag_restore"] = {"rejected": True, **genie.err(e),
                                    "agent_unchanged": definition_hash(still["definition"]) == h1}

# atomicity: invalid definition + metadata change in one PATCH
bad = copy.deepcopy(v1)
bad["resources"]["tables"] = list(reversed(bad["resources"]["tables"]))  # invalid ordering
cur = genie.get(w, aid)
try:
    genie.update(w, aid, {"definition": bad, "description": "SHOULD NOT APPLY"}, "definition,description", etag=cur["etag"])
    R["S6_7_atomic"] = {"rejected": False}
except DatabricksError as e:
    time.sleep(2)
    after = genie.get(w, aid)
    R["S6_7_atomic"] = {"rejected": True, "error_code": e.error_code,
                        "metadata_applied_anyway": after.get("description") == "SHOULD NOT APPLY",
                        "definition_unchanged": definition_hash(after["definition"]) == h1}

# restore to a missing table
missing = copy.deepcopy(v1)
missing["resources"]["tables"].append({"identifier": MISSING})
missing["resources"]["tables"].sort(key=lambda t: t["identifier"])
cur = genie.get(w, aid)
try:
    genie.update(w, aid, {"definition": missing}, "definition", etag=cur["etag"])
    R["S6_6_restore_missing_table"] = {"rejected": False}
except DatabricksError as e:
    R["S6_6_restore_missing_table"] = {"rejected": True, **genie.err(e)}


# ---------------- S12
def try_create(label, definition, **extra):
    try:
        x = genie.create(w, extra.pop("name", genie.display_name(f"s12-{label}")), extra.pop("warehouse", cfg.warehouse_id),
                         definition, **extra)
        cleanup.append(genie.agent_id(x))
        R[f"S12_{label}"] = {"rejected": False}
    except DatabricksError as e:
        R[f"S12_{label}"] = {"rejected": True, **genie.err(e)}


d = minimal_definition(cfg.tables)
d["resources"]["tables"] = [{"identifier": MISSING}]
try_create("missing_table", d)
try_create("bad_warehouse", minimal_definition(cfg.tables), warehouse="0123456789abcdef")
try_create("name_64_chars", minimal_definition(cfg.tables), name="spike-gf-" + "x" * 55)
try_create("name_with_slash", minimal_definition(cfg.tables), name="spike-gf-a/b")
d = minimal_definition(cfg.tables)
d.pop("resources")
try_create("no_resources", d)
d = rich_definition(cfg.tables)
d["benchmarks"]["questions"][0]["id"] = d["config"]["sample_questions"][0]["id"]
d["benchmarks"]["questions"].sort(key=lambda q: q["id"], reverse=True)
try_create("duplicate_ids_across_sections", d)
d = minimal_definition(cfg.tables)
d["resources"]["tables"][0]["column_configs"] = [{"column": "zz_no_such_column", "description": "x"}]
try_create("missing_column_config", d)

# pre-check: table existence via UC
for t in (ORDERS, MISSING):
    t0 = time.time()
    try:
        w.tables.get(t)
        R[f"S12_precheck_uc_get_{t.split('.')[-1]}"] = {"exists": True, "latency_s": round(time.time() - t0, 2)}
    except DatabricksError as e:
        R[f"S12_precheck_uc_get_{t.split('.')[-1]}"] = {"exists": False, "error_code": e.error_code, "latency_s": round(time.time() - t0, 2)}
t0 = time.time()
eff = w.api_client.do("GET", f"/api/2.1/unity-catalog/effective-permissions/table/{ORDERS}",
                      query={"principal": w.current_user.me().user_name})
R["S12_precheck_effective_permissions"] = {"ok": True, "latency_s": round(time.time() - t0, 2),
                                          "privileges": sorted({p["privilege"] for a in eff.get("privilege_assignments", []) for p in a.get("privileges", [])})}

for x in cleanup:
    try:
        genie.delete(w, x)
    except DatabricksError:
        pass
R["cleanup_deleted"] = len(cleanup)
print(json.dumps(R, indent=2))
