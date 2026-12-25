# Game Panel API compatibility

**Status:** initial version-family policy implemented; live version discovery, API permission probes and the Panel 2.x adapter are not implemented.

## Purpose

Orinoco should support the existing Panel 1.x integration and the Panel 2.x API model without scattering version checks throughout customer support code. The compatibility layer classifies a verified Panel version and exposes a conservative capability profile. API-family availability is not proof that a configured credential has permission.

## Version-family policy

| Capability | Panel 1.x | Panel 2.x |
|---|---|---|
| Client API | Supported | Supported |
| Application API | Supported | Supported |
| Separate Admin API | Not available in this integration | Available |
| Nest catalogue | Legacy Application API | Not used |
| Tag catalogue | Not used | Admin API model |
| Admin API credential | Not applicable | Root administrator Client API key |

Panel 2.x Admin API access must use a root administrator Client API credential. The existing operator `ptla_` Application API key remains separate and cannot be silently reused for Admin API calls. Customer `ptlc_` keys must never be used for operator-wide administration.

The version classifier is in `orinoco/hosting/panel_compat.py`. It parses explicit semantic versions, classifies 1.x and 2.x, and fails closed for unknown major versions. It does not guess the version from an endpoint response, call a Panel, or claim that permissions have been verified.

## Adapter design

- Keep the customer Client API adapter separate from operator Application API and root Admin API credentials.
- Keep Panel 1.x Nest/Egg reads in the existing Application API adapter.
- Add a separate Panel 2.x Admin API adapter only after each endpoint, permission, payload and response shape is verified against official 2.x documentation and contract tests.
- Use one internal catalogue contract so higher-level Orinoco features do not need to know whether a category is a Nest or a tag.
- Do not send a 1.x Nest request to a 2.x Panel, or a 2.x Admin API request to a 1.x Panel.
- Unknown version, ambiguous version, missing credentials or unverified permissions must disable the affected operation.
- Version support never grants permission. Every operation must still handle 401/403 and revalidate the relevant customer or operator authorisation.

## Next implementation steps

1. Establish a trusted, read-only Panel version discovery method and record the evidence/source and timestamp.
2. Build separate read-only 2.x Admin API contract tests for Eggs and tags, including root-key authentication and permission failures.
3. Add a shared, sanitised catalogue result contract for both version families.
4. Add capability status to the administrator integration diagnostics.
5. Add disposable Panel 1.x and 2.x integration tests before enabling writes or customer-facing changes.

## Security boundaries

- No automatic conversion of an Application API key into an Admin API credential.
- Do not request or store a root Client API key until a feature explicitly needs the Admin API and the operator knowingly configures it.
- No arbitrary endpoints, paths, request bodies or methods derived from model output.
- No undocumented endpoints, direct database writes, browser scraping or stored administrator passwords.
- Keep customer-facing language as **Cymru Hosting Game Panel** or **Game Panel**. Internal API and migration documentation may use upstream technical names.

## References

- Panel 1.x API: https://docs.pterodactyl.io/v1/api
- Panel 2.x API overview: https://docs.pterodactyl.io/v2/api
- Panel 2.x Admin API documentation: https://docs.pterodactyl.io/v2/api/admin-api
