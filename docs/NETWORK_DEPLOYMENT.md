# Network and reverse-proxy deployment plan

**Status: configuration design and templates only. Nothing in this guide has been applied to the Leaseweb VPS yet.** The host address, Pterodactyl allocation, domain and actual Docker bridge addresses must be confirmed during the live deployment.

This design preserves three access paths without weakening Orinoco's secure session cookie:

1. Public subdomain: `https://ORINOCO_DOMAIN/` on TCP 443.
2. Public IP and port: `https://PUBLIC_IPV4:8443/`.
3. Private tailnet URL: the server's Tailscale DNS name on HTTPS port 8444.

All three terminate TLS before reaching Orinoco. Keep **Secure session cookies** enabled in Orinoco Settings → Privacy & security (the default). Do not make the production session cookie available over plain HTTP just to support a raw-IP URL.

## Request path

```text
Public browser
  ├── https://ORINOCO_DOMAIN:443 ─────────────┐
  └── https://PUBLIC_IPV4:8443 ───────────────┤
                                               v
                                        Caddy (TLS)
                                               |
                                               v
                                  Nginx 127.0.0.1:8081
                                  - real client IP from Caddy
                                  - request-body limits
                                  - per-IP rate and connection limits
                                               |
                                               v
                                  Pterodactyl allocation on host
                                               |
                                               v
                                  Orinoco container / Uvicorn

Tailnet browser
  └── https://SERVER.TAILNET.ts.net:8444
          |
          v
       Tailscale Serve (tailnet only)
          |
          v
       Nginx 127.0.0.1:8081
```

Caddy is the public TLS endpoint. Nginx is deliberately placed behind it because stock Caddy does not provide the Nginx-style per-client HTTP request limiting used in this plan. Nginx listens on loopback only; it must not be reachable directly from the internet. Tailscale Serve is a separate tailnet-only ingress to that same local Nginx listener.

Ready-to-edit examples are committed at `deploy/caddy/Caddyfile.example`
and `deploy/nginx/orinoco.conf.example`. The base Nginx file belongs in
`/etc/nginx/conf.d/` (inside the `http` context); replace its example
Pterodactyl port before validating it. The optional Host Worker listener is a
separate file, `deploy/nginx/host-worker.conf.example`, and must not be
installed until its local Caddy→Nginx mTLS certificates have been provisioned.
Install it as `/etc/nginx/conf.d/zz-host-worker.conf` so the `orinoco_app`
upstream is defined first. The base browser configuration remains usable
without Host Worker certificates or signer installation. These are templates,
not a script that automatically changes the host.

## 1. Nginx edge limits

Install Nginx on the VPS host, not inside the Orinoco container. The example below assumes:

- Nginx listens on `127.0.0.1:8081`.
- Caddy is the only public reverse proxy and connects from `127.0.0.1`.
- The Pterodactyl host allocation assigned to Orinoco is `28080`. Replace this with the actual allocation.
- Caddy overwrites/sets the forwarded client address; Nginx trusts forwarded addresses only from loopback.

Place the `limit_req_zone` and `limit_conn_zone` directives inside Nginx's `http` context (for example, in a file included from `/etc/nginx/conf.d/`):

```nginx
# Per-client edge limits. The application also has account-scoped limits.
limit_req_zone $binary_remote_addr zone=orinoco_login:10m rate=5r/m;
limit_req_zone $binary_remote_addr zone=orinoco_chat:10m rate=20r/m;
limit_req_zone $binary_remote_addr zone=orinoco_api:10m rate=60r/m;
limit_conn_zone $binary_remote_addr zone=orinoco_connections:10m;

upstream orinoco_app {
    server 127.0.0.1:28080; # Replace with the actual Pterodactyl allocation.
    keepalive 16;
}

server {
    listen 127.0.0.1:8081;
    server_name _;

    # Trust the forwarding header only from the local Caddy process.
    set_real_ip_from 127.0.0.1;
    real_ip_header X-Forwarded-For;
    real_ip_recursive on;

    client_max_body_size 12m;
    client_body_timeout 20s;
    limit_conn orinoco_connections 20;
    limit_req_status 429;
    limit_conn_status 429;

    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    # Replace any incoming chain with the address Nginx resolved from Caddy.
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto $http_x_forwarded_proto;
    proxy_set_header Connection "";

    proxy_connect_timeout 5s;
    proxy_send_timeout 30s;
    # Keep this above the Ollama client's 600-second request timeout.
    proxy_read_timeout 660s;
    send_timeout 300s;
    proxy_buffering off;

    location = /api/auth/login {
        limit_req zone=orinoco_api burst=20 nodelay;
        limit_req zone=orinoco_login burst=5 nodelay;
        proxy_pass http://orinoco_app;
    }

    location = /api/chat {
        limit_req zone=orinoco_api burst=30 nodelay;
        limit_req zone=orinoco_chat burst=10 nodelay;
        proxy_pass http://orinoco_app;
    }

    # Allow multipart overhead, but not an unbounded upload body.
    location ^~ /api/documents {
        client_max_body_size 11m;
        limit_req zone=orinoco_api burst=20 nodelay;
        proxy_pass http://orinoco_app;
    }

    location ^~ /api/admin/shared-documents {
        client_max_body_size 11m;
        limit_req zone=orinoco_api burst=20 nodelay;
        proxy_pass http://orinoco_app;
    }

    location ^~ /api/ {
        limit_req zone=orinoco_api burst=30 nodelay;
        proxy_pass http://orinoco_app;
    }

    location / {
        proxy_pass http://orinoco_app;
    }
}
```

The Nginx API and login/chat limits are intentionally conservative starting values. Review access logs and adjust them after a real test; do not remove the account-scoped Orinoco limits. The global 12 MiB limit matches the application's declared-body guard, while upload routes are capped at 11 MiB to leave room for multipart overhead above the 10 MiB file limit.

Validate the file before reload with `nginx -t`. Confirm the real client IP appears in Nginx's access log. If it always shows loopback, stop and fix the proxy chain rather than trusting arbitrary `X-Forwarded-For` values.

## 2. Caddy public HTTPS

Use a current Caddy 2.11 release from the official Caddy repository. Replace the example domain and public IPv4 address with the actual values. Keep Caddy's certificate and state directory persistent and protected. The IP-certificate block uses the ACME `shortlived` profile; see the [Caddy TLS/ACME profile documentation](https://caddyserver.com/docs/caddyfile/directives/tls) for the current syntax and requirements.

Example Caddyfile:

```caddyfile
{
    email {$ACME_EMAIL}
    # Some clients omit SNI when connecting to a literal IP address.
    default_sni {$ORINOCO_PUBLIC_IPV4}
}

{$ORINOCO_DOMAIN} {
    reverse_proxy 127.0.0.1:8081 {
        # Do not preserve a client-supplied X-Forwarded-For value.
        header_up X-Forwarded-For {remote_host}
    }
}

https://{$ORINOCO_PUBLIC_IPV4}:8443 {
    tls {
        issuer acme {
            profile shortlived
        }
    }

    reverse_proxy 127.0.0.1:8081 {
        header_up X-Forwarded-For {remote_host}
    }
}
```

Use a DNS-only A record for the first deployment so Caddy sees the real
connecting client. If a CDN or DNS-provider HTTP proxy is later placed in front
of Caddy, configure Caddy's trusted-proxy CIDRs for that provider and test the
full forwarded-header chain; do not simply trust all forwarded headers.

The subdomain uses Caddy's normal automatic HTTPS. The IP listener uses a Let's Encrypt IP-address certificate with the `shortlived` ACME profile. These IP certificates are valid for 160 hours (a little over six days), so Caddy must be allowed to renew them automatically. Use the public static IPv4 address, Caddy 2.11 or newer, and ensure the host can receive ACME validation traffic on TCP 80 and 443. The browser URL is `https://PUBLIC_IPV4:8443/`; port 8443 is the user-facing Orinoco IP-access port, not the Pterodactyl allocation.

Do not assume IP certificate issuance has succeeded just because Caddy starts. Check Caddy's logs and verify the certificate from an external device with a normal browser or `curl`. If the certificate cannot be issued, do not silently fall back to HTTP or disable Secure cookies; use the subdomain or Tailscale path until the IP certificate issue is resolved.


## 2.1 Optional Host Worker mTLS ingress and revocation

The Host Worker endpoint uses a separate hostname and a custom Caddy binary.
The optional site at `deploy/caddy/host-worker.Caddyfile.example` now
requires the pinned `caddy-revocation-validator v1.1.0` module. **Do not
activate this site with stock Caddy**: stock Caddy does not contain the
`tls.client_auth.verifier.revocation` module and will reject the verifier
configuration.

Build the pinned image from the repository root:

```bash
docker build --pull -f deploy/caddy/Dockerfile.host-worker \
  -t orinoco-caddy-host-worker:2.11.9 .
docker run --rm orinoco-caddy-host-worker:2.11.9 caddy list-modules \
  | grep -Fx 'tls.client_auth.verifier.revocation'
```

The build definition pins Caddy 2.11.9 and verifier v1.1.0. It produces a
custom Caddy image; it does not replace or restart the host's Caddy service.
The workflow `.github/workflows/host-worker-caddy.yml` builds this image and
checks that the module is present and the dedicated Caddyfile parses. A host
deployment still needs an operator-reviewed binary/image rollout and a
rollback copy of the previous Caddy binary.

The isolated signer installer creates
`/var/lib/orinoco-host-worker-signer-public` as a separate public-material
directory (mode 0750, owned by the signer and the `orinoco-host-worker`
group). Only the signed CRL is published there, as a mode-0640 file. The
private CA key, signer ledger and signer state directory remain elsewhere and
must never be mounted into Caddy. Give the Caddy process read access to the
`orinoco-host-worker` group using the service's explicit supplementary-group
configuration (or the equivalent numeric group mapping if Caddy is
containerised). Mount/copy only the public root certificate, intermediate
certificate and CRL file. Do not make the signer state directory group-readable.

Set these variables in the Caddy service environment and point them at those
public files:

- `ORINOCO_HOST_WORKER_DOMAIN`: dedicated worker-only DNS name.
- `ORINOCO_HOST_WORKER_CA_CERT`: offline root public certificate.
- `ORINOCO_HOST_WORKER_INTERMEDIATE_CERT`: public intermediate certificate
  used to verify the CRL signature.
- `ORINOCO_HOST_WORKER_PUBLIC_CRL`:
  `/var/lib/orinoco-host-worker-signer-public/worker-intermediate.crl.pem`.

The verifier uses CRL-only checking, validates the CRL signature against the
public intermediate certificate, refreshes the local file every minute, and
sets `predefined_crl_strict true`. A missing, unreadable, invalid or expired
predefined CRL therefore denies new client TLS handshakes rather than silently
allowing them. The signer publishes a new CRL immediately on revocation and
refreshes its 30-minute CRL before the final 10 minutes of validity when its
status is queried. If the signer stops refreshing, the cached CRL expires and
the ingress fails closed. This bounds stale-CRL acceptance by the CRL
`nextUpdate` period; it does not prove instantaneous revocation across an
already-established TLS connection. Existing connections and the application
heartbeat/renewal checks remain separate controls.

Before production use, test at the actual TLS listener that (1) an active
certificate is accepted, (2) a revoked certificate is rejected on a new TLS
handshake after the CRL refresh, (3) a missing/invalid/expired CRL rejects new
handshakes, (4) the Caddy process can read the public CRL but cannot read
signer state, and (5) a signer outage results in fail-closed behaviour when
the CRL expires. The automated Caddy build/config workflow is not a substitute
for these live host tests.

## 3. Private Tailscale access

Install and authenticate Tailscale on the VPS, enable HTTPS certificates for the tailnet, and apply tailnet access-control rules so only approved devices/users can reach Orinoco.

The intended Serve target is the local Nginx listener on a separate tailnet HTTPS port:

```bash
sudo tailscale serve --bg --https=8444 http://127.0.0.1:8081
sudo tailscale serve status
sudo tailscale funnel status
```

Use the HTTPS tailnet DNS name shown by `tailscale serve status`, including port 8444. Confirm the Serve status is private to the tailnet and that Funnel has no active public listener. See the [current Tailscale Serve CLI reference](https://tailscale.com/docs/reference/tailscale-cli/serve) before applying the command, as Serve/Funnel syntax changed in Tailscale 1.52. Do not run `tailscale funnel` for Orinoco. Tailscale Serve requires HTTPS certificates to be enabled in the tailnet; its access-control rules apply to served services. If the VPS is rebuilt, re-check the Serve configuration rather than assuming it persisted.

## 4. Network and firewall boundaries

The intended public inbound ports are:

| Port | Purpose | Public exposure |
| --- | --- | --- |
| TCP 80 | ACME HTTP validation and HTTPS redirect | Yes |
| TCP 443 | Subdomain HTTPS and ACME TLS-ALPN validation | Yes |
| TCP 8443 | HTTPS by public IP address | Yes |
| TCP 22 | SSH administration | Restricted source addresses or tailnet |
| UDP 41641 | Optional direct Tailscale connectivity | Only if required by the Tailscale setup |
| TCP 8081 | Local Nginx browser/admin reverse-proxy listener | Loopback only |
| TCP 8082 | Dedicated Host Worker mTLS heartbeat listener | Loopback only |
| Pterodactyl allocation | Orinoco container web process | Host-local proxy access only; block direct public access |
| TCP 11434 | Ollama API | Container loopback only; never public |

Pterodactyl/Wings and Docker publish allocated ports through Docker networking. Do not assume a basic UFW deny rule blocks a published container port: Docker may route published traffic around UFW's normal INPUT path. On the live node, inspect Docker's published-port bindings and firewall chains (including `DOCKER-USER` where applicable), then test from a genuinely external host that the Orinoco allocation cannot be reached directly. Only the proxy path should be reachable. Keep the Panel and Wings management ports limited to the administrator's approved network.

Do not expose the Nginx listener, SQLite database, data directory, Ollama port, or backup storage. Do not create an allocation for Ollama.

## 5. Uvicorn forwarded-header policy

The container startup command explicitly uses `--no-proxy-headers`; do not enable Uvicorn's general forwarded-header processing. Login throttling has a separate, administrator-only trusted-proxy allowlist in Orinoco Settings → Privacy & security. It is blank by default. In production, while it is blank, the application deliberately avoids creating username/IP failure buckets because every visitor may appear to come from the same reverse-proxy address; Nginx's per-client edge limits are the primary protection.

After deployment, measure the exact Nginx peer address as seen inside the Orinoco container and set only that address (or a narrowly scoped CIDR no broader than IPv4 `/24` or IPv6 `/64`) in that Orinoco setting. Orinoco will then accept a single `X-Forwarded-For` client address only when the connecting peer matches that allowlist. It rejects comma-separated chains and non-global forwarded addresses rather than guessing. The Nginx template overwrites `X-Forwarded-For` with the address it resolved from the trusted Caddy connection. Keep Uvicorn's `--no-proxy-headers` setting unchanged.

Do not use `*`, broad private ranges or a client-editable allowlist. Test both a valid proxy request and spoofed `X-Forwarded-For` requests from an untrusted source. Tailscale Serve may present its local loopback peer rather than an individual tailnet address; tailnet ACLs remain the primary access control for that path.

## 6. Live deployment verification checklist

- [ ] Confirm the Leaseweb public IPv4 address is static and the subdomain A record points to it.
- [ ] Confirm IPv6 only if the VPS, firewall, DNS and proxy are all configured for it; otherwise do not publish an AAAA record.
- [ ] Confirm the actual Pterodactyl allocation and that the container listens on that assigned port.
- [ ] Install Caddy 2.11+ and Nginx on the host; preserve their config and certificate state.
- [ ] Run `nginx -t` and Caddy's configuration validation before reloading either service.
- [ ] Verify subdomain HTTPS and public IP HTTPS from outside the VPS, including automatic certificate renewal behaviour.
- [ ] Verify Nginx sees the real public client IP, measure the Nginx peer from inside Orinoco, and add that exact peer to Orinoco Settings → Privacy & security only after measurement.
- [ ] Verify Orinoco accepts forwarded client IPs only from the allowlisted peer and ignores spoofed headers from untrusted sources; confirm login/chat/API edge limits return 429 when exceeded.
- [ ] Verify an oversized/chunked upload is rejected by Nginx before FastAPI multipart parsing.
- [ ] Verify the Pterodactyl allocation, Nginx 8081 and Ollama 11434 are not reachable directly from the public internet.
- [ ] Verify `orinoco_session` is marked Secure and sign-in persists on all three HTTPS access paths.
- [ ] Verify Tailscale Serve works from an authorised tailnet device and fails from a device outside the tailnet.
- [ ] Verify Funnel has no active listener.
- [ ] Reboot the VPS and confirm Caddy, Nginx, Tailscale and the Pterodactyl server return in the correct order.

## Official references

- [Caddy automatic HTTPS](https://caddyserver.com/docs/automatic-https)
- [Caddy reverse-proxy forwarded-header behaviour](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy)
- [Let's Encrypt IP-address and 6-day certificates](https://letsencrypt.org/2026/01/15/6day-and-ip-general-availability/)
- [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve)
- [Tailscale Serve CLI reference](https://tailscale.com/docs/reference/tailscale-cli/serve)

No public deployment should proceed until these checks are completed on the actual Leaseweb/Pterodactyl host.


## Host Worker enrolment and mTLS heartbeat ingress

The worker heartbeat uses a separate DNS name; never enable client-certificate
authentication on the browser/admin hostname. Set these host-side Caddy
environment values only after the CA has been explicitly initialized and its
**public certificate** has been exported from Orinoco:

- `ORINOCO_HOST_WORKER_DOMAIN`: dedicated worker-only DNS name.
- `ORINOCO_HOST_WORKER_CA_CERT`: absolute host path to the exported public CA
  certificate (for example, `/etc/caddy/host-worker-ca.pem`). Never copy the CA
  private key to Caddy or to a worker host.

Use the optional site block in `deploy/caddy/host-worker.Caddyfile.example`
and add it to the active Caddyfile only after the CA is ready. Caddy's dedicated
site uses `require_and_verify` against that CA and overwrites the three
`X-Orinoco-Worker-*` headers with values from the verified TLS client
certificate. The ordinary browser/admin and IP sites explicitly strip those
headers and overwrite `X-Forwarded-Proto`; a browser request must never be
able to impersonate the worker ingress. Nginx's listener must remain bound to
loopback; it passes the Caddy-authenticated headers to Orinoco and rate-limits
the heartbeat endpoint. Do not expose Nginx or the Orinoco allocation directly.

For the mTLS worker site, Caddy proxies over authenticated HTTPS to Nginx
loopback port 8082, not the ordinary browser/admin listener on 8081. The 8081
listener returns 404 for both heartbeat and certificate-renewal paths. Nginx 8082 requires Caddy's local
client certificate before it can forward the worker-verification headers; a
local process without that credential is rejected during TLS negotiation.
The worker listener accepts only heartbeat and renewal paths, resolves the
real worker address from the authenticated Caddy connection and rate-limits
per worker. Both listeners remain loopback-only; never publish 8082.

The application independently checks the certificate fingerprint and worker
URI identity against the active, unrevoked certificate record. It also requires
the immediate TCP peer address to exactly match
`ORINOCO_HOST_WORKER_TRUSTED_PROXY_IPS`. Configure that variable in the
Orinoco container environment with the **exact Nginx peer IP as seen from
inside the Orinoco container**, not the public client IP and not a broad subnet.
It is empty by default, which intentionally rejects every heartbeat. Measure
the peer from the actual deployment before setting it. Do not enable general
Uvicorn forwarded-header processing to make this work.

The heartbeat stores only a fixed, bounded status snapshot (worker version,
service/timer state and self-check result), sequence and timestamps. It does not
collect console output, customer files, process arguments, credentials or
arbitrary logs. Sequence and request-ID replay claims are atomic. Receipt does
not mark the host Verified; Test Centre acceptance remains a separate step.

The enrolment endpoint itself remains token-bound HTTPS and is not the mTLS
heartbeat endpoint. The application currently checks the reverse proxy's
`X-Forwarded-Proto: https` evidence for enrolment. That check is not a
substitute for firewalling the application allocation or authenticating the
proxy peer.

## Host Worker enrolment ingress

The one-time Host Worker enrolment endpoint (`/api/host-worker/v1/enrol`) is
available only through the HTTPS reverse-proxy path. The application rejects
requests that do not carry the proxy's `X-Forwarded-Proto: https` evidence.
Keep the Orinoco application/Pterodactyl allocation private behind the proxy;
do not expose the application port directly to the internet. The Nginx example
applies a dedicated low request rate to token redemption. Caddy must terminate
public TLS and overwrite forwarded-protocol headers before proxying to Nginx.
This header check is defence in depth, not a substitute for firewalling the
application allocation.

