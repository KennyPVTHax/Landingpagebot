"""Account-only interface for local integration tests.

No production startup entry point, credentials, release endpoints, or provider
integrations. Dispatch is injected by the isolated test harness.
"""
from typing import Literal
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from identity import verify_identity

class IdentityInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    init_data: str = Field(min_length=1, max_length=16384)

class IssueInput(IdentityInput):
    days: int = Field(ge=1, le=3650)
    uses: int = Field(default=1, ge=1, le=1000)

class RedeemInput(IdentityInput):
    key: str = Field(min_length=10, max_length=150)

class AccountUpdate(IdentityInput):
    target_id: int = Field(gt=0)
    action: Literal["suspend", "reactivate"]

def make_access_preview(token, owners, dispatch):
    """Exercise account-only operations in an isolated, synthetic environment."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    def actor(data, *, owner=False):
        try:
            uid = verify_identity(data.init_data, token)
        except ValueError:
            raise HTTPException(401, "Invalid identity") from None
        if owner and uid not in owners:
            raise HTTPException(403, "Owner access required")
        return uid

    def result(route, uid, **values):
        response = dispatch(route, telegram_id=uid, **values)
        if response.status_code != 200:
            raise HTTPException(response.status_code, "Account operation rejected")
        return response.json()

    @app.post("/status")
    def status(data: IdentityInput):
        return result("status", actor(data))

    @app.post("/users")
    def users(data: IdentityInput):
        return result("users", actor(data, owner=True))

    @app.post("/keys/issue")
    def issue(data: IssueInput):
        return result("issue", actor(data, owner=True), days=data.days, uses=data.uses, slots=2)

    @app.post("/keys/redeem")
    def redeem(data: RedeemInput):
        return result("redeem", actor(data), key=data.key)

    @app.post("/accounts/update")
    def update_account(data: AccountUpdate):
        return result("suspend", actor(data, owner=True), target_id=data.target_id,
                      value=data.action == "suspend")

    return app
