# Spike results — Genie Agent Governance Framework
Date: 2026-12-19   Workspace: Databricks **Free Edition** (acts as DEV; `dbc-74aeb0b0-8a35`)   CLI: v1.32.0   databricks-sdk: 0.178.0   Python: 3.12.13

> Free Edition results prove behaviour in principle. Items marked **re-run in client dev** depend on enterprise workspace configuration (network policy, admin scope restrictions, synced AD groups).

## Human actions needed
1. **S10 — decide** whether to create a GitHub App now for the commit test, or defer it to the client dev workspace.

## Summary
| Item | Status | One-line finding |
|---|---|---|
| S0 | PASS | Single admin user; 1 PRO serverless 2X-Small warehouse; `samples` tables available; 2 of 3 app slots used |
| S1 | PASS (with deviations) | CRUD works as documented; list lags ~11 s; GET right after delete briefly still returns the agent |
| S2 | PASS | Agents API round trip is lossless; all sorting rules confirmed; 26,000-char instruction accepted |
| S2b | PASS | **Spaces API (`serialized_space` v2) round trip is lossless**, converts losslessly to/from the Agents-API view; etag semantics identical (ABORTED on stale etag) |
| S3 | PASS (column-description edit not performed) | UI edits to instructions, sample questions, benchmarks and the name are fully visible via the API; etag changes on definition edits |
| S4 | PASS | Agents API and Spaces API address the **same objects** (`genie_agent_id == space_id`); conversations work on Agents-API agents |
| S5 | PASS (single user) | Permissions API object type `genie`; levels `CAN_READ, CAN_RUN, CAN_EDIT, CAN_MANAGE`; PATCH adds, PUT replaces; **creator's CAN_MANAGE is inherited from the home folder**; `/Workspace/Shared` gives all users CAN_MANAGE. CAN_RUN-user test not possible (no second user) |
| S6 | PASS | Restore is exact (definition + name + description), including over edits made in the Genie UI; PATCH is atomic; stale etag → ABORTED |
| S7 | PASS for MVP scope (decision recorded) | App scopes `sql`+`genie`. **Spaces API create/get/update/delete as the user all work.** Agents API as the user is refused (needs `genie-agents`); permission grants as the user are refused (needs `access-management`); **both scopes are rejected by Databricks as app scopes** ("not a valid scope"). Escalated → human decision: MVP makes no permission changes |
| S8 | PASS | App API callable from outside the browser with a CLI U2M OAuth token (`databricks auth token`); app receives the forwarded identity and token |
| S9 | PASS | App SP connects to Lakebase (PG 17.12); JSONB round trip exact; 50 parallel advisory-lock version allocations unique and contiguous (0.7 s); owner-separated grants make the version table truly append-only |
| S10 | IN PROGRESS | **Egress from the app to api.github.com and github.com works** in Free Edition; commit test needs a GitHub App |
| S11 | PASS | Every Genie API call and each fine-grained UI edit is logged with the user's email — **including the app's OBO actions** (`genieCreateSpace` at 09:09 under the user's email); permission changes logged as `workspace`/`changeWorkspaceAcl`; observed lag ~20 min |
| S12 | PASS | Error catalogue below; missing table → PERMISSION_DENIED (misleading); invalid warehouse id accepted at create |

## Decisions
| Decision | Outcome | Evidence |
|---|---|---|
| D1 Management API | **Inside the app (OBO): Genie Spaces API (`serialized_space` v2)**, because `genie-agents` is not a valid app scope. Both APIs manage the same objects and both round-trip losslessly, so nothing is lost. The Agents API is usable only by clients with full OAuth tokens (CLI/CI) | S1, S2, S2b, S4, S7 |
| D2 App user scopes | **`sql`, `genie`** (`genie-agents` and `access-management` are rejected as app scopes). The bundle schema (CLI 1.32) supports `user_api_scopes` (Public Preview) and `postgres` app resources, so both can be declared in `databricks.yml` | S7 |
| D3 OBO SDK client construction | Inside the app all three work: `WorkspaceClient(host=cfg.host, token=t, auth_type="pat")`, `WorkspaceClient(config=Config(host=…, token=t, auth_type="pat"))`, raw HTTP Bearer. Use option 1 | S7, S8 |
| D4 Who sets permissions | Works as the user with a full-scope token (local). **Inside the app with `sql`+`genie`, the Permissions API is refused: needs scope `access-management`** (not in the documented app scope list). `access-management` is **not a valid app scope** → the portal **cannot grant permissions on behalf of the user**. **Decision (human, 2026-12-19): MVP does not grant any permissions.** Access = creator (CAN_MANAGE, inherited from home folder) + workspace admins (CAN_MANAGE). Group-based access is platform-team follow-up work (see below) | S5, S7 |
| D5 CAN_RUN users read definitions? | Not testable (single user) — **re-run in client dev** | S5 |
| D6 Restore fidelity | **Lossless**; restore definition + display_name + description in one atomic PATCH | S2, S6 |
| D7 Drift signal | **etag is reliable for definition changes** (API and Genie UI edits change it; metadata-only and no-op updates do not). Compare display_name/description/warehouse separately | S1, S2, S3 |
| D8 Lakebase immutability | **Owner-separated**: tables owned by a separate owner role; app role gets SELECT/INSERT on the version table (+ trigger). With app-owned tables the app can disable the trigger itself → weaker | S9 |
| D9 GitHub mirror from app | Network egress from the app to GitHub **works**; authenticated commit test pending (needs a GitHub App) | S10 |
| D10 Pre-validation | `w.tables.get()` for existence (0.3 s, `TABLE_DOES_NOT_EXIST`); effective-permissions API for SELECT (0.6 s); validate warehouse with `w.warehouses.get()` (Genie does not) | S12 |
| D11 Programmatic app access | **Works** with a U2M OAuth token from the CLI (`Authorization: Bearer`) → CLI/MCP clients are feasible | S8 |
| D12 Agent folder | **Keep the default (creator's home folder)**; never `/Workspace/Shared` (all users inherit CAN_MANAGE). Platform-group / AD-group access is follow-up work (P1, P2) | S1, S5 |
| D13 Genie UI link pattern | `https://<host>/genie/rooms/<agent id>?o=<workspace id>` | S4 |

## Detailed results

### S0 — Environment
- `current-user me`: `jayapal1122@gmail.com`, groups `admins`, `users` (workspace admin).
- Warehouse `9766c74ae7c4b5b5` "Serverless Starter Warehouse": PRO, serverless, 2X-Small.
- `samples.nyctaxi.trips`, `samples.tpch.orders`, `samples.tpch.customer` exist.
- Apps: `obs-pipeline-appkit`, `obs-portal-py` (stopped). Free Edition limit is 3 → 1 slot free.
- Admin setting `allowedAppsUserApiScopes` = `["*"]` (all scopes allowed for apps).
- Created for the spike: groups `spike-gf-users`, `spike-gf-platform`; secret scope `spike-gf`; Lakebase project `genie-gf-spike` (PG 17, endpoint `projects/genie-gf-spike/branches/production/endpoints/primary`, 0.5 GB branch limit, 7-day history).
- `system.access.audit` query succeeded (0 `aibiGenie` events in the last 7 days at the time).

### S1 — Agents API CRUD (script `spike/s1_agents_crud.py`)
- Create returns `name` = `agents/<32-hex id>`, `etag`, `effective_parent_path` = creator's home folder. Latency ~1–2 s.
- GET returns `create_time, definition, display_name, effective_parent_path, etag, name, update_time, warehouse_id` (+ `description` when set).
- List: BASIC view fields `create_time, display_name, name, update_time, warehouse_id`; FULL view adds `definition, effective_parent_path, etag`. A new agent appeared in BASIC list after ~11 s.
- Description-only update: etag **unchanged**, update_time changed. Definition update: etag **changed**.
- Stale etag → `Aborted` / `ABORTED` "The Genie Agent configuration has changed. Get the agent again before retrying." — applies to metadata-only updates too.
- SDK `w.genie_agents.get_genie_agent(name="agents/<id>")` matches REST.
- Delete → trash. **Deviation:** an immediate GET still returned the agent; seconds later GET → `NotFound` "The Genie Agent is in the trash. Restore it to access it." Eventually consistent.
- Reusing a trashed id → `AlreadyExists` / `ALREADY_EXISTS`.
- Caller-chosen `genie_agent_id` (time-ordered 32-hex) accepted.

### S2 — Round trip (script `spike/s2_roundtrip.py`)
- Rich definition (sample questions, tables + column configs, text instruction, example SQL incl. parameters and usage guidance, join spec with relationship type, filters/expressions/measures, benchmarks incl. evaluation note): returned **byte-identical** to the canonical submission.
- No-op PATCH: definition identical, **etag unchanged**.
- Validation messages (all `InvalidParameterValue` / `INVALID_PARAMETER_VALUE`):
  - unsorted tables → "resources.tables must be sorted by identifier."
  - upper-case id → "config.sample_questions[0].id must be 32 lowercase hexadecimal characters…"
  - benchmarks ascending → "benchmarks.questions must be sorted by id in descending order."
  - sample questions descending → "config.sample_questions must be sorted by id."
- Text instruction of 20,000 and 26,000 characters accepted (no 25,000 limit observed on the Agents API).
- **Conclusion: GET → store → PATCH is lossless.**

### S2b — Spaces API round trip (script `spike/s2b_spaces_roundtrip.py`)
- `serialized_space` v2 shape (as returned for the rich definition): top level `version`(=2), `config`, `data_sources`, `instructions`, `benchmarks`. `instructions` keys `text_instructions` (**list, max 1 item**), `example_question_sqls`, `join_specs`, `sql_snippets`; `data_sources.tables`. All text fields (`question`, `sql`, `content`, `description`) are **lists of strings**. Join spec keys `id, left, right, sql`; `sql` has **2 elements** (condition + relationship marker). Benchmarks returned in **descending id** order.
- Create a new space from that serialized_space → stored **identical**. No-op PATCH → identical, **etag unchanged**. The Agents-API view of the copy equals the Agents-API view of the source (lossless conversion both ways).
- Rules: unsorted `data_sources.tables` → rejected ("Invalid export proto: data_sources.tables must be sorted by identifier"); missing `version` → rejected ("supports versions 1 and 2"); two text instructions → rejected ("must contain at most one item"); **reversed sample questions or benchmarks are accepted but re-sorted by the server** (stored ≠ submitted) → always canonicalize before sending so stored == sent.
- Etag: definition change → etag changes; description-only PATCH → etag unchanged; stale etag on PATCH → `Aborted`/`ABORTED` "Space configuration has been modified since this export was taken…"; agent unchanged.

### S3 — UI edits (script `spike/s3_ui_edits.py`)
- Agent created via API with the rich definition; baseline etag + hash stored.
- Human edits in the Genie UI: (a) added an instruction line, (b) added a sample question, (c) added a benchmark with SQL answer, (e) renamed the agent. (d) column description edit was **not performed** — column configs are covered by the API round trip in S2.
- After the edits: etag changed; definition hash changed; changed paths = `instructions.text_instruction.content`, `config.sample_questions` (3→4), `benchmarks.questions` (3→4); `display_name` changed. Every edit was visible with the exact text entered.
- IDs generated by the UI are 32 lowercase hex and keep the sorting rules (sample questions ascending; benchmarks descending).
- Clone test (S3.4) and second-user edit (S3.5) not performed (single user) — re-run in client dev.

### S4 — Interop (script `spike/s4_s5_interop_permissions.py`)
- `GET /api/2.0/genie/spaces/<agent id>?include_serialized_space=true` returns the same object (same id, title = display_name, serialized v2 with keys `config, data_sources, instructions, version`).
- `w.genie.start_conversation_and_wait(space_id=<agent id>)` completed with attachments.
- A space created via the Spaces API can be read and updated via the Agents API; the Spaces API sees the update.
- **Conclusion:** one object, two APIs.

### S5 — Permissions
- `GET /api/2.0/permissions/genie/<agent id>` works; `object_type` = `genie`.
- `permissionLevels`: `CAN_READ, CAN_RUN, CAN_EDIT, CAN_MANAGE` (note: **CAN_READ**, not CAN_VIEW, in the API).
- Agent in home folder: creator's CAN_MANAGE and `admins` CAN_MANAGE are **inherited** (from the home folder / workspace), not direct grants.
- PATCH as creator added `spike-gf-users` CAN_RUN and `spike-gf-platform` CAN_MANAGE (direct); creator unchanged.
- PUT replaced direct grants: test group removed; platform group kept (direct); inherited entries unaffected.
- Agent created with `parent_path=/Workspace/Shared/spike-gf-agents`: inherited `users` CAN_MANAGE and `admins` CAN_MANAGE; **the creator received no direct grant**. → Never place agents in a broadly shared folder.
- Not tested: CAN_RUN user reading definitions (needs a second user) — re-run in client dev.

### S6 — Restore (script `spike/s6_s12_restore_errors.py`)
- V1 → V2 (instructions, sample question, benchmark, name, description) → restore V1 in one PATCH (`update_mask=definition,display_name,description`): definition hash, name and description all equal V1.
- Restore with stale etag → `ABORTED`; agent unchanged.
- PATCH with invalid definition + new description → rejected; **description not applied** (atomic).
- Restore referencing a missing table → `PermissionDenied` / `PERMISSION_DENIED` "…Table '…' does not exist…".
- Restoring the API-created baseline over the UI-edited agent (`update_mask=definition,display_name`): definition hash and name equal the baseline; etag changed.

### S7 — OBO from the Databricks App (browser session, scopes `sql` + `genie`)
- `whoami`: headers `x-forwarded-access-token, x-forwarded-email, x-forwarded-for, x-forwarded-host, x-forwarded-preferred-username, x-forwarded-proto, x-forwarded-user, x-request-id`; email and preferred username = the user (preferred username is present for browser sessions, absent for CLI-token calls).
- `sdk-identity`: modes 1, 2 and raw HTTP all resolve to the user.
- **Agents API create / list as the user → `PermissionDenied` (403): "Provided OAuth token does not have required scopes: genie-agents".**
- **Spaces API create as the user → OK** (agent `01f1fb8b…898a`).
- The app scope picker in the UI lists `genie` but not `genie-agents`.
- Spaces API as the user on that agent: GET (with `include_serialized_space`) OK; PATCH (serialized_space + description + etag) OK — etag changed, instruction saved; DELETE (trash) OK.
- **Permissions API as the user (`PATCH /api/2.0/permissions/genie/<id>`) → 403 "Provided OAuth token does not have required scopes: access-management".**
- Setting scopes via API: `databricks apps create-update obs-portal-py --json '{"update_mask":"user_api_scopes","app":{"user_api_scopes":[…,"genie-agents",…]}}'` → "The specified scope genie-agents is not a valid scope." Same for `access-management`.
- Audit check (09:27 UTC): the app's OBO `genieCreateSpace` (09:09) and `genieGetSpace` calls appear with `user_identity.email` = the user.

### S8 — Programmatic call to the app (curl with `databricks auth token`)
- `GET /api/spike/whoami`: forwarded headers present: `x-forwarded-access-token, x-forwarded-email, x-forwarded-for, x-forwarded-host, x-forwarded-proto, x-forwarded-user, x-request-id`. `X-Forwarded-Email` = the user. **`X-Forwarded-Preferred-Username` was NOT present** — do not rely on it.
- `GET /api/spike/sdk-identity`: modes 1, 2 and raw HTTP all resolve to the user.
- PAT test skipped (documented as unsupported).

### S9 — Lakebase from the app (`POST /api/spike/db/test`)
- App resource `postgres` (key `database`) injects `PGAPPNAME, PGDATABASE, PGHOST, PGPORT, PGSSLMODE, PGUSER`; the endpoint name is not injected → configure it (`SPIKE_LAKEBASE_ENDPOINT` / `GF_LAKEBASE_ENDPOINT`).
- **The Apps runtime's preinstalled databricks-sdk lacked `w.postgres`** → `AttributeError`. Fixed by pinning `databricks-sdk>=0.178.0` in requirements.txt. The implementation must pin the SDK version.
- Credential: `WorkspaceClient().postgres.generate_database_credential(endpoint=…)` as the app SP; `current_user` = `PGUSER` (SP client id).
- JSONB round trip (incl. unicode, nested nulls): equal.
- App-owned table + trigger: UPDATE blocked by trigger, but the app (owner) **can** `DISABLE TRIGGER`.
- Owner-separated (schema/tables created by the project owner, grants: USAGE on schema; SELECT/INSERT/UPDATE on mutable table; SELECT/INSERT on append table + sequence USAGE): app insert OK; update/delete on append table → `permission denied`; disable trigger / drop table → `must be owner`.
- Concurrency: 50 parallel transactions (`pg_advisory_xact_lock(hashtext(agent))` + max+1) → 50 unique, contiguous numbers in 0.7 s.
- Owner SQL was run by the project owner's own OAuth identity (local psycopg + `generate_database_credential`), not by the app.

### S11 — Audit (`system.access.audit`, service `aibiGenie`, last day, aggregated)
- Actions seen with `user_identity.email` = the user: `createGenieAgent`, `getGenieAgent`, `updateGenieAgent`, `deleteGenieAgent`, `listGenieAgents` (Agents API); `genieCreateSpace`, `genieGetSpace`, `genieListSpaces`, `genieStartConversationMessage`, `genieGetConversationMessage` (Spaces/Conversation API); Genie UI: `getSpace`, `updateSpace` (rename), `updateInstruction`, `updateSampleQuestions`, `createCuratedQuestion` (benchmark), `listInstructions`, `listCuratedQuestions`, `listEvaluationRuns`.
- Permission changes appear under service `workspace`, action `changeWorkspaceAcl`.
- Ingestion lag observed: ~20 minutes.

### S12 — Validation and error mapping
See catalogue. Pre-checks: `w.tables.get(full_name)` (exists → 0.3 s; missing → `TABLE_DOES_NOT_EXIST`); `GET /api/2.1/unity-catalog/effective-permissions/table/<name>?principal=<user>` returns effective privileges (0.6 s).

## Error code catalogue
| Scenario | Exception / error_code | Message pattern | Proposed framework code |
|---|---|---|---|
| Stale etag (any update) | `Aborted` / `ABORTED` | "configuration has changed. Get the agent again" | `GENIE_CONFLICT` (409) |
| Unsorted list / bad id / duplicate id / no resources / missing column | `InvalidParameterValue` / `INVALID_PARAMETER_VALUE` | "Invalid genie_agent.definition: …" | `GENIE_INVALID_DEFINITION` (422) — framework should never send these (canonicalize first) |
| display_name > 63 chars | `INVALID_PARAMETER_VALUE` | "display_name must be at most 63 characters" | `SPEC_INVALID` (pre-validated) |
| display_name contains `/` | `INVALID_PARAMETER_VALUE` | "Workspace items cannot contain the '/' character" | `SPEC_INVALID` (pre-validated) |
| Missing table | `PermissionDenied` / `PERMISSION_DENIED` | "Failed to fetch tables… Table '…' does not exist" | `TABLE_NOT_FOUND` via UC pre-check; never rely on this message |
| Invalid warehouse id | **accepted** | — | `WAREHOUSE_NOT_FOUND` via `w.warehouses.get()` pre-check |
| Trashed agent GET | `NotFound` / `NOT_FOUND` | "is in the trash. Restore it to access it." | `AGENT_TRASHED` (410) |
| Reuse trashed id | `AlreadyExists` / `ALREADY_EXISTS` | "is in the trash…" | n/a |

**Security note:** SDK error strings include `Config: host=…, account_id=…, workspace_…`. The framework must map errors to its own codes and **never return raw SDK messages** to clients or logs visible to users.

## Observed definition schema
Exactly the SDK dataclasses in `databricks.sdk.service.genieagents` (0.178.0): top level `config{sample_questions[{id,question}]}`, `resources{tables[{identifier,description,column_configs[{column,description,display_name,enable_entity_matching,enable_format_assistance,exclude,synonyms[]}]}], sql_functions[{id,identifier}], volumes[{path,description}], mcp_connections[{mcp_connection}]}`, `instructions{text_instruction{id,content}, example_question_sqls[{id,question,sql,usage_guidance,parameters[{name,type_hint,description,default_value{values[],value_range{min,max}}}]}], join_specs[{id,left{identifier,alias},right{identifier,alias},sql,comment,instruction,relationship_type}], sql_snippets{filters[{id,sql,display_name,instruction,synonyms[]}], expressions[{id,sql,alias,display_name,instruction,synonyms[]}], measures[{id,sql,alias,display_name,instruction,synonyms[]}]}}`, `benchmarks{questions[{id,question,answer[{format,content}],evaluation_note}]}`. No server-added fields observed.

## Why the portal uses the Spaces API (not a Free Edition limitation)
The restriction comes from **Databricks Apps user authorization**, not from Free Edition: an app acting as the user only receives the scopes Databricks allows for apps (documented generally: `sql`, `genie`, `files`, `postgres`, …). The Agents API requires scope `genie-agents`, which the Apps API rejects as "not a valid scope". The Spaces API needs only `genie`. Outside an app (CLI/CI with a full OAuth token) the Agents API works (S1, S2). Both APIs manage the same objects (S4) and both round-trip losslessly (S2, S2b), so nothing is lost. Re-confirm in client dev (P6) and revisit when Databricks adds the scope (P7).

## Remaining platform-team work (not in the MVP)
Context: an app acting on behalf of the user has scopes `sql` + `genie`. Databricks rejects `genie-agents` and `access-management` as app scopes, so the portal cannot change agent permissions as the user. MVP decision: **no automated grants** — the creator (inherited CAN_MANAGE from their home folder) and workspace admins manage each agent; analysts share agents manually in the Genie UI if needed.

| # | Work item | Why | Candidate approach | Owner |
|---|---|---|---|---|
| P1 | Group-based access to agents (AD groups → CAN_RUN / CAN_EDIT) | Governed access via the access-request portal | (a) **Folder per agent owned by the app identity**: app SP creates the folder and grants groups on it; the analyst creates the agent inside it (OBO); the agent inherits the folder ACL — needs its own spike (parent_path via Spaces API, inheritance, non-admin analyst). (b) Wait for Databricks to allow `access-management` as an app scope | Platform team |
| P2 | Platform group as co-manager of every agent | No agent should depend on one person | Same mechanism as P1 (folder ACL) | Platform team |
| P3 | Agents of leavers | Agents sit in the creator's home folder | Admin runbook: transfer/move agents of deactivated users; later automate via P1 folders | Platform team |
| P4 | Agents created outside the portal | Direct Genie UI creation stays possible (Databricks SQL entitlement) | Scheduled audit-log scan (`createSpace`/`createGenieAgent`/`cloneSpace` not in the registry) → report or register | Platform team |
| P5 | Attribution of outside edits | Drift versions record "unknown" author | Look up `system.access.audit` (`updateInstruction`, `updateSampleQuestions`, `createCuratedQuestion`, `updateSpace`…, ~20 min lag) and fill `changed_by` | Platform team |
| P6 | Confirm in client dev | Free Edition is single-user, admin | Re-run S3.5/S5.6 (second user, CAN_RUN visibility), S10, and P1 spike with a non-admin analyst | Platform team |
| P7 | Agents API in the app | Structured definitions are nicer | Re-check when Databricks adds `genie-agents` to app scopes; until then Spaces API in-app, Agents API only for CLI/CI with full tokens | Platform team |

## Cleanup performed
- All `spike-gf-*` agents from S1, S2, S4, S5, S6, S12 trashed; folder `/Workspace/Shared/spike-gf-agents` removed.
- S3 agent trashed after the restore test.
- Still present (needed): groups `spike-gf-users`, `spike-gf-platform`; secret scope `spike-gf`; Lakebase project `genie-gf-spike`.

## Open issues / escalations
1. ~~ESCALATION (D4)~~ **Resolved for the MVP** by the human: no automated grants; creator + workspace admins manage agents. Follow-up work listed in "Remaining platform-team work".
2. **D1 consequence (applied):** in-app create/update/restore use the Spaces API (`serialized_space` v2). Implementation doc updated.
3. S10 (GitHub commit) pending a GitHub App; app egress to GitHub confirmed.
