"""S2b — Spaces API (serialized_space v2) round trip and format rules, since in-app OBO must use the Spaces API."""
import copy
import json

from databricks.sdk.errors import DatabricksError

from common import config, genie
from common.canonical import diff_paths
from common.definitions import rich_definition

cfg = config.load()
w = config.client(cfg)
SP = "/api/2.0/genie/spaces"
R, cleanup = {}, []


def sget(sid):
    s = w.api_client.do("GET", f"{SP}/{sid}", query={"include_serialized_space": "true"})
    return s, json.loads(s["serialized_space"])


def screate(label, ser):
    s = w.api_client.do("POST", SP, body={"warehouse_id": cfg.warehouse_id, "title": genie.display_name(label),
                                          "serialized_space": json.dumps(ser)})
    cleanup.append(s["space_id"])
    return s["space_id"]


# 1. Rich agent via Agents API, read as serialized_space
a = genie.create(w, genie.display_name("s2b-src"), cfg.warehouse_id, rich_definition(cfg.tables))
src_id = genie.agent_id(a)
cleanup.append(src_id)
_, ser = sget(src_id)
R["1_serialized_shape"] = {
    "top_keys": sorted(ser), "version": ser.get("version"),
    "instructions_keys": sorted(ser.get("instructions", {})),
    "data_sources_keys": sorted(ser.get("data_sources", {})),
    "text_instructions_is_list": isinstance(ser.get("instructions", {}).get("text_instructions"), list),
    "text_content_type": type(ser["instructions"]["text_instructions"][0]["content"]).__name__,
    "sample_question_type": type(ser["config"]["sample_questions"][0]["question"]).__name__,
    "example_sql_type": type(ser["instructions"]["example_question_sqls"][0]["sql"]).__name__,
    "benchmark_ids_order": "desc" if [q["id"] for q in ser["benchmarks"]["questions"]] == sorted([q["id"] for q in ser["benchmarks"]["questions"]], reverse=True) else "asc" if [q["id"] for q in ser["benchmarks"]["questions"]] == sorted([q["id"] for q in ser["benchmarks"]["questions"]]) else "other",
    "join_spec_keys": sorted(ser["instructions"]["join_specs"][0]),
    "join_sql_elements": len(ser["instructions"]["join_specs"][0]["sql"]),
    "sql_functions_location": "instructions" if "sql_functions" in ser.get("instructions", {}) else "data_sources" if "sql_functions" in ser.get("data_sources", {}) else "absent",
}

# 2. Create a new space from that serialized_space; compare
new_id = screate("s2b-copy", ser)
_, ser2 = sget(new_id)
R["2_create_from_serialized"] = {"equal": ser2 == ser, "differences": diff_paths(ser, ser2)[:20]}

# 3. No-op PATCH
s3, before = sget(new_id)
w.api_client.do("PATCH", f"{SP}/{new_id}", body={"serialized_space": json.dumps(before), "etag": s3["etag"]})
s4, after = sget(new_id)
R["3_noop_patch"] = {"equal": after == before, "etag_changed": s4["etag"] != s3["etag"]}

# 4. Agents API view of the space created from serialized -> equals original agent definition?
R["4_agents_view_equal_to_source"] = genie.get(w, new_id)["definition"] == genie.get(w, src_id)["definition"]


# 5. Format rules
def expect(label, mutate):
    d = copy.deepcopy(ser)
    mutate(d)
    try:
        sid = screate(f"s2b-{label}", d)
        _, back = sget(sid)
        R[f"5_{label}"] = {"rejected": False, "stored_equal_to_submitted": back == d}
    except DatabricksError as e:
        R[f"5_{label}"] = {"rejected": True, **genie.err(e)}


expect("tables_unsorted", lambda d: d["data_sources"]["tables"].reverse())
expect("benchmarks_reversed", lambda d: d["benchmarks"]["questions"].reverse())
expect("sample_questions_reversed", lambda d: d["config"]["sample_questions"].reverse())
expect("no_version", lambda d: d.pop("version"))
expect("two_text_instructions", lambda d: d["instructions"]["text_instructions"].append(
    {"id": "f" * 32, "content": ["second block"]}))

# 6. Stale etag on Spaces PATCH (first change the definition so the old etag is really stale)
cur, conf = sget(new_id)
changed = copy.deepcopy(conf)
changed["instructions"]["text_instructions"][0]["content"] = ["changed once"]
w.api_client.do("PATCH", f"{SP}/{new_id}", body={"serialized_space": json.dumps(changed), "etag": cur["etag"]})
try:
    w.api_client.do("PATCH", f"{SP}/{new_id}", body={"serialized_space": json.dumps(conf), "etag": cur["etag"]})
    R["6_stale_etag"] = {"rejected": False}
except DatabricksError as e:
    R["6_stale_etag"] = {"rejected": True, **genie.err(e)}
# 6b. Does a description-only PATCH change the Spaces etag?
c1, _ = sget(new_id)
w.api_client.do("PATCH", f"{SP}/{new_id}", body={"description": "meta only"})
c2, _ = sget(new_id)
R["6b_meta_only_changes_etag"] = c2["etag"] != c1["etag"]

for x in cleanup:
    try:
        genie.delete(w, x)
    except DatabricksError:
        pass
R["cleanup_deleted"] = len(cleanup)
print(json.dumps(R, indent=2))
