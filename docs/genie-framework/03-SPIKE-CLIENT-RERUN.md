# SPIKE RE-RUN in the client's DEV workspace — instructions for a coding agent

> **Audience:** a coding agent (Claude Code, or the team's opencode-based assistant) on the client machine/VDI, working with a human.
> **Read in this order before doing anything:** `AGENTS.md` (repo root) → this document → `SPIKE-RESULTS.md` (the Free Edition baseline you are comparing against). `AGENTS.md` rules always win.
> **Kit:** the folder `spike/` (scripts + `spike/app/` standalone app) and this `docs/genie-framework/` folder. `01-SPIKE-genie-framework.md` is the original plan (background only; where it differs from this document, **this document wins**).

---

## 0. Why we are re-running

The spike already ran on 2026-12-19 in a **Databricks Free Edition** workspace (single admin user). It proved the design and produced decisions D1–D13 (`SPIKE-RESULTS.md`). Several results depend on how an **enterprise** workspace is configured, so they must be confirmed in the client's DEV workspace:

| Must confirm in client DEV | Why it can differ | Free Edition result |
|---|---|---|
| App user-authorization scopes: is `genie` allowed? are `genie-agents` / `access-management` still rejected? | Admin scope allow-list; Databricks may add scopes | `genie` OK; `genie-agents` and `access-management` rejected as "not a valid scope" |
| OBO create/read/update/delete via the Spaces API from the app | Scopes, entitlements, policies | All work |
| A **non-admin analyst** can create an agent through the app | Free Edition user was a workspace admin | Not testable |
| A CAN_RUN user can/cannot read an agent's config (D5) | Needed a second user | Not testable |
| Edits by a second user are visible/captured (S3.5) | Needed a second user | Not testable |
| Groups synced from AD/Entra exist in the workspace and can be granted (S5) | Identity sync setup | Local test groups only |
| App → GitHub network egress (S10) | Enterprise network policies / serverless egress controls | Egress worked |
| Lakebase available, app can connect, owner-separated grants (S9) | Lakebase enablement, policies | All worked |
| `system.access.audit` readable; OBO actions logged under the user (S11) | System-table access | Worked; ~20 min lag |
| Apps runtime SDK version (S9) | Runtime image | Preinstalled SDK lacked `w.postgres` → pin `databricks-sdk>=0.178.0` |

Everything else (API round trips, sorting rules, etag behaviour, restore) is platform behaviour and is expected to be identical — re-run it anyway (cheap) to catch regressions.

---

## 1. Hard rules (non-negotiable)

1. **Client DEV workspace only.** Never point anything at production. If unsure which workspace a CLI profile points at, stop and ask the human.
2. **The agent never deploys or reconfigures apps**: no `databricks bundle deploy`, `databricks apps deploy|start|stop|create|create-update|update`, no scope or resource changes. Prepare everything, then ask the human to run it (give exact commands). Uploading source files is also left to the human unless they explicitly ask you to.
3. **No real business data.** Use `samples.*` tables, or synthetic tables created by `spike/setup_synthetic_tables.py`. Never print query rows into chat, logs or result files — record status codes, error codes, field names and timings only.
4. **No secrets** in files or chat. Never read or print `.env` files, tokens, client secrets or private keys. Use the CLI's OAuth login and Databricks secret scopes.
5. **Spike objects are identifiable and cleaned up**: Genie agents named `spike-gf-*`, groups/scopes/schemas named `spike-gf*` / `spike_gf*`. Run cleanup at the end (section 9).
6. **Dependencies:** ask the human before installing anything (section 2 lists what is needed).
7. **Report faithfully.** A clear FAIL or BLOCKED with the exact error code is a valuable result. Never mark PASS without running it.
8. **Respect client policy.** If a step needs a permission you do not have (create groups, create Lakebase projects, add app resources), do not look for workarounds — mark it BLOCKED and tell the human who can unblock it.
9. **Existing app caution.** The human said a Databricks App already exists in the client workspace. Changing its **scopes** replaces the whole scope list and makes users re-consent; adding a **resource** or **env vars** and redeploying changes it for everyone who uses it. Before using it, confirm with the human that it is a DEV/test app that may be modified and redeployed. If not, use the standalone spike app (section 6.1, option B).

---

## 2. Prerequisites

### 2.1 On the client machine (agent checks; human installs if missing)
| Need | Check | Notes |
|---|---|---|
| Databricks CLI **≥ 1.32** | `databricks --version` | needs the `apps`, `postgres` and `api` commands. The spike used v1.32.0 |
| `uv` | `uv --version` | manages Python + deps for `spike/` |
| Python 3.12 | `uv python find 3.12` (uv installs it on first `uv sync` if allowed) | `spike/pyproject.toml` pins `>=3.12,<3.13` |
| `curl`, `jq` (bash) or PowerShell equivalents | | S8 |
| git | | to bring the kit across |
| Network from the VDI to the workspace host and (for `uv sync`) to PyPI | `databricks current-user me` after login; `uv sync` | if PyPI is blocked, ask the human for the internal package mirror settings — do not change global config yourself |
| OS | detect it | Use `spike-config.example.sh` (bash) or `spike-config.example.ps1` (PowerShell) accordingly |

Dependencies to ask approval for (spike only, inside `spike/`): `databricks-sdk>=0.178.0`, `fastapi`, `uvicorn`, `psycopg[binary,pool]`, `httpx`, `PyJWT[crypto]`.

### 2.2 In the client DEV workspace (human provides; agent verifies in Phase A)
| Item | Needed for | How to verify |
|---|---|---|
| Human test user with the **Databricks SQL** entitlement and CAN USE on a pro/serverless warehouse | everything | `databricks current-user me` (entitlements), `databricks warehouses get <id>` |
| Whether that user is a **workspace admin** (record it!) | interpreting S5/S7 | groups in `current-user me` |
| A **second, non-admin** test user (strongly recommended) | S3.5, S5.6, non-admin create | human confirms |
| Tables: `samples.nyctaxi.trips`, `samples.tpch.orders`, `samples.tpch.customer` — or a sandbox schema where synthetic tables may be created | all Genie tests | `databricks tables get samples.tpch.orders` |
| Two groups for grant tests (`spike-gf-users`, `spike-gf-platform`), **or** two existing AD-synced test groups the human nominates | S5 | `databricks groups list` |
| Lakebase: an existing DEV project/branch/endpoint the spike may use, or permission to create one | S9 | `databricks postgres list-projects` |
| The existing app's name, framework (FastAPI? Node?), current scopes and resources; who may redeploy it | S7–S10 | `databricks apps get <name> -o json` |
| Admin setting "Restrict OAuth scopes for apps" | S7 interpretation | `databricks workspace-settings-v2 get-public-workspace-setting allowedAppsUserApiScopes -o json` |
| Secret scope for S10 (optional) | S10 | `databricks secrets list-scopes` |
| `system.access.audit` read access | S11 | Phase A query |
| Throwaway GitHub repo + GitHub App (optional) | S10 commit | human |

---

## 3. Results file

Create `docs/genie-framework/SPIKE-RESULTS-CLIENT.md` at the start and update it after every step:

```markdown
# Spike re-run — client DEV workspace
Date: <yyyy-mm-dd>  Workspace: <DEV host, no tokens>  CLI: <ver>  databricks-sdk: <ver>  Test user admin?: <yes/no>

## Human actions needed
(numbered checklist of what you are waiting for; empty when none)

## Comparison with Free Edition
| Item | Free Edition (baseline) | Client DEV | Same? | Impact on design |
| S0 … S12, S2b, C1–C6 | (copy one line from SPIKE-RESULTS.md) | | | |

## Decisions re-confirmed / changed
| Decision | Free Edition outcome | Client outcome | Action needed |
| D1 … D13 | | | |

## Detailed results  (one subsection per item: commands, evidence, contradictions)
## Error code catalogue differences
## Cleanup performed
## Open issues / escalations
```

**Escalate immediately (stop and tell the human)** if any of these differ from Free Edition: OBO create via the Spaces API fails; the round trip is not lossless; restore is not exact; the etag does not change on UI edits; the app cannot reach Lakebase; or a scope that was rejected in Free Edition is accepted (that is good news but changes D1/D4).

---

## 4. Phase A — setup and environment (agent, with human for login)

1. Human logs in: `databricks auth login --host https://<client-dev-host> --profile <profile>` (OAuth in the browser). Agent: `databricks current-user me -p <profile>`; ask the human to **confirm the host is DEV**.
2. Copy `spike/spike-config.example.sh` → `spike/spike-config.sh` (or `.ps1`), fill in values with the human, load it. These files are git-ignored.
3. `cd spike && uv sync` (after dependency approval).
4. Record (S0): user name, admin yes/no, entitlements; warehouse type/size/state (`databricks warehouses get`); tables exist (`databricks tables get <name>` for each); groups (`databricks groups list`); apps (`databricks apps list`); scope allow-list setting (2.2); Lakebase projects (`databricks postgres list-projects`); secret scopes.
5. If `samples` tables are missing: with the human's OK and a sandbox schema, `SPIKE_SYNTH_SCHEMA=<cat>.<sch> uv run python setup_synthetic_tables.py`, then set `SPIKE_TABLES=<cat>.<sch>.orders,<cat>.<sch>.customer` (first table is used for minimal agents; one table must end with `.orders`, one with `.customer`).
6. Groups for S5: create `spike-gf-users` and `spike-gf-platform` (`databricks groups create --display-name …`) **only if the human agrees and policy allows**; otherwise use two AD-synced test groups the human names (this also tests C4).
7. Audit access: `uv run python s11_audit.py` → record whether it succeeds.

## 5. Phase B — API scripts (agent, as the human's CLI identity)

Run each with `uv run python <script>`, paste the JSON output's key facts into the results file, compare with `SPIKE-RESULTS.md`:

| Step | Script | Baseline to compare (Free Edition) |
|---|---|---|
| S1 | `s1_agents_crud.py` | create/get/list OK; list lag ~11 s; description-only update keeps etag; definition update changes etag; stale etag → `ABORTED`; reuse trashed id → `ALREADY_EXISTS`; caller-chosen id accepted; GET right after delete briefly still succeeded |
| S2 | `s2_roundtrip.py` | rich definition byte-identical; no-op PATCH keeps etag; unsorted tables / upper-case id / ascending benchmarks / descending sample questions rejected with the messages in the error catalogue; 26,000-char instruction accepted |
| S2b | `s2b_spaces_roundtrip.py` | Spaces format: text fields are lists; ≤1 text instruction; join `sql` has 2 elements; benchmarks DESC; create from serialized → identical; Agents view equal; unsorted tables rejected; reversed sample questions/benchmarks accepted but re-sorted; missing version rejected. Stale etag on a Spaces PATCH → `ABORTED`; description-only PATCH keeps the etag. |
| S4/S5 | `s4_s5_interop_permissions.py` | same object in both APIs; conversation works; Spaces-created agent manageable via Agents API; permission levels `CAN_READ, CAN_RUN, CAN_EDIT, CAN_MANAGE`; PATCH adds; PUT replaces; creator's CAN_MANAGE **inherited** from home folder; agent in `/Workspace/Shared/...` inherits `users` CAN_MANAGE (the script creates and removes `/Workspace/Shared/spike-gf-agents` — **ask the human before running** if creating folders in Shared is not allowed; then skip S5.7) |
| S6/S12 | `s6_s12_restore_errors.py` | restore exact incl. name/description; stale etag → `ABORTED`, unchanged; invalid definition + metadata → nothing applied; missing table → `PERMISSION_DENIED` (misleading); **invalid warehouse id accepted**; 64-char name / "/" in name / no resources / duplicate ids / missing column rejected; `w.tables.get` and effective-permissions pre-checks work |
| cleanup | `cleanup.py` | trashes `spike-gf-*` agents created by you |

Note: scripts S1–S6/S12 run with the human's **full-scope CLI token**; they test the platform, not the app scopes (that is Phase D).

## 6. Phase C — Genie UI edits (human, ~5 min) — S3

1. Agent: `uv run python s3_ui_edits.py prepare` → gives an agent name.
2. Human, in the Genie UI on that agent: add an instruction line; add a sample question; add a benchmark with a SQL answer (use one of the spike tables); edit a column description of a table; rename it. Also send the agent's browser URL (record the pattern; baseline `https://<host>/genie/rooms/<id>?o=<workspace id>`).
3. Agent: `uv run python s3_ui_edits.py check` → every edit visible; etag changed (baseline: yes).
4. **C2 (second user, if available):** give the second user CAN_EDIT on the agent (human, Genie Share dialog); second user makes an edit; agent re-runs `check` → the change and a new etag are visible.
5. Agent: `uv run python s3_ui_edits.py restore` → restores the baseline over the UI edits, verifies (baseline: definition and name restored exactly, etag changes), trashes the agent.

---

## 7. Phase D — app tests (S7–S10)

### 7.1 Choose where the spike routes run (ask the human)
- **Option A — mount into the existing app** (only if it is a **Python FastAPI** app and the human confirms it is DEV and may be changed/redeployed): copy `spike/app/spike_routes.py` into the app's source, include its router behind a flag (`SPIKE_ROUTES_ENABLED=true`), add the env vars from `spike/app/app.yaml` and the dependencies from `spike/app/requirements.txt` (keep `databricks-sdk>=0.178.0`). If the app already has its own token/`Config` helpers you may reuse them, but the routes must keep using the **forwarded user token** and must never fall back to the app identity. This is what was done in Free Edition (`databricks-app-portal`, branch `spike/genie-framework`, commit `db2d5e6`).
- **Option B — standalone spike app** (`spike/app/`, FastAPI, root redirects to the test page): use when the existing app is not FastAPI, must not be touched, or the human prefers isolation. Needs the human to create an app (free slot / permission).

### 7.2 Configure (human; agent prepares exact values)
1. Fill in the env values in `app.yaml` (table, platform group, Lakebase endpoint).
2. App settings → **User authorization** → scopes: keep the app's existing scopes, add **`genie`** and **`sql`**. Record which scopes the picker offers (baseline: `genie` offered, `genie-agents` not).
3. App settings → **Resources**: `sql-warehouse` (CAN_USE) and **Database** (Lakebase project/branch/database, "Can connect and create"). For S10 commit: three secret resources (`gh-app-id`, `gh-installation-id`, `gh-private-key`).
4. Upload and deploy (human):
   ```
   databricks workspace import-dir <local app folder> <workspace source path> --overwrite -p <profile>
   databricks apps deploy <app> --source-code-path <workspace source path> -p <profile>
   ```
   Notes from Free Edition: `databricks apps start` also deploys whatever source is currently in the workspace folder; when pasting long commands make sure they stay on one line.

### 7.3 Tests
| Step | Who | How | Baseline |
|---|---|---|---|
| S8 (agent) | agent | `TOKEN=$(databricks auth token -p <profile> \| jq -r .access_token)`; `curl -s -H "Authorization: Bearer $TOKEN" https://<app-url>/api/spike/<route>` for `whoami`, `sdk-identity`, `db/env`, `github/egress` (never echo the token; `unset TOKEN` afterwards) | headers present incl. `x-forwarded-access-token`, `x-forwarded-email` (no preferred-username for CLI tokens); all 3 client modes OK; `PG*` env present; GitHub reachable |
| S7 (human, browser) | human | open `https://<app-url>/api/spike/ui`, consent, click: whoami → sdk-identity → create (Agents API) → create (Spaces API) → (id auto-filled from Spaces create) get (Spaces) → update (Spaces) → grant platform group → list → delete (Spaces); paste the results box | Agents API → 403 "required scopes: genie-agents"; Spaces create/get/update/delete OK; grant → 403 "required scopes: access-management" |
| S7 scope test (human) | human | `databricks apps create-update <app> --json '{"update_mask":"user_api_scopes","app":{"user_api_scopes":[<EXISTING SCOPES…>,"sql","genie","genie-agents"]}}' -p <profile>` and separately with `"access-management"`. **Include the app's existing scopes** — the list is replaced. | both rejected: "The specified scope … is not a valid scope" |
| C1 non-admin create (human #2) | second, non-admin user | open the spike page as that user; create (Spaces API); get; update; delete | not testable in Free Edition — record result (needs Databricks SQL entitlement) |
| C3 / D5 CAN_RUN read (human) | first user grants CAN_RUN to the second user on a spike agent (Genie Share); second user clicks get (Spaces) | not testable in Free Edition — decides whether non-editors can see definitions |
| S9 setup (agent) | agent | after the Database resource exists: get the app SP client id (`databricks apps get <app> -o json` → `service_principal_client_id`), then `uv run python s9_lakebase_owner_setup.py --app-role <id>` (you must be the Lakebase project owner or have rights to create schemas/grant) | owner-separated schema created |
| S9 test (agent) | agent | `curl -s -X POST -H "Authorization: Bearer $TOKEN" https://<app-url>/api/spike/db/test` | ping OK; JSONB equal; app-owned trigger blocks update but app can disable it; owner-separated: insert OK, update/delete "permission denied", disable/drop "must be owner"; 50 parallel allocations unique+contiguous |
| S10 egress | agent | `GET /api/spike/github/egress` | reachable |
| S10 commit (optional) | human creates GitHub App (Contents: read & write, one throwaway repo), stores id/installation id/key in a secret scope, adds secret resources + `SPIKE_GH_REPO`; redeploy; agent calls `POST /api/spike/github/commit` | not done in Free Edition — two commits with the user as author |

### 7.4 Audit (S11)
~30 minutes after Phase D: `uv run python s11_audit.py --since <UTC time Phase D started>` → the app's OBO actions (`genieCreateSpace`, `genieGetSpace`, …) should show `by_current_user = true` for the human who clicked. Baseline: yes, ~20 min lag.

---

## 8. Phase E — client-only checks (agent + human)

| Id | Check | How |
|---|---|---|
| C4 | AD/Entra groups are synced and usable | human names an AD-synced test group; agent grants CAN_RUN to it on a spike agent with the CLI identity (`PATCH /api/2.0/permissions/genie/<id>`), then reads the ACL |
| C5 | Admin scope allow-list | record `allowedAppsUserApiScopes`; if it is not `*`, note whether `genie` is allowed |
| C6 | Agents of a non-admin creator | after C1: read the agent's ACL (CLI identity) — confirm creator CAN_MANAGE inherited from their home folder and admins inherited |
| P1 (optional, only if the human asks) | folder-per-agent access model | not designed yet — do not attempt without a written plan agreed with the human |

---

## 9. Cleanup (mandatory)
- `uv run python cleanup.py` (trashes `spike-gf-*` agents you created; check that agents created by the second user are trashed by them or by an admin).
- Remove `/Workspace/Shared/spike-gf-agents` if S5.7 ran and it still exists.
- `uv run python s9_lakebase_owner_setup.py --app-role <id> --drop`; the app-owned schema `spike_gf_app` (created by the app during `db/test`) can be dropped by the app role or an admin — list it for the human.
- If synthetic tables were created: `uv run python setup_synthetic_tables.py --drop`.
- Human: remove spike routes from the existing app (revert the change and redeploy) **or** delete the standalone spike app; remove spike scopes/resources if they were added only for the spike; delete test groups/secret scope if created; delete the GitHub App/repo if used.
- Record everything in "Cleanup performed".

## 10. Done when
Every row of the comparison table has a client result (or BLOCKED with reason), D1–D13 are re-confirmed or flagged as changed, cleanup is recorded, and you have told the human which differences need a decision.
