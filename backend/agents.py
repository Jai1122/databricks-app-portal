"""Agents part of the portal: Genie Agents (formerly Genie spaces).

Identity rules
- LIST all agents        → as the APP (users can't discover agents they have no access to)
- everything else        → as the signed-in USER (Databricks enforces Can View / Can Edit)
- version history table  → read/written by the APP; shown only to users who can edit the agent

Versioning
- Databricks has no built-in version history for Genie Agents, so the portal keeps one.
- Every save stores the configuration Genie actually saved (re-read after the update).
- Restoring an old version applies it and records a NEW version ("Restored from vN").
- If the live agent differs from our latest version (edited directly in Databricks),
  we first store the live one as "Changed outside the portal", so nothing is lost.
"""
import json
import os
import re
import uuid

from databricks.sdk import WorkspaceClient
from databricks.sdk.errors import Aborted, NotFound, PermissionDenied
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import cfg, get_user_token
from common import parse_name
from db import run_query

router = APIRouter(prefix="/api/agents", tags=["agents"])

WAREHOUSE_ID = os.environ["DATABRICKS_WAREHOUSE_ID"]
VERSIONS_TABLE = os.getenv("AGENT_VERSIONS_TABLE", "workspace.portal_admin.agent_versions")
if not re.match(r"^[A-Za-z0-9_]+\.[A-Za-z0-9_]+\.[A-Za-z0-9_]+$", VERSIONS_TABLE):
    raise RuntimeError("AGENT_VERSIONS_TABLE must be catalog.schema.table")


# ----------------------------------------------------------------------
# Clients: one per identity
# ----------------------------------------------------------------------
def user_ws(token: str) -> WorkspaceClient:
    """Databricks client acting as the signed-in user."""
    return WorkspaceClient(host=cfg.host, token=token, auth_type="pat")


def app_ws() -> WorkspaceClient:
    """Databricks client acting as the app (its service principal when deployed)."""
    return WorkspaceClient(config=cfg)


def app_token() -> str:
    return cfg.authenticate()["Authorization"].removeprefix("Bearer ")


# ----------------------------------------------------------------------
# Request / response models
# ----------------------------------------------------------------------
class ExampleSQL(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    sql: str = Field(min_length=1, max_length=20000)


class AgentIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=4000)
    tables: list[str] = Field(min_length=1, max_length=50)
    instructions: str = Field(default="", max_length=20000)
    example_sqls: list[ExampleSQL] = Field(default_factory=list, max_length=50)
    comment: str = Field(default="", max_length=500)   # change note for the version history
    etag: str | None = None                             # from GET, for conflict detection


class RestoreIn(BaseModel):
    etag: str | None = None


# ----------------------------------------------------------------------
# Config helpers: portal form  <->  Genie serialized_space JSON
# ----------------------------------------------------------------------
def build_config(body: AgentIn, base: str | None = None) -> dict:
    """Apply the form fields onto the existing config (or a new one).

    Keeps everything the form doesn't manage (column settings, join specs
    on remaining tables, sample questions...) so we never lose UI-made settings.
    """
    conf = json.loads(base) if base else {"version": 2}
    tables = sorted(set(body.tables))

    existing = {t["identifier"]: t for t in conf.get("data_sources", {}).get("tables", [])}
    conf.setdefault("data_sources", {})["tables"] = [existing.get(t, {"identifier": t}) for t in tables]

    ins = conf.setdefault("instructions", {})
    if body.instructions.strip():
        old = ins.get("text_instructions") or [{}]
        ins["text_instructions"] = [{
            "id": old[0].get("id") or uuid.uuid4().hex,       # Genie IDs are 32 lowercase hex chars
            "content": body.instructions.strip().splitlines(keepends=True),
        }]
    else:
        ins.pop("text_instructions", None)

    if body.example_sqls:
        ins["example_question_sqls"] = [
            {"id": uuid.uuid4().hex, "question": [e.question], "sql": e.sql.strip().splitlines(keepends=True)}
            for e in body.example_sqls
        ]
    else:
        ins.pop("example_question_sqls", None)

    # Drop joins that point at tables no longer in the agent
    if "join_specs" in ins:
        ins["join_specs"] = [j for j in ins["join_specs"]
                             if j["left"]["identifier"] in tables and j["right"]["identifier"] in tables]
        if not ins["join_specs"]:
            ins.pop("join_specs")
    if not ins:
        conf.pop("instructions")
    return conf


def simplify(serialized: str) -> dict:
    """The parts of a config the portal shows and edits."""
    conf = json.loads(serialized)
    ins = conf.get("instructions", {})
    return {
        "tables": [t["identifier"] for t in conf.get("data_sources", {}).get("tables", [])],
        "instructions": "".join("".join(t.get("content", [])) for t in ins.get("text_instructions", [])),
        "example_sqls": [{"question": "".join(e.get("question", [])), "sql": "".join(e.get("sql", []))}
                         for e in ins.get("example_question_sqls", [])],
        "join_count": len(ins.get("join_specs", [])),
    }


def check_tables(token: str, tables: list[str]) -> list[str]:
    """As the USER: every table must exist and be visible. Returns PII warnings."""
    for t in tables:
        parse_name(t)
    params = {f"t{i}": t for i, t in enumerate(tables)}
    placeholders = ", ".join(f":t{i}" for i in range(len(tables)))   # no user input in the SQL text
    full = "concat_ws('.', {c}, {s}, {t})"

    found = run_query(
        f"SELECT {full.format(c='table_catalog', s='table_schema', t='table_name')} AS name "
        f"FROM system.information_schema.tables "
        f"WHERE {full.format(c='table_catalog', s='table_schema', t='table_name')} IN ({placeholders})",
        token, params)
    missing = sorted(set(tables) - {r["name"] for r in found})
    if missing:
        raise HTTPException(400, f"Tables not found or not accessible to you: {', '.join(missing)}")

    pii = run_query(
        f"SELECT {full.format(c='catalog_name', s='schema_name', t='table_name')} AS tbl, column_name, tag_value "
        f"FROM system.information_schema.column_tags "
        f"WHERE tag_name = 'pii' AND {full.format(c='catalog_name', s='schema_name', t='table_name')} IN ({placeholders})",
        token, params)
    return [f"{r['tbl']}.{r['column_name']} is tagged PII ({r['tag_value']}). "
            f"Instructions alone won't hide it; ask for a column mask." for r in pii]


def get_editable(w: WorkspaceClient, space_id: str):
    """Fetch the full config as the user. Raises 403 if they can't edit, 404 if not found."""
    try:
        return w.genie.get_space(space_id, include_serialized_space=True)
    except PermissionDenied:
        raise HTTPException(403, "You need Can Edit on this agent")
    except NotFound:
        raise HTTPException(404, "Agent not found or not accessible")


# ----------------------------------------------------------------------
# Version store (written as the APP)
# ----------------------------------------------------------------------
def latest_version(space_id: str) -> dict | None:
    rows = run_query(
        f"SELECT version, config FROM {VERSIONS_TABLE} WHERE space_id = :sid ORDER BY version DESC LIMIT 1",
        app_token(), {"sid": space_id})
    return rows[0] if rows else None


def save_version(space, author: str, comment: str, source: str) -> None:
    # Demo-grade numbering: max + 1. With many concurrent editors, use Lakebase/a sequence instead.
    run_query(
        f"""INSERT INTO {VERSIONS_TABLE}
              (space_id, version, title, description, config, author, comment, source, created_at)
            SELECT :sid, coalesce(max(version), 0) + 1, :title, :descr, :config, :author, :comment, :source,
                   current_timestamp()
            FROM {VERSIONS_TABLE} WHERE space_id = :sid""",
        app_token(),
        {"sid": space.space_id, "title": space.title, "descr": space.description,
         "config": space.serialized_space, "author": author, "comment": comment, "source": source})


def record_outside_changes(live) -> None:
    """If the agent changed outside the portal since our last version, keep that state first."""
    latest = latest_version(live.space_id)
    if latest is None:
        save_version(live, "outside the portal", "Baseline (first time the portal saw this agent)", "external")
    elif json.loads(latest["config"]) != json.loads(live.serialized_space):
        save_version(live, "outside the portal", "Changed outside the portal", "external")


def apply_config(w, live, conf: dict, title: str, description: str, etag: str | None,
                 author: str, comment: str, source: str) -> None:
    record_outside_changes(live)
    try:
        w.genie.update_space(live.space_id, serialized_space=json.dumps(conf),
                             title=title, description=description, etag=etag or live.etag)
    except Aborted:
        raise HTTPException(409, "Someone else changed this agent since you opened it. Reload and try again.")
    saved = w.genie.get_space(live.space_id, include_serialized_space=True)   # store what Genie actually kept
    save_version(saved, author, comment, source)


def ts(value) -> str | None:
    """SDK timestamps are protobuf Timestamps; return ISO 8601 text for JSON."""
    if value is None:
        return None
    return value.ToJsonString() if hasattr(value, "ToJsonString") else str(value)


def whoami(w: WorkspaceClient) -> str:
    return w.current_user.me().user_name


# ----------------------------------------------------------------------
# Endpoints
# ----------------------------------------------------------------------
def _list_all(w: WorkspaceClient) -> list:
    spaces, token = [], None
    while True:
        page = w.genie.list_spaces(page_size=100, page_token=token)
        spaces += page.spaces or []
        token = page.next_page_token
        if not token:
            return spaces


@router.get("")
def list_agents(token: str = Depends(get_user_token)):
    everything = _list_all(app_ws())                          # browse: as the app
    mine = {s.space_id for s in _list_all(user_ws(token))}    # access: as the user
    return [
        {"space_id": s.space_id, "title": s.title, "description": s.description,
         "updated": ts(s.update_time), "has_access": s.space_id in mine}
        for s in sorted(everything, key=lambda s: (s.title or "").lower())
    ]


@router.get("/{space_id}")
def agent_details(space_id: str, token: str = Depends(get_user_token)):
    w = user_ws(token)
    try:
        s = w.genie.get_space(space_id, include_serialized_space=True)
        can_edit = True
    except PermissionDenied:
        try:
            s = w.genie.get_space(space_id)            # Can View / Can Run: metadata only
            can_edit = False
        except (PermissionDenied, NotFound):
            raise HTTPException(404, "Agent not found or you don't have access")
    except NotFound:
        raise HTTPException(404, "Agent not found or you don't have access")
    return {
        "space_id": s.space_id, "title": s.title, "description": s.description,
        "updated": ts(s.update_time), "folder": s.parent_path, "can_edit": can_edit,
        "etag": s.etag if can_edit else None,
        "config": simplify(s.serialized_space) if can_edit else None,
    }


@router.post("", status_code=201)
def create_agent(body: AgentIn, token: str = Depends(get_user_token)):
    warnings = check_tables(token, body.tables)
    w = user_ws(token)                                      # created AS THE USER → they get Can Manage
    created = w.genie.create_space(warehouse_id=WAREHOUSE_ID, serialized_space=json.dumps(build_config(body)),
                                   title=body.title, description=body.description)
    saved = w.genie.get_space(created.space_id, include_serialized_space=True)
    save_version(saved, whoami(w), body.comment or "Created", "portal")
    return {"space_id": created.space_id, "warnings": warnings}


@router.put("/{space_id}")
def update_agent(space_id: str, body: AgentIn, token: str = Depends(get_user_token)):
    warnings = check_tables(token, body.tables)
    w = user_ws(token)
    live = get_editable(w, space_id)
    apply_config(w, live, build_config(body, base=live.serialized_space), body.title, body.description,
                 body.etag, whoami(w), body.comment or "Edited", "portal")
    return {"space_id": space_id, "warnings": warnings}


@router.delete("/{space_id}", status_code=204)
def delete_agent(space_id: str, token: str = Depends(get_user_token)):
    w = user_ws(token)
    get_editable(w, space_id)                                # fail early with a clear message
    try:
        w.genie.trash_space(space_id)                        # needs Can Manage; version history is kept
    except PermissionDenied:
        raise HTTPException(403, "You need Can Manage to delete this agent")


@router.get("/{space_id}/versions")
def list_versions(space_id: str, token: str = Depends(get_user_token)):
    get_editable(user_ws(token), space_id)                   # history is shown only to editors
    return run_query(
        f"SELECT version, title, author, comment, source, created_at FROM {VERSIONS_TABLE} "
        f"WHERE space_id = :sid ORDER BY version DESC",
        app_token(), {"sid": space_id})


@router.get("/{space_id}/versions/{version}")
def get_version(space_id: str, version: int, token: str = Depends(get_user_token)):
    get_editable(user_ws(token), space_id)
    rows = run_query(
        f"SELECT version, title, description, config, author, comment, created_at FROM {VERSIONS_TABLE} "
        f"WHERE space_id = :sid AND version = :v",
        app_token(), {"sid": space_id, "v": version})
    if not rows:
        raise HTTPException(404, f"Version {version} not found")
    row = rows[0]
    return {**{k: row[k] for k in row if k != "config"}, "config": simplify(row["config"])}


@router.post("/{space_id}/versions/{version}/restore")
def restore_version(space_id: str, version: int, body: RestoreIn, token: str = Depends(get_user_token)):
    w = user_ws(token)
    live = get_editable(w, space_id)
    rows = run_query(
        f"SELECT title, description, config FROM {VERSIONS_TABLE} WHERE space_id = :sid AND version = :v",
        app_token(), {"sid": space_id, "v": version})
    if not rows:
        raise HTTPException(404, f"Version {version} not found")
    old = rows[0]
    old_conf = json.loads(old["config"])
    tables = [t["identifier"] for t in old_conf.get("data_sources", {}).get("tables", [])]
    warnings = check_tables(token, tables)                   # old tables may be gone or no longer yours
    apply_config(w, live, old_conf, old["title"], old["description"] or live.description,
                 body.etag, whoami(w), f"Restored from v{version}", "restore")
    return {"space_id": space_id, "restored_from": version, "warnings": warnings}
