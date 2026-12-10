# Observability Portal (Python prototype)

Databricks App prototype with two parts:

- **Data** — catalog, schema contract, lineage & impact, data quality (Unity Catalog metadata, read as the signed-in user)
- **Agents** — browse, create, edit and delete Genie Agents, with version history and restore

Backend: FastAPI (`backend/`). Frontend: React + Vite (`frontend/`, built into `backend/static/`).

## Identity rules

- Every data read runs as the **signed-in user** (token from the Databricks Apps proxy header `x-forwarded-access-token`).
- Listing **all** Genie Agents runs as the **app** (users can't discover agents they have no access to); everything else on an agent runs as the user.
- The agent version table is read and written by the app; history is shown only to users with Can Edit on that agent.

## One-time setup

Run `setup_agent_versions.sql` as an admin (creates `workspace.portal_admin.agent_versions`).

## Run locally

```bash
# Backend (uses your Databricks CLI login instead of the proxy header)
cd backend
python3.11 -m venv .venv && .venv/bin/pip install -r requirements.txt
LOCAL_DEV=true DATABRICKS_CONFIG_PROFILE=<profile> DATABRICKS_WAREHOUSE_ID=<warehouse-id> \
  .venv/bin/uvicorn app:app --reload --port 8000

# Frontend (proxies /api to :8000)
cd frontend
npm install && npm run dev        # http://localhost:5173
```

## Deploy as a Databricks App

1. `cd frontend && npm run build` (writes `backend/static/`)
2. Upload `backend/` to the workspace and deploy it as an app with:
   - resource `sql-warehouse` (SQL warehouse, Can use)
   - user authorization scopes: `sql`, `dashboards.genie`
3. Give the app's service principal **Can View** on all Genie Agents, and the grants listed at the bottom of `setup_agent_versions.sql`.
