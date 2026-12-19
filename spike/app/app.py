"""Standalone spike app: only the Genie framework spike routes (S7–S10). Use when the routes cannot be mounted in an existing app."""
from fastapi import FastAPI
from fastapi.responses import RedirectResponse

from spike_routes import router

app = FastAPI(title="Genie framework spike")
app.include_router(router)


@app.get("/")
def root():
    return RedirectResponse("/api/spike/ui")
