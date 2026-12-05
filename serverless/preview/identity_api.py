"""Read-only owner identity probe; no publishing or release operations."""
import os
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from identity import verify_identity

class Probe(BaseModel):
    init_data: str = Field(min_length=1, max_length=16384)

def make_app(bot_token: str, owner_ids: frozenset[int]) -> FastAPI:
    if not bot_token or not owner_ids:
        raise ValueError("Authentication configuration required")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/health")
    def health():
        return {"ok": True, "mode": "identity-preview"}

    @app.post("/identity")
    def identity(probe: Probe):
        try:
            user_id = verify_identity(probe.init_data, bot_token)
        except ValueError:
            raise HTTPException(status_code=401, detail="Invalid or expired identity") from None
        if user_id not in owner_ids:
            raise HTTPException(status_code=403, detail="Owner access required")
        return {"authenticated": True, "role": "owner", "mode": "read-only-preview"}

    return app

def from_environment():
    owners = frozenset(int(v.strip()) for v in os.environ.get("ADMIN_TELEGRAM_IDS", "").split(",") if v.strip())
    return make_app(os.environ.get("BOT_TOKEN", ""), owners)
