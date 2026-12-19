# IMPLEMENTATION: Genie Agent Governance Framework — MVP

> **Audience:** a Claude Code instance working in this repository on a client machine.
> **Read this whole document, then `AGENTS.md`, then `docs/genie-framework/SPIKE-RESULTS.md`, before writing any code.** `AGENTS.md` rules always win if anything here appears to conflict.
> **Status:** revised 2026-12-19 after the spike. Design decisions cite spike evidence as `[S#]` / `[D#]` (see `SPIKE-RESULTS.md`). If you observe behaviour that contradicts `SPIKE-RESULTS.md` (e.g. in the client's workspace), **stop and tell the human** — do not silently adapt the design.

---

## 0. How to work through this document

1. **Plan first, per milestone.** `AGENTS.md` requires a short plan and the human's OK for any change touching more than 2 files or adding a dependency. Every milestone in section 14 does, so: for each milestone, post a plan (files, dependencies, tests), wait for OK, implement, run the checks, report the exact commands and results.
2. **Dependencies.** Section 3.2 lists them. Ask the human to approve them (once, as a list) before M0. Do not add anything else without asking.
3. **Unknown → ask.** If something is not specified here, not in `SPIKE-RESULTS.md` and not derivable from the code, ask the human. Section 15 lists known open questions; do not invent answers.
4. **"Done"** per milestone (per `AGENTS.md`): relevant tests pass (`uv run pytest`), frontend tests pass and it builds (`npm test`, `npm run build`) once it exists, and `databricks bundle validate -t dev` passes once `databricks.yml` exists. Report exactly which commands you ran and their results.
5. **Never deploy or configure apps** (`databricks bundle deploy`, `databricks apps deploy|start|create-update`, anything against prod). Humans do that, following the runbook.

---

## 1. Context

Analysts use Databricks **Genie agents** (formerly *Genie spaces*). Databricks documents no version history or rollback for agents, and governance sits with whoever created each agent. This MVP builds a **portal-based framework for creating agents and versioning them**:

- Analysts create agents through a **form in the portal** (a Databricks App: FastAPI + React).
- The backend creates and updates agents **as the analyst** (on-behalf-of-user "OBO", the forwarded user token) for traceability. **Never** use the app service principal to create or modify agents.
- Inside the app the only Genie scope available is `genie`, so the backend uses the **Genie Spaces API** (`/api/2.0/genie/spaces`, `serialized_space` v2). The newer Agents API needs scope `genie-agents`, which Databricks rejects as an app scope [S7, D1]. Both APIs manage the same objects [S4] and both round-trip losslessly [S2, S2b].
- Every state of every agent is saved as an immutable **version** in **Lakebase** (system of record).
- Each version is mirrored **asynchronously** to **GitHub** (`workspaces/<workspace_key>/agents/<agent_id>/agent.json`), behind a feature flag.
- Analysts may edit agents directly in the Genie UI. The framework **detects and captures** such changes as versions [S3, D7].
- Analysts can view history, diff versions and **restore** an earlier version [S6, D6].
- **Access (MVP decision by the human):** the portal **does not change permissions**. Each agent is managed by its creator (CAN_MANAGE inherited from their home folder) and workspace admins [S5, D4]. The Permissions API needs scope `access-management`, which Databricks rejects as an app scope [S7]. Group-based access is platform-team follow-up work (`SPIKE-RESULTS.md` → "Remaining platform-team work").
- All logic sits in a core library behind a REST API, so later clients (CLI, MCP server, CI) reuse it [D11].

### 1.1 In scope (MVP)
Create agent (form) · edit agent (form) · save current state as a version (button) · automatic drift capture · version list · version detail · diff two versions · restore a version · registry list of managed agents visible to the caller · register (adopt) an existing agent (workspace admins) · GitHub mirror (feature-flagged) · JSON Schema endpoint for the agent spec · runbook.

### 1.2 Out of scope (do not build)
Any permission/ACL changes; chat; MLflow tracing; running benchmarks; audit-log attribution of outside edits (column `changed_by` reserved); scheduled drift scans; CLI; MCP server; multi-workspace registry; trashing agents from the portal; approval workflows; certification; Genie Agents API inside the app.

---

## 2. Architecture

```
Browser (React, relative URLs only)
   │  HTTPS; the Databricks Apps proxy adds X-Forwarded-* headers + x-forwarded-access-token (OBO)
   ▼
server/app.py  (FastAPI)
   ├── server/api/                HTTP layer only: parse request → build CallerContext → call service → map errors
   └── server/genie_framework/    CORE (no FastAPI imports anywhere in here)
         ├── spec/                AgentSpec models + JSON Schema
         ├── definition/          ids, canonical form, render, merge, diff, instruction template block
         ├── templates/           platform-team template loading
         ├── policy/              validation & guardrail rules (incl. pre-checks)
         ├── genie/               GenieGateway protocol + Spaces API adapter + fake
         ├── store/               Repository protocol + Postgres (Lakebase) implementation + migrations + fake
         ├── mirror/              Git outbox worker + GitHub client + fake
         └── service/             AgentService: create / edit / capture / restore / register / list / …
                │                           │                        │
                ▼                           ▼                        ▼
        Genie Spaces REST API        Lakebase (app SP)         GitHub (GitHub App)
        (as the user, scope `genie`)
```

**Rules**
- `server/api` has no business logic. `server/genie_framework` never imports FastAPI, never reads HTTP headers or env vars (settings are injected).
- Every operation receives a `CallerContext` (6.1).
- Genie only through `GenieGateway`; DB only through `Repository`; GitHub only through `GitMirror`. Each has an in-memory fake.
- The user token is used per request and **never stored, logged or returned**.
- One app deployment serves **one workspace** (the OBO token is scoped to the app's workspace). `GF_WORKSPACE_KEY` identifies it.
- **Never return or log raw Databricks SDK error messages**: they contain `Config: host=…, account_id=…` [S12]. Map to framework codes (section 9).

---

## 3. Stack, layout and dependencies

### 3.1 Stack (from `AGENTS.md`)
Python + FastAPI + uv + pytest; React + Vite + TypeScript + vitest; Databricks Apps + bundles. **Ask the human for the Python version** (`AGENTS.md` TODO; the spike used 3.12).

### 3.2 Proposed dependencies (ask for approval as one list)
Python: `fastapi`, `uvicorn`, `pydantic` (v2), **`databricks-sdk>=0.178.0`** (must be pinned: the Apps runtime's preinstalled SDK lacked `w.postgres` [S9]), `psycopg[binary,pool]`, `PyYAML`, `httpx`, `PyJWT[crypto]`. Dev: `pytest`, `pytest-asyncio`.
Frontend: `react`, `react-dom`, `react-router-dom`, `typescript`, `vite`, `@vitejs/plugin-react`, `vitest`, `@testing-library/react`, `@testing-library/user-event`, `jsdom`. **No UI component library** unless approved.
Databricks Apps installs Python packages from `requirements.txt`: generate it with `uv export --no-hashes --no-dev -o requirements.txt` and keep it in sync.

### 3.3 Layout
```
pyproject.toml, uv.lock, requirements.txt
app.yaml                              # Databricks Apps start command + env
databricks.yml                        # bundle: targets dev (default), prod
templates/default.yaml                # platform-team template (section 8)
server/
  app.py                              # exposes `app`; routers; serves frontend build; lifespan starts mirror worker
  settings.py                         # Settings from env (section 11)
  api/context.py                      # CallerContext from request
  api/errors.py                       # error envelope + exception handlers
  api/routers/agents.py               # /api/v1/agents...
  api/routers/meta.py                 # /api/v1/me, /schema/agent-spec, /templates, /health
  genie_framework/
    errors.py  context.py
    spec/models.py
    definition/ids.py  canonical.py  render.py  merge.py  instructions.py  diff.py
    templates/loader.py
    policy/rules.py
    genie/gateway.py  spaces_api.py  fake.py
    store/repository.py  postgres.py  pool.py  fake.py  migrate.py
    store/migrations/0001_init.sql  0002_append_only.sql  0003_grants.sql
    mirror/github.py  worker.py  fake.py
    service/agent_service.py
  tests/unit/  tests/service/  tests/api/  tests/integration/   # integration: @pytest.mark.integration, skipped unless GF_TEST_PG_DSN is set
  tests/fixtures/serialized_space_shape.json                    # copy of docs/genie-framework/serialized_space_shape.json
frontend/                             # Vite React TS app (12.2)
docs/genie-framework/runbook.md       # deliverable (14.1)
```
The repository may already contain the portal prototype (`databricks-app-portal`, `backend/` + `frontend/`, which already does OBO create/edit/restore with the Spaces API and a Delta version table). **Ask the human** whether to build inside it (adapting this layout) or as a new app. Do not restructure existing code without an OK.

---

## 4. Genie definition handling (Spaces API format)

### 4.1 The definition = parsed `serialized_space` v2
The structure below was captured from a live export [S2b] and is saved as `docs/genie-framework/serialized_space_shape.json` (keys and types only). The framework stores and compares the **parsed** object and sends `json.dumps(canonicalize(d))` as `serialized_space`.
```jsonc
{
  "version": 2,
  "config": { "sample_questions": [ { "id": "<32hex>", "question": ["…"] } ] },
  "data_sources": {
    "tables": [ { "identifier": "cat.sch.tbl", "description": ["…"],
                  "column_configs": [ { "column_name": "c", "description": ["…"], "synonyms": ["…"] } ] } ]
  },
  "instructions": {
    "text_instructions": [ { "id": "<32hex>", "content": ["line 1\n", "line 2\n", "line 3"] } ],   // AT MOST ONE item
    "example_question_sqls": [ { "id": "<32hex>", "question": ["…"], "sql": ["SELECT …\n", "FROM …"],
                                 "usage_guidance": ["…"],
                                 "parameters": [ { "name": "p", "type_hint": "STRING", "description": ["…"],
                                                   "default_value": { "values": ["…"] } } ] } ],
    "join_specs": [ { "id": "<32hex>", "left": { "identifier": "…", "alias": "…" }, "right": { "identifier": "…", "alias": "…" },
                      "sql": ["<join condition>", "--rt=FROM_RELATIONSHIP_TYPE_MANY_TO_ONE--"] } ],
    "sql_snippets": {
      "filters":     [ { "id": "<32hex>", "sql": ["…"], "display_name": "…", "synonyms": ["…"] } ],
      "expressions": [ { "id": "<32hex>", "alias": "…", "sql": ["…"], "display_name": "…" } ],
      "measures":    [ { "id": "<32hex>", "alias": "…", "sql": ["…"], "display_name": "…" } ]
    }
  },
  "benchmarks": { "questions": [ { "id": "<32hex>", "question": ["…"],
                                   "answer": [ { "format": "SQL", "content": ["SELECT …"] } ],
                                   "evaluation_note": ["…"] } ] }
}
```
- **Text fields are lists of strings**; multi-line text is one element per line with trailing `\n` except the last. Read with `"".join(lst)`; write with `text.splitlines(keepends=True)`. (Note: `display_name`, `alias` and `type_hint` are plain strings.)
- Other optional keys may appear (e.g. column config flags, metric views, volumes, functions). **Treat the definition as opaque except for the parts the form owns** (5.3); preserve everything else untouched through edits and restores.

### 4.2 `definition/ids.py`
`new_id() -> str`: 32 lowercase hex, time-ordered: 12 hex = ms since epoch, 4 hex = counter within the ms, 16 hex = random; never all zeros. Existing ids are never regenerated. (Accepted by Genie [S1, S2].)

### 4.3 `definition/canonical.py`
- `canonicalize(d)`: deep copy; drop empty strings, empty lists, empty objects and `None`; sort as Genie stores [S2, S2b]:
  - `data_sources.tables` by `identifier` (**unsorted is rejected**);
  - each `column_configs` by `column_name`;
  - `benchmarks.questions` by `id` **descending**;
  - every other list of objects with an `id` by `id` ascending (unsorted is accepted but re-sorted by Genie, so canonicalize to make stored == sent);
  - lists without object items keep their order; `version` stays 2.
- `canonical_json(obj)`: `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`.
- `definition_hash(d)`: sha256 hex of `canonical_json(canonicalize(d))`.
- **Always** canonicalize before sending and before storing.

### 4.4 `definition/render.py` (new agent)
`render_new(spec, template)`: `version: 2`; `config.sample_questions` (template defaults first, then spec) as `{id, question: [q]}`; `data_sources.tables` as `{identifier, description: [d]}` (omit empty); `instructions.text_instructions = [{id, content: lines(compose_instructions(template, spec.instructions))}]`; `example_question_sqls` as `{id, question: [q], sql: lines(sql), usage_guidance: [g]}`; `benchmarks.questions` as `{id, question: [q], answer: [{format: "SQL", content: lines(sql)}]}`; return `canonicalize(...)`.

### 4.5 `definition/merge.py` (edit)
`merge_edit(current, spec, template)` applies form-owned fields onto the **live** definition:
- Sample questions / example SQLs / benchmarks: spec items carry an optional `id`. Existing id → update form-owned fields in place (keep other fields, e.g. `parameters`, `evaluation_note`). No id → new item. Items absent from the spec → removed. Unknown id → `SPEC_UNKNOWN_ITEM_ID`.
- Tables: kept identifiers keep their entry (incl. `column_configs`); description replaced only if the spec gives one; new → added; removed → dropped, and join specs referencing a removed table are dropped with warning `JOIN_SPECS_REMOVED`.
- Text instruction: keep the existing item id (or create one); content = `compose_instructions(...)`.
- Everything else untouched; return `canonicalize(...)`.
`extract_spec(definition, row)`: inverse for prefilling the edit form.

### 4.6 `definition/diff.py`
`diff(a, b) -> list[Change{path, kind: added|removed|changed, before, after}]`; objects matched by `id`, tables by `identifier`, column configs by `column_name`; text lists compared after joining; metadata diffed via `{"metadata": {title, description, warehouse_id}, "definition": …}`; deterministic; pure.

---

## 5. The agent spec (portal ↔ framework contract)

### 5.1 `spec/models.py` (Pydantic v2, `extra="forbid"`, `str_strip_whitespace=True`)
```python
SCHEMA_VERSION = "1.0"

class TableRef(BaseModel):
    identifier: str            # ^[A-Za-z0-9_]+\.[A-Za-z0-9_]+\.[A-Za-z0-9_]+$
    description: str | None = None   # ≤ 4000

class SampleQuestion(BaseModel):
    id: str | None = None      # ^[0-9a-f]{32}$ for existing items
    question: str              # 1..1000

class ExampleSql(BaseModel):
    id: str | None = None
    question: str              # 1..1000
    sql: str                   # 1..20000
    usage_guidance: str | None = None   # ≤ 2000

class Benchmark(BaseModel):
    id: str | None = None
    question: str              # 1..1000
    sql_answer: str            # 1..20000

class AgentSpec(BaseModel):
    schema_version: Literal["1.0"] = "1.0"
    title: str                 # ^[^/\x00-\x1f\x7f]{1,63}$  (Genie: ≤63 chars, no "/" [S12])
    description: str           # 1..4096
    warehouse_id: str          # ^[0-9a-f]{16}$
    template_id: str = "default"
    tables: list[TableRef]     # 1..GF_MAX_TABLES, unique (case-insensitive)
    instructions: str = ""     # analyst instructions
    sample_questions: list[SampleQuestion] = []
    example_sqls: list[ExampleSql] = []
    benchmarks: list[Benchmark] = []
```

### 5.2 Request bodies
`CreateAgentRequest {spec, change_note? ≤500}` · `EditAgentRequest {spec, expected_version, change_note 1..500}` · `RestoreRequest {version_no, expected_version, change_note 1..500}` · `CaptureRequest {change_note? ≤500}` · `RegisterRequest {agent_id (32hex), template_id="default", change_note?}`.

### 5.3 Form-owned fields
`title, description, warehouse_id, tables (identifier + description), instructions (analyst section), sample_questions, example_sqls (question, sql, usage_guidance), benchmarks (question + SQL answer)`. Everything else is edited in the Genie UI and captured.

### 5.4 JSON Schema
`GET /api/v1/schema/agent-spec` → `AgentSpec.model_json_schema()` + `x-schema-version`.

---

## 6. Service layer (`service/agent_service.py`)

### 6.1 CallerContext
```python
@dataclass(frozen=True)
class CallerContext:
    user_email: str        # X-Forwarded-Email (required; else 401 UNAUTHENTICATED)
    user_name: str | None  # X-Forwarded-Preferred-Username — present for browser sessions, absent for CLI-token calls [S7, S8]
    user_token: str        # x-forwarded-access-token (required; never logged/stored)
    client: str            # X-GF-Client ∈ {portal, cli, mcp, ci}; default portal; else 400
    request_id: str        # Idempotency-Key (≤64, [A-Za-z0-9_-]) else X-Request-Id else uuid4
```
OBO client: `WorkspaceClient(host=<host from Config()>, token=ctx.user_token, auth_type="pat")` — `auth_type="pat"` is required because the app SP's credentials are also in the environment [S7, D3].
Local dev only (`GF_LOCAL_DEV=true`, never in `app.yaml`): context from the developer's CLI profile; refuse when `DATABRICKS_APP_PORT` is set.

### 6.2 Rules for mutating operations
1. **Idempotency:** `operations` row keyed by `request_id`. `succeeded` → return stored result; `started` → `409 OPERATION_IN_PROGRESS`; `failed` → retry allowed.
2. **Serialisation:** version writes inside a transaction that first takes `pg_advisory_xact_lock(hashtext(agent_id))` [S9].
3. **Drift before write:** edit and restore first run `capture_if_drifted`.
4. **Store what Genie holds:** after every Genie write, GET with `include_serialized_space=true` and store that.
5. **Errors** per section 9; failed operations record `error_code`.
6. **Outbox:** each new version inserts a `git_outbox` row in the same transaction (if the mirror is enabled).
7. **Logging:** operation, agent id, version, request id, client, outcome, latency only.

### 6.3 `create_agent`
1. Validate spec; policy + pre-checks (section 7).
2. `definition = render_new(spec, template)`.
3. Idempotency row.
4. `POST /api/2.0/genie/spaces {warehouse_id, serialized_space, title, description}` as the user — **no `parent_path`**: the agent goes to the creator's home folder; never a shared folder (in `/Workspace/Shared` every user inherits CAN_MANAGE) [D12].
5. GET it (with config).
6. Transaction: insert `agents` + version 1 (`source="create"`) + outbox; operation `succeeded`.
7. If 6 fails after 4: log ERROR with ids; `500 REGISTRY_WRITE_FAILED` with `details: [{"agent_id": …}]`; recovery = runbook "Register an existing agent".
8. `201`. **No permission changes.**

### 6.4 `edit_agent`
1. Load row (`404 AGENT_NOT_MANAGED`; `410 AGENT_TRASHED`). 2. `capture_if_drifted`. 3. `expected_version` ≠ current → `409 VERSION_CONFLICT`. 4. Policy + pre-checks (new tables; warehouse if changed). 5. `live = GET`; `new = merge_edit(live.definition, spec, template)`. 6. No change (hash, title, description, warehouse) → `200 {no_change: true}`. 7. `PATCH /api/2.0/genie/spaces/{id} {serialized_space, title, description, warehouse_id, etag: live.etag}`; `ABORTED` → `409 GENIE_CONFLICT`. 8. GET → transaction: version (`source="edit"`), update `agents`, outbox, operation.

### 6.5 `capture` (button)
`capture_if_drifted(source="capture", note)` → `{captured, version_no}`.

### 6.6 `capture_if_drifted(source="drift", note=None)`
1. GET live (with config).
   - `NOT_FOUND` ("in the trash"): if the caller is in `GF_ADMIN_GROUP`, mark `agents.status='trashed'`; otherwise change nothing. Return. (Right after a delete GET may still succeed for a few seconds [S1] — harmless.)
   - `PERMISSION_DENIED`: return (caller cannot read the config).
2. Drifted if `live.etag != agents.current_etag` **or** `definition_hash(live) != latest.definition_hash` **or** title/description/warehouse differ. (The etag changes on every definition change, from the API or the Genie UI, and not on metadata-only or no-op updates [S1, S2b, S3, D7].)
3. If drifted: transaction + lock; re-read latest inside the lock; insert version (`source` "drift" or "capture"; note or "Change made outside the portal; detected by <email>"; `created_by` = caller; `changed_by` NULL); update `agents`; outbox.
4. Missing/invalid platform block (8.2) → warning `TEMPLATE_BLOCK_MISSING`.
Runs on `GET /agents/{id}`, `GET /agents/{id}/spec`, before edit and restore.

### 6.7 `restore`
1. Load row; `capture_if_drifted`; check `expected_version`. 2. Load target (`404 VERSION_NOT_FOUND`); equal to current → `200 no_change`. 3. Pre-check the target's tables and the **current** warehouse. 4. `PATCH {serialized_space: target.definition, title: target.title, description: target.description, etag: live.etag}` — one atomic call [S6: exact; invalid definition leaves metadata unchanged]. Never changes warehouse, folder or permissions. 5. GET → version (`source="restore"`, `restored_from`), update `agents`, outbox, operation.

### 6.8 `register_existing` (admins)
Caller in `GF_ADMIN_GROUP` (OBO `current_user.me().groups`) else `403 NOT_ADMIN`; `409 AGENT_ALREADY_MANAGED` if present; GET (needs ≥ CAN EDIT); insert `agents` + version 1 (`source="register"`).

### 6.9 Reads
- `list_agents`: Spaces list as the user (`page_size` 100, all pages) ∩ active rows for `GF_WORKSPACE_KEY`; sort `updated_at desc`; paginate ≤100. New agents can take ~11 s to appear in list results [S1]: also include rows created by the caller in the last 10 minutes.
- `get_agent`: drift capture, then row + latest metadata + `genie_url` + `can_edit` (config GET succeeded).
- `list_versions`: rows without `definition`, newest first; agent must be visible to the caller (else 404).
- `get_version`, `diff_versions`: only with `can_edit`, else `403 DEFINITION_NOT_VISIBLE` (CAN_RUN visibility not testable in the spike [D5]; this is the safe default).

---

## 7. Policy rules and pre-checks (`policy/rules.py`)

Issues → `422 VALIDATION_FAILED` with `details`. **Business thresholds not set by the human stay disabled.**

| Code | Rule | Config / evidence |
|---|---|---|
| `SPEC_INVALID` | Pydantic errors | — |
| `TITLE_TAKEN` | another active managed agent has the same title (case-insensitive) | always on |
| `TABLE_LIMIT_EXCEEDED` | > `GF_MAX_TABLES` | default 50 |
| `TABLE_CATALOG_NOT_ALLOWED` | catalog not allowed | `GF_ALLOWED_CATALOGS` (unset = off) |
| `WAREHOUSE_NOT_ALLOWED` | not allowed | `GF_ALLOWED_WAREHOUSE_IDS` (unset = off) |
| `WAREHOUSE_NOT_FOUND` | `w.warehouses.get(id)` as the user fails | **mandatory — Genie accepts invalid warehouse ids [S12]** |
| `TABLE_NOT_FOUND` | `w.tables.get(name)` as the user → not found (~0.3 s) | [S12]; Genie reports a missing table as a misleading `PERMISSION_DENIED` |
| `TABLE_NO_ACCESS` | effective permissions lack SELECT (`GET /api/2.1/unity-catalog/effective-permissions/table/<name>?principal=<email>`, ~0.6 s) | [S12] |
| `USER_AGENT_QUOTA_EXCEEDED` | ≥ N active agents by the caller | `GF_MAX_AGENTS_PER_USER` (unset = off) |
| `TEMPLATE_UNKNOWN` | template not loaded | — |
| `INSTRUCTIONS_TOO_LONG` | composed text > `GF_MAX_INSTRUCTION_CHARS` | default 20000 (26,000 accepted by Genie [S2]) |
| `DUPLICATE_ITEM` | duplicate questions within a section | always on |

Pre-checks run as the user, in parallel, 10 s total timeout (on timeout skip and rely on Genie errors). The spike ran these calls with a full-scope CLI token; **in M3 verify them with the app scopes `sql`+`genie` in DEV**. If one is refused for scope reasons, fall back to the `system.information_schema` queries over the SQL warehouse (scope `sql`), as the existing prototype's `check_tables` does, and tell the human.

---

## 8. Templates

### 8.1 `templates/default.yaml`
```yaml
template_id: default
template_version: "1"
standard_instructions: |
  PLACEHOLDER – replace with platform team standard instructions
default_sample_questions: []
```
Content comes from the platform team (open question). Loaded at startup; invalid → startup fails clearly.

### 8.2 One text instruction, two sections
Genie allows **at most one** text instruction [S2b]:
```
[[PLATFORM-STANDARD-INSTRUCTIONS template=default version=1 — managed by the portal; do not edit]]
<standard_instructions>
[[END-PLATFORM-STANDARD-INSTRUCTIONS]]

<analyst instructions>
```
`compose_instructions(template, analyst_text)`; `split_instructions(content) -> (template_id, version, block, analyst_text) | None` (None → `TEMPLATE_BLOCK_MISSING`; next form edit re-adds the block and keeps the whole existing text as analyst text). The block is regenerated from the current template on every edit.

---

## 9. Errors

### 9.1 Envelope
`{ "error": { "code", "message", "details": [ { "path", "code", "message" } ] }, "request_id" }`

### 9.2 Codes (Genie mapping from the spike's error catalogue)
| HTTP | Code | Source |
|---|---|---|
| 400 | `BAD_REQUEST`, `SPEC_UNKNOWN_ITEM_ID` | framework |
| 401 | `UNAUTHENTICATED` | missing forwarded identity/token |
| 403 | `GENIE_PERMISSION_DENIED` (Genie `PERMISSION_DENIED` after pre-checks passed), `NOT_ADMIN`, `DEFINITION_NOT_VISIBLE` | |
| 404 | `AGENT_NOT_MANAGED`, `VERSION_NOT_FOUND`, `GENIE_NOT_FOUND` | |
| 409 | `VERSION_CONFLICT`, `GENIE_CONFLICT` (Genie `ABORTED`), `OPERATION_IN_PROGRESS`, `AGENT_ALREADY_MANAGED` | |
| 410 | `AGENT_TRASHED` (Genie `NOT_FOUND` "in the trash") | |
| 422 | `VALIDATION_FAILED`, `GENIE_INVALID_DEFINITION` (Genie `INVALID_PARAMETER_VALUE`; should not happen if canonicalize is right — log as a bug) | |
| 500 | `REGISTRY_WRITE_FAILED`, `INTERNAL` | |
| 503 | `GENIE_UNAVAILABLE` (after retries), `REGISTRY_UNAVAILABLE` | |
Retry `TEMPORARILY_UNAVAILABLE`/429/5xx up to 3× (0.5 s, 1 s, 2 s) for GET and etag-guarded PATCH; never auto-retry create. Client-facing messages are the framework's own text.

---

## 10. Lakebase (`store/`)

### 10.1 Connection (`store/pool.py`)
- App resource **postgres** ("Database": project/branch/database, "Can connect and create"). Injected env: `PGAPPNAME, PGDATABASE, PGHOST, PGPORT, PGSSLMODE, PGUSER` [S9]. **The endpoint name is not injected** → `GF_LAKEBASE_ENDPOINT`.
- Password = `WorkspaceClient().postgres.generate_database_credential(endpoint=GF_LAKEBASE_ENDPOINT).token` (app SP; needs `databricks-sdk>=0.178.0`); cache; refresh < 5 min before `expire_time` (1 h tokens). `sslmode=require`.
- `psycopg_pool.ConnectionPool` with a connection class injecting a fresh password; `max_lifetime` < 3 days; `GF_DB_POOL_MIN=1`, `GF_DB_POOL_MAX=10`.
- DB port setting uses `validation_alias="PGPORT"` (the runtime also sets `PORT`).
- Parameterised SQL only; schema `GF_DB_SCHEMA` (default `genie_registry`, `^[a-z_][a-z0-9_]{0,62}$`) via `psycopg.sql.Identifier` / `SET search_path`.

### 10.2 Ownership model [D8]
Tables are **owned by a separate owner role** (an admin/project owner), not by the app role. App role grants: `USAGE` on the schema; `SELECT, INSERT, UPDATE` on `agents`, `operations`, `git_outbox`; **`SELECT, INSERT` only on `agent_versions`**; plus a trigger blocking `UPDATE`/`DELETE`/`TRUNCATE` on `agent_versions`. Spike: the app could insert but update/delete → "permission denied"; disable trigger / drop → "must be owner"; with app-owned tables the app could disable the trigger itself [S9]. App role name = the app SP client id (= `PGUSER`); it exists only after the `postgres` resource is added.

### 10.3 Migrations
`0001_init.sql`
```sql
CREATE TABLE IF NOT EXISTS schema_migrations (version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now());

CREATE TABLE agents (
  agent_id         text PRIMARY KEY CHECK (agent_id ~ '^[0-9a-f]{32}$'),
  workspace_key    text NOT NULL,
  title            text NOT NULL,
  description      text NOT NULL,
  warehouse_id     text NOT NULL,
  template_id      text NOT NULL,
  status           text NOT NULL DEFAULT 'active' CHECK (status IN ('active','trashed')),
  current_version  integer NOT NULL CHECK (current_version >= 1),
  current_etag     text,
  created_by       text NOT NULL,
  created_at       timestamptz NOT NULL DEFAULT now(),
  updated_by       text NOT NULL,
  updated_at       timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX agents_active_title_uq ON agents (workspace_key, lower(title)) WHERE status = 'active';
CREATE INDEX agents_created_by_idx ON agents (created_by);

CREATE TABLE agent_versions (
  agent_id          text    NOT NULL REFERENCES agents(agent_id),
  version_no        integer NOT NULL CHECK (version_no >= 1),
  source            text    NOT NULL CHECK (source IN ('create','edit','capture','drift','restore','register')),
  restored_from     integer,
  title             text    NOT NULL,
  description       text    NOT NULL,
  warehouse_id      text    NOT NULL,
  definition        jsonb   NOT NULL,     -- parsed serialized_space v2
  definition_hash   text    NOT NULL CHECK (definition_hash ~ '^[0-9a-f]{64}$'),
  etag              text,
  template_id       text,
  template_version  text,
  change_note       text,
  warnings          jsonb   NOT NULL DEFAULT '[]'::jsonb,
  created_by        text    NOT NULL,     -- who caused the version to be recorded
  changed_by        text,                 -- who made the change, if known (NULL for drift)
  client            text    NOT NULL CHECK (client IN ('portal','cli','mcp','ci','system')),
  request_id        text,
  created_at        timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (agent_id, version_no),
  CHECK ((source = 'restore') = (restored_from IS NOT NULL))
);
CREATE INDEX agent_versions_created_idx ON agent_versions (agent_id, created_at DESC);

CREATE TABLE operations (
  request_id  text PRIMARY KEY,
  op_type     text NOT NULL CHECK (op_type IN ('create','edit','capture','restore','register')),
  agent_id    text,
  status      text NOT NULL CHECK (status IN ('started','succeeded','failed')),
  actor       text NOT NULL,
  client      text NOT NULL,
  error_code  text,
  result      jsonb,
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE git_outbox (
  agent_id         text    NOT NULL,
  version_no       integer NOT NULL,
  status           text    NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','done','failed')),
  attempts         integer NOT NULL DEFAULT 0,
  next_attempt_at  timestamptz NOT NULL DEFAULT now(),
  last_error       text,
  commit_sha       text,
  updated_at       timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (agent_id, version_no),
  FOREIGN KEY (agent_id, version_no) REFERENCES agent_versions(agent_id, version_no)
);
CREATE INDEX git_outbox_due_idx ON git_outbox (status, next_attempt_at);
```
`0002_append_only.sql`: plpgsql function raising an exception; `BEFORE UPDATE OR DELETE … FOR EACH ROW` and `BEFORE TRUNCATE … FOR EACH STATEMENT` triggers on `agent_versions`.
`0003_grants.sql`: grants per 10.2; app role passed as a parameter and quoted with `psycopg.sql.Identifier`.
`store/migrate.py`: `uv run python -m server.genie_framework.store.migrate --endpoint <projects/...> --schema genie_registry --app-role <sp-client-id> [--dry-run]`. Connects as the **current CLI user** (host from `w.postgres.get_endpoint(name=…).status.hosts.host`, database `databricks_postgres` unless configured, password from `generate_database_credential`) — that user becomes the owner. Creates the schema, `SET search_path`, applies files in order (one transaction each), records `schema_migrations`, idempotent. This exact pattern worked in the spike [S9]. **Run it only against DEV and only after the human says so.**

### 10.4 Repository protocol
`get_agent`, `list_agents`, `count_active_by_creator`, `title_taken`, `latest_version`, `get_version`, `list_versions`, `insert_agent_with_first_version`, `append_version_and_update_agent` (lock, re-check `expected_version` if given, `max+1`), `mark_trashed`, `operation_begin/succeed/fail`, `outbox_claim_due` (`FOR UPDATE SKIP LOCKED`, lowest pending version per agent), `outbox_mark_done/failed`. `store/fake.py` implements the same with conflict semantics.

---

## 11. Settings and Databricks configuration

Env vars only (`app.yaml` literals / `valueFrom`) or bundle variables. **No hardcoded hosts, ids, catalogs, groups or repo names.**

| Env var | Required | Default | Purpose |
|---|---|---|---|
| `GF_WORKSPACE_KEY` | yes | — | `^[a-z0-9-]{1,40}$` |
| `GF_WORKSPACE_ID` | yes | — | numeric workspace id (Genie link `?o=`) |
| `GF_ADMIN_GROUP` | no | `admins` | may `register` and mark trashed |
| `GF_DEFAULT_WAREHOUSE_ID` | yes | — | `valueFrom` the `sql-warehouse` resource |
| `GF_ALLOWED_WAREHOUSE_IDS` / `GF_ALLOWED_CATALOGS` | no | unset | comma lists |
| `GF_MAX_TABLES` | no | 50 | |
| `GF_MAX_AGENTS_PER_USER` | no | unset | |
| `GF_MAX_INSTRUCTION_CHARS` | no | 20000 | |
| `GF_GENIE_URL_TEMPLATE` | no | `https://{host}/genie/rooms/{id}?o={workspace_id}` | [D13] |
| `GF_LAKEBASE_ENDPOINT` | yes | — | `projects/<p>/branches/<b>/endpoints/<e>` |
| `GF_DB_SCHEMA` | no | `genie_registry` | |
| `GF_DB_POOL_MIN` / `GF_DB_POOL_MAX` | no | 1 / 10 | |
| `GF_TEMPLATES_DIR` | no | `templates` | |
| `GF_GIT_MIRROR_ENABLED` | no | `false` | |
| `GF_GITHUB_REPO`, `GF_GIT_BRANCH` | if mirror | — / `main` | |
| `GF_GITHUB_APP_ID`, `GF_GITHUB_INSTALLATION_ID`, `GF_GITHUB_PRIVATE_KEY` | if mirror | — | `valueFrom` **secret** resources only |
| `GF_GIT_MAX_ATTEMPTS` | no | 10 | |
| `GF_LOCAL_DEV` | no | `false` | never in `app.yaml` |

`app.yaml`: `command: ["uvicorn", "server.app:app", "--host", "0.0.0.0", "--port", "8000"]` (the spike app ran with port 8000), env above, resources `sql-warehouse`, `postgres`, `secret`s.
`databricks.yml`: one `apps` resource; targets `dev` (default), `prod`; bundle variables for environment values; `user_api_scopes: [sql, genie]` (bundle schema supports it, Public Preview [D2]); resources incl. `postgres`. **Only `databricks bundle validate -t dev`.**
Operational notes for the runbook: `databricks apps start` deploys the current workspace source automatically; app code is uploaded with `databricks workspace import-dir <dir> <workspace path> --overwrite` before `databricks apps deploy` (humans).

---

## 12. REST API and frontend

### 12.1 Endpoints (`/api/v1`)
| Method & path | Service | Success |
|---|---|---|
| `GET /health` | DB ping | 200 |
| `GET /me` | identity + admin flag | 200 |
| `GET /templates` | templates | 200 |
| `GET /schema/agent-spec` | JSON Schema | 200 |
| `POST /agents:validate` | spec + policy, no writes | 200 `{valid, issues}` |
| `POST /agents` | create | 201 |
| `GET /agents` | list | 200 |
| `GET /agents/{id}` | detail (drift first) | 200 |
| `GET /agents/{id}/spec` | prefill edit form (drift first; non-editors 403) | 200 |
| `PUT /agents/{id}` | edit | 200 |
| `POST /agents/{id}/versions` | capture | 201/200 |
| `GET /agents/{id}/versions` | versions | 200 |
| `GET /agents/{id}/versions/{n}` | version detail | 200 |
| `GET /agents/{id}/diff?from=&to=` | diff | 200 |
| `POST /agents/{id}/restore` | restore | 200 |
| `POST /agents:register` | register (admins) | 201 |
Test that `/agents:validate` and `/agents:register` resolve to their own handlers.

### 12.2 Frontend
Relative URLs only; no `localhost` in built code. Pages: **Registry**, **Create agent** (5.1 fields; "Check" → `:validate`; field errors from `details[].path`; `Idempotency-Key` per submission), **Agent detail** (metadata, warnings, "Open in Genie", Edit, "Save current state as a version", **Versions** tab: list, compare two, view, restore with diff + required note), **Edit agent** (prefilled; `expected_version`; 409 → reload). Non-editors see metadata only. Show on the agent page: "Access is managed in Genie (Share). The portal does not change permissions."

---

## 13. GitHub mirror (`mirror/`)
Enabled only when `GF_GIT_MIRROR_ENABLED=true`. App egress to GitHub works [S10]. If `SPIKE-RESULTS.md` shows the S10 commit test incomplete, build M8 against the fake only and tell the human.
- Worker: asyncio task from lifespan; every 15 s claim ≤10 due rows (lowest pending version per agent); blocking I/O in a thread; clean shutdown.
- Auth: GitHub App JWT (RS256, `iat` now−60 s, `exp` now+540 s, `iss` app id) → `POST /app/installations/{id}/access_tokens`; cache until 5 min before expiry.
- Write: `PUT /repos/{owner}/{repo}/contents/workspaces/{workspace_key}/agents/{agent_id}/agent.json` on `GF_GIT_BRANCH` with current `sha` (GET first; 404 → create). Content: pretty JSON `{agent_id, workspace_key, version_no, source, restored_from, title, description, warehouse_id, template_id, template_version, change_note, warnings, created_by, changed_by, client, created_at, definition}`; `author` = `created_by`; message `"<title>: v<n> (<source>)\n\n<note>\n\nAgent-Id: …\nVersion: …\nSource: …\nRestored-From: …\nWorkspace: …\nClient: …"`.
- Errors: sha mismatch → refetch, retry once; else `attempts+1`, backoff `min(2^attempts, 60)` minutes, `last_error` (no secrets); after `GF_GIT_MAX_ATTEMPTS` → `failed`. Never fails a user operation.

---

## 14. Milestones and acceptance criteria

| # | Milestone | Acceptance criteria |
|---|---|---|
| M0 | Scaffold | `uv sync`, `uv run pytest`, `npm ci && npm test && npm run build`, `databricks bundle validate -t dev` pass |
| M1 | Definition logic (ids, canonical, spec, templates, render, merge, extract_spec, instructions, diff) | Unit tests: id format/order; every sort rule (tables, column configs by `column_name`, benchmarks DESC, id lists); empty removal; hash stability; text list join/split round trip incl. trailing newlines; full render; merge add/update/remove per section; preservation of non-form fields and unknown keys (use `serialized_space_shape.json` keys); join specs dropped with removed tables (+warning); unknown id error; compose/split + missing marker; diff for every change kind incl. metadata. Synthetic data only |
| M2 | Policy + error model | Unit tests per rule incl. disabled-when-unset |
| M3 | `GenieGateway` + Spaces adapter + fake + error mapping + pre-check calls | Stubbed-SDK tests (ABORTED, INVALID_PARAMETER_VALUE, NOT_FOUND "in the trash", PERMISSION_DENIED); fake with etag semantics, trash, list lag; with the human's OK, a DEV smoke run of the pre-checks under app scopes `sql`+`genie` |
| M4 | Store (migrations, pool, repository, fake, migrate CLI) | Fake-based tests; integration tests only with `GF_TEST_PG_DSN` (append-only trigger, grants model, 50 parallel allocations, outbox ordering). Report whether they ran |
| M5 | `AgentService` | Fake-based tests for every flow and error path of section 6 (incl. registry write failure after create, idempotent replay, drift before edit, no-op edit, version conflict, Genie conflict, restore + no-op, capture no-op, trashed admin vs non-admin, non-admin register, non-editor definition access) |
| M6 | REST API | TestClient: codes, envelope, missing headers → 401, colon routes, no token / raw SDK message in responses or logs (caplog) |
| M7 | Frontend | vitest: form → spec, error-path mapping, diff rendering, 409 handling; build; no `localhost` in `dist` |
| M8 | GitHub mirror (flagged) | Fake GitHub: per-agent order, sha retry, backoff, failed after max, flag off → no worker |
| M9 | Runbook + config review | Covers 14.1; bundle validates; final report |

After M9, **stop**. Deployment, scopes, PROD migrations and GitHub App setup are human tasks.

### 14.1 Runbook contents (`docs/genie-framework/runbook.md`)
Each: purpose, who, prerequisites, steps, verification, rollback.
1. One-time setup per workspace: Lakebase project; app resources (`sql-warehouse`, `postgres` "Can connect and create", `secret`s); scopes `sql`, `genie`; first deploy (so the app role exists); migrations as the owner with `--app-role`; GitHub App + secret scope; env values. Note `apps start` deploys the current source.
2. Create an agent. 3. Edit an agent; Genie UI edits are captured. 4. Save current state. 5. Versions: view, compare, restore (does **not** change warehouse, folder or permissions).
6. **Share an agent manually in Genie** (Share → users/groups); the portal does not manage access in the MVP.
7. Register an existing agent (admins). 8. Recover from `REGISTRY_WRITE_FAILED`. 9. Requeue failed mirror rows (owner SQL) and rotate the GitHub App key. 10. Update a template (YAML, bump version, humans redeploy). 11. Promote a framework release DEV → PROD. 12. Database recovery (point-in-time restore → new branch → repoint resource and `GF_LAKEBASE_ENDPOINT`). 13. Agents of leavers (admins move/transfer from deactivated users' home folders). 14. Known limitations (1.2 and `SPIKE-RESULTS.md` → "Remaining platform-team work").

---

## 15. Open questions (ask the human when you reach them)
1. Python version. 2. Build inside `databricks-app-portal` or as a new app? 3. Template content. 4. Allowed warehouses/catalogs, per-user quota. 5. `GF_WORKSPACE_KEY` naming. 6. Who runs migrations (owner identity) per environment. 7. How the frontend build is shipped. 8. Items still open in `SPIKE-RESULTS.md` (S10 commit test, client-dev re-runs P6).

---

## 16. Self-check before reporting a milestone as done
- [ ] No hardcoded hosts, ids, catalogs, groups, repo names.
- [ ] No token, definition, SQL, data or raw SDK message in logs or responses.
- [ ] SQL parameterised; identifiers via `psycopg.sql.Identifier` after regex validation.
- [ ] **No permission/ACL API calls anywhere** (MVP decision).
- [ ] Synthetic test fixtures only.
- [ ] No dependency beyond the approved list.
- [ ] `grep -r fastapi server/genie_framework` is empty.
- [ ] Commands run and results reported verbatim.
