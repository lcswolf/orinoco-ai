"""Bridge authorised game-server adapters into progressive investigation checks.

This module does not open connections. The supplied adapter remains responsible
for resolving approved endpoints and re-checking customer ownership.
"""
from __future__ import annotations

from hashlib import sha256

from orinoco.game_servers.contracts import GameServerAdapter, ServerReference, ServerStatus
from orinoco.investigation.contracts import CheckContext, CheckResult, CheckSpec


_HEALTHY_STATES = frozenset({"online", "running", "healthy"})
_DEGRADED_STATES = frozenset({"starting", "stopping", "restarting", "degraded"})
_UNHEALTHY_STATES = frozenset({"offline", "stopped", "unhealthy"})
_TIMED_OUT_STATES = frozenset({"timed_out"})
_RATE_LIMITED_STATES = frozenset({"rate_limited"})
_PERMISSION_DENIED_STATES = frozenset({"permission_denied"})


def game_server_status_check(
    adapter: GameServerAdapter,
    server: ServerReference,
    *,
    cache_ttl_seconds: float = 5.0,
) -> CheckSpec:
    """Create a quick, customer-scoped Level 1 status check for one server.

    The check refuses mismatched tenant/resource context before calling the
    adapter. Adapters must still re-check ownership themselves. Only bounded
    player counts are forwarded; provider-controlled map/version/text fields
    are deliberately omitted from the model-facing result.
    """
    adapter_spec = adapter.spec
    adapter_id = adapter_spec.adapter_id
    if not isinstance(adapter_id, str) or not adapter_id:
        raise ValueError("The game-server adapter must have a valid identifier.")
    check_suffix = sha256(f"{adapter_id}:{server.game}".encode("utf-8")).hexdigest()[:12]

    async def run(context: CheckContext) -> CheckResult:
        if context.tenant_id != str(server.customer_id) or context.resource_id != server.server_id:
            return CheckResult(status="permission_denied")
        if server.game not in adapter_spec.games or not adapter_spec.capabilities.status:
            return CheckResult(status="unsupported")

        status = await adapter.get_status(server)
        if not isinstance(status, ServerStatus):
            return CheckResult(status="unknown")
        if status.server_id != server.server_id or status.adapter_id != adapter_id:
            return CheckResult(status="unknown")

        state = status.state.casefold().strip() if isinstance(status.state, str) else ""
        if state in _HEALTHY_STATES:
            result_status = "healthy"
        elif state in _DEGRADED_STATES:
            result_status = "degraded"
        elif state in _UNHEALTHY_STATES:
            result_status = "unhealthy"
        elif state in _TIMED_OUT_STATES:
            result_status = "timed_out"
        elif state in _RATE_LIMITED_STATES:
            result_status = "rate_limited"
        elif state in _PERMISSION_DENIED_STATES:
            result_status = "permission_denied"
        else:
            result_status = "unknown"

        details: dict[str, int] = {}
        if isinstance(status.players_online, int) and not isinstance(status.players_online, bool):
            details["players_online"] = status.players_online
        if isinstance(status.players_max, int) and not isinstance(status.players_max, bool):
            details["players_max"] = status.players_max

        return CheckResult(
            status=result_status,
            observed_at=status.checked_at,
            details=details,
        )

    return CheckSpec(
        name=f"game_server_status_{check_suffix}",
        level=1,
        run=run,
        cache_ttl_seconds=cache_ttl_seconds,
    )
