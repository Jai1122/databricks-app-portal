"""Who is calling? — the most important file in the portal.

Deployed:  Databricks' proxy logs the user in and forwards their OAuth token
           in the `x-forwarded-access-token` request header.
Local dev: there is no proxy, so we fall back to YOUR CLI login (profile `free`).
"""
import os

from databricks.sdk.core import Config
from fastapi import HTTPException, Request

# Deployed: reads DATABRICKS_HOST etc. injected by the platform.
# Local:    reads the profile named in DATABRICKS_CONFIG_PROFILE (we use `free`).
cfg = Config()

LOCAL_DEV = os.getenv("LOCAL_DEV", "false").lower() == "true"


def get_user_token(request: Request) -> str:
    """FastAPI dependency — like a Spring HandlerMethodArgumentResolver.

    Endpoints declare `token: str = Depends(get_user_token)` and receive
    the signed-in user's token.
    """
    # 1. Deployed: the proxy forwards the signed-in user's token
    token = request.headers.get("x-forwarded-access-token")

    # 2. Local dev only: no proxy, so use the developer's CLI login
    if not token and LOCAL_DEV:
        auth_header = cfg.authenticate().get("Authorization", "")
        token = auth_header.removeprefix("Bearer ")

    # 3. No user identity → refuse. Never fall back to the app's service
    #    principal: users would see data they aren't allowed to see.
    if not token:
        raise HTTPException(status_code=401, detail="No user token. Open this app through Databricks.")

    return token
