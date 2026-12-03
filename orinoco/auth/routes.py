"""Login, logout and current-account API routes."""

from __future__ import annotations

import hmac
import ipaddress
import os
import secrets
import time
from collections import OrderedDict, deque

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from orinoco.auth.sessions import get_session_user

from orinoco.db import (
    AccountError,
    User,
    authenticate_user,
    create_first_admin,
    reset_admin_password_with_recovery_token,
    change_user_password,
    get_database_path,
    get_user_by_id,
    initialise_database,
    list_users,
)

router = APIRouter(prefix="/api/auth", tags=["authentication"])
MAX_LOGIN_FAILURES = 5
MAX_LOGIN_FAILURES_PER_IP = 30
LOGIN_WINDOW_SECONDS = 15 * 60
MAX_TRACKED_LOGIN_IDENTITIES = 10_000
_login_failures: OrderedDict[str, deque[float]] = OrderedDict()
_login_ip_failures: OrderedDict[str, deque[float]] = OrderedDict()


class LoginRequest(BaseModel):
    """Validated username and password supplied to the login endpoint."""
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=1, max_length=1024)


class BootstrapRequest(BaseModel):
    """One-time credentials for creating the initial administrator."""
    token: str = Field(min_length=32, max_length=256)
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=12, max_length=1024)


class AdminRecoveryRequest(BaseModel):
    """One-time recovery credentials for an existing administrator."""
    token: str = Field(min_length=32, max_length=256)
    username: str = Field(min_length=3, max_length=32)
    new_password: str = Field(min_length=12, max_length=1024)


class PasswordChangeRequest(BaseModel):
    """Validated current and replacement password fields."""
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=12, max_length=1024)


def _require_csrf(request: Request) -> None:
    """Reject browser mutations that do not carry the session's CSRF token."""
    expected = request.session.get("csrf_token")
    supplied = request.headers.get("x-csrf-token")
    if (
        not isinstance(expected, str)
        or not isinstance(supplied, str)
        or not hmac.compare_digest(expected, supplied)
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your security token has expired. Refresh the page and try again.",
        )


def _login_failures_for(username: str) -> deque[float]:
    """Return a bounded failure queue, evicting the least-recently-used identity if needed."""
    failures = _login_failures.get(username)
    if failures is None:
        if len(_login_failures) >= MAX_TRACKED_LOGIN_IDENTITIES:
            _login_failures.popitem(last=False)
        failures = deque()
        _login_failures[username] = failures
    else:
        _login_failures.move_to_end(username)
    return failures


def _login_ip_failures_for(remote_ip: str) -> deque[float]:
    """Return a bounded failure queue for a client address."""
    failures = _login_ip_failures.get(remote_ip)
    if failures is None:
        if len(_login_ip_failures) >= MAX_TRACKED_LOGIN_IDENTITIES:
            _login_ip_failures.popitem(last=False)
        failures = deque()
        _login_ip_failures[remote_ip] = failures
    else:
        _login_ip_failures.move_to_end(remote_ip)
    return failures


def _check_login_bucket(
    key: str,
    failures: deque[float],
    maximum: int,
    tracker: OrderedDict[str, deque[float]],
) -> None:
    """Apply a rolling-window limit to one username or remote-address bucket."""
    now = time.monotonic()
    while failures and now - failures[0] > LOGIN_WINDOW_SECONDS:
        failures.popleft()
    if not failures:
        tracker.pop(key, None)
        return
    if len(failures) >= maximum:
        retry_after = max(1, int(LOGIN_WINDOW_SECONDS - (now - failures[0])))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many unsuccessful sign-in attempts. Please wait and try again.",
            headers={"Retry-After": str(retry_after)},
        )


def _resolve_client_ip(request: Request) -> str | None:
    """Resolve a client address only from a direct peer or an explicitly trusted proxy.

    Uvicorn proxy-header handling stays disabled. In production, if the host
    proxy has not yet been measured and allow-listed, return None so a shared
    proxy address cannot create a username-wide lockout bucket. The Nginx edge
    remains responsible for per-client throttling until that allowlist exists.
    """
    peer = request.client.host if request.client else None
    if not peer:
        return None
    try:
        peer_address = ipaddress.ip_address(peer)
    except ValueError:
        # Test clients and non-IP ASGI transports can still be isolated by
        # their transport identifier; production network peers are IP literals.
        return peer

    from orinoco.runtime_settings import get_runtime_setting
    raw_trusted = str(get_runtime_setting("security.trusted_proxy_ips")).strip()
    trusted_networks = []
    for item in raw_trusted.split(","):
        if not item.strip():
            continue
        try:
            network = ipaddress.ip_network(item.strip(), strict=False)
        except ValueError:
            # Invalid entries are ignored; a malformed allowlist never grants trust.
            continue
        minimum_prefix = 24 if network.version == 4 else 64
        if network.prefixlen >= minimum_prefix:
            trusted_networks.append(network)

    if os.environ.get("ORINOCO_ENV", "development").strip().lower() == "production" and not trusted_networks:
        return None

    if any(peer_address in network for network in trusted_networks):
        forwarded = request.headers.get("x-forwarded-for", "").strip()
        # Nginx is configured to overwrite this header with one resolved address.
        # Reject chains rather than guessing which hop is the real client.
        if not forwarded or "," in forwarded:
            return None
        try:
            forwarded_address = ipaddress.ip_address(forwarded)
        except ValueError:
            return None
        # Shared/private proxy addresses (for example, Tailscale Serve via
        # loopback) are not unique client identities; rely on edge ACLs/limits.
        return forwarded_address.compressed if forwarded_address.is_global else None

    if peer_address.is_global:
        return peer_address.compressed
    if os.environ.get("ORINOCO_ENV", "development").strip().lower() != "production":
        return peer_address.compressed
    return None


def _login_identity_key(username: str, remote_ip: str) -> str:
    """Scope a username failure bucket to the observed client to avoid account lockout DoS."""
    # A global username-only bucket would let anyone lock a victim out by
    # submitting five bad passwords. Pairing username and client address keeps
    # targeted throttling while the separate address bucket limits rotation.
    return f"{username}\\x1f{remote_ip}" if remote_ip else username


def _check_login_rate(username: str, remote_ip: str) -> None:
    """Throttle repeated failures per username/client pair and per client address.

    The address is request.client.host only; untrusted forwarded headers are
    deliberately ignored. A reverse proxy should apply its own IP-level limit.
    """
    identity_key = _login_identity_key(username, remote_ip)
    _check_login_bucket(
        identity_key,
        _login_failures_for(identity_key),
        MAX_LOGIN_FAILURES,
        _login_failures,
    )
    if remote_ip:
        _check_login_bucket(
            remote_ip,
            _login_ip_failures_for(remote_ip),
            MAX_LOGIN_FAILURES_PER_IP,
            _login_ip_failures,
        )


def _public_user(user: User) -> dict[str, object]:
    """Return account details without exposing credential or session data."""
    return {
        "id": user.id,
        "username": user.username,
        "role": user.role,
    }


_BOOTSTRAP_WINDOW_SECONDS = 15 * 60
_BOOTSTRAP_MAX_FAILURES = 5
_BOOTSTRAP_TOKEN_TTL_SECONDS = 30 * 60
_BOOTSTRAP_ARMED_AT = time.monotonic()
_bootstrap_failures: OrderedDict[str, deque[float]] = OrderedDict()


def _check_bootstrap_rate(request: Request) -> str | None:
    """Limit failed setup-token attempts by the observed client address."""
    remote_ip = _resolve_client_ip(request)
    # Never combine unrelated clients into one global "unknown" bucket. When
    # the proxy is not trusted yet, the reverse proxy must enforce edge limits.
    if remote_ip is None:
        return None
    now = time.monotonic()
    failures = _bootstrap_failures.get(remote_ip)
    if failures is None:
        if len(_bootstrap_failures) >= MAX_TRACKED_LOGIN_IDENTITIES:
            _bootstrap_failures.popitem(last=False)
        failures = deque()
        _bootstrap_failures[remote_ip] = failures
    else:
        _bootstrap_failures.move_to_end(remote_ip)
    while failures and now - failures[0] > _BOOTSTRAP_WINDOW_SECONDS:
        failures.popleft()
    if len(failures) >= _BOOTSTRAP_MAX_FAILURES:
        retry_after = max(1, int(_BOOTSTRAP_WINDOW_SECONDS - (now - failures[0])))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many setup attempts. Please wait before trying again.",
            headers={"Retry-After": str(retry_after)},
        )
    return remote_ip


@router.get("/setup-status")
async def setup_status() -> dict[str, bool]:
    """Expose only whether first-run setup is needed and has been armed in the Panel."""
    initialise_database(get_database_path())
    return {
        "setup_required": not bool(list_users(database_path=get_database_path())),
        "bootstrap_enabled": (
            len(os.environ.get("ORINOCO_BOOTSTRAP_TOKEN", "")) >= 32
            and time.monotonic() - _BOOTSTRAP_ARMED_AT <= _BOOTSTRAP_TOKEN_TTL_SECONDS
        ),
    }


@router.post("/bootstrap")
async def bootstrap_first_admin(
    payload: BootstrapRequest,
    request: Request,
) -> dict[str, object]:
    """Create the first administrator using a hidden, one-time Panel token."""
    _require_csrf(request)
    remote_ip = _check_bootstrap_rate(request)
    configured_token = os.environ.get("ORINOCO_BOOTSTRAP_TOKEN", "")
    # Always perform a constant-time comparison, including when setup is not armed.
    expected_token = configured_token.encode("utf-8") if configured_token else bytes(32)
    token_matches = hmac.compare_digest(payload.token.encode("utf-8"), expected_token)
    if (
        len(configured_token) < 32
        or time.monotonic() - _BOOTSTRAP_ARMED_AT > _BOOTSTRAP_TOKEN_TTL_SECONDS
        or not token_matches
    ):
        if remote_ip is not None:
            _bootstrap_failures.setdefault(remote_ip, deque()).append(time.monotonic())
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Setup is not available or the setup token was not accepted.",
        )

    initialise_database(get_database_path())
    try:
        user = create_first_admin(
            payload.username,
            payload.password,
            database_path=get_database_path(),
        )
    except AccountError as exc:
        # Do not return account-existence or username details through the public setup route.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Initial setup has already been completed or the details were invalid.",
        ) from exc

    # Establish a fresh authenticated session. The database's one-account guard
    # remains authoritative even if the Panel variable is left configured.
    if remote_ip is not None:
        _bootstrap_failures.pop(remote_ip, None)
    request.session.clear()
    request.session["user_id"] = user.id
    request.session["session_version"] = user.session_version
    request.session["csrf_token"] = secrets.token_urlsafe(32)
    return {"authenticated": True, "user": _public_user(user)}


_ADMIN_RECOVERY_TOKEN_TTL_SECONDS = 30 * 60
_ADMIN_RECOVERY_ARMED_AT = time.monotonic()
_admin_recovery_failures: OrderedDict[str, deque[float]] = OrderedDict()


def _check_admin_recovery_rate(request: Request) -> str | None:
    """Throttle failed recovery attempts without storing submitted credentials."""
    remote_ip = _resolve_client_ip(request)
    # A shared/unknown proxy identity would let one caller lock out everyone.
    # Rely on the configured reverse-proxy edge limit until client IPs are trusted.
    if remote_ip is None:
        return None
    now = time.monotonic()
    failures = _admin_recovery_failures.get(remote_ip)
    if failures is None:
        if len(_admin_recovery_failures) >= MAX_TRACKED_LOGIN_IDENTITIES:
            _admin_recovery_failures.popitem(last=False)
        failures = deque()
        _admin_recovery_failures[remote_ip] = failures
    else:
        _admin_recovery_failures.move_to_end(remote_ip)
    while failures and now - failures[0] > _BOOTSTRAP_WINDOW_SECONDS:
        failures.popleft()
    if len(failures) >= _BOOTSTRAP_MAX_FAILURES:
        retry_after = max(1, int(_BOOTSTRAP_WINDOW_SECONDS - (now - failures[0])))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many recovery attempts. Please wait before trying again.",
            headers={"Retry-After": str(retry_after)},
        )
    return remote_ip


@router.post("/recover-admin")
async def recover_admin_account(
    payload: AdminRecoveryRequest,
    request: Request,
) -> dict[str, object]:
    """Reset an administrator password with a Panel-armed, expiring, one-use token."""
    _require_csrf(request)
    remote_ip = _check_admin_recovery_rate(request)
    configured_token = os.environ.get("ORINOCO_ADMIN_RECOVERY_TOKEN", "")
    expected_token = configured_token.encode("utf-8") if configured_token else bytes(32)
    token_matches = hmac.compare_digest(payload.token.encode("utf-8"), expected_token)
    if (
        len(configured_token) < 32
        or time.monotonic() - _ADMIN_RECOVERY_ARMED_AT > _ADMIN_RECOVERY_TOKEN_TTL_SECONDS
        or not token_matches
    ):
        if remote_ip is not None:
            _admin_recovery_failures.setdefault(remote_ip, deque()).append(time.monotonic())
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator recovery is not available or the recovery token was not accepted.",
        )

    try:
        user = reset_admin_password_with_recovery_token(
            payload.username,
            payload.new_password,
            payload.token,
            database_path=get_database_path(),
        )
    except AccountError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The new password did not meet the account requirements.",
        ) from exc
    if user is None:
        if remote_ip is not None:
            _admin_recovery_failures.setdefault(remote_ip, deque()).append(time.monotonic())
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator recovery is not available or the recovery token was not accepted.",
        )

    # Password reset increments session_version, invalidating every prior session.
    if remote_ip is not None:
        _admin_recovery_failures.pop(remote_ip, None)
    request.session.clear()
    request.session["user_id"] = user.id
    request.session["session_version"] = user.session_version
    request.session["csrf_token"] = secrets.token_urlsafe(32)
    return {"authenticated": True, "user": _public_user(user)}


@router.get("/csrf")
async def csrf_token(request: Request) -> dict[str, str]:
    """Create or return the CSRF token associated with the current session."""
    token = request.session.get("csrf_token")
    if not isinstance(token, str):
        token = secrets.token_urlsafe(32)
        request.session["csrf_token"] = token
    return {"csrf_token": token}


@router.post("/login")
async def login(payload: LoginRequest, request: Request) -> dict[str, object]:
    """Authenticate an active account and establish its signed browser session."""
    _require_csrf(request)
    username = payload.username.strip().lower()
    remote_ip = _resolve_client_ip(request)
    if remote_ip is not None:
        _check_login_rate(username, remote_ip)
    initialise_database(get_database_path())
    user = authenticate_user(
        username,
        payload.password,
        database_path=get_database_path(),
    )
    if user is None:
        if remote_ip is not None:
            failed_at = time.monotonic()
            identity_key = _login_identity_key(username, remote_ip)
            _login_failures_for(identity_key).append(failed_at)
            _login_ip_failures_for(remote_ip).append(failed_at)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="The username or password was not recognised.",
        )

    if remote_ip is not None:
        _login_failures.pop(_login_identity_key(username, remote_ip), None)
    # Rotate the session after authentication to prevent session fixation.
    request.session.clear()
    request.session["user_id"] = user.id
    request.session["session_version"] = user.session_version
    request.session["csrf_token"] = secrets.token_urlsafe(32)
    return {"authenticated": True, "user": _public_user(user)}


@router.get("/me")
async def current_account(request: Request) -> dict[str, object]:
    """Return the currently authenticated account, if the session is valid."""
    user_id = request.session.get("user_id")
    if not isinstance(user_id, int):
        return {"authenticated": False}

    initialise_database(get_database_path())
    user = get_user_by_id(user_id, database_path=get_database_path())
    if (
        user is None
        or not user.active
        or user.session_version != request.session.get("session_version")
    ):
        request.session.clear()
        return {"authenticated": False}

    return {"authenticated": True, "user": _public_user(user)}


@router.post("/logout")
async def logout(request: Request) -> dict[str, bool]:
    """Invalidate the current browser session and clear its cookie."""
    _require_csrf(request)
    request.session.clear()
    return {"authenticated": False}



@router.post("/password")
async def change_password(
    payload: PasswordChangeRequest,
    request: Request,
) -> dict[str, bool]:
    """Verify the current password and update the authenticated account's hash."""
    _require_csrf(request)
    user = get_session_user(request)
    user_id = user.id

    initialise_database(get_database_path())
    try:
        changed = change_user_password(
            user_id,
            payload.current_password,
            payload.new_password,
            database_path=get_database_path(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if not changed:
        raise HTTPException(
            status_code=400,
            detail="The current password was not accepted.",
        )

    updated_user = get_user_by_id(user_id, database_path=get_database_path())
    if updated_user is None or not updated_user.active:
        request.session.clear()
        raise HTTPException(status_code=401, detail="Please sign in to continue.")
    request.session.clear()
    request.session["user_id"] = user_id
    request.session["session_version"] = updated_user.session_version
    request.session["csrf_token"] = secrets.token_urlsafe(32)
    return {"changed": True}
