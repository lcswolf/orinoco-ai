"""Customer-owned review endpoints for proposed game-server updates.

Approving a request records consent to the exact proposal only. It does not
create a backup, contact the Game Panel, consume approval, or execute an update.
"""
from __future__ import annotations

import hmac
import re
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from orinoco.approvals.store import (
    ApprovalError,
    ApprovalStatus,
    decide_approval_request,
    get_approval_request,
    list_pending_game_server_update_approvals,
)
from orinoco.auth.sessions import get_session_user
from orinoco.db import get_database_path

router = APIRouter(prefix="/api/game-server-updates", tags=["game-server-updates"])
_APPROVAL_ID_RE = re.compile(r"^[a-f0-9]{32}$")


class UpdateApprovalDecisionRequest(BaseModel):
    """Explicit customer decision for one exact update proposal."""

    approve: bool = Field(strict=True)


def _require_csrf(request: Request) -> None:
    """Require the signed-in session's CSRF token before a customer decision."""
    expected = request.session.get("csrf_token")
    supplied = request.headers.get("x-csrf-token")
    if (
        not isinstance(expected, str)
        or not isinstance(supplied, str)
        or not hmac.compare_digest(expected, supplied)
    ):
        raise HTTPException(status_code=403, detail="Refresh the page and try again.")


def _customer_approval_response(approval: Any) -> dict[str, object]:
    """Return a strict allowlist of proposal fields, never the raw intent."""
    payload = approval.intent.get("payload")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=409, detail="The saved update proposal is invalid.")
    return {
        "approval_id": approval.approval_id,
        "status": approval.status.value,
        "created_at": approval.created_at,
        "expires_at": approval.expires_at,
        "game": payload.get("workload"),
        "software": payload.get("software"),
        "installed_version": payload.get("installed_game_version"),
        "target_version": payload.get("target_version"),
        "release_source": payload.get("target_source_url"),
        "compatibility": payload.get("compatibility"),
        "compatibility_source": payload.get("compatibility_source_url"),
        "preservation_scope": payload.get("preservation_scope"),
        "backup_required": payload.get("backup_required") is True,
        "rollback_available": payload.get("rollback_available") is True,
        "rollback_method": payload.get("rollback_method"),
        "expected_downtime_seconds": payload.get("expected_downtime_seconds"),
        "execution_started": False,
    }


@router.get("/approvals")
async def list_customer_game_server_update_approvals(request: Request) -> dict[str, object]:
    """List pending update proposals belonging only to the signed-in customer."""
    user = get_session_user(request)
    try:
        approvals = list_pending_game_server_update_approvals(
            user.id, database_path=get_database_path()
        )
    except ApprovalError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"approvals": [_customer_approval_response(item) for item in approvals]}


@router.post("/approvals/{approval_id}/decision")
async def decide_customer_game_server_update_approval(
    approval_id: str,
    payload: UpdateApprovalDecisionRequest,
    request: Request,
) -> dict[str, object]:
    """Approve or decline one owner-scoped proposal; never execute the update."""
    _require_csrf(request)
    user = get_session_user(request)
    if not _APPROVAL_ID_RE.fullmatch(approval_id):
        raise HTTPException(status_code=404, detail="Update approval not found.")
    database_path = get_database_path()
    approval = get_approval_request(
        approval_id, user.id, database_path=database_path
    )
    if (
        approval is None
        or approval.intent.get("operation") != "game_server.update"
        or approval.status is not ApprovalStatus.PENDING
    ):
        raise HTTPException(status_code=404, detail="Pending update approval not found.")
    try:
        decided = decide_approval_request(
            approval_id,
            user.id,
            approve=payload.approve,
            actor_user_id=user.id,
            database_path=database_path,
        )
    except ApprovalError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {
        "approval_id": decided.approval_id,
        "status": decided.status.value,
        "execution_started": False,
        "message": (
            "Your approval has been recorded. No update has been started."
            if payload.approve
            else "The update proposal was declined. No server changes were made."
        ),
    }
