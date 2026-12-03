"""Validador do planejamento em ``.tasks/`` (tools/tasks_check.py)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "tools" / "tasks_check.py"
SPEC = importlib.util.spec_from_file_location("tasks_check", MODULE)
assert SPEC and SPEC.loader
tasks_check = importlib.util.module_from_spec(SPEC)
sys.modules["tasks_check"] = tasks_check
SPEC.loader.exec_module(tasks_check)

SCHEMA = json.loads((ROOT / ".tasks" / "task.schema.json").read_text(encoding="utf-8"))


def _task(
    tid: str,
    status: str = "To Do",
    *,
    extra: str = "",
    body: str = "## Descrição\n\nTexto.\n",
) -> str:
    return (
        f'---\nid: {tid}\ntitle: "Tarefa {tid}"\nstatus: {status}\n'
        f"assignee: dev\npriority: High\n{extra}---\n\n{body}"
    )


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    tasks = tmp_path / ".tasks"
    (tasks / "testing").mkdir(parents=True)
    (tasks / "sprints").mkdir()
    (tasks / "task.schema.json").write_text(json.dumps(SCHEMA), encoding="utf-8")
    (tasks / "ROADMAP.md").write_text(
        "# Roadmap\n\n<!-- board:begin progress -->\n<!-- board:end progress -->\n\n"
        "## M1 — Primeiro marco\n",
        encoding="utf-8",
    )
    (tasks / "sprints" / "S01.md").write_text(
        "# Sprint S01 — 2026-12-03 a 2026-12-16\n\n"
        "<!-- board:begin board -->\n<!-- board:end board -->\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(tasks_check, "ROOT", tmp_path)
    monkeypatch.setattr(tasks_check, "TASKS_DIR", tasks)
    return tasks


def _write(repo: Path, name: str, text: str) -> Path:
    path = repo / "testing" / name
    path.write_text(text, encoding="utf-8")
    return path


def test_sync_generates_boards_and_epic_checklist_then_check_passes(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    epic = _write(
        repo,
        "COV-00-epic.md",
        _task(
            "COV-00",
            "In Progress",
            extra="milestone: M1\nsprint: S01\ntags: [epic]\n",
            body="## Passos\n\n- [ ] [COV-01](COV-01-a.md): a\n- [x] [COV-02](COV-02-b.md): b\n",
        ),
    )
    _write(
        repo,
        "COV-01-a.md",
        _task("COV-01", "Done", extra="parent: COV-00\nmilestone: M1\nsprint: S01\n"),
    )
    _write(
        repo,
        "COV-02-b.md",
        _task(
            "COV-02",
            "In Progress",
            extra="parent: COV-00\nmilestone: M1\nsprint: S01\n",
            body="- [x] feito\n- [ ] falta\n",
        ),
    )

    assert tasks_check.main(["check"]) == 1
    stale = capsys.readouterr().out
    assert "checklist de COV-01 deve ser [x]" in stale
    assert "checklist de COV-02 deve ser [ ]" in stale
    assert "quadro desatualizado" in stale

    assert tasks_check.main(["sync"]) == 0
    assert tasks_check.main(["check"]) == 0
    assert "tarefas ok: 3 tarefa(s)" in capsys.readouterr().out

    epic_text = epic.read_text(encoding="utf-8")
    assert "- [x] [COV-01](COV-01-a.md): a" in epic_text
    assert "- [ ] [COV-02](COV-02-b.md): b" in epic_text
    sprint = (repo / "sprints" / "S01.md").read_text(encoding="utf-8")
    assert "Progresso: **1/3 Done (33%)** · 2 In Progress · 0 To Do" in sprint
    # Em andamento primeiro; link relativo à pasta do sprint; checklist contado.
    rows = [line for line in sprint.splitlines() if line.startswith("| [COV")]
    assert rows[0].startswith("| [COV-00](../testing/COV-00-epic.md)")
    assert "| In Progress | High | 1/2 |" in rows[1]
    roadmap = (repo / "ROADMAP.md").read_text(encoding="utf-8")
    assert "| M1 — Primeiro marco | 1 | 2 | 0 | 33% |" in roadmap
    assert (
        "| [S01](sprints/S01.md) | 2026-12-03 a 2026-12-16 | 1/3 | 2 | 33% |" in roadmap
    )


def test_check_reports_schema_reference_and_wip_errors(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(repo, "COV-01-a.md", _task("COV-01", "Doing", extra="parent: COV-99\n"))
    _write(repo, "COV-02-b.md", _task("COV-03", extra="sprint: S07\nfoo: bar\n"))
    _write(repo, "COV-04-c.md", "sem front matter\n")
    _write(repo, "COV-05-d.md", "---\nlinha quebrada\n---\n")
    for tid in ("COV-06", "COV-07", "COV-08"):
        _write(repo, f"{tid}-x.md", _task(tid, "In Progress", extra="sprint: S01\n"))
    _write(
        repo,
        "COV-09-y.md",
        _task("COV-09", extra="related_tasks: [COV-77]\ntags: solto\n"),
    )
    _write(repo, "COV-10-z.md", _task("COV-10", extra="parent: COV-09\n"))

    assert tasks_check.main(["check"]) == 1
    out = capsys.readouterr().out
    assert "status='Doing' fora de" in out
    assert "parent COV-99 não existe" in out
    assert "nome do arquivo deve começar com 'COV-03-'" in out
    assert "sprint S07 sem .tasks/sprints/S07.md" in out
    assert "campo desconhecido: foo" in out
    assert "COV-04-c.md: sem front matter" in out
    assert "linha sem ':' no front matter" in out
    assert "S01: WIP 3 > 2: COV-06, COV-07, COV-08" in out
    assert "related_tasks COV-77 não existe" in out
    assert "tags deve ser lista" in out
    assert "filho COV-10 fora do checklist do épico" in out


def test_duplicate_ids_and_list_filters(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(repo, "COV-01-a.md", _task("COV-01", extra="milestone: M1\n"))
    _write(repo, "COV-01-b.md", _task("COV-01", "Done", extra="milestone: M2\n"))

    assert tasks_check.main(["check"]) == 1
    assert "id COV-01 repetido" in capsys.readouterr().out

    assert tasks_check.main(["list", "--milestone", "M2"]) == 0
    listed = capsys.readouterr().out.splitlines()
    assert len(listed) == 1
    assert listed[0].startswith("Done")


def test_schema_rejects_bad_formats() -> None:
    errors = tasks_check.validate_schema(
        {
            "id": "cov1",
            "title": "x",
            "status": "To Do",
            "assignee": "a",
            "priority": "High",
            "sprint": ["S01"],
            "related_tasks": ["nope"],
        },
        SCHEMA,
    )
    assert "id='cov1' não casa com ^[A-Z]+-[0-9]+$" in errors
    assert "title com menos de 5 caracteres" in errors
    assert "sprint não pode ser lista" in errors
    assert any(e.startswith("related_tasks='nope'") for e in errors)


def test_repository_planning_is_consistent() -> None:
    # O próprio .tasks/ versionado precisa passar: é o que o CI confere.
    assert tasks_check.run("check", {}) == 0
