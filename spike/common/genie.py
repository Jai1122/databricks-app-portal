"""Thin raw-REST helpers for the Genie Agents API (so the spike sees exactly what the API returns)."""
import time

from databricks.sdk import WorkspaceClient
from databricks.sdk.errors import DatabricksError

from common.config import PREFIX

BASE = "/api/2.0/genie/agents"


def display_name(item: str) -> str:
    return f"{PREFIX}{item}-{time.strftime('%H%M%S')}"


def create(w: WorkspaceClient, name: str, warehouse_id: str, definition: dict, **extra) -> dict:
    body = {"display_name": name, "warehouse_id": warehouse_id, "definition": definition, **extra}
    query = {}
    if "genie_agent_id" in body:
        query["genie_agent_id"] = body.pop("genie_agent_id")
    return w.api_client.do("POST", BASE, body=body, query=query or None)


def get(w: WorkspaceClient, agent_id: str) -> dict:
    return w.api_client.do("GET", f"{BASE}/{agent_id}")


def update(w: WorkspaceClient, agent_id: str, fields: dict, mask: str, etag: str | None = None) -> dict:
    query = {"update_mask": mask}
    if etag:
        query["etag"] = etag
    return w.api_client.do("PATCH", f"{BASE}/{agent_id}", body=fields, query=query)


def delete(w: WorkspaceClient, agent_id: str, etag: str | None = None):
    return w.api_client.do("DELETE", f"{BASE}/{agent_id}", query={"etag": etag} if etag else None)


def list_all(w: WorkspaceClient, view: str = "GENIE_AGENT_VIEW_BASIC") -> list[dict]:
    out, token = [], None
    while True:
        q = {"page_size": 100, "view": view}
        if token:
            q["page_token"] = token
        page = w.api_client.do("GET", BASE, query=q)
        out += page.get("genie_agents", [])
        token = page.get("next_page_token")
        if not token:
            return out


def agent_id(agent: dict) -> str:
    return agent["name"].split("/", 1)[1]


def err(e: Exception) -> dict:
    """Error summary safe to record (no tokens, no data)."""
    if isinstance(e, DatabricksError):
        return {"exception": type(e).__name__, "error_code": e.error_code, "message": str(e)[:300]}
    return {"exception": type(e).__name__, "message": str(e)[:300]}
