"""Generate web push VAPID keys (and the cron secret) into backend/.env.

    backend\\.venv\\Scripts\\python.exe scripts\\generate_vapid_keys.py [--force]

Writes VAPID_PUBLIC_KEY, VAPID_PRIVATE_KEY, VAPID_SUBJECT and ALERTS_CRON_SECRET into
backend/.env. Existing real values are kept unless --force (new VAPID keys invalidate every
browser subscription). Placeholders ("your-...", "replace-...") count as missing.
Prints only which names were written, never a value.
"""

import argparse
import base64
import re
import secrets
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

ENV_FILE = Path(__file__).resolve().parents[1] / "backend" / ".env"
PLACEHOLDER = re.compile(r"^(your-|replace-|$)")


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def vapid_keys() -> tuple[str, str]:
    """(public key as the browser's applicationServerKey, raw private key), both base64url."""
    key = ec.generate_private_key(ec.SECP256R1())
    public = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    private = key.private_numbers().private_value.to_bytes(32, "big")
    return b64url(public), b64url(private)


def read_env(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            name, value = line.split("=", 1)
            out[name.strip()] = value.strip()
    return out


def write_values(text: str, values: dict[str, str]) -> str:
    lines = text.splitlines()
    for name, value in values.items():
        for i, line in enumerate(lines):
            if line.split("=", 1)[0].strip() == name and not line.lstrip().startswith("#"):
                lines[i] = f"{name}={value}"
                break
        else:
            lines.append(f"{name}={value}")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true", help="replace existing VAPID keys and cron secret")
    parser.add_argument("--subject", default="mailto:admin@example.com", help="VAPID subject (mailto: or https:)")
    args = parser.parse_args()
    if not ENV_FILE.exists():
        print("backend/.env not found: copy backend/.env.example first.")
        return 1
    text = ENV_FILE.read_text(encoding="utf-8")
    current = read_env(text)

    def missing(name: str) -> bool:
        return args.force or bool(PLACEHOLDER.match(current.get(name, "")))

    values: dict[str, str] = {}
    if missing("VAPID_PUBLIC_KEY") or missing("VAPID_PRIVATE_KEY"):
        values["VAPID_PUBLIC_KEY"], values["VAPID_PRIVATE_KEY"] = vapid_keys()
    if missing("VAPID_SUBJECT") or current.get("VAPID_SUBJECT") == "mailto:you@example.com":
        values["VAPID_SUBJECT"] = args.subject
    if missing("ALERTS_CRON_SECRET"):
        values["ALERTS_CRON_SECRET"] = secrets.token_urlsafe(32)
    if not values:
        print("Nothing to do: keys and secret already set (use --force to replace them).")
        return 0
    ENV_FILE.write_text(write_values(text, values), encoding="utf-8")
    print("Wrote to backend/.env:", ", ".join(values))
    return 0


if __name__ == "__main__":
    sys.exit(main())
