"""PIPE-08: o que o usuário encontra, sempre com o denominador ao lado."""

from __future__ import annotations

import contextlib
import json
import sqlite3
from pathlib import Path

import hub_guide
import run_consumption
import run_funnel

RUN = "run-bbb"
NOW = 1_800_000_000.0
HOUR = 3600.0


def _variant(tvg_id: str = "", *, health: str = "ok", source: str = "fonte") -> dict:
    return {"health": health, "tvg_id": tvg_id, "source": source}


def _card(*variants: dict, genre: str = "abertos", logo: str = "l.png") -> dict:
    return {"genre": genre, "logo": logo, "variants": list(variants)}


def _guide(built_at: float = NOW, **programmes: tuple[float, float]):
    """Guia com um programa por canal, em horas a partir de ``NOW``."""
    return hub_guide.GuideSnapshot(
        built_at=built_at,
        programmes={
            channel.replace("_", "."): [
                hub_guide.Programme(NOW + start * HOUR, NOW + stop * HOUR, "Jornal")
            ]
            for channel, (start, stop) in programmes.items()
        },
        aliases={"canaltresbr": "canal.tres.br"},
        errors=[],
    )


def test_a_channel_without_a_working_variant_leaves_the_denominator() -> None:
    section = run_consumption.linear(
        [
            _card(_variant(), _variant()),
            _card(_variant(), _variant(health="falhou"), logo=""),
            _card(_variant(health="falhou")),
            _card(),
        ],
        {},
        None,
        NOW,
    )

    assert section["canais"] == 2
    # A reserva só conta fonte boa: a que falhou não salva ninguém.
    assert section["canais_com_reserva"] == {"n": 1, "de": 2, "pct": 50.0}
    assert section["logos"] == {"canais_com_logo": {"n": 1, "de": 2, "pct": 50.0}}


def test_no_channels_has_no_rate() -> None:
    section = run_consumption.linear([], {}, None, NOW)

    assert section["canais_com_reserva"] == {"n": 0, "de": 0, "pct": None}
    assert section["por_genero"] == {}


def test_logo_losses_name_the_sources_that_lose_most() -> None:
    report = {
        "streams_total": 10,
        "streams_with_accessible_logo": 6,
        "by_source": {
            "boa": {"streams": 3, "accessible": 3},
            "ruim": {"streams": 5, "accessible": 2},
            "media": {"streams": 2, "accessible": 1},
        },
    }

    logos = run_consumption.linear([], report, None, NOW)["logos"]

    assert logos["streams_com_logo_acessivel"] == {"n": 6, "de": 10, "pct": 60.0}
    assert logos["fontes_com_mais_streams_sem_logo"] == [
        {"fonte": "ruim", "sem_logo": 3, "de": 5},
        {"fonte": "media", "sem_logo": 1, "de": 2},
    ]


def test_guide_is_matched_like_the_hub_and_measured_by_hour() -> None:
    section = run_consumption.linear(
        [
            _card(_variant("Canal.Um.BR")),
            _card(_variant("canal.dois.br")),
            # Só a chave casa, como no Hub ("Canal Três.br" → alias).
            _card(_variant("Canal Três.br")),
            _card(_variant("sem.guia.br")),
        ],
        {},
        _guide(
            NOW - 2 * HOUR,
            canal_um_br=(-1, 4),
            canal_dois_br=(5, 7),
            canal_tres_br=(-2, 20),
        ),
        NOW,
    )

    guide = section["guia"]
    assert guide["guia_idade_horas"] == 2.0
    assert guide["canais_com_programacao"] == {"n": 3, "de": 4, "pct": 75.0}
    assert {hour: row["n"] for hour, row in guide["canais_no_ar_por_hora"].items()} == {
        "+0h": 2,
        "+3h": 2,
        "+6h": 2,
        "+9h": 1,
        "+12h": 1,
    }


def test_the_first_source_with_a_guide_speaks_for_the_channel() -> None:
    section = run_consumption.linear(
        [_card(_variant("sem.guia.br"), _variant("canal.um.br"))],
        {},
        _guide(canal_um_br=(-1, 1)),
        NOW,
    )

    assert section["guia"]["canais_com_programacao"]["n"] == 1
    assert section["por_genero"] == {
        "abertos": {"canais": 1, "com_logo": 1, "com_programacao": 1}
    }


def test_radio_stays_out_of_the_guide_denominator() -> None:
    section = run_consumption.linear(
        [
            _card(_variant("canal.um.br")),
            _card(_variant("radio.br"), genre="radio"),
        ],
        {},
        _guide(canal_um_br=(-1, 1)),
        NOW,
    )

    assert section["canais"] == 2
    assert section["guia"]["canais_de_tv"] == 1
    assert section["guia"]["canais_com_programacao"]["pct"] == 100.0


def test_a_tvg_id_made_by_the_pipeline_is_not_an_identity() -> None:
    generated = _variant("Fonte-canal-um", source="Fonte")
    guide = _guide(canal_um_br=(-1, 1))
    guide.aliases["fontecanalum"] = "canal.um.br"
    section = run_consumption.linear([_card(generated)], {}, guide, NOW)["guia"]

    assert section["canais_com_tvg_id_da_fonte"]["n"] == 0
    # Mas o guia pode conhecê-lo pelo nome do canal, e o Hub mostra.
    assert section["canais_com_programacao"]["n"] == 1


def test_a_tvg_id_shared_by_two_channels_is_ambiguous() -> None:
    section = run_consumption.linear(
        [
            # Duas fontes do mesmo canal com o mesmo id: é o normal.
            _card(_variant("globo.br"), _variant("GLOBO.br")),
            _card(_variant("abc"), _variant("")),
            _card(_variant("ABC"), _variant("outro.br")),
        ],
        {},
        None,
        NOW,
    )

    assert section["guia"]["tvg_ids_ambiguos"] == 1
    assert section["guia"]["canais_com_tvg_id_ambiguo"] == {
        "n": 2,
        "de": 3,
        "pct": 66.67,
    }


def test_a_guide_the_server_would_refuse_is_not_measured() -> None:
    cards = [_card(_variant("canal.um.br"))]
    expired = run_consumption.linear(
        cards, {}, _guide(NOW - 12 * HOUR, canal_um_br=(-1, 1)), NOW
    )["guia"]
    # Relógio adiantado de quem montou: idade negativa não é idade.
    future = run_consumption.linear(
        cards, {}, _guide(NOW + HOUR, canal_um_br=(-1, 1)), NOW
    )["guia"]

    assert expired["guia_vencido"] is True
    assert "canais_com_programacao" not in expired
    assert "guia_idade_horas" not in future


def _vod_db(path: Path) -> None:
    with contextlib.closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript(
            """
            CREATE TABLE titles (id TEXT, year INTEGER, genres TEXT, adult INTEGER,
                                 source_count INTEGER, tmdb_id INTEGER);
            CREATE TABLE items (title_id TEXT, logo TEXT);
            CREATE TABLE series (id TEXT, logo TEXT, year INTEGER, genres TEXT,
                                 adult INTEGER);
            INSERT INTO titles VALUES
                ('a', 2001, '["drama"]', 0, 3, 11),
                ('b', NULL, '[]', 0, 1, NULL),
                ('x', 2002, '["drama"]', 1, 9, 12);
            INSERT INTO items VALUES ('a', ''), ('a', 'c.jpg'), ('b', ''),
                                     ('x', 'x.jpg');
            INSERT INTO series VALUES ('s', 's.jpg', NULL, '["drama"]', 0),
                                      ('t', '', 2010, '[]', 0),
                                      ('y', 'y.jpg', 2011, '[]', 1);
            """
        )


def test_vod_counts_titles_without_adult_content(tmp_path: Path) -> None:
    _vod_db(tmp_path / "vod.db")

    section = run_consumption.vod(tmp_path / "vod.db")

    half = {"n": 1, "de": 2, "pct": 50.0}
    assert section == {
        "filmes": {
            "titulos": 2,
            "com_capa_na_fonte": half,
            "com_ficha_tmdb": half,
            "com_ano": half,
            "com_genero": half,
            "com_reserva": half,
        },
        "series": {
            "titulos": 2,
            "com_capa_na_fonte": half,
            "com_ano": half,
            "com_genero": half,
        },
    }
    assert run_consumption.vod(tmp_path / "nada.db") is None


def test_logo_report_of_another_run_is_ignored(tmp_path: Path) -> None:
    run_report = tmp_path / f"run-{RUN}.json"
    logo_report = tmp_path / "logo_report.json"

    assert run_consumption.load_logo_report(run_report, RUN) == {}
    logo_report.write_text("[]", encoding="utf-8")
    assert run_consumption.load_logo_report(run_report, RUN) == {}
    logo_report.write_text(json.dumps({"run_id": "outro"}), encoding="utf-8")
    assert run_consumption.load_logo_report(run_report, RUN) == {}
    logo_report.write_text(json.dumps({"run_id": RUN}), encoding="utf-8")
    assert run_consumption.load_logo_report(run_report, RUN) == {"run_id": RUN}


def test_the_vod_run_gets_its_own_section(tmp_path: Path, capsys) -> None:
    folder = tmp_path / "vod-reports" / "2026-12-27"
    folder.mkdir(parents=True)
    (folder / f"run-{RUN}.json").write_text(
        json.dumps({"run_id": RUN, "run_kind": "vod", "stages": {}}), encoding="utf-8"
    )
    _vod_db(tmp_path / "vod.db")
    with contextlib.closing(sqlite3.connect(tmp_path / "vod.db")) as conn, conn:
        for column in ("kind", "title", "series_title"):
            conn.execute(f"ALTER TABLE items ADD COLUMN {column} TEXT DEFAULT ''")

    arguments = [RUN, "--data-dir", str(tmp_path), "--stdout"]
    assert run_funnel.main([*arguments, "--vod-db", str(tmp_path / "vod.db")]) == 0

    funnel = json.loads(capsys.readouterr().out)
    # VOD e linear nunca dividem denominador.
    assert set(funnel["consumo"]) == {"vod"}
    assert funnel["consumo"]["vod"]["filmes"]["titulos"] == 2
