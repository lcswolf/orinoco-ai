"""Read-only WHMCS product catalogue adapter.

Only the public product catalogue action is permitted. Customer, billing,
ticket, order and provisioning APIs are deliberately out of scope.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from html import unescape
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

from orinoco.runtime_settings import get_runtime_setting

MAX_RESPONSE_BYTES = 1024 * 1024
MAX_PRODUCTS = 500
_PRICE_PERIODS = {
    "monthly": "monthly",
    "quarterly": "quarterly",
    "semiannually": "six-monthly",
    "annually": "annually",
    "biennially": "two-year",
    "triennially": "three-year",
}
_SETUP_FIELDS = {
    "monthly": "msetupfee",
    "quarterly": "qsetupfee",
    "semiannually": "ssetupfee",
    "annually": "asetupfee",
    "biennially": "bsetupfee",
    "triennially": "tsetupfee",
}


class WhmcsError(ValueError):
    """Safe, user-displayable WHMCS error without secrets or response bodies."""


def normalise_whmcs_base_url(value: str) -> str:
    """Accept a WHMCS installation URL or common client-area entry-point URL.

    Query strings on client-area links are deliberately discarded: API calls
    always target the fixed includes/api.php endpoint at the installation root.
    """
    raw = str(value).strip()
    try:
        parsed = urlsplit(raw)
        port = parsed.port
    except ValueError:
        raise WhmcsError("The configured WHMCS URL is invalid.") from None
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.fragment
        or port not in {None, 443}
    ):
        raise WhmcsError("Configure a valid HTTPS WHMCS client-area URL in Orinoco Admin.")
    path = parsed.path.rstrip("/")
    entry_points = {
        "clientarea.php", "index.php", "cart.php", "viewinvoice.php",
        "viewquote.php", "knowledgebase.php", "announcements.php",
        "downloads.php", "serverstatus.php", "submitticket.php",
        "contact.php", "supporttickets.php", "domainchecker.php", "upgrade.php",
    }
    is_entry_point = path.rsplit("/", 1)[-1].casefold() in entry_points
    if parsed.query and not is_entry_point:
        raise WhmcsError("Configure a valid HTTPS WHMCS client-area URL in Orinoco Admin.")
    if is_entry_point:
        path = path.rsplit("/", 1)[0]
    return f"https://{parsed.hostname.casefold()}" + (f":{port}" if port else "") + path.rstrip("/")


def configured_whmcs_base_url() -> str:
    """Return the normalised WHMCS installation root."""
    return normalise_whmcs_base_url(str(get_runtime_setting("business.whmcs_url")))


def _clean_text(value: object, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    soup = BeautifulSoup(value[: max(limit * 4, 512)], "html.parser")
    for element in soup(["script", "style", "noscript", "iframe", "svg"]):
        element.decompose()
    return " ".join(unescape(soup.get_text(" ", strip=True)).split())[:limit]


def _optional_bool(value: object) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in {0, 1}:
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().casefold()
        if normalized in {"1", "true", "yes"}:
            return True
        if normalized in {"0", "false", "no", ""}:
            return False
    return None


def _safe_decimal(value: object) -> str | None:
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        return None
    raw = str(value).strip()
    if len(raw) > 32 or not re.fullmatch(r"\d{1,12}(?:\.\d{1,4})?", raw):
        return None
    try:
        amount = Decimal(raw)
        if not amount.is_finite() or amount < 0:
            return None
        return format(amount.quantize(Decimal("0.01")), "f")
    except (InvalidOperation, ValueError):
        return None


def _normalise_product(item: object, base_url: str) -> dict[str, object] | None:
    if not isinstance(item, dict):
        return None
    raw_id = item.get("pid")
    if isinstance(raw_id, bool):
        return None
    try:
        product_id = int(raw_id)
    except (TypeError, ValueError):
        return None
    if product_id < 1 or product_id > 2_147_483_647:
        return None
    name = _clean_text(item.get("name"), 160)
    if not name:
        return None

    raw_url = item.get("product-url")
    candidate = (
        raw_url.strip()
        if isinstance(raw_url, str) and raw_url.strip() and len(raw_url) <= 2048
        else f"cart.php?a=add&pid={product_id}"
    )
    product_url = urljoin(base_url.rstrip("/") + "/", candidate)
    try:
        base = urlsplit(base_url)
        link = urlsplit(product_url)
        _ = link.port
    except ValueError:
        return None
    if (
        link.scheme != "https"
        or not link.hostname
        or link.username
        or link.password
        or link.hostname.casefold() != base.hostname.casefold()
        or (link.port or 443) != (base.port or 443)
    ):
        product_url = urljoin(base_url.rstrip("/") + "/", f"cart.php?a=add&pid={product_id}")

    raw_pricing = item.get("pricing")
    pricing: list[dict[str, str]] = []
    if isinstance(raw_pricing, dict):
        for currency, values in list(raw_pricing.items())[:20]:
            if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
                continue
            if not isinstance(values, dict):
                continue
            for field, label in _PRICE_PERIODS.items():
                amount = _safe_decimal(values.get(field))
                if amount is None:
                    continue
                raw_setup_fee = values.get(_SETUP_FIELDS[field])
                setup_fee = (
                    "0.00" if raw_setup_fee is None else _safe_decimal(raw_setup_fee)
                )
                if setup_fee is None:
                    continue
                pricing.append({
                    "currency": currency,
                    "billing_period": label,
                    "amount": amount,
                    "setup_fee": setup_fee,
                })

    return {
        "product_id": product_id,
        "group_id": int(item["gid"]) if str(item.get("gid", "")).isdigit() else 0,
        "name": name,
        "description": _clean_text(item.get("description"), 4000),
        "product_type": _clean_text(item.get("type"), 80),
        "pay_type": _clean_text(item.get("paytype"), 40),
        "hidden": _optional_bool(item.get("hidden")),
        "retired": _optional_bool(item.get("retired")),
        "pricing": pricing,
        "order_url": product_url,
    }


def normalise_catalogue(payload: object, base_url: str) -> list[dict[str, object]]:
    """Validate and reduce a WHMCS GetProducts response to public catalogue fields."""
    if not isinstance(payload, dict) or payload.get("result") != "success":
        raise WhmcsError("WHMCS did not return a successful product catalogue response.")
    products_container = payload.get("products")
    raw_products = products_container.get("product") if isinstance(products_container, dict) else None
    if isinstance(raw_products, dict):
        raw_products = [raw_products]
    if not isinstance(raw_products, list):
        raise WhmcsError("WHMCS returned an unexpected product catalogue format.")
    if len(raw_products) > MAX_PRODUCTS:
        raise WhmcsError(
            f"WHMCS returned more than the supported {MAX_PRODUCTS} products; "
            "the catalogue was not partially imported."
        )
    products: list[dict[str, object]] = []
    for item in raw_products:
        product = _normalise_product(item, base_url)
        if product is not None:
            products.append(product)
    return products


async def fetch_whmcs_catalogue(
    identifier: str,
    secret: str,
    *,
    base_url: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[dict[str, object]]:
    """Fetch products with the fixed, read-only GetProducts action only."""
    if not isinstance(identifier, str) or not identifier.strip() or len(identifier) > 512:
        raise WhmcsError("The WHMCS API identifier is missing or invalid.")
    if not isinstance(secret, str) or not secret.strip() or len(secret) > 512:
        raise WhmcsError("The WHMCS API secret is missing or invalid.")
    origin = normalise_whmcs_base_url(base_url or configured_whmcs_base_url())
    endpoint = origin + "/includes/api.php"
    fields = {
        "action": "GetProducts",
        "identifier": identifier.strip(),
        "secret": secret.strip(),
        "responsetype": "json",
    }
    body = bytearray()
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(10.0, connect=4.0),
            trust_env=False,
            follow_redirects=False,
            transport=transport,
        ) as client:
            async with client.stream(
                "POST",
                endpoint,
                data=fields,
                headers={"Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"},
            ) as response:
                if response.is_redirect:
                    raise WhmcsError("WHMCS redirected the API request. Check the configured client-area URL.")
                if response.status_code in {401, 403}:
                    raise WhmcsError("WHMCS rejected the API credentials or their API role.")
                if response.status_code == 429:
                    raise WhmcsError("WHMCS is rate-limiting catalogue requests. Try again shortly.")
                if response.status_code < 200 or response.status_code >= 300:
                    raise WhmcsError("The WHMCS catalogue request failed. Check service availability and configuration.")
                async for chunk in response.aiter_bytes():
                    if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                        raise WhmcsError("The WHMCS catalogue response exceeded the 1 MiB safety limit.")
                    body.extend(chunk)
    except WhmcsError:
        raise
    except (httpx.HTTPError, OSError):
        raise WhmcsError("Orinoco could not reach the configured WHMCS service.") from None
    try:
        payload = httpx.Response(200, content=bytes(body)).json()
    except ValueError:
        raise WhmcsError("WHMCS returned an invalid catalogue response.") from None
    return normalise_catalogue(payload, origin)
