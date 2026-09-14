#!/usr/bin/env python3
"""Idempotency guard for expensive full-validations."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path


def input_fingerprint(root: Path, preset: str = "balanced") -> str:
    """Hash code and non-secret source configuration that determine a full run."""
    candidates = [root / "streamworks"]
    candidates.extend(sorted((root / "src").glob("*.py")))
    candidates.extend(sorted((root / "tools" / "ci").glob("*.py")))
    candidates.extend(sorted((root / "tools" / "ci").glob("*.sh")))
    candidates.extend(sorted((root / "deploy" / "docker").rglob("*")))
    candidates.extend(sorted((root / "config").glob("*.txt")))
    candidates.extend(sorted((root / "config").glob("*.json")))
    # Values are only hashed, never written to the state or logs.
    candidates.append(root / ".env")
    digest = hashlib.sha256()
    digest.update(preset.encode())
    for path in candidates:
        if not path.is_file():
            continue
        relative = path.relative_to(root).as_posix().encode()
        digest.update(len(relative).to_bytes(4, "big"))
        digest.update(relative)
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    return digest.hexdigest()


def should_skip(
    state_path: Path, fingerprint: str, cooldown_seconds: int, now: float | None = None
) -> bool:
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
        completed_at = float(state["completed_epoch"])
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return False
    instant = time.time() if now is None else now
    return (
        state.get("fingerprint") == fingerprint
        and instant - completed_at < cooldown_seconds
    )


def record_success(state_path: Path, fingerprint: str, preset: str) -> None:
    payload = {
        "status": "completed",
        "fingerprint": fingerprint,
        "preset": preset,
        "completed_epoch": time.time(),
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }
    state_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = state_path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(temporary, state_path)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("check", "record", "fingerprint"))
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--state", type=Path)
    parser.add_argument("--cooldown", type=int, default=6 * 3600)
    parser.add_argument("--preset", default="balanced")
    args = parser.parse_args()
    fingerprint = input_fingerprint(args.root, preset=args.preset)
    if args.action == "fingerprint":
        print(fingerprint)
        return
    state = args.state or args.root / "data" / "full-validation-state.json"
    if args.action == "check":
        print(fingerprint)
        raise SystemExit(75 if should_skip(state, fingerprint, args.cooldown) else 0)
    record_success(state, fingerprint, args.preset)
    print(fingerprint)


if __name__ == "__main__":
    main()
