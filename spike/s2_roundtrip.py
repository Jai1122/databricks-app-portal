"""S2 — Definition round-trip fidelity."""
import copy
import json

from databricks.sdk.errors import DatabricksError

from common import config, genie
from common.canonical import canonicalize, definition_hash, diff_paths
from common.definitions import minimal_definition, rich_definition

cfg = config.load()
w = config.client(cfg)
R, cleanup = {}, []

# 1. create rich, compare submitted vs returned
submitted = rich_definition(cfg.tables)
try:
    created = genie.create(w, genie.display_name("s2-rich"), cfg.warehouse_id, submitted)
except DatabricksError as e:
    print(json.dumps({"1_create_rich": genie.err(e)}, indent=2))
    raise SystemExit(1)
aid = genie.agent_id(created)
cleanup.append(aid)
got = genie.get(w, aid)
returned = got["definition"]
R["1_rich_create"] = {
    "raw_equal": returned == submitted,
    "canonical_equal": canonicalize(returned) == canonicalize(submitted),
    "differences_raw": diff_paths(submitted, returned)[:30],
    "top_level_keys_returned": sorted(returned),
}

# 2. patch back unchanged
etag_before = got["etag"]
up = genie.update(w, aid, {"definition": returned}, "definition", etag=etag_before)
again = genie.get(w, aid)
R["2_noop_patch"] = {"canonical_equal": definition_hash(again["definition"]) == definition_hash(returned),
                     "etag_changed_on_noop": again["etag"] != etag_before,
                     "differences": diff_paths(returned, again["definition"])[:30]}


def expect_reject(label, definition):
    try:
        x = genie.create(w, genie.display_name(f"s2-{label}"), cfg.warehouse_id, definition)
        cleanup.append(genie.agent_id(x))
        back = genie.get(w, genie.agent_id(x))["definition"]
        R[f"3_{label}"] = {"rejected": False, "server_reordered": back != definition}
    except DatabricksError as e:
        R[f"3_{label}"] = {"rejected": True, **genie.err(e)}


# 3a. unsorted tables
d = copy.deepcopy(submitted)
d["resources"]["tables"] = list(reversed(d["resources"]["tables"]))
expect_reject("unsorted_tables", d)
# 3b. upper-case id
d = copy.deepcopy(submitted)
d["config"]["sample_questions"][0]["id"] = d["config"]["sample_questions"][0]["id"].upper()
expect_reject("uppercase_id", d)
# 3c. benchmarks ascending
d = copy.deepcopy(submitted)
d["benchmarks"]["questions"] = sorted(d["benchmarks"]["questions"], key=lambda q: q["id"])
expect_reject("benchmarks_ascending", d)
# 3d. sample questions descending
d = copy.deepcopy(submitted)
d["config"]["sample_questions"] = sorted(d["config"]["sample_questions"], key=lambda q: q["id"], reverse=True)
expect_reject("sample_questions_descending", d)

# 4. long text instruction
for size in (20000, 26000):
    d = minimal_definition(cfg.tables)
    d["instructions"]["text_instruction"]["content"] = "x" * size
    expect_reject(f"text_instruction_{size}_chars", d)

# 5. conclusion
R["5_lossless_roundtrip"] = R["1_rich_create"]["canonical_equal"] and R["2_noop_patch"]["canonical_equal"]

for a in cleanup:
    try:
        genie.delete(w, a)
    except DatabricksError:
        pass
R["cleanup_deleted"] = len(cleanup)
print(json.dumps(R, indent=2))
