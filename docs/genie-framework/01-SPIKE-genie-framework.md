# SPIKE: Genie Agent Governance Framework — technical feasibility

> **Executed 2026-12-19** in a Databricks Free Edition workspace. Results and decisions: `SPIKE-RESULTS.md`. App-side items (S7–S10) ran as feasibility routes in the existing portal app (`databricks-app-portal`, branch `spike/genie-framework`, file `backend/spike_routes.py`) instead of a separate `spike/app/`; S2b (Spaces API round trip) was added after S7 showed the app must use the Spaces API.

> **Audience:** a Claude Code instance working in this repository on a client machine.
> **Read this whole document before doing anything.** Then read `AGENTS.md` at the repo root. `AGENTS.md` rules always win over this document if they ever appear to conflict.
> **Companion documents:** `02-IMPLEMENTATION-genie-framework-mvp.md` (the build, which depends on the results of this spike). The leads' proposal (`Genie_Agent_Governance_Framework_Proposal.docx`) explains the business context; you do not need it to run the spike.

---

## 0. Purpose in one paragraph

We are building a governance framework for Databricks **Genie Agents** (formerly called *Genie Spaces*). Analysts will create agents through a portal (a Databricks App: FastAPI backend + React frontend). The portal creates and updates agents **as the analyst** (on-behalf-of-user, "OBO"), stores every version of every agent in **Lakebase** (Databricks managed Postgres), mirrors each version to **GitHub** asynchronously, and lets analysts **restore** an earlier version. Several things this design relies on are not confirmed by documentation. **This spike proves or disproves each one with small, throwaway scripts and a minimal test app in the DEV workspace**, and records the results in `docs/genie-framework/SPIKE-RESULTS.md` so the implementation can pick the right options.

The spike produces **evidence and decisions, not production code**. Nothing from `spike/` is reused by the implementation except as reference.

---

## 1. Hard rules for this spike (non-negotiable)

These restate `AGENTS.md` and add spike-specific rules.

1. **DEV workspace only.** Never point any script, CLI command or app at a production workspace. If you are unsure which workspace a profile points at, stop and ask the human.
2. **Never run** `databricks bundle deploy`, `databricks apps deploy`, `databricks apps start`, `databricks bundle run`, or `databricks apps create`/`create-update`. **Deploying and configuring apps is done by the human.** When a step needs a deployment, prepare everything, write the exact commands into the hand-off note (section 9), and **stop and ask the human to run them**.
3. **No real business data.** Use only the Databricks sample dataset `samples.nyctaxi.trips` (and other `samples.*` tables if needed), or tables the human explicitly names as synthetic. Never print query result rows into chat, logs, files or `SPIKE-RESULTS.md`. Record **shapes, field names, status codes and error codes**, never row contents.
4. **No secrets in files or chat.** Never read or print `.env` files, tokens, client secrets or private keys. Use Databricks CLI profiles (`databricks auth login`) and Databricks secret scopes. Redact any token that appears in output before recording it (record only `<redacted>`).
5. **No hardcoded hosts, warehouse IDs, catalog names, project names or group names** in code. Read them from environment variables listed in section 3.
6. **Clean up** every Genie agent, permission grant, Lakebase table and GitHub test commit/branch the spike creates (section 8). Spike agents must be identifiable: their display name **must start with `spike-gf-`**.
7. **Dependencies:** before adding any dependency (Python or npm), ask the human, as `AGENTS.md` requires. The dependencies the spike needs are listed in section 4; ask once for the whole list.
8. **Report faithfully.** If something fails, record the failure, the exact error code/message (secrets redacted) and what you tried. A clear FAIL is a valuable result. Never mark an item PASS without having run it.
9. **Parameterised SQL only.** For Postgres use driver parameters (`%s` placeholders with psycopg). For Databricks SQL use named parameters. Identifiers that come from configuration (schema/table names) must be validated against `^[A-Za-z_][A-Za-z0-9_]{0,62}$` before being placed into DDL, and quoted.

---

## 2. Background facts already verified from Databricks documentation (Dec 2026)

You do not need to re-verify these, but **if behaviour you observe contradicts them, record the contradiction** — that is important.

### 2.1 Two management APIs for Genie
| | **Genie Agents API** (newer) | **Genie Spaces API** (older) |
|---|---|---|
| Base path | `/api/2.0/genie/agents` | `/api/2.0/genie/spaces` |
| Object id | `genie_agent_id` (resource name `agents/{id}`) | `space_id` |
| Config format | `definition`: structured JSON object (keys `config`, `resources`, `instructions`, `benchmarks`; no `version` field; plain strings) | `serialized_space`: JSON **string** (keys `version`=2, `config`, `data_sources`, `instructions`, `benchmarks`; arrays of strings) |
| Create | `POST /api/2.0/genie/agents` body: `display_name` (req, ≤63 chars), `definition` (req), `warehouse_id` (req), `description` (≤4096), `parent_path` (≤4096). Optional query `genie_agent_id`. | `POST /api/2.0/genie/spaces` body: `warehouse_id` (req), `serialized_space` (req), `title`, `description`, `parent_path` |
| Get | `GET /api/2.0/genie/agents/{id}` | `GET /api/2.0/genie/spaces/{space_id}?include_serialized_space=true` (needs ≥ CAN EDIT for the serialized config) |
| List | `GET /api/2.0/genie/agents?page_size=&page_token=&view=GENIE_AGENT_VIEW_BASIC\|GENIE_AGENT_VIEW_FULL` — documented: agents created from integrations are not listed; a new agent may take time to appear | `GET /api/2.0/genie/spaces` — "spaces the caller can access, most recently updated first" |
| Update | `PATCH /api/2.0/genie/agents/{id}?update_mask=<fields>&etag=<etag>`; `definition` replaced as a whole; `update_mask` required; `*` replaces everything | `PATCH /api/2.0/genie/spaces/{space_id}`; `serialized_space` replaces whole config; omitted fields kept |
| Concurrency | `etag` = "weak etag of **definition only**; metadata changes do not affect it". Mismatch → `ABORTED`. Update may return `TEMPORARILY_UNAVAILABLE` → retry | `etag` optional (Public Preview) |
| Delete | `DELETE /api/2.0/genie/agents/{id}?etag=` → moves to trash; id stays reserved while in trash | `DELETE /api/2.0/genie/spaces/{space_id}` → trash |
| OAuth scope (API scopes page) | `genie-agents` | `genie` |
| Python SDK | `w.genie_agents.create_genie_agent(genie_agent, genie_agent_id=None)`, `get_genie_agent(name)`, `list_genie_agents(...)`, `update_genie_agent(name, genie_agent, update_mask, etag=None)`, `delete_genie_agent(name, etag=None)` | `w.genie.create_space(...)`, `get_space(space_id, include_serialized_space=...)`, `update_space(...)`, `list_spaces(...)`, `trash_space(space_id)` |
| Status | All five operations labelled GA | Operations labelled GA; `etag`, `parent_path` on update are Public Preview |

**Definition rules (Agents API):** all ids are 32-character lowercase hex (not all zeros). Lists must be pre-sorted or the call fails with `INVALID_PARAMETER_VALUE`: `resources.tables` by `identifier`; `column_configs` by `column`; `volumes` by `path`; `sql_functions` by `id` then `identifier`; `mcp_connections` by `mcp_connection`; **`benchmarks.questions` by `id` in DESCENDING order**; every other list that has an `id` by `id`. Omit empty strings, empty objects and unspecified enums. `instructions.text_instruction` is a **single object** (`id`, `content`). Documented: "The API returns the definition exactly as you submit it."

**Conversations (chat)** use Spaces-style paths: `/api/2.0/genie/spaces/{space_id}/conversations...`. Not needed for the MVP, but relevant to item S4.

### 2.2 Permissions
- Genie permission levels: CAN VIEW, CAN RUN, CAN EDIT, CAN MANAGE. The creator automatically gets CAN MANAGE.
- Generic Permissions API: `GET|PUT|PATCH /api/2.0/permissions/{request_object_type}/{request_object_id}` and `.../permissionLevels`. The object type string for Genie is **`genie`**. Whether `request_object_id` equals the `genie_agent_id` is **not documented** (item S5).
- Agent permissions do **not** grant data access. Users need Unity Catalog `SELECT` on every attached table; if any one is missing they cannot send messages.
- To create or edit an agent a user needs: the **Databricks SQL** workspace entitlement (consumer-only users cannot create), CAN USE on a pro or serverless SQL warehouse, SELECT on the data, and ≥ CAN EDIT on an existing agent to update it. Partner-powered AI features must be enabled at account and workspace level.

### 2.3 Databricks Apps authentication
- **App authorization:** the app's own service principal; env vars `DATABRICKS_CLIENT_ID`, `DATABRICKS_CLIENT_SECRET` are injected.
- **User authorization (OBO):** the user's token arrives in header **`x-forwarded-access-token`**. Identity headers: `X-Forwarded-Email`, `X-Forwarded-User`, `X-Forwarded-Preferred-Username`, `X-Request-Id`. The forwarded token is **scoped to the workspace where the app runs**.
- **Scopes** are configured per app (UI: app → Settings → User authorization → Add scope; CLI: `databricks apps create-update <app> --json '{"update_mask":"user_api_scopes","app":{"user_api_scopes":[...]}}'`). Documented supported scopes: `ai-functions, ai-gateway, apps, files, genie, model-serving, postgres, sandbox, sql, vector-search, sql:read, sql:restricted-query`, plus SDK scopes `catalog.catalogs, catalog.connections, catalog.schemas, catalog.tables, workspace.workspace` (each optionally `:read`). Default with no scopes: `iam.access-control:read`, `iam.current-user:read`. **`genie-agents` is not in the documented Apps list** even though the API scopes page uses it for the Agents API (item S7 — the most important item).
- Admins can restrict allowed scopes (Settings → Development → "Restrict OAuth scopes for apps to selected values"; default "All APIs (*)"). Users consent once per app and scope set.
- **Programmatic calls to an app** (for future CLI/MCP clients): supported for routes under `/api/`; caller needs CAN USE on the app; OAuth token whose scopes are a superset of the app's user scopes (`databricks auth token` gives full workspace access). **PATs are not supported.**

### 2.4 Lakebase
- Current offering: **Lakebase Autoscaling** (projects → branches → endpoints/databases). Provisioned is legacy (no new instances since March 12, 2026).
- App resource type `postgres` (UI: Add resource → Database), permission "Can connect and create". Injected env vars: `PGAPPNAME, PGDATABASE, PGHOST, PGPORT, PGSSLMODE, PGUSER` (`PGUSER` = app SP client id = Postgres role name). No password env var: the app must mint an OAuth token: `WorkspaceClient().postgres.generate_database_credential(endpoint="projects/<p>/branches/<b>/endpoints/<e>")` → `.token`, `.expire_time`. Tokens expire after **1 hour** (checked at login only; open connections survive). `sslmode=require`. Connection limits: 24 h idle timeout, 3-day max connection life.
- Adding the resource creates a Postgres role named after the SP client id and grants it `CONNECT` and `CREATE` on the database. Standard `GRANT`/`REVOKE` are supported.
- Point-in-time restore window 2–30 days (default 7); restore creates a **new branch**, not an in-place restore.
- **No OBO for Lakebase** from an app was found in the docs: the app connects as its service principal.
- Lakebase Change Data Feed (Public Preview) can stream Postgres tables to Unity Catalog Delta tables; JSONB lands as STRING.
- Gotcha: the Apps runtime sets `PORT`; a Pydantic settings field named `port` will pick it up. Use `validation_alias="PGPORT"` for the DB port.

### 2.5 Audit
- `system.access.audit`, `service_name = 'aibiGenie'`. Documented actions include `createSpace`, `updateSpace`, `trashSpace`, `cloneSpace`, and for the Agents API `createGenieAgent`, `getGenieAgent`, `updateGenieAgent`, `deleteGenieAgent`, `listGenieAgents`. Identity in `user_identity.email`. Regional; 395-day free retention (configurable). No real-time guarantee.

---

## 3. Inputs the human must provide before you start

Ask the human for these and put them in **environment variables or a CLI profile**, never in committed files. If any is missing, do the items that don't need it and mark the rest **BLOCKED** with the reason.

| Variable | Meaning | Needed by |
|---|---|---|
| `DATABRICKS_CONFIG_PROFILE` | Databricks CLI profile for the **DEV** workspace, created with `databricks auth login --host <dev-host> --profile <name>` (OAuth U2M). Must belong to a human test user who has the Databricks SQL entitlement. | all |
| `SPIKE_WAREHOUSE_ID` | A pro or serverless SQL warehouse in DEV the test user can USE | S1–S7, S12 |
| `SPIKE_TABLES` | Comma-separated fully qualified sample tables, default `samples.nyctaxi.trips` (≥1 table; ≥2 preferred for join tests) | S1–S7 |
| `SPIKE_NO_ACCESS_TABLE` | (optional) a table the test user can see in UC but has **no SELECT** on, for error-code tests | S12 |
| `SPIKE_TEST_GROUP` | An existing workspace group to grant CAN_RUN to (any harmless test group) | S5 |
| `SPIKE_PLATFORM_GROUP` | An existing workspace group to grant CAN_MANAGE to (stand-in for the platform team) | S5 |
| `SPIKE_SECOND_USER` | (optional) a second human test user available for the concurrency/visibility checks | S3, S5 |
| `SPIKE_LAKEBASE_ENDPOINT` | Lakebase endpoint resource name `projects/<p>/branches/<b>/endpoints/<e>` in DEV | S9 |
| `SPIKE_GITHUB_REPO` | A **throwaway** GitHub repo `owner/name` for mirror tests | S10 |
| GitHub App credentials | GitHub App id, installation id and private key, stored by the human in a Databricks **secret scope**; you only ever reference scope/key names | S10 |

---

## 4. Dependencies to request (ask once, before writing code)

Python (managed with `uv`, in a separate `spike/pyproject.toml` so the spike does not pollute the main project):
- `databricks-sdk` (latest available; **record the exact installed version** in results)
- `fastapi`, `uvicorn` (spike app)
- `psycopg[binary,pool]` (Lakebase)
- `PyJWT[crypto]` (GitHub App JWT) and `httpx` (GitHub REST calls)

No npm dependencies are needed for the spike.

---

## 5. Repository layout for the spike

```
spike/
  pyproject.toml            # spike-only deps (uv)
  README.md                 # how to run each script; filled in by you
  common/
    config.py               # reads env vars from section 3; validates identifiers
    ids.py                  # 32-hex id generator (see 6.0)
    canonical.py            # canonical JSON + sha256 (see 6.0)
    definitions.py          # builders for test definitions
  s1_agents_crud.py
  s2_roundtrip.py
  s3_ui_edits.py
  s4_spaces_interop.py
  s5_permissions.py
  s6_restore.py
  s11_audit.py
  s12_validation_errors.py
  cleanup.py
  app/                      # minimal Databricks App used by S7, S8, S9, S10
    app.py
    app.yaml
    databricks.yml          # bundle for the spike app, target dev ONLY
    requirements.txt        # generated from pyproject for the Apps runtime
docs/genie-framework/SPIKE-RESULTS.md   # the deliverable
```

Every script: prints a short structured summary (`PASS`/`FAIL`/`PARTIAL` + evidence), never row data, never tokens; exits non-zero on unexpected exceptions; is idempotent where practical; tags every created object with the `spike-gf-` name prefix.

---

## 6. Spike items

Order matters: **S0 → S1 → S2 first; S7 is the highest-risk item — prepare its app early so the human can deploy it while you work on S3–S6.**

For every item record in `SPIKE-RESULTS.md`: status, exact commands/scripts run, evidence (status codes, error codes, field names, timings), observations that contradict section 2, and the **decision impact** listed in section 7.

### S0 — Environment sanity
1. `databricks current-user me` with the profile → record user name (it's fine to record the test user's email) and that the host is DEV (ask the human to confirm the host is DEV).
2. `databricks warehouses get $SPIKE_WAREHOUSE_ID` → record type (pro/serverless) and state.
3. Record `databricks --version` and the installed `databricks-sdk` version.
4. Confirm the test user can `SELECT` on each table in `SPIKE_TABLES` by running a `SELECT COUNT(*)` (aggregate only — record only success/failure, not the count) through the Statement Execution API or SDK.

**Pass:** all four succeed.

### 6.0 Shared helpers (write these before S1)
- `ids.py`: `new_id() -> str` returns a 32-char lowercase hex id, **time-ordered**: first 12 hex chars = milliseconds since epoch (zero-padded), remaining 20 = random hex; never all zeros. Unit-check: 10,000 ids unique, regex `^[0-9a-f]{32}$`, sorting ids preserves creation order.
- `canonical.py`: `canonicalize(definition: dict) -> dict` sorts lists exactly as the rules in 2.1 require (benchmarks DESC); `canonical_json(obj) -> str` = `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`; `content_hash(obj) -> str` = sha256 hex of canonical json.
- `definitions.py`: `minimal_definition(tables)` and `rich_definition(tables)`. The rich one must include **every** documented section that is valid for the sample tables: `config.sample_questions` (≥3), `resources.tables` (with `description` and ≥1 `column_configs` entry with `description` and `synonyms`), `resources.sql_functions` only if the human provides a UC function (otherwise omit and note it), `instructions.text_instruction`, `instructions.example_question_sqls` (≥2, one with `parameters` and `usage_guidance`), `instructions.join_specs` (only if ≥2 tables share a joinable key; otherwise omit and note it), `instructions.sql_snippets` (≥1 each of filters, expressions, measures), `benchmarks.questions` (≥3 with SQL answers, one with `evaluation_note`). Build it from the field names in 2.1 and the official examples on https://docs.databricks.com/aws/en/genie-agents/manage-using-api. If the API rejects a field, record the exact error and adjust — that is a finding.

### S1 — Genie Agents API CRUD as a user (local, U2M)
Run with the human's CLI profile (this is the same identity type the portal will use via OBO).
1. Create with `minimal_definition` via `w.genie_agents.create_genie_agent` (display name `spike-gf-s1-<timestamp>`). Record: response fields, `name` format, id, `etag`, `effective_parent_path`, latency.
2. `get_genie_agent` → record all returned fields; confirm `definition` is returned and to which permission level (the creator has CAN MANAGE).
3. `list_genie_agents` with `view=GENIE_AGENT_VIEW_BASIC` and `FULL` → is the new agent listed? After how long (poll every 5 s up to 2 min)? Which fields appear in each view? Is `etag` present in FULL?
4. Update `description` only with `update_mask=description` → does `etag` change? (Expected: no.) Does `update_time` change?
5. Update `definition` (add one sample question) with `update_mask=definition` and the current `etag` → does `etag` change? (Expected: yes.)
6. Update again using the **stale** etag from step 4 → expect `ABORTED`. Record the exact exception class, HTTP status and error code.
7. Raw REST parity: repeat steps 2 and 4 using `w.api_client.do(...)` against the paths in 2.1 → confirm SDK and REST agree (catches SDK/doc mismatches).
8. Delete (trash) with etag → subsequent GET → record error code (expected `NOT_FOUND`). Try to create a new agent passing the trashed id as `genie_agent_id` → record error (expected `ALREADY_EXISTS`).

**Pass:** 1–6 and 8 behave as documented or deviations are fully recorded.

### S2 — Definition round-trip fidelity
1. Create an agent with `rich_definition`. GET it. Compare `canonicalize(submitted)` vs `canonicalize(returned)` → record **every** difference (added fields, removed fields, reordered lists, normalised strings, generated ids).
2. PATCH the returned definition back unchanged (`update_mask=definition`) → GET → compare again. Does `etag` change on a no-op update?
3. Submit a definition with a deliberately **unsorted** list (e.g. tables out of order) → record the error. Submit one with an upper-case id → record the error. Submit benchmarks sorted ascending → record whether it is rejected (docs say DESC).
4. Submit `text_instruction.content` of 20,000 characters → accepted? Record any size limit errors (string element max documented at 25,000 chars for the Spaces API; unknown for Agents API).
5. Conclude: **Is GET→store→PATCH a lossless round trip?** This determines whether restore is exact.

**Pass:** round trip is lossless, or every lossy field is identified.

### S3 — Edits made in the Genie UI are visible through the API
Needs the human to click in the UI. Write precise instructions for them in the hand-off note.
1. Create agent `spike-gf-s3-*` via API. Record etag E0 and canonical hash H0.
2. Ask the human to, in the Genie UI: (a) add a sentence to the general instructions, (b) add one sample question, (c) add one benchmark question with SQL answer, (d) edit one table/column description, (e) rename the agent.
3. GET → record etag E1, hash H1. Confirm each of (a)–(d) appears in `definition`, and (e) in `display_name`. Did etag change for (a)–(d)? Did it change for (e) alone (test (e) separately if needed)?
4. Ask the human to **Clone** the agent in the UI. Find the clone via `list_genie_agents`. Is the clone's definition identical to the source (minus ids/name)? Is it listed? Record.
5. (If `SPIKE_SECOND_USER` available) second user with CAN EDIT edits the agent in UI → does GET by the first user show the change and a new etag?

**Pass:** UI changes are fully visible in the API definition, and etag is a reliable "definition changed" signal.

### S4 — Agents API ↔ Spaces API interoperability
1. For an agent created via the Agents API, call `w.genie.get_space(space_id=<genie_agent_id>, include_serialized_space=True)` → same object? Record.
2. Does the agent appear in the Genie UI under the same id (URL contains the id)? (Ask the human.) **Record the exact URL pattern** of an agent in the UI with host and id replaced by placeholders (e.g. `https://<host>/<path>/<id>`); the portal will build "Open in Genie" links from it.
3. Start a conversation on it via `w.genie.start_conversation_and_wait(space_id=<genie_agent_id>, content="How many trips are there?")` → succeeds? Record only status, not the answer content.
4. Create one agent via the **Spaces API** (`create_space` with a minimal `serialized_space`) → can it be read and updated via the Agents API?
5. Conclude: **is `genie_agent_id` == `space_id`, and can both APIs manage the same objects?**

### S5 — Permissions
1. `GET /api/2.0/permissions/genie/<genie_agent_id>` → does it work with the agent id? Record the ACL (principal types and levels only).
2. `GET .../permissionLevels` → record the exact level names available for `genie`.
3. As the creator, `PATCH` to grant `CAN_RUN` to `SPIKE_TEST_GROUP` and `CAN_MANAGE` to `SPIKE_PLATFORM_GROUP` → success? Confirm with GET.
4. Confirm the creator still has CAN_MANAGE (and whether it shows as `IS_OWNER` or similar).
5. Confirm **PATCH adds** without removing the creator, and **PUT replaces** direct permissions (do PUT on a throwaway agent only, and make sure the creator is included in the PUT body so you don't lock yourself out).
6. (If second user available, member of the test group) as second user: list agents → is it visible? GET definition with CAN_RUN → allowed or denied? Record the error code. **This decides whether consumers can read agent definitions.**
7. **Folder placement.** S1 recorded `effective_parent_path` when `parent_path` is omitted (expected: the creator's home folder). Ask the human for a test workspace folder the test user can write to (e.g. under `/Workspace/Shared/`), create an agent with `parent_path` set to it, and record: (a) does it succeed, (b) does the agent's ACL **inherit** the folder's permissions (GET the ACL and look for inherited entries), (c) what happens to an agent in a user's home folder if that user loses access is **not** testable here — note it as an open question.

### S6 — Restore an earlier version
1. Create agent with definition V1. Record (definition, etag, hash).
2. Update to V2 (change instructions, add sample question, add benchmark). Record.
3. Have the human make a UI edit (V3).
4. Restore V1: GET current etag → PATCH `update_mask=definition` with V1's stored definition and the current etag → GET → canonical hash equals H(V1)? Record.
5. Restore with a stale etag → `ABORTED`, nothing changed (GET and compare hash to confirm).
6. Restore V1 after **removing** one of its tables from accessibility (use `SPIKE_NO_ACCESS_TABLE` swapped into a V1 copy) → record the error code returned, so the framework can pre-validate.
7. Also restore `display_name` and `description` together with `definition` in one PATCH (`update_mask=display_name,description,definition`) → works atomically? If the definition is invalid, are metadata changes applied anyway? (Docs warn metadata may already be applied on ABORTED.) Record precisely.

### S7 — OBO from a Databricks App (HIGHEST RISK)
Build `spike/app/` — a minimal FastAPI app (no frontend) with these routes, all under `/api/`:

| Route | Behaviour |
|---|---|
| `GET /api/whoami` | Return the **names** of `X-Forwarded-*` headers present, the values of `X-Forwarded-Email` and `X-Forwarded-Preferred-Username`, and whether `x-forwarded-access-token` is present (boolean only — never the token). |
| `GET /api/sdk-identity` | Build a `WorkspaceClient` from the forwarded token (see below) and return `current_user.me().user_name`. |
| `POST /api/agents` | Create a `spike-gf-s7-*` agent with `minimal_definition` **using the forwarded token**; return id + etag. |
| `GET /api/agents/{id}` | Get the agent with the forwarded token; return field names + etag. |
| `PATCH /api/agents/{id}` | Update description with the forwarded token. |
| `POST /api/agents/{id}/grant` | Grant `CAN_MANAGE` to `SPIKE_PLATFORM_GROUP` using the forwarded token. |
| `GET /api/agents` | List agents visible to the user (forwarded token); return count + ids of `spike-gf-` agents only. |
| `POST /api/spaces` | Same as `POST /api/agents` but via the **Spaces API** (fallback path). |

**Building the client from the forwarded token.** In Databricks Apps the SP credentials are present as env vars, so the SDK may complain about multiple auth methods. Try, in order, and record which works:
1. `WorkspaceClient(host=os.environ["DATABRICKS_HOST"] (or Config().host), token=user_token, auth_type="pat")`
2. `Config(host=..., token=user_token, auth_type="pat")` then `WorkspaceClient(config=cfg)`
3. Raw HTTP with header `Authorization: Bearer <user_token>` via `httpx` against the REST paths in 2.1.

Never log or return the token. Never store it.

`app.yaml` must start uvicorn on `0.0.0.0` and port `$DATABRICKS_APP_PORT` (default 8000). Read config from env vars defined in `app.yaml`/resources (`SPIKE_WAREHOUSE_ID` via a SQL warehouse resource with `valueFrom`).

**Hand-off to the human** (write these steps in section 9's note; do not run them):
1. Deploy the spike app to DEV (`databricks bundle deploy -t dev`, then start/deploy the app as they normally do).
2. Configure **user authorization scopes** — run the experiments in this order and record each outcome:
   - **Experiment A:** scopes `genie-agents` (+ `sql`). Is the scope accepted by the Apps API/UI at all? If accepted, call `POST /api/agents`, `GET`, `PATCH`, `GET /api/agents`, `POST /grant`.
   - **Experiment B:** scopes `genie` (+ `sql`). Repeat all calls, **both** Agents API routes and `POST /api/spaces`.
   - **Experiment C:** if neither allows grants, add any scope that plausibly covers the Permissions API (the API scopes page names it `access-management`) and retry `POST /grant`. Record whether the Apps UI accepts it.
   - For each experiment the human opens the app in the browser (consent prompt), then calls each route (the app can expose a tiny HTML page with buttons, or the human uses the browser for GETs and `curl` with `databricks auth token` for POST/PATCH — see S8).
3. After a successful OBO create: check in the Genie UI who the **creator/owner** is (must be the human user, not the app SP), and run S11 to confirm the audit `user_identity.email` is the human.

**Decision outputs:** which API (Agents vs Spaces) works under OBO; which scope set the app needs; how to build the SDK client; whether OBO can set permissions. If **no** combination allows OBO create, mark S7 **FAIL** — this blocks the implementation design and must be escalated to the human/leads (see 7).

### S8 — Programmatic call to the app API (future CLI/MCP clients)
1. From the local machine: `TOKEN=$(databricks auth token -p $DATABRICKS_CONFIG_PROFILE | jq -r .access_token)` (do not echo it), then `curl -s -H "Authorization: Bearer $TOKEN" https://<app-url>/api/whoami`.
2. Record: does it work, is `X-Forwarded-Email` the user, is `x-forwarded-access-token` present, can `POST /api/agents` create an agent with that identity?
3. Confirm a PAT is rejected (only if the human has a DEV PAT they are willing to test; otherwise skip and note "documented as unsupported").

### S9 — Lakebase from the app
Human adds a `postgres` resource (Lakebase Autoscaling endpoint in DEV) to the spike app.
1. In the app, mint a credential with `WorkspaceClient().postgres.generate_database_credential(endpoint=...)` (app SP identity). Record the env var names actually injected and whether the endpoint name is available from env or must be configured (`SPIKE_LAKEBASE_ENDPOINT`).
2. Connect with a `psycopg_pool.ConnectionPool` whose connection class injects a fresh token (pattern from the Lakebase authentication docs); refresh when <5 min to expiry. Add route `GET /api/db/ping` returning `select 1` success + server version (`SHOW server_version`).
3. Schema/ownership experiment (human runs the DDL as the **project owner** in the Lakebase SQL editor; you prepare the SQL file `spike/app/lakebase_ownership.sql`):
   - create schema `spike_gf` and tables `t_mutable(id text primary key, v jsonb)` and `t_append(id bigserial primary key, v jsonb)` owned by the owner role;
   - `GRANT USAGE ON SCHEMA spike_gf TO "<app-sp-client-id>"`; `GRANT SELECT, INSERT, UPDATE ON spike_gf.t_mutable`; `GRANT SELECT, INSERT ON spike_gf.t_append`; `GRANT USAGE ON SEQUENCE spike_gf.t_append_id_seq`;
   - create a trigger function that raises an exception on `UPDATE` or `DELETE` of `t_append`, and the trigger.
   Then from the app: insert JSONB into both, update `t_mutable` (expect OK), update/delete `t_append` (expect permission denied), and confirm the app role cannot `DROP TRIGGER`.
4. Alternative (no owner separation): app SP creates its own schema/tables (it has CREATE on the DB). Confirm the trigger still blocks UPDATE/DELETE, and record that the owner could disable it (`ALTER TABLE ... DISABLE TRIGGER`) — i.e. weaker guarantee.
5. Concurrency: from two concurrent requests, allocate `version_no` with `SELECT pg_advisory_xact_lock(hashtext(%s))` + `max(version_no)+1` inside a transaction → no duplicate numbers across 50 parallel inserts.
6. Record JSONB round-trip of a `rich_definition` (insert → select → canonical hash equal).

### S10 — GitHub mirror from the app
Human creates a GitHub App with **Contents: Read & write** on `SPIKE_GITHUB_REPO` only, installs it, and stores app id, installation id and private key in a Databricks secret scope exposed to the spike app as `secret` resources (env via `valueFrom`).
1. From the app: create a JWT (RS256, `iat` = now−60 s, `exp` ≤ now+9 min, `iss` = app id), exchange for an installation token (`POST /app/installations/{id}/access_tokens`).
2. **Network egress:** does the app reach `api.github.com` at all? Record any network-policy block — this is a key finding (serverless egress controls may block it; if so, record the exact error and stop S10).
3. Commit `workspaces/dev/agents/<test-id>/agent.json` using `PUT /repos/{owner}/{repo}/contents/{path}` with `message`, base64 `content`, `author` {name, email of the human test user}, `committer` {GitHub App bot}; then update it (needs the file `sha`); verify two commits exist with the human as **author**.
4. Record rate-limit headers and latency.

### S11 — Audit trail
1. Query (aggregate/metadata only) `system.access.audit` for `service_name = 'aibiGenie'` and the spike agent ids, last 2 days: `event_time, action_name, user_identity.email, request_params.*` field **names**. Use parameters for the id and date.
2. Record: which `action_name`s appear for Agents-API create/update/delete and for UI edits/clone; whether OBO calls from the app show the **human's** email; ingestion latency observed (time between action and appearance).
3. Note whether permission changes appear (and under which service name).

### S12 — Validation and error mapping
Create attempts (OBO identity, local) that should fail, recording exception class, HTTP status, `error_code` and message for each:
1. Table that does not exist.
2. `SPIKE_NO_ACCESS_TABLE` (no SELECT), if provided.
3. Warehouse id that does not exist / user lacks CAN USE (if available).
4. `display_name` of 64 characters.
5. Missing `resources` (no tables).
6. Duplicate ids across sample questions and benchmarks.
Also check: can table existence be pre-checked with `w.tables.get(full_name)` (scope `catalog.tables:read`)? Can SELECT be pre-checked cheaply (e.g. `w.grants.get_effective` or a `SELECT 1 FROM <table> LIMIT 0` via the warehouse with the user token)? Record latency. These become the framework's pre-validation rules and error-code mapping.

---

## 7. Decision matrix (fill in `SPIKE-RESULTS.md` section "Decisions")

| Decision | Options | Decided by |
|---|---|---|
| D1 Management API | Agents API (preferred) / Spaces API (fallback) | S1, S4, S7 |
| D2 App user scopes | e.g. `genie-agents`+`sql` / `genie`+`sql` / other | S7 |
| D3 OBO SDK client construction | option 1 / 2 / 3 from S7 | S7 |
| D4 Who sets permissions after create | OBO user (preferred) / not possible → escalate | S5, S7 |
| D5 Can consumers (CAN RUN) read definitions? | yes / no → registry shows metadata only to them | S5 |
| D6 Restore fidelity | lossless / lossy (list fields) | S2, S6 |
| D7 Drift signal | etag reliable / must compare hashes | S1, S3 |
| D8 Lakebase immutability | owner-separated grants + trigger / trigger only | S9 |
| D9 GitHub mirror feasible from app | yes / blocked by egress → mirror via a scheduled job or deferred | S10 |
| D10 Pre-validation rules | which checks are possible and their error codes | S12 |
| D11 Programmatic app access for CLI/MCP | works / doesn't | S8 |
| D12 Agent folder (`parent_path`) | creator's home (default) / shared governed folder (and whether ACLs inherit) | S1, S5 |
| D13 Genie UI link pattern | recorded pattern | S4 |

**Escalation rule:** if S7 shows OBO creation is impossible with every scope combination, or S2/S6 show restore cannot be made reliable, **stop and tell the human** — these invalidate the agreed design and need a leads decision. Do not invent a workaround (e.g. silently switching to the app service principal).

---

## 8. Cleanup (mandatory, script `cleanup.py`)
- Delete (trash) every agent whose display name starts with `spike-gf-` **and** was created by the test user (check the creator before deleting; never delete anything else).
- Remove permission grants made by S5 (they disappear with the agent).
- Drop schema `spike_gf` in Lakebase (human runs the DROP as owner; you provide the SQL).
- Delete the test branch/files in the throwaway GitHub repo (or ask the human to delete the repo).
- Record what was cleaned up in `SPIKE-RESULTS.md`.

---

## 9. Hand-off notes to the human
Whenever you need the human (deploy app, set scopes, UI clicks, run owner SQL, create the GitHub App), write a numbered checklist under the heading **"Human actions needed"** at the top of `SPIKE-RESULTS.md`, then stop and tell them. Each action states: what, where (DEV only), exact command or click path, and what to report back.

---

## 10. Deliverable: `docs/genie-framework/SPIKE-RESULTS.md`

Use exactly this structure:

```markdown
# Spike results — Genie Agent Governance Framework
Date: <yyyy-mm-dd>   Workspace: DEV (<host>)   CLI: <version>   databricks-sdk: <version>

## Human actions needed
(empty when none outstanding)

## Summary
| Item | Status (PASS/FAIL/PARTIAL/BLOCKED) | One-line finding |
| S0 | | |
... S1–S12

## Decisions
| Decision | Outcome | Evidence (item) |
| D1 ... D13 | | |

## Detailed results
### S0 ... S12
- What was run (script/command)
- Evidence (status codes, error codes, field names, timings — no data rows, no secrets)
- Contradictions with the documentation (section 2 of the spike doc)
- Decision impact

## Error code catalogue (from S1, S6, S12)
| Scenario | Exception / HTTP status | error_code | Message pattern | Proposed framework error code |

## Observed definition schema
(The canonical definition shape actually returned by GET, field names and types only, with notes on server-added fields.)

## Cleanup performed

## Open issues / escalations
```

**The spike is done when:** every item S0–S12 has a status, every decision D1–D13 has an outcome (or is explicitly BLOCKED with the reason), cleanup is recorded, and you have told the human which decisions need their or the leads' attention.
