"""Histórico e regressão do benchmark noturno do app Android (UX-10)."""

from __future__ import annotations

import importlib.util
import io
import json
import zipfile
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

MODULE = (
    Path(__file__).resolve().parents[1]
    / "tools"
    / "ci"
    / "android_benchmark_history.py"
)
SPEC = importlib.util.spec_from_file_location("android_benchmark_history", MODULE)
assert SPEC and SPEC.loader
history = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(history)

Run = dict[str, Any]


def _run(run_id: int, cold: float = 1000.0, scroll: float = 9.0, **extra: Any) -> Run:
    return {
        "run_id": str(run_id),
        "date": "2026-12-29 06:27",
        "sha": "a" * 40,
        "cpu": "CPU de teste",
        "cold_start_ms": cold,
        "scroll_cpu_p90_ms": scroll,
        "accepted": True,
        **extra,
    }


def _zip(content: object, name: str = "history.json") -> bytes:
    text = content if isinstance(content, str) else json.dumps(content)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(name, text)
    return buffer.getvalue()


def _broken_deflate() -> bytes:
    """Zip com índice correto e bloco comprimido de um tipo que não existe."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("history.json", json.dumps([_run(1)]))
    content = bytearray(buffer.getvalue())
    content[30 + len("history.json")] = 0xFF
    return bytes(content)


class FakeGitHub:
    """Responde às três rotas usadas; o filtro `--jq` é conferido à parte."""

    def __init__(self, **branches: dict[int, bytes | None]) -> None:
        self.branches = branches
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, *args: str) -> bytes:
        self.calls.append(args)
        path = next(arg for arg in args if arg.startswith("repos/"))
        if path.endswith("/runs"):
            branch = next(a for a in args if a.startswith("branch=")).split("=")[1]
            return "\n".join(map(str, self.branches.get(branch, {}))).encode()
        everything = {k: v for runs in self.branches.values() for k, v in runs.items()}
        if path.endswith("/artifacts"):
            run_id = int(path.split("/")[-2])
            return b"" if everything[run_id] is None else str(run_id).encode()
        content = everything[int(path.split("/")[-2])]
        assert content is not None
        return content


class Workflow:
    """Executa o script como o workflow, uma execução atrás da outra."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.tmp = tmp_path
        self.monkeypatch = monkeypatch
        self.output = tmp_path / "history" / "history.json"

    def __call__(
        self,
        github: FakeGitHub,
        cold: float = 1000.0,
        scroll: float = 9.0,
        run_id: int = 999,
        reset: str = "",
        branch: str = "main",
    ) -> int:
        report = self.tmp / "results" / "aparelho" / "x-benchmarkData.json"
        report.parent.mkdir(parents=True, exist_ok=True)
        cases = [
            {
                "name": "coldStart",
                "metrics": {"timeToInitialDisplayMs": {"median": cold}},
                "sampledMetrics": {},
            },
            {
                "name": "scroll",
                "metrics": {},
                "sampledMetrics": {"frameDurationCpuMs": {"P90": scroll}},
            },
        ]
        report.write_text(json.dumps({"benchmarks": cases}))
        self.output.unlink(missing_ok=True)
        real = history.find_history
        with self.monkeypatch.context() as patch:
            patch.setattr(history, "cpu_model", lambda: "CPU de teste")
            patch.setattr(
                history, "find_history", lambda repo, ref: real(repo, ref, github)
            )
            return history.main(
                ["--results", str(self.tmp / "results"), "--output", str(self.output)]
                + ["--repo", "example/test", "--branch", branch]
                + ["--run-id", str(run_id), "--sha", "b" * 40, "--reset", reset]
            )

    @property
    def runs(self) -> list[Run]:
        runs: list[Run] = json.loads(self.output.read_text())
        return runs

    def series(self, values: list[float], start: list[Run] | None = None) -> list[int]:
        """Códigos de saída; cada execução lê o arquivo que a anterior publicou."""
        saved = start or []
        codes = []
        for value in values:
            github = FakeGitHub(main={1: _zip(saved)} if saved else {})
            codes.append(self(github, cold=value, run_id=1000 + len(saved)))
            saved = self.runs
        return codes


@pytest.fixture
def workflow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Workflow:
    return Workflow(tmp_path, monkeypatch)


def test_first_run_starts_the_history_under_the_ceiling(
    workflow: Workflow, capsys: pytest.CaptureFixture[str]
) -> None:
    assert workflow(FakeGitHub(main={5: None}), cold=5999, scroll=249) == 0
    assert [run["run_id"] for run in workflow.runs] == ["999"]
    assert workflow.runs[0]["accepted"] is True
    captured = capsys.readouterr()
    assert "teto (0 de 5 aceitas)" in captured.out
    assert "| 999 |" in captured.out and "bbbbbbbbb" in captured.out
    assert captured.err == ""


def test_short_history_keeps_only_the_ceiling(workflow: Workflow) -> None:
    short = FakeGitHub(main={1: _zip([_run(n) for n in range(4)])})
    assert workflow(short, cold=5000) == 0
    assert workflow(short, cold=6001) == 1


@pytest.mark.parametrize(
    ("cold", "scroll", "failed"),
    [
        (1649.0, 17.0, None),
        (1651.0, 9.0, "Abertura a frio"),
        (1000.0, 17.2, "CPU por quadro"),
    ],
)
def test_one_step_regression(
    workflow: Workflow,
    capsys: pytest.CaptureFixture[str],
    cold: float,
    scroll: float,
    failed: str | None,
) -> None:
    # Uma noite ruim aceita no meio não afrouxa o limite: é mediana, não média.
    previous = [_run(1), _run(2), _run(3, cold=5000, scroll=200), _run(4), _run(5)]
    code = workflow(FakeGitHub(main={1: _zip(previous)}), cold, scroll)
    captured = capsys.readouterr()
    assert code == (1 if failed else 0)
    # A reprovada fica no histórico, marcada.
    assert [run["accepted"] for run in workflow.runs] == [True] * 5 + [not failed]
    if failed:
        assert f"::error::{failed}" in captured.err
        assert "**regressão**" in captured.out
        assert "**reprovada, fora da conta**" in captured.out


def test_persistent_regression_never_becomes_the_reference(workflow: Workflow) -> None:
    assert workflow.series([1000.0] * 10 + [2000.0] * 30) == [0] * 10 + [1] * 30
    assert len(workflow.runs) == 40
    # E o app corrigido volta a passar sem ninguém mexer no histórico.
    assert workflow.series([1000.0], start=workflow.runs) == [0]


def test_slow_drift_is_measured_against_the_first_accepted_runs(
    workflow: Workflow,
) -> None:
    values = [1000.0 * 1.08**n for n in range(23)]
    codes = workflow.series(values)
    # Cinco primeiras: mediana de 1.166 ms, limite de 1.925 ms.
    assert codes == [0] * 9 + [1] * 14
    # Só pela mediana recente, a décima execução passaria.
    recent = history.statistics.median(values[:9])
    assert values[9] < recent * 1.65


def test_ceiling_applies_even_when_the_reference_is_slow(workflow: Workflow) -> None:
    slow = FakeGitHub(main={1: _zip([_run(n, cold=5500) for n in range(10)])})
    assert workflow(slow, cold=5900) == 0
    assert workflow(slow, cold=6001) == 1


def test_reset_restarts_the_reference_and_is_shown(
    workflow: Workflow, capsys: pytest.CaptureFixture[str]
) -> None:
    old = [_run(n) for n in range(10)] + [_run(10, cold=2000, accepted=False)]
    github = FakeGitHub(main={1: _zip(old)})
    assert workflow(github, cold=2000, run_id=11) == 1
    assert workflow(github, cold=2000, run_id=11, reset=" emulador\n38 | novo ") == 0
    assert workflow.runs[-1]["reset"] == "emulador 38 novo"
    assert len(workflow.runs) == 12, "o recomeço não apaga medição"
    assert "**recomeço**: emulador 38 novo; aceita" in capsys.readouterr().out

    # O patamar novo vale daqui em diante; o antigo não conta mais.
    codes = workflow.series([2000.0] * 14 + [3200.0, 3400.0], start=workflow.runs)
    assert codes == [0] * 15 + [1]
    # A linha do recomeço já saiu da tabela; o aviso embaixo dela continua.
    last = capsys.readouterr().out.rsplit("### Histórico", 1)[1]
    assert "| 11 |" not in last
    assert "A referência recomeçou em" in last
    assert "na execução 11: emulador 38 novo." in last


def test_reset_still_respects_the_ceiling(workflow: Workflow) -> None:
    assert workflow(FakeGitHub(), cold=6001, reset="imagem nova") == 1
    assert workflow.runs[-1]["accepted"] is False


def _without(field: str) -> Run:
    return {key: value for key, value in _run(2).items() if key != field}


INVALID: dict[str, bytes] = {
    "objeto vazio": _zip({}),
    "lista vazia": _zip([]),
    "registro que não é objeto": _zip([_run(1), 3]),
    "sem date": _zip([_run(1), _without("date")]),
    "date fora do formato": _zip([_run(1, date="ontem")]),
    "sem sha": _zip([_without("sha")]),
    "sem accepted": _zip([_without("accepted")]),
    "accepted como número": _zip([_run(1, accepted=1)]),
    "reset vazio": _zip([_run(1, reset="")]),
    "medida como texto": _zip([_run(1, cold="1000")]),  # type: ignore[arg-type]
    "medida booleana": _zip([_run(1, cold=True)]),
    "medida NaN": _zip([_run(1, cold=float("nan"))]),
    "medida infinita": _zip([_run(1, scroll=float("inf"))]),
    "medida zerada": _zip([_run(1, cold=0)]),
    "medida negativa": _zip([_run(1, scroll=-1)]),
    "execução repetida": _zip([_run(1), _run(1)]),
    "JSON truncado": _zip(json.dumps([_run(1)])[:-9]),
    "zip sem o arquivo": _zip([_run(1)], name="outro.json"),
    "zip truncado": _zip([_run(1)])[:40],
    "bloco comprimido corrompido": _broken_deflate(),
    "número que não cabe em float": _zip([_run(1, cold=10**400)]),
}


@pytest.mark.parametrize("content", INVALID.values(), ids=INVALID.keys())
def test_invalid_history_falls_back_to_the_previous_valid_one(
    workflow: Workflow, capsys: pytest.CaptureFixture[str], content: bytes
) -> None:
    good = _zip([_run(n) for n in range(5)])
    assert workflow(FakeGitHub(main={8: content, 7: good}), cold=1700) == 1
    assert [run["run_id"] for run in workflow.runs] == ["0", "1", "2", "3", "4", "999"]
    assert "::warning::histórico da execução 8:" in capsys.readouterr().err


@pytest.mark.parametrize("content", INVALID.values(), ids=INVALID.keys())
def test_only_invalid_history_stops_until_an_explicit_reset(
    workflow: Workflow, capsys: pytest.CaptureFixture[str], content: bytes
) -> None:
    github = FakeGitHub(main={8: content})
    assert workflow(github) == 2
    assert not workflow.output.exists(), "nada novo para o upload publicar"
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "::error::Há histórico publicado e nenhum é válido" in captured.err

    assert workflow(github, reset="histórico corrompido") == 0
    assert [run["run_id"] for run in workflow.runs] == ["999"]


def test_nothing_is_written_when_the_table_fails(
    workflow: Workflow, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(runs: list[Run]) -> list[str]:
        raise KeyError("date")

    monkeypatch.setattr(history, "history_table", broken)
    with pytest.raises(KeyError):
        workflow(FakeGitHub())
    assert not workflow.output.exists()


@pytest.mark.parametrize("value", [0, -1, float("nan"), float("inf"), "1000", None])
def test_run_without_measurement_never_enters_the_history(
    workflow: Workflow, value: Any
) -> None:
    with pytest.raises(ValueError, match="sem medição"):
        workflow(FakeGitHub(), cold=value)
    assert not workflow.output.exists()


def test_rerun_replaces_its_own_entry(workflow: Workflow) -> None:
    github = FakeGitHub(main={1: _zip([_run(98), _run(99, cold=1)])})
    assert workflow(github, cold=1000, run_id=99) == 0
    assert [(r["run_id"], r["cold_start_ms"]) for r in workflow.runs] == [
        ("98", 1000),
        ("99", 1000),
    ]


def test_branch_prefers_its_own_history_and_main_never_reads_a_branch() -> None:
    github = FakeGitHub(
        ramo={9: None, 8: _zip([_run(8)])}, main={7: _zip([_run(7)])}, novo={}
    )

    def found(branch: str) -> list[str]:
        runs, problems = history.find_history("example/test", branch, github)
        assert problems == []
        return [run["run_id"] for run in runs]

    assert found("ramo") == ["8"]
    assert found("novo") == ["7"]
    github.calls.clear()
    assert found("main") == ["7"]
    assert not any("branch=ramo" in call for call in github.calls)


def test_search_covers_every_page_of_this_workflow_only() -> None:
    github = FakeGitHub(main={n: None for n in range(250, 0, -1)})
    today = datetime(2026, 12, 29)
    assert history.find_history("example/test", "main", github, today) == ([], [])
    listing = github.calls[0]
    assert "--paginate" in listing
    assert "repos/example/test/actions/workflows/android-benchmark.yml/runs" in listing
    # Concluída inclui a reprovada por regressão.
    assert "status=completed" in listing
    assert "created=>=2026-09-30" in listing
    assert len(github.calls) == 1 + 250


def _jq(program: str, data: object) -> str:
    import subprocess

    return subprocess.run(
        ["jq", "-r", program], input=json.dumps(data), text=True, check=True,
        stdout=subprocess.PIPE,
    ).stdout.strip()  # fmt: skip


def test_filters_drop_forks_and_expired_artifacts() -> None:
    github = FakeGitHub(main={1: _zip([_run(1)])})
    history.find_history("example/test", "main", github)
    programs = [call[call.index("--jq") + 1] for call in github.calls[:2]]
    runs = [
        {"id": 3, "repository": {"id": 1}, "head_repository": {"id": 2}},
        {"id": 2, "repository": {"id": 1}, "head_repository": None},
        {"id": 1, "repository": {"id": 1}, "head_repository": {"id": 1}},
    ]
    assert _jq(programs[0], {"workflow_runs": runs}) == "1"
    artifacts = [
        {"id": 11, "expired": False, "created_at": "2026-12-29T02:00:00Z"},
        {"id": 12, "expired": True, "created_at": "2026-12-29T03:00:00Z"},
        {"id": 10, "expired": False, "created_at": "2026-12-29T01:00:00Z"},
    ]
    assert _jq(programs[1], {"artifacts": artifacts}) == "11"
    assert _jq(programs[1], {"artifacts": []}) == ""


def test_github_failure_is_not_mistaken_for_an_empty_history(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    gh = tmp_path / "gh"
    gh.write_text('#!/bin/sh\n[ "$2" = ok ] && printf conteúdo && exit 0\nexit 1\n')
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    assert history.gh_api("ok").decode() == "conteúdo"
    with pytest.raises(history.subprocess.CalledProcessError):
        history.find_history("example/test", "main")


def test_cpu_model_is_read_from_cpuinfo(tmp_path: Path) -> None:
    cpu_model: Callable[[Path], str] = history.cpu_model
    cpuinfo = tmp_path / "cpuinfo"
    cpuinfo.write_text("processor\t: 0\nmodel name\t: CPU X: 2 GHz\n")
    assert cpu_model(cpuinfo) == "CPU X: 2 GHz"
    cpuinfo.write_text("processor\t: 0\n")
    assert cpu_model(cpuinfo) == "?"
