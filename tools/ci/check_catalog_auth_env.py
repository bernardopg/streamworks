"""Fail closed before exposing the catalog service through Caddy."""

from __future__ import annotations

import os
import sys


def validate(mode: str, raw_tokens: str) -> str | None:
    if mode.strip().lower() != "required":
        return "IPTV_CATALOG_AUTH_MODE must be required"
    tokens = [token.strip() for token in raw_tokens.split(",") if token.strip()]
    if not tokens:
        return "IPTV_CATALOG_READ_TOKENS must contain at least one token"
    if any(token.lower() in {"replace-me", "changeme"} for token in tokens):
        return "IPTV_CATALOG_READ_TOKENS contains a placeholder"
    if any(len(token) < 32 for token in tokens):
        return "each catalog read token must contain at least 32 characters"
    return None


def main() -> int:
    error = validate(
        os.environ.get("IPTV_CATALOG_AUTH_MODE", ""),
        os.environ.get("IPTV_CATALOG_READ_TOKENS", ""),
    )
    if error:
        print(f"catalog auth configuration refused: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
