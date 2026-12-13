"""Local-only opt-in helper: generate a node key and sign a prepared report."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from community.protocol import generate_keypair, sign_report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    keygen = sub.add_parser("keygen", help="create a local Ed25519 node identity")
    keygen.add_argument("--private-key", type=Path, required=True)
    keygen.add_argument("--public-key", type=Path, required=True)
    sign = sub.add_parser("sign-report", help="sign a prepared, privacy-minimal JSON report")
    sign.add_argument("--private-key", type=Path, required=True)
    sign.add_argument("--input", type=Path, required=True)
    sign.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    if args.command == "keygen":
        if args.private_key.exists() or args.public_key.exists():
            parser.error("refusing to overwrite an existing key")
        private, public = generate_keypair()
        args.private_key.parent.mkdir(parents=True, exist_ok=True)
        args.private_key.write_bytes(private)
        os.chmod(args.private_key, 0o600)
        args.public_key.write_bytes(public)
        os.chmod(args.public_key, 0o644)
        print("Created local node identity. Back up the private key securely; never share it.")
        return

    report = json.loads(args.input.read_text(encoding="utf-8"))
    signed = sign_report(report, args.private_key.read_bytes())
    args.output.write_text(json.dumps(signed, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Signed report written to {args.output}. It has not been uploaded.")


if __name__ == "__main__":
    main()
