"""Run the isolated Host Worker CA signer."""
from __future__ import annotations

import argparse
import os
from pathlib import Path

from .service import IntermediateSigner, serve


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--socket", default="/run/orinoco-host-worker-signer/signer.sock")
    parser.add_argument("--state-dir", default="/var/lib/orinoco-host-worker-signer")
    parser.add_argument("--audit", default="/var/log/orinoco-host-worker-signer/issuance.jsonl")
    parser.add_argument("--allowed-app-uid", type=int, required=True)
    parser.add_argument("--public-crl", default="/var/lib/orinoco-host-worker-signer/public/worker-intermediate.crl.pem")
    args = parser.parse_args()
    if os.geteuid() == 0:
        parser.error("signer must run as its dedicated non-root service identity")
    serve(Path(args.socket), IntermediateSigner(Path(args.state_dir),
        allowed_app_uid=args.allowed_app_uid, audit_path=Path(args.audit),
        public_crl_path=Path(args.public_crl)))


if __name__ == "__main__":
    main()
