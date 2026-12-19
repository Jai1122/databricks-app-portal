"""SPIKE ONLY — portable copy of databricks-app-portal/backend/spike_routes.py — feasibility checks S7–S10 of the Genie framework spike.

Mounted only when SPIKE_ROUTES_ENABLED=true. Never returns or logs tokens, secrets or table data.
S7  OBO: create/read/update/list/grant Genie agents as the signed-in user
S8  same routes, called from outside the browser with a CLI OAuth token
S9  Lakebase from the app (app service principal)
S10 GitHub egress (+ commit, if a GitHub App is configured)
"""
import base64
import concurrent.futures
import hashlib
import json
import os
import secrets
import time

import httpx
from databricks.sdk import WorkspaceClient
from databricks.sdk.core import Config
from databricks.sdk.errors import DatabricksError
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse


# --- Portable identity helpers (replaces the portal's `auth` module) ---------------------------
cfg = Config()   # deployed: host + app SP credentials injected by Databricks Apps; local: DATABRICKS_CONFIG_PROFILE
LOCAL_DEV = os.getenv("LOCAL_DEV", "false").lower() == "true"


def get_user_token(request: Request) -> str:
    """The signed-in user's token forwarded by the Databricks Apps proxy. Never falls back to the app identity."""
    token = request.headers.get("x-forwarded-access-token")
    if not token and LOCAL_DEV and not os.getenv("DATABRICKS_APP_PORT"):
        token = cfg.authenticate().get("Authorization", "").removeprefix("Bearer ")
    if not token:
        raise HTTPException(status_code=401, detail="No user token. Open this app through Databricks.")
    return token


router = APIRouter(prefix="/api/spike", tags=["spike"])

WAREHOUSE_ID = os.environ["DATABRICKS_WAREHOUSE_ID"]
SPIKE_TABLE = os.getenv("SPIKE_TABLE", "samples.nyctaxi.trips")
PLATFORM_GROUP = os.getenv("SPIKE_PLATFORM_GROUP", "")
LAKEBASE_ENDPOINT = os.getenv("SPIKE_LAKEBASE_ENDPOINT", "")
AGENTS = "/api/2.0/genie/agents"


# ----------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------
def _err(e: Exception) -> dict:
    """Error summary without the SDK's appended config (host/account id)."""
    msg = str(e).split(" Config: ")[0][:300]
    return {"exception": type(e).__name__, "error_code": getattr(e, "error_code", None), "message": msg}


def _new_id() -> str:
    return f"{int(time.time() * 1000):012x}0000{secrets.token_hex(8)}"


def _minimal_definition() -> dict:
    return {
        "config": {"sample_questions": [{"id": _new_id(), "question": "How many rows are there?"}]},
        "resources": {"tables": [{"identifier": SPIKE_TABLE}]},
        "instructions": {"text_instruction": {"id": _new_id(), "content": "Spike S7 agent created on behalf of the user."}},
    }


def user_client(token: str, mode: int = 1) -> WorkspaceClient:
    """Three candidate ways to build an OBO client (S7 / D3)."""
    if mode == 1:
        return WorkspaceClient(host=cfg.host, token=token, auth_type="pat")
    if mode == 2:
        return WorkspaceClient(config=Config(host=cfg.host, token=token, auth_type="pat"))
    raise ValueError("mode must be 1 or 2 (mode 3 = raw HTTP, see _raw)")


def _raw(token: str, method: str, path: str, **kw):
    r = httpx.request(method, f"{cfg.host.rstrip('/')}{path}", headers={"Authorization": f"Bearer {token}"}, timeout=60, **kw)
    return r.status_code, (r.json() if r.content else {})


# ----------------------------------------------------------------------
# S7 / S8 — identity and Genie as the user
# ----------------------------------------------------------------------
@router.get("/whoami")
def whoami(request: Request):
    h = request.headers
    return {
        "forwarded_header_names": sorted(k for k in h.keys() if k.lower().startswith("x-forwarded") or k.lower() == "x-request-id"),
        "x_forwarded_email": h.get("x-forwarded-email"),
        "x_forwarded_preferred_username": h.get("x-forwarded-preferred-username"),
        "access_token_present": bool(h.get("x-forwarded-access-token")),
    }


@router.get("/sdk-identity")
def sdk_identity(token: str = Depends(get_user_token)):
    out = {}
    for mode in (1, 2):
        try:
            out[f"mode{mode}"] = {"ok": True, "user": user_client(token, mode).current_user.me().user_name}
        except Exception as e:  # noqa: BLE001
            out[f"mode{mode}"] = {"ok": False, **_err(e)}
    status, body = _raw(token, "GET", "/api/2.0/preview/scim/v2/Me")
    out["mode3_raw_http"] = {"status": status, "user": body.get("userName")}
    return out


@router.post("/agents")
def create_agent(api: str = "agents", token: str = Depends(get_user_token)):
    w = user_client(token)
    name = f"spike-gf-s7-{api}-{time.strftime('%H%M%S')}"
    try:
        if api == "agents":
            a = w.api_client.do("POST", AGENTS, body={"display_name": name, "warehouse_id": WAREHOUSE_ID,
                                                       "definition": _minimal_definition()})
            return {"ok": True, "api": api, "id": a["name"].split("/", 1)[1], "etag_present": "etag" in a,
                    "effective_parent_path_is_user_home": "/Users/" in a.get("effective_parent_path", "")}
        serialized = {"version": 2, "data_sources": {"tables": [{"identifier": SPIKE_TABLE}]}}
        s = w.api_client.do("POST", "/api/2.0/genie/spaces", body={"warehouse_id": WAREHOUSE_ID, "title": name,
                                                                   "serialized_space": json.dumps(serialized)})
        return {"ok": True, "api": api, "id": s["space_id"]}
    except DatabricksError as e:
        return {"ok": False, "api": api, **_err(e)}


@router.get("/agents")
def list_agents(token: str = Depends(get_user_token)):
    w = user_client(token)
    try:
        page = w.api_client.do("GET", AGENTS, query={"page_size": 100})
        items = page.get("genie_agents", [])
        return {"ok": True, "count": len(items),
                "spike_ids": [a["name"].split("/", 1)[1] for a in items if a["display_name"].startswith("spike-gf-")]}
    except DatabricksError as e:
        return {"ok": False, **_err(e)}


SPACES = "/api/2.0/genie/spaces"


@router.get("/agents/{agent_id}")
def get_agent(agent_id: str, api: str = "agents", token: str = Depends(get_user_token)):
    w = user_client(token)
    try:
        if api == "agents":
            a = w.api_client.do("GET", f"{AGENTS}/{agent_id}")
            return {"ok": True, "api": api, "fields": sorted(a), "etag": a.get("etag")}
        s = w.api_client.do("GET", f"{SPACES}/{agent_id}", query={"include_serialized_space": "true"})
        return {"ok": True, "api": api, "fields": sorted(s), "etag": s.get("etag"),
                "serialized_keys": sorted(json.loads(s.get("serialized_space", "{}")))}
    except DatabricksError as e:
        return {"ok": False, "api": api, **_err(e)}


@router.patch("/agents/{agent_id}")
def update_agent(agent_id: str, api: str = "agents", token: str = Depends(get_user_token)):
    w = user_client(token)
    note = f"updated via app {time.strftime('%H:%M:%S')}"
    try:
        if api == "agents":
            cur = w.api_client.do("GET", f"{AGENTS}/{agent_id}")
            w.api_client.do("PATCH", f"{AGENTS}/{agent_id}", body={"description": note},
                            query={"update_mask": "description", "etag": cur["etag"]})
            return {"ok": True, "api": api}
        cur = w.api_client.do("GET", f"{SPACES}/{agent_id}", query={"include_serialized_space": "true"})
        conf = json.loads(cur["serialized_space"])
        conf.setdefault("instructions", {})["text_instructions"] = [{"id": _new_id(), "content": [note]}]
        w.api_client.do("PATCH", f"{SPACES}/{agent_id}", body={"serialized_space": json.dumps(conf), "description": note,
                                                                "etag": cur.get("etag")})
        after = w.api_client.do("GET", f"{SPACES}/{agent_id}", query={"include_serialized_space": "true"})
        return {"ok": True, "api": api, "etag_changed": after.get("etag") != cur.get("etag"),
                "instruction_saved": note in after.get("serialized_space", "")}
    except DatabricksError as e:
        return {"ok": False, "api": api, **_err(e)}


@router.post("/agents/{agent_id}/grant")
def grant(agent_id: str, token: str = Depends(get_user_token)):
    if not PLATFORM_GROUP:
        raise HTTPException(400, "SPIKE_PLATFORM_GROUP not set")
    w = user_client(token)
    try:
        w.api_client.do("PATCH", f"/api/2.0/permissions/genie/{agent_id}",
                        body={"access_control_list": [{"group_name": PLATFORM_GROUP, "permission_level": "CAN_MANAGE"}]})
        acl = w.api_client.do("GET", f"/api/2.0/permissions/genie/{agent_id}")
        return {"ok": True, "groups": {e["group_name"]: [p["permission_level"] for p in e["all_permissions"]]
                                       for e in acl["access_control_list"] if "group_name" in e}}
    except DatabricksError as e:
        return {"ok": False, **_err(e)}


@router.delete("/agents/{agent_id}")
def delete_agent(agent_id: str, api: str = "agents", token: str = Depends(get_user_token)):
    try:
        user_client(token).api_client.do("DELETE", f"{AGENTS if api == 'agents' else SPACES}/{agent_id}")
        return {"ok": True, "api": api}
    except DatabricksError as e:
        return {"ok": False, **_err(e)}


# ----------------------------------------------------------------------
# S9 — Lakebase as the app service principal
# ----------------------------------------------------------------------
_token_cache: dict = {}


def _pg_password() -> str:
    now = time.time()
    if _token_cache.get("exp", 0) - now > 300:
        return _token_cache["token"]
    cred = WorkspaceClient().postgres.generate_database_credential(endpoint=LAKEBASE_ENDPOINT)
    exp = cred.expire_time.timestamp() if hasattr(cred.expire_time, "timestamp") else now + 3000
    _token_cache.update(token=cred.token, exp=exp)
    return cred.token


def _pg_connect():
    import psycopg
    return psycopg.connect(host=os.environ["PGHOST"], port=int(os.getenv("PGPORT", "5432")), dbname=os.environ["PGDATABASE"],
                           user=os.environ["PGUSER"], password=_pg_password(), sslmode=os.getenv("PGSSLMODE", "require"),
                           autocommit=True)


@router.get("/db/env")
def db_env():
    return {"pg_env_present": sorted(k for k in os.environ if k.startswith("PG")), "endpoint_configured": bool(LAKEBASE_ENDPOINT)}


@router.post("/db/test")
def db_test(_: str = Depends(get_user_token)):
    """Runs all S9 checks as the app SP. Uses only schema spike_gf_app (app-owned) and spike_gf (owner-owned, optional)."""
    out = {}
    try:
        with _pg_connect() as c:
            out["ping"] = {"ok": c.execute("SELECT 1").fetchone()[0] == 1,
                           "server_version": c.execute("SHOW server_version").fetchone()[0],
                           "current_user_is_pguser": c.execute("SELECT current_user").fetchone()[0] == os.environ["PGUSER"]}
            # JSONB round trip in an app-owned schema
            c.execute("CREATE SCHEMA IF NOT EXISTS spike_gf_app")
            c.execute("CREATE TABLE IF NOT EXISTS spike_gf_app.t_json (id bigserial PRIMARY KEY, v jsonb NOT NULL)")
            doc = {"definition": _minimal_definition(), "unicode": "naïve – ✓", "nested": {"a": [1, 2, {"b": None}]}}
            rid = c.execute("INSERT INTO spike_gf_app.t_json (v) VALUES (%s::jsonb) RETURNING id", (json.dumps(doc),)).fetchone()[0]
            back = c.execute("SELECT v FROM spike_gf_app.t_json WHERE id = %s", (rid,)).fetchone()[0]
            h = lambda o: hashlib.sha256(json.dumps(o, sort_keys=True).encode()).hexdigest()  # noqa: E731
            out["jsonb_roundtrip_equal"] = h(back) == h(doc)
            # Append-only via trigger on an app-owned table
            c.execute("""CREATE OR REPLACE FUNCTION spike_gf_app.block_changes() RETURNS trigger LANGUAGE plpgsql AS
                         $$ BEGIN RAISE EXCEPTION 'append-only table'; END $$""")
            c.execute("CREATE TABLE IF NOT EXISTS spike_gf_app.t_append (id bigserial PRIMARY KEY, v jsonb)")
            c.execute("DROP TRIGGER IF EXISTS t_append_block ON spike_gf_app.t_append")
            c.execute("CREATE TRIGGER t_append_block BEFORE UPDATE OR DELETE ON spike_gf_app.t_append FOR EACH ROW EXECUTE FUNCTION spike_gf_app.block_changes()")
            c.execute("INSERT INTO spike_gf_app.t_append (v) VALUES ('{}'::jsonb)")
            try:
                c.execute("UPDATE spike_gf_app.t_append SET v = '{\"x\":1}'::jsonb")
                out["app_owned_trigger_blocks_update"] = False
            except Exception as e:  # noqa: BLE001
                out["app_owned_trigger_blocks_update"] = "append-only" in str(e)
            try:
                c.execute("ALTER TABLE spike_gf_app.t_append DISABLE TRIGGER t_append_block")
                out["app_owner_can_disable_trigger"] = True
                c.execute("ALTER TABLE spike_gf_app.t_append ENABLE TRIGGER t_append_block")
            except Exception:  # noqa: BLE001
                out["app_owner_can_disable_trigger"] = False
            # Owner-separated schema (created by the project owner; optional)
            exists = c.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'spike_gf'").fetchone()[0]
            if exists:
                res = {}
                for label, sql in [
                    ("insert_mutable", "INSERT INTO spike_gf.t_mutable (id, v) VALUES (md5(random()::text), '{}'::jsonb)"),
                    ("update_mutable", "UPDATE spike_gf.t_mutable SET v = '{\"u\":1}'::jsonb"),
                    ("insert_append", "INSERT INTO spike_gf.t_append (v) VALUES ('{}'::jsonb)"),
                    ("update_append", "UPDATE spike_gf.t_append SET v = '{\"u\":1}'::jsonb"),
                    ("delete_append", "DELETE FROM spike_gf.t_append"),
                    ("disable_trigger", "ALTER TABLE spike_gf.t_append DISABLE TRIGGER t_append_block"),
                    ("drop_table", "DROP TABLE spike_gf.t_append"),
                ]:
                    try:
                        c.execute(sql)
                        res[label] = "allowed"
                    except Exception as e:  # noqa: BLE001
                        res[label] = "denied: " + str(e).splitlines()[0][:120]
                out["owner_separated"] = res
            else:
                out["owner_separated"] = "schema spike_gf not present (owner SQL not run yet)"
        # Concurrency: 50 parallel version allocations under an advisory lock
        with _pg_connect() as c:
            c.execute("CREATE TABLE IF NOT EXISTS spike_gf_app.t_versions (agent_id text, version_no int, PRIMARY KEY (agent_id, version_no))")
        agent = f"agent-{secrets.token_hex(4)}"

        def alloc(_):
            import psycopg
            with psycopg.connect(host=os.environ["PGHOST"], dbname=os.environ["PGDATABASE"], user=os.environ["PGUSER"],
                                 password=_pg_password(), sslmode="require") as conn:
                with conn.transaction():
                    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (agent,))
                    n = conn.execute("SELECT coalesce(max(version_no), 0) + 1 FROM spike_gf_app.t_versions WHERE agent_id = %s",
                                     (agent,)).fetchone()[0]
                    conn.execute("INSERT INTO spike_gf_app.t_versions VALUES (%s, %s)", (agent, n))
                    return n
        t0 = time.time()
        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
            nums = list(ex.map(alloc, range(50)))
        out["concurrency_50"] = {"unique": len(set(nums)) == 50, "contiguous": sorted(nums) == list(range(1, 51)),
                                 "seconds": round(time.time() - t0, 1)}
    except Exception as e:  # noqa: BLE001
        out["error"] = _err(e)
    return out


# ----------------------------------------------------------------------
# S10 — GitHub
# ----------------------------------------------------------------------
@router.get("/github/egress")
def github_egress():
    out = {}
    for url in ("https://api.github.com/zen", "https://github.com"):
        t0 = time.time()
        try:
            r = httpx.get(url, timeout=10)
            out[url] = {"reachable": True, "status": r.status_code, "seconds": round(time.time() - t0, 2)}
        except Exception as e:  # noqa: BLE001
            out[url] = {"reachable": False, "error": type(e).__name__, "detail": str(e)[:200]}
    return out


@router.post("/github/commit")
def github_commit(request: Request):
    import jwt
    app_id, inst, key, repo = (os.getenv(k) for k in ("SPIKE_GH_APP_ID", "SPIKE_GH_INSTALLATION_ID", "SPIKE_GH_PRIVATE_KEY", "SPIKE_GH_REPO"))
    if not all((app_id, inst, key, repo)):
        raise HTTPException(400, "GitHub App env not configured")
    now = int(time.time())
    app_jwt = jwt.encode({"iat": now - 60, "exp": now + 540, "iss": app_id}, key, algorithm="RS256")
    gh = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    t = httpx.post(f"https://api.github.com/app/installations/{inst}/access_tokens", headers={**gh, "Authorization": f"Bearer {app_jwt}"}, timeout=20)
    if t.status_code != 201:
        return {"ok": False, "step": "installation_token", "status": t.status_code}
    hdr = {**gh, "Authorization": f"Bearer {t.json()['token']}"}
    path = f"workspaces/dev/agents/spike-{secrets.token_hex(4)}/agent.json"
    email = request.headers.get("x-forwarded-email") or "spike@example.com"
    shas = []
    for n in (1, 2):
        cur = httpx.get(f"https://api.github.com/repos/{repo}/contents/{path}", headers=hdr, timeout=20)
        body = {"message": f"spike: v{n}\n\nAgent-Id: spike\nVersion: {n}\nSource: spike",
                "content": base64.b64encode(json.dumps({"version_no": n}, indent=2).encode()).decode(),
                "author": {"name": email, "email": email}}
        if cur.status_code == 200:
            body["sha"] = cur.json()["sha"]
        r = httpx.put(f"https://api.github.com/repos/{repo}/contents/{path}", headers=hdr, json=body, timeout=20)
        if r.status_code not in (200, 201):
            return {"ok": False, "step": f"commit_v{n}", "status": r.status_code}
        shas.append(r.json()["commit"]["sha"][:10])
    return {"ok": True, "path": path, "commits": shas, "rate_remaining": r.headers.get("x-ratelimit-remaining")}


# ----------------------------------------------------------------------
# Tiny page so POST/PATCH routes can be triggered from the browser
# ----------------------------------------------------------------------
@router.get("/ui", response_class=HTMLResponse)
def ui():
    return """<!doctype html><meta charset="utf-8"><title>Genie framework spike</title>
<style>body{font-family:system-ui;margin:24px;max-width:900px}button{margin:4px}pre{background:#f4f4f4;padding:12px;white-space:pre-wrap}</style>
<h1>Genie framework spike (S7–S10)</h1>
<p>Agent id for get/update/grant/delete: <input id="aid" size="40"></p>
<div>
<button onclick="go('GET','whoami')">whoami</button>
<button onclick="go('GET','sdk-identity')">sdk-identity</button>
<button onclick="go('POST','agents?api=agents')">create (Agents API)</button>
<button onclick="go('POST','agents?api=spaces')">create (Spaces API)</button>
<button onclick="go('GET','agents')">list</button>
<br><b>Spaces API (as user):</b>
<button onclick="go('GET','agents/'+aid.value+'?api=spaces')">get (Spaces)</button>
<button onclick="go('PATCH','agents/'+aid.value+'?api=spaces')">update (Spaces)</button>
<button onclick="go('DELETE','agents/'+aid.value+'?api=spaces')">delete (Spaces)</button>
<br><b>Agents API (as user):</b>
<button onclick="go('GET','agents/'+aid.value)">get</button>
<button onclick="go('PATCH','agents/'+aid.value)">update</button>
<button onclick="go('POST','agents/'+aid.value+'/grant')">grant platform group</button>
<button onclick="go('DELETE','agents/'+aid.value)">delete</button>
<button onclick="go('GET','db/env')">db env</button>
<button onclick="go('POST','db/test')">db test</button>
<button onclick="go('GET','github/egress')">github egress</button>
</div><pre id="out">results appear here</pre>
<script>
const log=[];
async function go(m,p){const r=await fetch('/api/spike/'+p,{method:m});const t=await r.text();
let j;try{j=JSON.parse(t)}catch{j=t}
if(j&&j.id)aid.value=j.id;
log.unshift({call:m+' '+p,status:r.status,body:j});out.textContent=JSON.stringify(log,null,2)}
</script>"""
