# Genie framework spike kit

Scripts that prove (or disprove) the Genie governance framework's assumptions in a Databricks workspace.
**Instructions for running the spike: `../docs/genie-framework/03-SPIKE-CLIENT-RERUN.md`.**

| File | Item |
|---|---|
| `common/` | config (env vars), ids, canonical form, Genie REST helpers, test definitions |
| `s1_agents_crud.py` | S1 Agents API CRUD, etag, list lag, trash |
| `s2_roundtrip.py` | S2 Agents API round trip + validation rules |
| `s2b_spaces_roundtrip.py` | S2b Spaces API round trip + rules (the API the app must use) |
| `s3_ui_edits.py` | S3 Genie UI edits visible via API (`prepare` / `check`) |
| `s4_s5_interop_permissions.py` | S4 Agents↔Spaces interop, S5 permissions + folder inheritance |
| `s6_s12_restore_errors.py` | S6 restore, S12 error catalogue + pre-checks |
| `s9_lakebase_owner_setup.py` | S9 owner-separated schema/grants (run as Lakebase owner) |
| `s11_audit.py` | S11 aggregated audit check |
| `setup_synthetic_tables.py` | synthetic `orders`/`customer` tables if `samples` is unavailable |
| `cleanup.py` | trash all `spike-gf-*` agents created by you |
| `app/` | standalone spike app (S7–S10 routes + browser test page `/api/spike/ui`) |

Run any script with: `uv run python <script>` after loading `spike-config.sh` / `spike-config.ps1`.
