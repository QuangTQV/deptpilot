"""Write a throwaway .env from .env.example with random secrets (CI and fresh clones).

Every value that is empty or starts with ``change-me`` gets a random one; LLM settings
stay empty so the stack runs on the offline FakeProvider. Refuses to overwrite .env.
"""

from __future__ import annotations

import base64
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_PREFIXES = ("LLM_", "LOCAL_LLM_", "REMOTE_LLM_")


def value_for(key: str) -> str:
    if key == "FIELD_ENCRYPTION_KEY":
        return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    return secrets.token_urlsafe(24)


def main() -> int:
    target = ROOT / ".env"
    if target.exists():
        print(".env already exists; not overwriting", file=sys.stderr)
        return 1
    lines = []
    for line in (ROOT / ".env.example").read_text().splitlines():
        if line and not line.startswith("#") and "=" in line:
            key, _, current = line.partition("=")
            if not key.startswith(SKIP_PREFIXES) and (
                not current or current.startswith("change-me")
            ):
                line = f"{key}={value_for(key)}"
        lines.append(line)
    target.write_text("\n".join(lines) + "\n")
    target.chmod(0o600)
    print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
