"""Ponteiros de instruções de agentes e skills do projeto."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "check_agent_instructions", ROOT / "tools" / "check_agent_instructions.py"
)
assert SPEC and SPEC.loader
checker = importlib.util.module_from_spec(SPEC)
sys.modules["check_agent_instructions"] = checker
SPEC.loader.exec_module(checker)

MARKERS = "--cov-fail-under=93 e ruff format --check"


def test_repository_instructions_are_in_sync(capsys: pytest.CaptureFixture) -> None:
    assert checker.main() == 0
    assert "sincronizadas com AGENTS.md" in capsys.readouterr().out


@pytest.fixture
def fake_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    skill = tmp_path / ".agents/skills/streamworks-demo/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text(
        "---\nname: streamworks-demo\ndescription: demo\n---\n", encoding="utf-8"
    )
    (tmp_path / ".claude/skills").mkdir(parents=True)
    (tmp_path / ".claude/skills/streamworks-demo").symlink_to(
        "../../.agents/skills/streamworks-demo"
    )
    (tmp_path / "AGENTS.md").write_text(
        f"{MARKERS}\n.agents/skills/streamworks-demo/SKILL.md\n", encoding="utf-8"
    )
    pointer = tmp_path / "CLAUDE.md"
    pointer.write_text(f"AGENTS.md {MARKERS}\n", encoding="utf-8")
    rule = tmp_path / ".cursor/rules/streamworks.mdc"
    rule.parent.mkdir(parents=True)
    rule.write_text(
        "---\ndescription: x\nalwaysApply: true\n---\nAGENTS.md\n", encoding="utf-8"
    )
    monkeypatch.setattr(checker, "ROOT", tmp_path)
    monkeypatch.setattr(checker, "CANONICAL", tmp_path / "AGENTS.md")
    monkeypatch.setattr(checker, "POINTERS", (pointer, tmp_path / "GEMINI.md"))
    monkeypatch.setattr(checker, "CURSOR_RULES", rule)
    monkeypatch.setattr(checker, "SKILLS_DIR", tmp_path / ".agents/skills")
    monkeypatch.setattr(checker, "CLAUDE_SKILLS_DIR", tmp_path / ".claude/skills")
    return tmp_path


def test_reports_missing_pointer_markers_and_skill_problems(
    fake_repo: Path, capsys: pytest.CaptureFixture
) -> None:
    assert checker.main() == 1
    assert "GEMINI.md: ponteiro ausente" in capsys.readouterr().err

    (fake_repo / "GEMINI.md").write_text("sem nada\n", encoding="utf-8")
    (fake_repo / "AGENTS.md").write_text(MARKERS + "\n", encoding="utf-8")
    (fake_repo / ".claude/skills/streamworks-demo").unlink()
    other = fake_repo / ".agents/skills/streamworks-outra/SKILL.md"
    other.parent.mkdir()
    other.write_text("---\nname: streamworks-outra\n---\n", encoding="utf-8")
    (fake_repo / ".agents/skills/streamworks-sem/").mkdir()
    (fake_repo / ".agents/skills/streamworks-sem/SKILL.md").write_text("x\n")

    assert checker.main() == 1
    err = capsys.readouterr().err
    assert "GEMINI.md: não referencia AGENTS.md" in err
    assert "GEMINI.md: marcador crítico ausente: --cov-fail-under=93" in err
    assert "AGENTS.md: não cita .agents/skills/streamworks-demo/SKILL.md" in err
    assert ".claude/skills/streamworks-demo: precisa ser link" in err
    assert "streamworks-outra/SKILL.md: frontmatter sem description" in err
    assert "streamworks-sem/SKILL.md: frontmatter sem 'name: streamworks-sem'" in err


def test_cursor_rule_frontmatter_is_required(
    fake_repo: Path, capsys: pytest.CaptureFixture
) -> None:
    (fake_repo / "GEMINI.md").write_text(f"AGENTS.md {MARKERS}\n", encoding="utf-8")
    rule = fake_repo / ".cursor/rules/streamworks.mdc"
    assert checker.main() == 0
    capsys.readouterr()

    rule.write_text("---\ndescription: x\n---\nsem ponteiro\n", encoding="utf-8")
    assert checker.main() == 1
    err = capsys.readouterr().err
    assert "frontmatter sem alwaysApply:" in err
    assert "não referencia AGENTS.md" in err

    rule.write_text("sem frontmatter\n", encoding="utf-8")
    assert checker.main() == 1
    assert "frontmatter YAML ausente" in capsys.readouterr().err

    rule.write_text("---\nsem fim\n", encoding="utf-8")
    assert checker.main() == 1
    assert "frontmatter malformado" in capsys.readouterr().err

    (fake_repo / "AGENTS.md").write_text(
        ".agents/skills/streamworks-demo/SKILL.md\n", encoding="utf-8"
    )
    rule.unlink()
    assert checker.main() == 1
    err = capsys.readouterr().err
    assert "AGENTS.md: marcador ausente: --cov-fail-under=93" in err
    assert "streamworks.mdc: regra ausente" in err


def test_unreadable_canonical_stops_check(fake_repo: Path):
    (fake_repo / "AGENTS.md").unlink()
    with pytest.raises(SystemExit, match="não foi possível ler .*AGENTS.md"):
        checker.main()
