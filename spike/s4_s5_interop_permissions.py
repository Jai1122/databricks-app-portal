"""S4 — Agents API <-> Spaces API interop.  S5 — Permissions API on Genie agents."""
import json

from databricks.sdk.errors import DatabricksError

from common import config, genie
from common.definitions import minimal_definition

cfg = config.load()
w = config.client(cfg)
R, cleanup = {}, []

a = genie.create(w, genie.display_name("s4"), cfg.warehouse_id, minimal_definition(cfg.tables))
aid = genie.agent_id(a)
cleanup.append(aid)

# S4.1 read via Spaces API with the agent id
try:
    sp = w.api_client.do("GET", f"/api/2.0/genie/spaces/{aid}", query={"include_serialized_space": "true"})
    ser = json.loads(sp.get("serialized_space", "{}"))
    R["S4_1_spaces_api_reads_agent"] = {"ok": True, "same_id": sp.get("space_id") == aid,
                                        "title_matches": sp.get("title") == a["display_name"],
                                        "serialized_keys": sorted(ser), "serialized_version": ser.get("version")}
except DatabricksError as e:
    R["S4_1_spaces_api_reads_agent"] = genie.err(e)

# S4.3 conversation via Spaces-style path
try:
    msg = w.genie.start_conversation_and_wait(space_id=aid, content="How many trips are there?")
    R["S4_3_conversation"] = {"ok": True, "status": str(msg.status), "has_attachments": bool(msg.attachments)}
except Exception as e:  # noqa: BLE001 - record any failure type
    R["S4_3_conversation"] = genie.err(e)

# S4.4 space created via Spaces API, managed via Agents API
serialized = {"version": 2, "data_sources": {"tables": [{"identifier": cfg.tables[0]}]}}
try:
    sp2 = w.api_client.do("POST", "/api/2.0/genie/spaces",
                          body={"warehouse_id": cfg.warehouse_id, "serialized_space": json.dumps(serialized),
                                "title": genie.display_name("s4-space")})
    sid = sp2["space_id"]
    cleanup.append(sid)
    ag = genie.get(w, sid)
    upd = genie.update(w, sid, {"description": "set via agents api"}, "description", etag=ag["etag"])
    back = w.api_client.do("GET", f"/api/2.0/genie/spaces/{sid}")
    R["S4_4_space_managed_by_agents_api"] = {"get_ok": True, "update_ok": True,
                                             "spaces_api_sees_update": back.get("description") == "set via agents api",
                                             "agents_definition_keys": sorted(ag["definition"])}
except DatabricksError as e:
    R["S4_4_space_managed_by_agents_api"] = genie.err(e)
R["S4_5_conclusion_same_object"] = (R["S4_1_spaces_api_reads_agent"].get("same_id") is True
                                    and R["S4_4_space_managed_by_agents_api"].get("update_ok") is True)

# S5 permissions
perm_path = f"/api/2.0/permissions/genie/{aid}"
try:
    acl = w.api_client.do("GET", perm_path)
    R["S5_1_get_acl"] = {"ok": True, "object_type": acl.get("object_type"),
                         "entries": [{"principal": "user" if "user_name" in e else "group" if "group_name" in e else "sp",
                                      "levels": [(p["permission_level"], bool(p.get("inherited"))) for p in e["all_permissions"]]}
                                     for e in acl.get("access_control_list", [])]}
except DatabricksError as e:
    R["S5_1_get_acl"] = genie.err(e)
try:
    lv = w.api_client.do("GET", f"{perm_path}/permissionLevels")
    R["S5_2_levels"] = [l["permission_level"] for l in lv.get("permission_levels", [])]
except DatabricksError as e:
    R["S5_2_levels"] = genie.err(e)
try:
    w.api_client.do("PATCH", perm_path, body={"access_control_list": [
        {"group_name": cfg.test_group, "permission_level": "CAN_RUN"},
        {"group_name": cfg.platform_group, "permission_level": "CAN_MANAGE"}]})
    acl = w.api_client.do("GET", perm_path)
    groups = {e["group_name"]: [p["permission_level"] for p in e["all_permissions"]]
              for e in acl["access_control_list"] if "group_name" in e}
    me = [e for e in acl["access_control_list"] if "user_name" in e]
    R["S5_3_patch_groups"] = {"ok": True, "groups": groups,
                              "creator_levels_after_patch": [p["permission_level"] for p in me[0]["all_permissions"]] if me else None}
except DatabricksError as e:
    R["S5_3_patch_groups"] = genie.err(e)

# S5.5 PUT replaces direct permissions (keep creator explicitly)
try:
    user = w.current_user.me().user_name
    w.api_client.do("PUT", perm_path, body={"access_control_list": [
        {"user_name": user, "permission_level": "CAN_MANAGE"},
        {"group_name": cfg.platform_group, "permission_level": "CAN_MANAGE"}]})
    acl = w.api_client.do("GET", perm_path)
    groups = {e["group_name"]: [(p["permission_level"], bool(p.get("inherited"))) for p in e["all_permissions"]]
              for e in acl["access_control_list"] if "group_name" in e}
    R["S5_5_put_replaces"] = {"ok": True, "test_group_removed": cfg.test_group not in groups, "groups_after": groups}
except DatabricksError as e:
    R["S5_5_put_replaces"] = genie.err(e)

# S5.7 folder placement: create in a shared folder
folder = "/Workspace/Shared/spike-gf-agents"
try:
    w.workspace.mkdirs(folder)
    f = genie.create(w, genie.display_name("s5-folder"), cfg.warehouse_id, minimal_definition(cfg.tables), parent_path=folder)
    fid = genie.agent_id(f)
    cleanup.append(fid)
    acl = w.api_client.do("GET", f"/api/2.0/permissions/genie/{fid}")
    inherited = sorted({("group:" + e["group_name"]) if "group_name" in e else "user"
                        for e in acl["access_control_list"] for p in e["all_permissions"] if p.get("inherited")})
    R["S5_7_shared_folder"] = {"ok": True, "effective_parent_path": f.get("effective_parent_path"),
                               "inherited_principals": inherited}
except DatabricksError as e:
    R["S5_7_shared_folder"] = genie.err(e)

for x in cleanup:
    try:
        genie.delete(w, x)
    except DatabricksError:
        pass
R["cleanup_deleted"] = len(cleanup)
print(json.dumps(R, indent=2))
