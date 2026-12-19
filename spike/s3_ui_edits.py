"""S3 — UI edits visible through the API.
Usage:  python s3_ui_edits.py prepare   -> creates the agent, stores etag/hash baseline
        python s3_ui_edits.py check     -> compares after the human edited it in the Genie UI
        python s3_ui_edits.py restore   -> restores the baseline over the UI edits (S6), verifies, trashes the agent
"""
import json
import pathlib
import sys

from common import config, genie
from common.canonical import definition_hash, diff_paths
from common.definitions import rich_definition

STATE = pathlib.Path(__file__).parent / "state" / "s3.json"
cfg = config.load()
w = config.client(cfg)

if sys.argv[1] == "prepare":
    a = genie.create(w, genie.display_name("s3-ui"), cfg.warehouse_id, rich_definition(cfg.tables))
    g = genie.get(w, genie.agent_id(a))
    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(json.dumps({"id": genie.agent_id(a), "etag": g["etag"], "display_name": g["display_name"],
                                 "hash": definition_hash(g["definition"]), "definition": g["definition"]}))
    print(json.dumps({"agent_id": genie.agent_id(a), "display_name": g["display_name"]}))
elif sys.argv[1] == "restore":
    s = json.loads(STATE.read_text())
    cur = genie.get(w, s["id"])
    genie.update(w, s["id"], {"definition": s["definition"], "display_name": s["display_name"]},
                 "definition,display_name", etag=cur["etag"])
    after = genie.get(w, s["id"])
    print(json.dumps({"restored_over_ui_edits": definition_hash(after["definition"]) == s["hash"],
                      "name_restored": after["display_name"] == s["display_name"],
                      "etag_changed_again": after["etag"] != cur["etag"]}, indent=2))
    genie.delete(w, s["id"])
    print("agent trashed")
else:
    s = json.loads(STATE.read_text())
    g = genie.get(w, s["id"])
    changed = diff_paths(s["definition"], g["definition"])
    print(json.dumps({
        "etag_changed": g["etag"] != s["etag"],
        "definition_hash_changed": definition_hash(g["definition"]) != s["hash"],
        "display_name_changed": g["display_name"] != s["display_name"],
        "changed_paths": changed,
        "instruction_lines_now": g["definition"].get("instructions", {}).get("text_instruction", {}).get("content", "").count("\n") + 1,
        "sample_questions_now": len(g["definition"].get("config", {}).get("sample_questions", [])),
        "benchmarks_now": len(g["definition"].get("benchmarks", {}).get("questions", [])),
    }, indent=2))
