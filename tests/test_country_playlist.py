"""Playlist completa por país (src/country_playlist.py), com fontes sintéticas."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

import country_playlist as bp
import control_room_server as crs
import iptv_ops


def _line(
    title: str,
    url: str,
    *,
    source: str,
    group: str = "",
    extra: str = "",
    tvg_id: str = "",
) -> str:
    tvg_id = tvg_id or f"{title}.br"
    attrs = f'group-title="{group}" iptv-source="{source}" tvg-id="{tvg_id}"'
    return f"#EXTINF:-1 {attrs},{title}\n{extra}{url}\n"


@pytest.fixture
def playlist(tmp_path: Path) -> Path:
    rows = [
        _line("Globo SP HD", "https://tv.test/globo", source="br-a", group="Geral"),
        _line(
            "PREMIERE 4 FHD",
            "https://tv.test/p4fhd",
            source="lista-x",
            group="Esportes",
            extra="#EXTVLCOPT:http-user-agent=UA Teste\n",
        ),
        _line("PREMIERE 4 HD", "https://tv.test/p4hd", source="br-a", group="Esportes"),
        _line(
            "PREMIERE 4 HD", "https://tv.test/p4hd2", source="br-b", group="Esportes"
        ),
        _line("SporTV 2 HD", "https://tv.test/s2", source="br-a", group="Esportes"),
        _line("ESPN 10", "https://tv.test/e10", source="br-a", group="Esportes"),
        _line("ESPN 2", "https://tv.test/e2", source="br-a", group="Esportes"),
        _line("Canal Rural", "https://tv.test/rural", source="br-a", group="Geral"),
        _line("15:45 - Cuiabá x Coritiba", "https://tv.test/jogo", source="br-a"),
        _line(
            "24H-Chaves S 03", "https://tv.test/chaves", source="br-a", group="Séries"
        ),
        _line(
            "Rádio Gaúcha",
            "https://tv.test/radio",
            source="br-a",
            group="Notícias",
        ),
        _line("AR: ESPN 2", "https://tv.test/espnar", source="br-a", group="Esportes"),
        # Sem país em lugar nenhum: só a classificação do pipeline decide.
        _line(
            "Canal Desconhecido",
            "https://tv.test/desconhecido",
            source="lista-y",
            tvg_id="desconhecido",
        ),
        # Fora do recorte: lista estrangeira, canal sem país.
        _line(
            "Cornhole TV",
            "https://tv.test/cornhole",
            source="fast-us",
            tvg_id="cornhole.us",
        ),
    ]
    path = tmp_path / "functional.m3u"
    path.write_text("#EXTM3U\n" + "".join(rows), encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def _no_catalog(monkeypatch) -> None:
    monkeypatch.setattr(
        crs.ChannelStore, "_catalog_metadata", staticmethod(lambda *_: {})
    )
    monkeypatch.setattr(bp, "_write_playlist_header", _plain_header)


def _plain_header(fh, title, subtitle, comments, epg_groups) -> None:
    fh.write(f"#EXTM3U\n# TITLE: {title}\n# EPG: {','.join(epg_groups)}\n")


def _profiles(tmp_path: Path) -> Path:
    path = tmp_path / "profiles.json"
    path.write_text(
        json.dumps(
            [
                {
                    "slug": "brasil-esportes",
                    "include": ["esporte", "premiere"],
                    "sources": ["ninguem"],
                },
                {"slug": "brasil-noticias", "include": ["noticia"]},
            ]
        ),
        encoding="utf-8",
    )
    return path


def _sections(text: str) -> list[tuple[str, str]]:
    rows = []
    for line in text.splitlines():
        if line.startswith("#EXTINF"):
            section = line.split('group-title="', 1)[1].split('"', 1)[0]
            rows.append((section, line.rsplit(",", 1)[1]))
    return rows


def test_build_organizes_brazilian_channels_by_section(playlist, tmp_path) -> None:
    output = tmp_path / "out" / "brasil.m3u"
    stats = bp.build(playlist, output, _profiles(tmp_path))
    text = output.read_text(encoding="utf-8")
    rows = _sections(text)

    assert [section for section, _ in rows] == sorted(
        (section for section, _ in rows), key=bp.SECTIONS.index
    )
    by_section: dict[str, list[str]] = {}
    for section, title in rows:
        by_section.setdefault(section, []).append(title)
    assert by_section["Abertos"] == ["Globo SP [HD]"]
    # Família primeiro (ordem do registro: Premiere, SporTV, ESPN) e ordem
    # natural dentro dela: ESPN 2 antes de ESPN 10.
    assert by_section["Esportes"] == [
        "Premiere 4 [FHD]",
        "Premiere 4 [HD]",
        "Premiere 4 [HD] #2",
        "SporTV 2 [HD]",
        "ESPN 2 [SD]",
        "ESPN 10 [SD]",
    ]
    assert by_section["Eventos ao Vivo"] == ["15:45 - Cuiabá x Coritiba [SD]"]
    assert by_section["24 Horas"] == ["24H-Chaves S 3 [SD]"]
    assert by_section["Rádios"] == ["Rádio Gaúcha [SD]"]
    assert by_section["Variedades"] == ["Canal Rural [SD]"]
    # Edição estrangeira de lista brasileira vai para Internacional, com país.
    assert by_section["Internacional"] == ["ESPN 2 (AR) [SD]"]
    assert "Cornhole" not in text
    # Contexto de reprodução e EPG brasileiro preservados.
    assert "#EXTVLCOPT:http-user-agent=UA Teste\nhttps://tv.test/p4fhd" in text
    assert "# EPG: country/br" in text
    assert 'tvg-logo="https://img.nnl.pw/draco/premiere.png"' in text
    assert stats["entries"] == len(rows)
    assert stats["sections"]["Esportes"] == {"cards": 4, "entries": 6}
    assert not list(output.parent.glob(".brasil.m3u.*"))


def test_brazilian_sources_by_prefix_or_share() -> None:
    items = [("br-mini", "")] + [("lista-br", "BR")] * 12 + [("lista-br", "AR")] * 3
    items += [("mundo", "BR")] * 12 + [("mundo", "US")] * 30
    items += [("pequena", "BR")] * 3
    assert bp.country_sources(items, "BR") == {"br-mini", "lista-br"}


def test_selection_rules() -> None:
    def ch(title: str, country: str = "", source: str = "x") -> dict:
        return {
            "title": title,
            "group": "",
            "source": source,
            "catalog": {"country": country},
        }

    assert bp.selection(ch("Globo", "br"), False, "BR") == "local"
    # Família brasileira entra mesmo sem país nem fonte brasileira.
    assert bp.selection(ch("PREMIERE 3"), False, "BR") == "local"
    assert bp.selection(ch("Canal Sem País"), True, "BR") == "local"
    assert bp.selection(ch("Telefe", "ar"), True, "BR") == "intl"
    assert bp.selection(ch("Telefe", "ar"), False, "BR") == ""
    assert bp.selection(ch("Canal Sem País"), False, "BR") == ""
    # Na playlist argentina o mesmo Telefe é local.
    assert bp.selection(ch("Telefe", "ar"), False, "AR") == "local"
    by_name = ch("Conmebol TV", "py") | {"country_by_name": True}
    assert bp.selection(by_name, True, "BR") == "local"
    assert bp.selection(by_name, False, "BR") == ""
    adult = ch("Globo", "br") | {"nsfw": True}
    assert bp.selection(adult, True, "BR") == ""


def test_entry_source_prefers_the_vault_origin() -> None:
    class Entry:
        source = "streamworks-vault"
        attrs = {"iptv-vault-origin": "br-origem"}

    assert bp.entry_source(Entry()) == "br-origem"


def test_versus_without_sport_signal_is_not_an_event() -> None:
    channel = {
        "title": "Bleach Arrankar VS Shinigami",
        "group": "Infantil",
        "source": "",
    }
    assert bp.channel_section(channel, []) != "Eventos ao Vivo"
    channel = {"title": "Flamengo vs Vasco", "group": "Esportes", "source": ""}
    assert bp.channel_section(channel, []) == "Eventos ao Vivo"


def test_build_without_catalog_uses_the_pipeline_classification(
    playlist, tmp_path, monkeypatch
) -> None:
    class Category:
        country = "br"

    monkeypatch.setattr(bp, "profile_category", lambda _entry: Category())
    stats = bp.build(playlist, tmp_path / "b.m3u", tmp_path / "ausente.json")
    # A lista estrangeira passa a contar como brasileira; o país declarado no
    # título ("AR: ESPN 2") continua vencendo a classificação.
    assert stats["sections"]["Internacional"] == {"cards": 1, "entries": 1}
    text = (tmp_path / "b.m3u").read_text(encoding="utf-8")
    assert "Canal Desconhecido [SD]" in text
    # O país do tvg-id (".us") vem antes da classificação de reserva.
    assert "Cornhole" not in text


def test_build_without_catalog_keeps_foreign_tvg_id_out(playlist, tmp_path) -> None:
    stats = bp.build(playlist, tmp_path / "c.m3u", tmp_path / "ausente.json")
    assert "Cornhole" not in (tmp_path / "c.m3u").read_text(encoding="utf-8")
    assert stats["sources"] >= 3


def test_run_and_main(playlist, tmp_path, capsys) -> None:
    output = tmp_path / "saida.m3u"
    assert bp.main(["--playlist", str(playlist), "--output", str(output)]) == 0
    assert json.loads(capsys.readouterr().out)["output"] == str(output)
    assert bp.main(["--playlist", str(tmp_path / "nada.m3u")]) == 1
    assert "playlist não encontrada" in capsys.readouterr().err


def test_cli_subcommand_runs_the_builder(playlist, tmp_path, capsys) -> None:
    output = tmp_path / "cli.m3u"
    code = iptv_ops.main(
        ["playlist-brasil", "--playlist", str(playlist), "--output", str(output)]
    )
    assert code == 0
    assert output.is_file()
    printed = capsys.readouterr().out
    assert '"country": "BR"' in printed
    code = iptv_ops.main(
        [
            "playlist-pais",
            "--pais",
            "ar",
            "--playlist",
            str(playlist),
            "--output",
            str(output),
        ]
    )
    assert code == 0
    assert 'tvg-country="AR"' in output.read_text(encoding="utf-8")
    args = argparse.Namespace(pais="BR", playlist=None, output=output, profiles=None)
    monkey_path = tmp_path / "inexistente.m3u"
    original = crs._active_playlist_path
    crs._active_playlist_path = lambda: monkey_path
    try:
        with pytest.raises(FileNotFoundError):
            bp.run(args)
    finally:
        crs._active_playlist_path = original


def _reference(monkeypatch, channels, blocked=()):
    index = cf_reference.build_index(channels, blocked, crs._reference_key)
    monkeypatch.setattr(
        crs, "_REFERENCE_STATE", (1e18, (0, 0), index, crs.ChannelLogoIndex.empty())
    )
    return index


import channel_reference as cf_reference  # noqa: E402


def test_reference_brings_country_shelf_and_funnel(
    playlist, tmp_path, monkeypatch
) -> None:
    """Telecine sem país, de lista estrangeira, entra pela base de referência."""
    _reference(
        monkeypatch,
        [
            {
                "id": "TelecineAction.br",
                "name": "Telecine Action",
                "country": "BR",
                "categories": ["movies"],
            },
            {
                "id": "Premiere4.br",
                "name": "Premiere 4",
                "country": "BR",
                "categories": ["sports"],
            },
            {
                "id": "CanalMorto.br",
                "name": "Canal Morto",
                "country": "BR",
                "categories": ["general"],
            },
            {
                "id": "Adulto.br",
                "name": "Canal Adulto",
                "country": "BR",
                "is_nsfw": True,
                "categories": ["xxx"],
            },
        ],
    )
    extra = (
        '#EXTINF:-1 group-title="" iptv-source="mundo" tvg-id="x",Telecine Action\n'
        "https://tv.test/telecine\n"
    )
    playlist.write_text(playlist.read_text(encoding="utf-8") + extra, encoding="utf-8")
    normalized = tmp_path / "normalized.m3u"
    normalized.write_text(
        playlist.read_text(encoding="utf-8")
        + '#EXTINF:-1 tvg-id="CanalMorto.br",Canal Morto\nhttps://tv.test/morto\n',
        encoding="utf-8",
    )
    stats = bp.build(
        playlist, tmp_path / "r.m3u", tmp_path / "x.json", "BR", normalized
    )
    text = (tmp_path / "r.m3u").read_text(encoding="utf-8")
    assert 'group-title="Filmes e Séries",Telecine Action [SD]' in text
    funnel = stats["funnel"]
    assert funnel["referencia"] == 3
    assert (funnel["nas_listas"], funnel["validados"], funnel["na_playlist"]) == (
        3,
        2,
        2,
    )
    assert funnel["perdidos"] == [
        {"id": "CanalMorto.br", "nome": "Canal Morto", "motivos": {"sem_registro": 1}}
    ]


def test_funnel_without_reference_and_loss_reasons() -> None:
    assert bp.country_funnel("BR", None, [], set(), None)["referencia"] == 0
    # AUD-20: o motivo é a classe do validate, com o cofre à parte.
    assert bp._loss_reason("[vault] rejeito ate 2026-12-18 falhas=6") == "cofre"
    assert bp._loss_reason("[http] failure=http_4xx") == "dead_http"
    assert bp._loss_reason("[circuit-breaker] host=x down") == "not_tested"
    assert bp._loss_reason("[http] timeout") == "transient"
    assert bp._loss_reason("algo novo") == "other_failure"
    assert bp._validation_details(None, ["u"]) == {}


def test_run_writes_the_funnel_report(playlist, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(
        bp.channel_reference, "refresh_cache", lambda *_a, **_k: "remote"
    )
    args = argparse.Namespace(
        pais="BR",
        playlist=playlist,
        output=tmp_path / "o.m3u",
        profiles=None,
        normalized=None,
        refresh_reference=True,
    )
    stats = bp.run(args)
    assert stats["referencia"] == "remote"
    report = json.loads(Path(stats["relatorio"]).read_text(encoding="utf-8"))
    assert report["country"] == "BR"


def test_validation_details_read_only_the_requested_run(tmp_path, monkeypatch) -> None:
    """O motivo da reprovação sai do catalog.db; outro run não vaza."""
    import contextlib
    import sqlite3

    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    urls = ["https://tv.test/a.m3u8", "https://tv.test/b.m3u8"]
    assert bp._validation_details("run-1", urls) == {}
    with contextlib.closing(sqlite3.connect(tmp_path / "catalog.db")) as db, db:
        db.execute(
            "CREATE TABLE stream_variants (variant_id INTEGER, secret_fingerprint TEXT)"
        )
        db.execute(
            "CREATE TABLE validation_results (variant_id INTEGER, run_id TEXT, "
            "status TEXT, detail_sanitized TEXT)"
        )
        for number, (url, run_id, detail) in enumerate(
            [(urls[0], "run-1", "HTTP 403"), (urls[1], "run-0", "timeout")], 1
        ):
            db.execute(
                "INSERT INTO stream_variants VALUES (?, ?)",
                (number, bp.catalog_variant_fingerprint(url)),
            )
            db.execute(
                "INSERT INTO validation_results VALUES (?, ?, 'invalid', ?)",
                (number, run_id, detail),
            )
    assert bp._validation_details(None, urls) == {}
    assert bp._validation_details("run-1", urls) == {urls[0]: "HTTP 403"}
    many = [*urls, *(f"https://tv.test/x{n}" for n in range(600))]
    assert bp._validation_details("run-0", many) == {urls[1]: "timeout"}


def test_validation_details_survive_unreadable_catalog(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    (tmp_path / "catalog.db").write_text("não é sqlite", encoding="utf-8")
    assert bp._validation_details("run-1", ["https://tv.test/a"]) == {}

    def refuse(*_args, **_kwargs):
        raise bp.sqlite3.OperationalError("bloqueado")

    monkeypatch.setattr(bp.sqlite3, "connect", refuse)
    assert bp._validation_details("run-1", ["https://tv.test/a"]) == {}


def test_failed_write_leaves_no_temporary_file(playlist, tmp_path, monkeypatch) -> None:
    """Erro no meio da escrita apaga o temporário e mantém a playlist anterior."""
    output = tmp_path / "out" / "brasil.m3u"
    output.parent.mkdir()
    output.write_text("#EXTM3U\n# anterior\n", encoding="utf-8")

    def explode(*_args, **_kwargs):
        raise RuntimeError("disco cheio")

    monkeypatch.setattr(bp, "_write_card", explode)
    with pytest.raises(RuntimeError, match="disco cheio"):
        bp.build(playlist, output, _profiles(tmp_path))
    assert sorted(p.name for p in output.parent.iterdir()) == ["brasil.m3u"]
    assert output.read_text(encoding="utf-8") == "#EXTM3U\n# anterior\n"


def test_funnel_counts_validated_channel_outside_selection(playlist, monkeypatch):
    _reference(
        monkeypatch, [{"id": "Premiere4.br", "name": "Premiere 4", "country": "BR"}]
    )
    funnel = bp.country_funnel(
        "BR", None, list(bp.parse_playlist_file(playlist)), set(), None
    )
    assert (funnel["nas_listas"], funnel["validados"], funnel["na_playlist"]) == (
        1,
        1,
        0,
    )


def test_build_skips_unsupported_protocol(playlist, tmp_path):
    with playlist.open("a") as stream:
        stream.write(_line("Canal UDP", "udp://tv.test/live", source="br-a"))
    out = tmp_path / "saida.m3u"
    bp.build(playlist, out, tmp_path / "profiles.json")
    assert "udp://" not in out.read_text()
    assert "https://tv.test/globo" in out.read_text()


def test_script_prints_help_without_running_job(monkeypatch, capsys):
    import runpy
    import sys

    monkeypatch.setattr(sys, "argv", [bp.__file__, "--help"])
    with pytest.raises(SystemExit) as result:
        runpy.run_path(bp.__file__, run_name="__main__")
    assert result.value.code == 0
    assert "--help" in capsys.readouterr().out
