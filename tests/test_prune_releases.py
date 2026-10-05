from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "tools/ci"))

import prune_releases  # noqa: E402


def test_prune_keeps_newest_releases_and_their_packages() -> None:
    releases = [
        {"tag_name": "v1.10.0", "released_at": "2026-09-26T00:00:00Z"},
        {"tag_name": "v1.11.0", "released_at": "2026-10-01T00:00:00Z"},
        {"tag_name": "v1.9.0", "released_at": "2026-09-20T00:00:00Z"},
    ]
    packages = [
        {"id": 9, "version": "v1.9.0"},
        {"id": 10, "version": "v1.10.0"},
        {"id": 11, "version": "v1.11.0"},
    ]
    calls: list[tuple[str, str]] = []

    def fake(method: str, path: str):
        calls.append((method, path))
        if method == "GET":
            return releases if "/releases" in path else packages
        if path.endswith("/packages/9"):
            raise OSError("403")
        return None

    rc = prune_releases.prune("g/p", 2, "streamworks", False, call=fake)

    deletes = [path for method, path in calls if method == "DELETE"]
    assert deletes == ["/projects/g%2Fp/packages/9", "/projects/g%2Fp/releases/v1.9.0"]
    assert rc == 1  # falha parcial não passa despercebida

    calls.clear()
    assert prune_releases.prune("g/p", 1, "streamworks", True, call=fake) == 0
    assert all(method == "GET" for method, _ in calls)
