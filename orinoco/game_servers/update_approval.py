"""Prepare an exact customer approval request for a reviewed game-server update.

This module creates a pending approval record only. It does not create or verify
backups, call a provider, execute an update, or consume an approval. The eventual
executor must repeat all live authorization checks and verify a backup before
any mutation.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Iterable

from orinoco.approvals.policy import (
    AuthorizationContext,
    OperationClass,
    OperationIntent,
    ProviderCapabilities,
    evaluate_policy,
)
from orinoco.approvals.store import (
    ApprovalError,
    ApprovalRequest,
    create_approval_request,
)
from orinoco.db import DEFAULT_DATABASE_PATH
from orinoco.game_servers.evidence import WorkloadAssessment
from orinoco.game_servers.update_preflight import (
    UpdatePreflightEvidence,
    assess_update_preflight,
)
from orinoco.game_servers.update_strategy import (
    UpdateStrategy,
    resolve_update_strategy,
)

_OPERATION = "game_server.update"
_CAPABILITY = "game_server.update"
_DEFAULT_APPROVAL_TTL_SECONDS = 15 * 60


class UpdateApprovalError(ValueError):
    """A safe, non-sensitive reason an update approval request was not created."""


def _timestamp(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


def create_update_approval_request(
    owner_user_id: int,
    assessment: WorkloadAssessment,
    *,
    installation_method: str,
    strategies: Iterable[UpdateStrategy],
    evidence: UpdatePreflightEvidence,
    authorization: AuthorizationContext,
    capabilities: ProviderCapabilities,
    policy_version: str,
    egg_uuid: str | None = None,
    now: datetime | None = None,
    max_evidence_age: timedelta = timedelta(hours=24),
    expires_in_seconds: int = _DEFAULT_APPROVAL_TTL_SECONDS,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> ApprovalRequest:
    """Create a customer-owned approval for one exact, preflight-ready update.

    The caller must supply fresh authorization facts from trusted application
    services, never from model output. All policy/consent/provider gates must
    pass before a pending customer approval is stored. The approval binds the
    target, strategy, preservation scope and rollback plan. Backup creation and
    verification remain mandatory later, immediately before execution.
    """
    if (
        not isinstance(owner_user_id, int)
        or isinstance(owner_user_id, bool)
        or owner_user_id < 1
    ):
        raise UpdateApprovalError("The authenticated customer account is invalid.")
    if (
        not isinstance(policy_version, str)
        or not policy_version.strip()
        or len(policy_version) > 128
        or any(ord(char) < 32 for char in policy_version)
    ):
        raise UpdateApprovalError("The current administrator policy version is invalid.")
    if not isinstance(authorization, AuthorizationContext):
        raise UpdateApprovalError("Fresh authorization context is required.")
    if not isinstance(capabilities, ProviderCapabilities):
        raise UpdateApprovalError("Verified provider capabilities are required.")
    if authorization.requester_id != str(owner_user_id):
        raise UpdateApprovalError("The approval requester does not match the authenticated customer.")
    if authorization.consent_required is not True or authorization.customer_consent_active is not True:
        raise UpdateApprovalError("Active customer consent is required for a game-server update.")
    if authorization.matching_approval_digest is not None:
        raise UpdateApprovalError("A new update request cannot reuse an existing approval.")

    current_time = now or datetime.now(UTC)
    try:
        strategy_resolution = resolve_update_strategy(
            assessment,
            installation_method=installation_method,
            strategies=strategies,
            egg_uuid=egg_uuid,
            now=current_time,
            max_evidence_age=max_evidence_age,
        )
        if strategy_resolution.status != "matched" or strategy_resolution.strategy is None:
            raise UpdateApprovalError(
                "A single reviewed update strategy could not be verified."
            )
        preflight = assess_update_preflight(
            strategy_resolution,
            evidence,
            now=current_time,
            max_evidence_age=max_evidence_age,
        )
        if preflight.status != "ready_for_customer_review":
            raise UpdateApprovalError(
                "The update preflight is not ready for customer review."
            )
    except UpdateApprovalError:
        raise
    except (TypeError, ValueError) as exc:
        raise UpdateApprovalError("The update evidence or strategy is invalid.") from exc

    strategy = strategy_resolution.strategy
    intent = OperationIntent(
        requester_id=str(owner_user_id),
        tenant_id=str(authorization.tenant_id or ""),
        provider_id=str(authorization.provider_id or ""),
        resource_id=str(authorization.resource_id or ""),
        operation=_OPERATION,
        operation_class=OperationClass.HIGH_IMPACT,
        required_capability=_CAPABILITY,
        policy_version=policy_version,
        payload={
            "strategy_id": strategy.strategy_id,
            "strategy_kind": strategy.kind,
            "strategy_source_url": strategy.source_url,
            "workload": strategy.workload,
            "software": strategy.software,
            "installed_game_version": assessment.game_version,
            "installed_software_version": assessment.software_version,
            "installation_method": installation_method,
            "egg_uuid": egg_uuid,
            "target_version": evidence.target_version,
            "target_source_kind": evidence.target_source_kind,
            "target_source_url": evidence.target_source_url,
            "target_fetched_at": _timestamp(evidence.target_fetched_at),
            "target_expires_at": _timestamp(evidence.target_expires_at),
            "compatibility": evidence.compatibility,
            "compatibility_source_url": evidence.compatibility_source_url,
            "compatibility_checked_at": _timestamp(evidence.compatibility_checked_at),
            "preconditions_checked_at": _timestamp(evidence.preconditions_checked_at),
            "required_disk_bytes": evidence.required_disk_bytes,
            "available_disk_bytes": evidence.available_disk_bytes,
            "preservation_scope": list(evidence.preservation_scope),
            "backup_required": True,
            "backup_scope": list(evidence.preservation_scope),
            "backup_must_be_created_and_verified_before_execution": True,
            "rollback_available": evidence.rollback_available,
            "rollback_method": evidence.rollback_method,
            "expected_downtime_seconds": evidence.expected_downtime_seconds,
        },
    )

    # Evaluate every independent gate before creating a customer approval.
    # For a high-impact operation with no matching approval yet, the one
    # expected denial is approval_required_or_invalid. Any other result fails.
    decision = evaluate_policy(authorization, capabilities, intent)
    if decision.allowed or not decision.approval_required or decision.reason != "approval_required_or_invalid":
        raise UpdateApprovalError(
            f"Update authorization checks did not pass: {decision.reason}."
        )

    try:
        return create_approval_request(
            owner_user_id,
            intent,
            expires_in_seconds=expires_in_seconds,
            database_path=database_path,
        )
    except ApprovalError as exc:
        raise UpdateApprovalError("The customer approval request could not be stored.") from exc
