#!/usr/bin/env bash
set -Eeuo pipefail

fail() { printf 'Host Worker Caddy builder: %s\n' "$1" >&2; exit 1; }
command -v docker >/dev/null 2>&1 || fail "Docker is required."
readonly ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
readonly IMAGE="orinoco-caddy-host-worker:2.11.9"
readonly OUTPUT="${1:-$ROOT/dist/host-worker-caddy}"
mkdir -p "$OUTPUT"
[[ ! -e "$OUTPUT/caddy" && ! -L "$OUTPUT/caddy" ]] || fail "output already exists; move it aside before building."

docker build --pull -f "$ROOT/deploy/caddy/Dockerfile.host-worker" -t "$IMAGE" "$ROOT"
docker run --rm "$IMAGE" caddy list-modules | grep -Fx 'tls.client_auth.verifier.revocation' >/dev/null \
  || fail "custom revocation verifier module is missing."
container="$(docker create "$IMAGE")"
cleanup() { docker rm -f "$container" >/dev/null 2>&1 || true; }
trap cleanup EXIT
docker cp "$container:/usr/bin/caddy" "$OUTPUT/caddy"
chmod 0755 "$OUTPUT/caddy"
sha256sum "$OUTPUT/caddy" > "$OUTPUT/caddy.sha256"
printf 'Built custom Caddy binary: %s/caddy\n' "$OUTPUT"
printf 'Checksum: %s/caddy.sha256\n' "$OUTPUT"
printf 'This script does not install, replace or restart the host Caddy service.\n'
