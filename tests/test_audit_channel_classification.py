"""Auditoria de classificação (tools/audit_channel_classification.py)."""

from __future__ import annotations

import json

import pytest
from pathlib import Path

from tools import audit_channel_classification as audit


def _group(key, *, brand="", titles=("x",), group_raw="", sports=(), name=None):
    return {
        "key": key,
        "display_name": name or key.title(),
        "brand": brand or key,
        "sports": list(sports),
        "group": "",
        "variant_count": len(titles),
        "variants": [
            {"title": title, "group": "", "group_raw": group_raw} for title in titles
        ],
    }


def test_audit_reports_each_finding() -> None:
    premiere = _group("PREMIERE4", brand="PREMIERE", titles=("PREMIERE 4",))
    cornhole = _group("CORNHOLETV", name="Cornhole TV")
    dirty = _group("SPORTV3", brand="SPORTV 3 🇧🇷", titles=("SporTV 3",))
    hoop = _group("HOOPTV", name="Hoop TV", group_raw="Sports")
    radio = _group(
        "RADIOESPN",
        titles=("ESPN",),
        group_raw="Radio · United States",
        name="Rádio ESPN",
    )
    all_groups = [premiere, cornhole, dirty, hoop, radio]
    shelves = {"esportes": [cornhole, dirty, radio], "todos": [premiere, hoop]}
    report = audit.audit(all_groups, shelves)
    keys = {name: [card["key"] for card in items] for name, items in report.items()}
    assert keys["family_outside_shelf"] == ["PREMIERE4"]
    assert keys["sports_without_signal"] == ["CORNHOLETV"]
    assert keys["dirty_brands"] == ["SPORTV3"]
    assert keys["sports_only_in_todos"] == ["HOOPTV"]
    assert keys["radios_on_blocked_shelves"] == ["RADIOESPN"]
    text = audit.format_report(report, limit=5)
    assert "== family_outside_shelf: 1" in text
    assert "premiere" in text


def test_main_writes_json_and_fails_on_request(monkeypatch, tmp_path: Path) -> None:
    class Store:
        _all_channel_groups = [_group("PREMIERE4", brand="PREMIERE")]
        _by_category_groups: dict = {}

    monkeypatch.setattr(audit, "load_store", lambda _playlist, _profiles: Store())
    out = tmp_path / "r.json"
    args = ["--playlist", str(tmp_path / "f.m3u"), "--json", str(out)]
    assert audit.main(args) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["family_outside_shelf"]
    assert audit.main([*args, "--fail-on", "family_outside_shelf"]) == 1


# ── Auditoria sobre o índice único (CAT-03) ─────────────────────────────────

import channel_index  # noqa: E402
import control_room_overview as overview  # noqa: E402
import control_room_server as crs  # noqa: E402

REPO = Path(__file__).resolve().parents[1]


def _index_card(key: str, name: str, genre: str, titles: list[str]) -> dict:
    return {
        "key": key,
        "name": name,
        "brand": name.upper(),
        "genre": genre,
        "sports": [],
        "adult": False,
        "logo": "",
        "logo_candidates": [],
        "variants": [
            {"id": f"{key}{n}", "title": t, "url": f"https://tv.test/{key}{n}"}
            for n, t in enumerate(titles)
        ],
    }


def _keyword_profiles(*profiles: dict) -> list[tuple[str, dict]]:
    return crs._thematic_keyword_profiles(list(profiles))


def test_index_audit_flags_family_outside_genre_and_noisy_keywords() -> None:
    cards = [
        ci_card
        for ci_card in (
            channel_index.Card(
                **_index_card("SPORTV3", "SporTV 3", "outros", ["SporTV 3"])
            ),
            channel_index.Card(
                **_index_card("SPORTV", "SporTV", "esportes", ["SporTV"])
            ),
            channel_index.Card(
                **_index_card("RADIOX", "Rádio X", "radio", ["Rádio X"])
            ),
            *(
                channel_index.Card(
                    **_index_card(
                        f"CULT{n}", f"TV Cultura {n}", "abertos", [f"TV Cultura {n}"]
                    )
                )
                for n in range(7)
            ),
            channel_index.Card(
                **_index_card("NEWS1", "Cultura News", "noticias", ["x"])
            ),
            channel_index.Card(**_index_card("OUT1", "Cultura Livre", "outros", ["x"])),
        )
    ]
    profiles = _keyword_profiles(
        {"slug": "news-and-docs", "include": ["news", "cultura"], "sources": ["br-a"]}
    )
    report = audit.audit_index(cards, profiles, threshold=5)
    families = report["index_family_outside_genre"]
    assert [item["key"] for item in families] == ["SPORTV3"]
    assert families[0]["expected"] == "esportes" and families[0]["family"] == "sportv"
    keywords = report["keyword_cross_category"]
    # "cultura" pega 7 cards de Abertos (acima de 5); o card de Notícias e o
    # sem categoria não contam. "news" não passa do limite.
    assert keywords == [
        {
            "keyword": "cultura",
            "profile": "news-and-docs",
            "category": "noticias",
            "cards": 7,
            "genres": {"abertos": 7},
            "examples": [f"TV Cultura {n}" for n in range(5)],
        }
    ]
    assert (
        audit.audit_index(cards, profiles, threshold=7)["keyword_cross_category"] == []
    )


def test_index_mode_writes_the_report_read_by_the_control_room(
    tmp_path: Path, capsys
) -> None:
    index_path = tmp_path / "channel_index.db"
    channel_index.write(
        index_path,
        [_index_card("SPORTV3", "SporTV 3", "outros", ["SporTV 3"])],
        {"run_id": "run-a"},
    )
    profiles = tmp_path / "profiles.json"
    profiles.write_text("[]", encoding="utf-8")
    out = tmp_path / "data" / "reports" / "classification-audit.json"
    args = ["--index", str(index_path), "--profiles", str(profiles), "--json", str(out)]
    assert audit.main(args) == 0
    assert "índice do run run-a: 1 cards" in capsys.readouterr().out
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["schema"] == audit.REPORT_SCHEMA
    assert report["totals"] == {
        "index_family_outside_genre": 1,
        "keyword_cross_category": 0,
    }
    assert report["total"] == 1 and report["run_id"] == "run-a"
    assert not list(out.parent.glob(".*.tmp"))

    summary = overview.classification_overview(tmp_path)
    assert summary["available"] is True
    assert summary["total"] == 1 and summary["cards"] == 1
    assert summary["families"] == [
        {
            "key": "SPORTV3",
            "family": "sportv",
            "genre": "outros",
            "expected": "esportes",
        }
    ]
    assert overview.operations_overview(tmp_path)["classification"]["total"] == 1

    assert audit.main(["--index", str(tmp_path / "x.db")]) == 2
    assert "índice ausente" in capsys.readouterr().err


def test_classification_overview_survives_missing_or_bad_reports(
    tmp_path: Path,
) -> None:
    assert overview.classification_overview(tmp_path) == {"available": False}
    path = tmp_path / overview.CLASSIFICATION_REPORT
    path.parent.mkdir(parents=True)
    path.write_text("{", encoding="utf-8")
    assert overview.classification_overview(tmp_path) == {"available": False}
    path.write_text("[]", encoding="utf-8")
    assert overview.classification_overview(tmp_path) == {"available": False}
    path.write_text(
        json.dumps(
            {
                "total": "x",
                "totals": [],
                "findings": {"keyword_cross_category": [{"keyword": "bbc"}, "lixo"]},
            }
        ),
        encoding="utf-8",
    )
    summary = overview.classification_overview(tmp_path)
    assert summary["total"] == 0 and summary["totals"] == {}
    assert summary["keywords"] == [{"keyword": "bbc", "profile": "", "cards": 0}]


def test_example_profiles_keep_known_channels_on_the_right_shelf() -> None:
    """Critério da CAT-03 sobre os perfis de exemplo de ``config/``."""
    profiles = json.loads((REPO / "config" / "profiles.json").read_text("utf-8"))
    keyword_profiles = crs._thematic_keyword_profiles(profiles)
    # Só a palavra genérica é proibida: "Documentários" continua casando o
    # perfil news-and-docs de propósito (no catálogo antigo, documentário fica
    # na prateleira de Notícias; o índice separa pelo grupo da fonte).
    cases = {
        # (título, grupo): prateleiras proibidas
        ("Animal Planet", "Cultura"): {"noticias"},
        ("Animal Planet", "Entretenimento"): {"noticias"},
        ("TV Cultura", "Abertos"): {"noticias"},
        ("BBC History", "Entretenimento"): {"noticias"},
        ("BBC Earth", "Natureza"): {"noticias"},
        ("Netflix Originals", "VIDAA"): {"religiosos"},
        ("Canal Qualquer", "VIDAA TV"): {"religiosos"},
    }
    for (title, group), forbidden in cases.items():
        channel = {"title": title, "group": group, "source": "br-a"}
        shelves = {
            category
            for category, profile in keyword_profiles
            if crs._profile_matches_channel(channel, profile)
        }
        assert not shelves & forbidden, (title, group, shelves)
    # As palavras trocadas continuam achando o canal certo.
    rede_vida = {"title": "Rede Vida HD", "group": "Religiosos", "source": "br-a"}
    bbc_news = {"title": "BBC News", "group": "News", "source": "br-a"}
    assert "religiosos" in {
        c for c, p in keyword_profiles if crs._profile_matches_channel(rede_vida, p)
    }
    assert "noticias" in {
        c for c, p in keyword_profiles if crs._profile_matches_channel(bbc_news, p)
    }


def test_index_report_carries_pipeline_genre_agreement(tmp_path: Path, capsys) -> None:
    # CAT-04: o relatório de cada run traz a concordância do gênero do pipeline.
    index_path = tmp_path / "channel_index.db"
    matrix = {"esportes": {"esportes": 19, "filmes": 1}, "ciencia": {"radio": 4}}
    channel_index.write(
        index_path,
        [_index_card("SPORTV", "SporTV", "esportes", ["SporTV"])],
        {"run_id": "run-g", "genre_agreement": json.dumps(matrix)},
    )
    profiles = tmp_path / "profiles.json"
    profiles.write_text("[]", encoding="utf-8")
    out = tmp_path / "audit.json"
    args = ["--index", str(index_path), "--profiles", str(profiles), "--json", str(out)]
    assert audit.main(args) == 0
    printed = capsys.readouterr().out
    assert "gênero do pipeline × índice (temáticas): 95.0%" in printed
    assert "esportes" in printed and "de 20 URLs" in printed
    agreement = json.loads(out.read_text(encoding="utf-8"))["pipeline_agreement"]
    assert agreement["thematic_ratio"] == 0.95
    assert agreement["categories"]["ciencia"]["mismatches"] == {"radio": 4}


@pytest.mark.parametrize(
    "meta",
    [None, {}, {"genre_agreement": "{"}, {"genre_agreement": '{"x": 1}'}],
)
def test_pipeline_agreement_tolerates_old_or_bad_meta(meta) -> None:
    # Índice de antes da CAT-04 (sem a matriz) ou corrompido: sem a seção.
    assert audit.pipeline_agreement(meta) is None
