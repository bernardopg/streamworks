"""Coletores de cobertura: relatório por componente e catraca de pisos."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(
        name, ROOT / "tools" / "coverage" / f"{name}.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


report = _load("coverage_report")
ratchet = _load("coverage_ratchet")

KT_PACKAGE = "com/streamworks/android"
KT_FILE = f"apps/android/app/src/main/java/{KT_PACKAGE}/MainActivity.kt"


def _lcov(path: Path, records: dict[str, dict[int, int]], branches=None) -> Path:
    lines: list[str] = []
    for source, hits in records.items():
        lines.append(f"SF:{source}")
        for number, count in hits.items():
            lines.append(f"DA:{number},{count}")
        for number, block, branch, taken in (branches or {}).get(source, []):
            lines.append(f"BRDA:{number},{block},{branch},{taken}")
        lines.append("end_of_record")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_component_and_production_rules() -> None:
    assert report.component_of("src/reporting/dashboard/app.js") == "dashboard"
    assert report.component_of("src/control_room_server.py") == "control-room"
    assert report.component_of("src/pipeline.py") == "pipeline"
    assert report.component_of("apps/hub/src/preload/index.ts") == "hub-electron"
    assert report.component_of("apps/hub/src/renderer/src/App.tsx") == "hub-ui"
    assert report.component_of("README.md") is None
    assert not report.is_production("apps/hub/src/renderer/src/main.tsx")
    assert not report.is_production("apps/hub/src/renderer/src/App.test.tsx")
    assert not report.is_production("tools/fuzz/fuzz_m3u.py")
    assert report.is_production("tools/tasks_check.py")


def test_read_lcov_applies_prefix_and_drops_tests_and_foreign_paths(
    tmp_path: Path,
) -> None:
    files: dict[str, object] = {}
    lcov = _lcov(
        tmp_path / "lcov.info",
        {
            "src/renderer/src/App.tsx": {1: 3, 2: 0},
            "src/renderer/src/App.test.tsx": {1: 1},
            "/fora/do/repo.ts": {1: 1},
        },
        {"src/renderer/src/App.tsx": [(1, 0, 0, "2"), (1, 0, 1, "-")]},
    )
    report.read_lcov(lcov, ROOT / "apps/hub", files)
    assert list(files) == ["apps/hub/src/renderer/src/App.tsx"]
    cov = files["apps/hub/src/renderer/src/App.tsx"]
    assert cov.lines == {1: 3, 2: 0}
    assert cov.branches == {(1, "0:0"): 2, (1, "0:1"): 0}


def test_read_jacoco_maps_package_to_kotlin_source(tmp_path: Path) -> None:
    xml = tmp_path / "report.xml"
    xml.write_text(
        f'<report name="app"><package name="{KT_PACKAGE}">'
        '<sourcefile name="MainActivity.kt">'
        '<line nr="10" mi="0" ci="4" mb="1" cb="1"/>'
        '<line nr="11" mi="3" ci="0" mb="0" cb="0"/>'
        "</sourcefile>"
        '<sourcefile name="NaoExiste.kt"><line nr="1" ci="1"/></sourcefile>'
        "</package></report>",
        encoding="utf-8",
    )
    files: dict[str, object] = {}
    report.read_jacoco(xml, files)
    assert list(files) == [KT_FILE]
    assert files[KT_FILE].lines == {10: 1, 11: 0}
    assert sorted(files[KT_FILE].branches.values()) == [0, 1]


def test_estimate_lines_skips_docstrings_comments_and_declarations(
    tmp_path: Path,
) -> None:
    source = tmp_path / "mod.py"
    source.write_text(
        '"""Docstring\nem várias linhas.\n"""\n'
        "import os\n"
        "# comentário\n"
        "\n"
        "VALOR = 1\n"
        "def f():\n"
        "    return VALOR\n"
        ")\n",
        encoding="utf-8",
    )
    assert report.estimate_lines(source) == [7, 8, 9]


def test_site_component_and_astro_estimate(tmp_path: Path) -> None:
    # COV-18: o site entra como componente; `.astro` conta só o código.
    assert report.component_of("site/src/lib/text.ts") == "site"
    assert report.component_of("site/scripts/check-dist.ts") == "site"
    assert report.component_of("site/src/pages/index.astro") == "site"
    assert report.component_of("site/src/styles/global.css") is None
    assert not report.is_production("site/tests/text.test.ts")
    page = tmp_path / "Page.astro"
    page.write_text(
        "---\n"
        "import Base from '../layouts/Base.astro';\n"
        "const title = 'StreamWorks';\n"
        "// comentário\n"
        "---\n"
        "<Base title={title}>\n"
        "  <h1>{title}</h1>\n"
        '  <script src="../scripts/site.ts"></script>\n'
        "  <script>\n"
        "    const n = 1;\n"
        "  </script>\n"
        "  <p>---</p>\n"
        "</Base>\n",
        encoding="utf-8",
    )
    # Frontmatter (sem import nem comentário) e o corpo do <script> inline;
    # a marcação, o <script src> e um "---" no HTML ficam fora.
    assert report.astro_code_lines(page.read_text(encoding="utf-8")) == {2, 3, 4, 10}
    assert report.estimate_lines(page) == [3, 10]


def test_v8_coverage_converts_to_line_lcov(tmp_path: Path) -> None:
    # COV-11: o intervalo mais interno decide a contagem da linha.
    v8 = _load("v8_to_lcov")
    rel = "src/reporting/dashboard/app.js"
    source = (ROOT / rel).read_text(encoding="utf-8")
    lines = report.estimate_lines(ROOT / rel)
    first, second = lines[0], lines[1]
    offsets = [0]
    for text in source.splitlines(keepends=True):
        offsets.append(offsets[-1] + len(text))
    # Script inteiro executado uma vez; um bloco cobrindo a 2ª linha nunca rodou.
    entry = {
        "url": "http://dashboard.test/app.js",
        "source": source,
        "functions": [
            {"ranges": [{"startOffset": 0, "endOffset": len(source), "count": 1}]},
            {
                "ranges": [
                    {
                        "startOffset": offsets[second - 1],
                        "endOffset": offsets[second],
                        "count": 0,
                    }
                ]
            },
        ],
    }
    dumps = tmp_path / "v8"
    dumps.mkdir()
    (dumps / "a.json").write_text(json.dumps([entry]), encoding="utf-8")
    (dumps / "b.json").write_text(
        json.dumps([{"url": "http://x/outro.js", "functions": []}]), encoding="utf-8"
    )
    out = tmp_path / "lcov.info"
    assert v8.main([str(dumps), str(out), rel]) == 0
    text = out.read_text(encoding="utf-8")
    assert f"DA:{first},1" in text and f"DA:{second},0" in text
    assert f"LF:{len(lines)}" in text and f"LH:{len(lines) - 1}" in text
    # Um segundo teste que executou o bloco vence: soma por máximo.
    entry["functions"][1]["ranges"][0]["count"] = 3
    (dumps / "c.json").write_text(json.dumps([entry]), encoding="utf-8")
    assert v8.main([str(dumps), str(out), rel]) == 0
    assert f"DA:{second},3" in out.read_text(encoding="utf-8")
    # Fonte divergente do repositório: falha em vez de contar a linha errada.
    entry["source"] = source + "\n// outro"
    (dumps / "d.json").write_text(json.dumps([entry]), encoding="utf-8")
    with pytest.raises(SystemExit, match="difere"):
        v8.main([str(dumps), str(out), rel])
    assert v8.main([str(dumps)]) == 2
    assert v8.main([str(tmp_path / "vazio"), str(out), rel]) == 1


def _vlq(*fields: int) -> str:
    digits = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
    text = ""
    for field in fields:
        value = (-field << 1) | 1 if field < 0 else field << 1
        while True:
            value, digit = value >> 5, value & 31
            text += digits[digit | (32 if value else 0)]
            if not value:
                break
    return text


def test_e2e_coverage_maps_the_bundle_back_to_the_source(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # COV-12: o pacote minificado volta à linha do fonte pelo source map.
    maps = _load("v8_maps_to_lcov")
    assert maps._vlq(_vlq(0, -1, 16, 1000)) == [0, -1, 16, 1000]
    assets = tmp_path / "assets"
    assets.mkdir()
    rel = "apps/hub/src/renderer/src/lib/format.ts"
    # O "😀" ocupa duas unidades UTF-16, como o V8 e o source map contam.
    bundle = '"😀";a();\nfunction b(){c()}'
    (assets / "app.js").write_text(bundle, encoding="utf-8")
    (assets / "sem-mapa.js").write_text("x()", encoding="utf-8")
    (assets / "app.js.map").write_text(
        json.dumps(
            {
                "sources": [str(ROOT / rel), str(tmp_path / "fora.js")],
                "mappings": ";".join(
                    [
                        # linha 1 (duas vezes: vale a menor coluna do fonte) e um
                        # segmento sem origem
                        ",".join([_vlq(5, 0, 0, 4), _vlq(1, 0, 0, -4), _vlq(1)]),
                        # linhas 2 e 3, e um arquivo de fora do repositório
                        ",".join(
                            [_vlq(0, 0, 1, 0), _vlq(13, 0, 1, 2), _vlq(1, 1, 0, 0)]
                        ),
                    ]
                ),
            }
        ),
        encoding="utf-8",
    )
    # A 2ª linha do pacote começa na unidade 10 (9 da primeira e a quebra).
    assert maps.anchors(assets / "app.js") == [(6, rel, 1), (10, rel, 2), (23, rel, 3)]

    def entry(count: int) -> dict:
        ranges = [(0, 29, 1), (10, 29, count)]
        return {
            "url": "http://127.0.0.1:1/app/assets/app.js?v=1",
            "functions": [
                {"ranges": [{"startOffset": a, "endOffset": b, "count": c}]}
                for a, b, c in ranges
            ],
        }

    dumps = tmp_path / "v8"
    dumps.mkdir()
    out = tmp_path / "saida" / "lcov.info"
    out.parent.mkdir()
    args = [str(dumps), str(assets), str(out)]
    assert maps.main(args) == 1
    assert "nenhuma cobertura V8" in capsys.readouterr().err
    other = {"url": "http://127.0.0.1:1/app/assets/outro.js", "functions": []}
    (dumps / "a.json").write_text(json.dumps([entry(0), other]), encoding="utf-8")
    assert maps.main(args) == 0
    text = out.read_text(encoding="utf-8")
    assert f"SF:{rel}" in text
    assert "DA:1,1" in text and "DA:2,0" in text and "DA:3,0" in text
    summary = (out.parent / "summary.md").read_text(encoding="utf-8")
    assert "1/3 linhas do renderer executadas (33.3%) por 1 testes" in summary
    assert "| `lib/format.ts` | 1/3 |" in summary
    # Outro teste chamou a função: a soma é por máximo.
    (dumps / "b.json").write_text(json.dumps([entry(2)]), encoding="utf-8")
    assert maps.main(args) == 0
    assert "DA:3,2" in out.read_text(encoding="utf-8")
    # Posição fora de todo intervalo não conta como executada.
    assert list(maps.counts({"functions": []}, [(3, rel, 1)])) == [(rel, 1, 0)]

    # Build sem source map: falha em vez de publicar 0%.
    (assets / "app.js.map").unlink()
    assert maps.main(args) == 1
    assert "nenhum source map" in capsys.readouterr().err
    assert maps.main([]) == 2


def test_badge_colors_by_threshold() -> None:
    assert report.badge("x", None)["message"] == "sem medição"
    colors = [report.badge("x", v)["color"] for v in (95, 85, 65, 45, 10)]
    assert colors == ["brightgreen", "green", "yellow", "orange", "red"]


def test_main_builds_summary_badges_and_flags_unmeasured_collectors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    # Só o coletor Python rodou: Hub e Android ficam "sem medição", e o
    # arquivo Python que nenhum teste importou entra como descoberto.
    monkeypatch.setattr(
        report,
        "tracked_sources",
        lambda: [
            "src/pipeline.py",
            "tools/tasks_check.py",
            "apps/hub/src/renderer/src/App.tsx",
            "src/reporting/dashboard/app.js",
        ],
    )
    monkeypatch.setenv("GITHUB_SHA", "abc123")
    lcov = _lcov(tmp_path / "python.lcov", {"src/pipeline.py": {1: 1, 2: 1, 3: 0}})
    out = tmp_path / "site"

    assert report.main([str(out), str(lcov)]) == 0

    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    comps = summary["components"]
    assert summary["commit"] == "abc123"
    assert summary["collectors"] == ["python"]
    assert summary["complete"] is False
    assert comps["pipeline"]["lines_covered"] == 2
    assert comps["pipeline"]["lines_total"] == 3
    assert comps["tools"]["lines_covered"] == 0
    assert comps["tools"]["estimated_files"] == 1
    assert comps["hub-ui"]["measured"] is False
    assert comps["hub-ui"]["files"] == 0
    # Desde a COV-11 o dashboard tem coletor próprio: sem ele, "sem medição".
    assert comps["dashboard"]["measured"] is False
    assert comps["dashboard"]["lines_percent"] is None
    md = (out / "summary.md").read_text(encoding="utf-8")
    assert (
        "> Sem medição nesta execução: dashboard, hub-ui, hub-electron, android, site."
        in md
    )
    hub_badge = json.loads((out / "badges/component-hub-ui.json").read_text())
    assert hub_badge["message"] == "sem medição"
    files = json.loads((out / "files.json").read_text(encoding="utf-8"))
    assert files["tools/tasks_check.py"]["estimated"] is True
    merged = (out / "merged.lcov").read_text(encoding="utf-8")
    assert "SF:src/pipeline.py\nDA:1,1\nDA:2,1\nDA:3,0\nLF:3\nLH:2" in merged
    assert "<table" in (out / "index.html").read_text(encoding="utf-8")
    assert "Total medido" in capsys.readouterr().out


def test_main_rejects_missing_arguments_and_reports(tmp_path: Path) -> None:
    assert report.main([str(tmp_path)]) == 2
    assert report.main([str(tmp_path), str(tmp_path / "nada.lcov")]) == 1


def _summary(tmp_path: Path, **components: tuple[float | None, int]) -> Path:
    path = tmp_path / "summary.json"
    path.write_text(
        json.dumps(
            {
                "components": {
                    cid: {
                        "measured": pct is not None,
                        "lines_percent": pct,
                        "lines_total": lines,
                    }
                    for cid, (pct, lines) in components.items()
                }
            }
        ),
        encoding="utf-8",
    )
    return path


def _floors(tmp_path: Path) -> Path:
    path = tmp_path / "floors.json"
    path.write_text(
        json.dumps(
            {
                "components": {
                    "pipeline": {
                        "min_percent": 99.5,
                        "target_percent": 100,
                        "min_lines": 100,
                    },
                    "tools": {"min_percent": 70, "target_percent": 90},
                    "android": {"min_percent": 20, "target_percent": 60},
                },
                "changed_production_lines": {"min_percent": 80},
            }
        ),
        encoding="utf-8",
    )
    return path


def test_ratchet_passes_at_floor_and_skips_unmeasured(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    summary = _summary(tmp_path, pipeline=(99.5, 100), tools=(71.0, 10))
    out = tmp_path / "ratchet.json"
    args = ["check", "--floors", str(_floors(tmp_path)), "--summary", str(summary)]
    assert ratchet.main([*args, "--json-out", str(out)]) == 0
    result = json.loads(out.read_text(encoding="utf-8"))
    assert result["components"]["android"] == {"status": "sem medição"}
    assert result["failures"] == []
    assert "- android: sem medição nesta execução" in capsys.readouterr().out


def test_ratchet_fails_below_floor_and_on_shrunk_denominator(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    summary = _summary(tmp_path, pipeline=(100.0, 90), tools=(69.9, 10))
    args = ["check", "--floors", str(_floors(tmp_path)), "--summary", str(summary)]
    assert ratchet.main(args) == 1
    out = capsys.readouterr().out
    assert "::error::tools: 69.9% < piso 70% (faltam 0.10 pontos; meta 90%)" in out
    assert "::error::pipeline: 90 linhas instrumentadas < mínimo 100" in out


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def test_ratchet_changed_lines_use_git_diff_against_base(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    _git(repo, "init", "-q")
    (repo / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "base")
    base = _git(repo, "rev-parse", "HEAD")
    (repo / "src" / "a.py").write_text("x = 1\ny = 2\nz = 3\nw = 4\n", encoding="utf-8")
    (repo / "src" / "b.py").write_text("sem_lcov = 1\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "mudança")
    monkeypatch.setattr(ratchet, "ROOT", repo)

    assert ratchet.changed_lines(base) == {"src/a.py": {2, 3, 4}, "src/b.py": {1}}

    lcov = _lcov(tmp_path / "merged.lcov", {"src/a.py": {1: 1, 2: 1, 3: 0, 4: 0}})
    summary = _summary(tmp_path, pipeline=(100.0, 100))
    args = [
        "check",
        "--floors",
        str(_floors(tmp_path)),
        "--summary",
        str(summary),
        "--lcov",
        str(lcov),
        "--diff-base",
        base,
    ]
    assert ratchet.main(args) == 1
    out = capsys.readouterr().out
    assert "1/3 (33.33%, mínimo 80.0%)" in out
    assert "::error::linhas de produção alteradas: 33.33% < 80.0% (1/3)" in out

    empty = _lcov(tmp_path / "vazio.lcov", {"src/c.py": {1: 1}})
    args[args.index("--lcov") + 1] = str(empty)
    assert ratchet.main(args) == 0
    assert "nenhuma instrumentada" in capsys.readouterr().out


def test_ratchet_reports_floor_without_instrumented_lines(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    summary = tmp_path / "summary.json"
    summary.write_text(
        json.dumps(
            {"components": {"tools": {"measured": True, "lines_percent": None}}}
        ),
        encoding="utf-8",
    )
    args = ["check", "--floors", str(_floors(tmp_path)), "--summary", str(summary)]
    assert ratchet.main(args) == 1
    assert "sem linhas instrumentadas" in capsys.readouterr().out


def _repo_with_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, files: dict[str, str]
) -> str:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "README").write_text("base\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "base")
    base = _git(repo, "rev-parse", "HEAD")
    for rel, text in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "mudança")
    monkeypatch.setattr(ratchet, "ROOT", repo)
    return base


def test_changed_lines_count_only_eligible_and_instrumented_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    """Android e arquivo estimado não entram; a conta sai por componente."""
    kotlin = f"apps/android/app/src/main/java/{KT_PACKAGE}/Tela.kt"
    base = _repo_with_change(
        tmp_path,
        monkeypatch,
        {
            "src/a.py": "a = 1\nb = 2\n",
            "tools/t.py": "t = 1\n",
            "src/reporting/dashboard/app.js": "x()\n",
            kotlin: "fun a() {}\n",
        },
    )
    lcov = _lcov(
        tmp_path / "merged.lcov",
        {
            "src/a.py": {1: 1, 2: 1},
            "tools/t.py": {1: 0},
            "src/reporting/dashboard/app.js": {1: 0},
            kotlin: {1: 0},
        },
    )
    files = tmp_path / "files.json"
    files.write_text(
        json.dumps(
            {
                "src/a.py": {"estimated": False},
                "tools/t.py": {"estimated": True},
                "src/reporting/dashboard/app.js": {"estimated": True},
            }
        ),
        encoding="utf-8",
    )
    floors = tmp_path / "floors.json"
    floors.write_text(
        json.dumps(
            {
                "components": {},
                "changed_production_lines": {
                    "min_percent": 80,
                    "components": ["pipeline", "tools", "dashboard"],
                },
            }
        ),
        encoding="utf-8",
    )
    out = tmp_path / "ratchet.json"
    args = [
        "check",
        "--skip-floors",
        "--floors",
        str(floors),
        "--lcov",
        str(lcov),
        "--files",
        str(files),
        "--diff-base",
        base,
        "--json-out",
        str(out),
    ]
    assert ratchet.main(args) == 0
    text = capsys.readouterr().out
    assert "2/2 (100.0%, mínimo 80.0%)" in text
    assert "  - pipeline: 2/2" in text
    assert "sem instrumentação nesta execução (fora da conta): 2" in text
    changed = json.loads(out.read_text(encoding="utf-8"))["changed"]
    assert changed["by_component"] == {"pipeline": {"covered": 2, "total": 2}}
    assert changed["unmeasured"] == 2
    assert changed["components"] == ["dashboard", "pipeline", "tools"]
    assert json.loads(out.read_text(encoding="utf-8"))["components"] == {}


def test_check_requires_summary_unless_floors_are_skipped(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    with pytest.raises(SystemExit) as exc:
        ratchet.main(["check", "--floors", str(_floors(tmp_path))])
    assert exc.value.code == 2
    assert "--summary é obrigatório" in capsys.readouterr().err


def _floors_doc(**overrides: object) -> dict:
    doc: dict = {
        "components": {
            "tools": {"min_percent": 77.3, "target_percent": 90, "min_lines": 4606},
            "android": {"min_percent": 22.4, "target_percent": 60, "min_lines": 10},
        },
        "changed_production_lines": {"min_percent": 80.0},
    }
    doc.update(overrides)
    return doc


REASON = "medição mudou de ferramenta e o número antigo não se compara"


def test_lowered_floors_need_a_written_reason() -> None:
    old = _floors_doc()
    assert ratchet.lowered_floors(old, _floors_doc()) == []
    raised = _floors_doc()
    raised["components"]["tools"]["min_percent"] = 79.3
    assert ratchet.lowered_floors(old, raised) == []

    lowered = _floors_doc()
    lowered["components"]["tools"]["min_percent"] = 70
    lowered["components"]["tools"]["min_lines"] = 4000
    problems = ratchet.lowered_floors(old, lowered)
    assert problems == [
        "tools: min_percent desceu de 77.3 para 70 sem lowered_reason "
        "(mínimo 20 caracteres)",
        "tools: min_lines desceu de 4606 para 4000 sem lowered_reason "
        "(mínimo 20 caracteres)",
    ]
    lowered["components"]["tools"]["lowered_reason"] = "curto"
    assert len(ratchet.lowered_floors(old, lowered)) == 2
    lowered["components"]["tools"]["lowered_reason"] = REASON
    assert ratchet.lowered_floors(old, lowered) == []


def test_rule_changes_and_removed_component_need_a_reason() -> None:
    old = _floors_doc()
    new = _floors_doc(
        components={"tools": old["components"]["tools"]},
        changed_production_lines={"min_percent": 70.0, "components": ["tools"]},
    )
    problems = ratchet.lowered_floors(old, new)
    assert problems == [
        "android: componente removido sem lowered_reason (mínimo 20 caracteres)",
        "linhas alteradas: min_percent desceu de 80.0 para 70.0 sem "
        "lowered_reason (mínimo 20 caracteres)",
        "linhas alteradas: android saiu da regra sem lowered_reason "
        "(mínimo 20 caracteres)",
    ]
    new["changed_production_lines"]["lowered_reason"] = REASON
    assert ratchet.lowered_floors(old, new) == []


def test_guard_compares_with_floors_at_base(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    repo = tmp_path / "repo"
    floors = repo / ratchet.FLOORS_PATH
    floors.parent.mkdir(parents=True)
    _git(repo, "init", "-q")
    (repo / "README").write_text("x\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "sem pisos")
    without = _git(repo, "rev-parse", "HEAD")
    floors.write_text(json.dumps(_floors_doc()), encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "pisos")
    base = _git(repo, "rev-parse", "HEAD")
    monkeypatch.setattr(ratchet, "ROOT", repo)

    assert ratchet.main(["guard", "--base", without]) == 0
    assert "nada a comparar" in capsys.readouterr().out
    assert ratchet.main(["guard", "--base", base]) == 0
    assert "nenhum piso desceu" in capsys.readouterr().out

    lowered = _floors_doc()
    lowered["components"]["android"]["min_percent"] = 20
    floors.write_text(json.dumps(lowered), encoding="utf-8")
    assert ratchet.main(["guard", "--base", base]) == 1
    assert "::error::android: min_percent desceu de 22.4 para 20" in (
        capsys.readouterr().out
    )


def test_versioned_floors_cover_every_measured_component() -> None:
    floors = json.loads(
        (ROOT / "tools/coverage/floors.json").read_text(encoding="utf-8")
    )
    known = {cid for cid, *_ in report.COMPONENTS}
    assert set(floors["components"]) <= known
    for cid, floor in floors["components"].items():
        assert floor["min_percent"] <= floor["target_percent"], cid
    rule = floors["changed_production_lines"]
    assert rule["min_percent"] >= 80
    # Todo componente fica dentro da regra das linhas alteradas ou fora dela
    # com o motivo e a tarefa que o traz de volta.
    eligible = set(rule["components"])
    excluded = rule.get("excluded", {})
    assert eligible <= known and not eligible & set(excluded)
    assert eligible | set(excluded) == known
    for cid, why in excluded.items():
        assert "COV-" in why, cid


def test_versioned_floors_pass_the_guard_against_main() -> None:
    """O floors.json do commit atual não desce piso sem motivo."""
    shown = subprocess.run(
        ["git", "show", f"origin/main:{ratchet.FLOORS_PATH}"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if shown.returncode != 0:
        pytest.skip("origin/main indisponível neste checkout")
    current = json.loads((ROOT / ratchet.FLOORS_PATH).read_text(encoding="utf-8"))
    assert ratchet.lowered_floors(json.loads(shown.stdout), current) == []
