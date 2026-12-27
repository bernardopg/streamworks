"""O teto pedido precisa valer no cgroup, inclusive quando o Compose muda."""

import pytest

from tools.ci import pipeline_scale as scale


def test_cgroup_contract(tmp_path, monkeypatch):
    monkeypatch.setattr(scale, "CGROUP", tmp_path)
    (tmp_path / "memory.max").write_text("536870912")
    (tmp_path / "memory.swap.max").write_text("0")
    scale.check_limits(512)
    with pytest.raises(RuntimeError, match="memory.max"):
        scale.check_limits(256)
    (tmp_path / "memory.swap.max").write_text("max")
    with pytest.raises(RuntimeError, match="memory.swap.max"):
        scale.check_limits(512)


def test_mismatched_limit_stops_before_preparation(tmp_path, monkeypatch):
    import sys

    monkeypatch.setattr(scale, "CGROUP", tmp_path)
    monkeypatch.setattr(scale, "WORK", tmp_path)
    monkeypatch.setattr(
        sys, "argv", ["pipeline_scale.py", "prepare", "--memory-mib", "512"]
    )
    (tmp_path / "memory.max").write_text("max")
    with pytest.raises(RuntimeError, match="memory.max"):
        scale.main()
    assert not (tmp_path / "report.jsonl").exists()
