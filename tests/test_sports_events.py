"""Jogos encerrados saem da lista e do contador de Esportes (CAT-10)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

import channel_index as ci
import control_room_server as crs
import sports_events
from test_channel_index import _get, _variant
from test_control_room_http_contracts import server_for


def _at(text: str) -> float:
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp()


NOW = _at("2026-12-27T23:00")


def _end(title: str, country: str = "", now: float = NOW) -> str | None:
    end = sports_events.event_end(title, country=country, now=now)
    if end is None:
        return None
    return datetime.fromtimestamp(end, timezone.utc).strftime("%Y-%m-%d %H:%M")


@pytest.mark.parametrize(
    ("title", "country", "end"),
    [
        # Brasília sem fuso escrito: 21h30 é 00:30 UTC, mais seis horas.
        ("Time A x Time B 27/12 às 21h30", "BR", "2026-12-28 06:30"),
        ("Time A x Time B 27/12 21h", "BR", "2026-12-28 06:00"),
        ("Time A x Time B [27/12/2026 21:30]", "BR", "2026-12-28 06:30"),
        ("Time A x Time B 27.12.26 21:30", "BR", "2026-12-28 06:30"),
        ("Time A x Time B 27 de dezembro de 2026 21:30", "BR", "2026-12-28 06:30"),
        ("Time A x Time B 27 dez 21:30", "BR", "2026-12-28 06:30"),
        # Só a data: vale até o fim do dia, mais a folga.
        ("Time A x Time B 27/12", "BR", "2026-12-28 09:00"),
        # Fuso escrito vence o país.
        ("Time A vs Time B @ 12/27 8:15 PM ET", "BR", "2026-12-28 07:15"),
        ("Team A vs Team B @ Dec 27 08:15 PM EST", "", "2026-12-28 07:15"),
        ("Team A vs Team B Dec 27, 2026 12:00 AM UTC", "US", "2026-12-27 06:00"),
        ("Team A vs Team B 27 Dec 20:00 UTC+3", "", "2026-12-27 23:00"),
        ("Team A vs Team B 2026-12-27T20:00:00+03:00", "", "2026-12-27 23:00"),
        ("Team A vs Team B 2026-12-27T20:00:00Z", "", "2026-12-28 02:00"),
        # Sem fuso e sem Brasil: a costa leste dos EUA, a leitura mais tardia.
        ("Fight Night (2026-12-27 22:00:00)", "", "2026-12-28 09:00"),
        # Dois fusos ou dois dias: o último.
        ("Game 27 Dec 8PM ET / 5PM PT", "US", "2026-12-28 07:00"),
        ("Torneio 27/12 a 29/12", "BR", "2026-12-30 09:00"),
        # A lista diz o fim: nada a supor.
        (
            "G1 start:2026-12-27 18:00:00 stop:2026-12-27 21:00:00 UTC",
            "",
            "2026-12-27 21:00",
        ),
    ],
)
def test_reads_date_time_and_zone(title: str, country: str, end: str) -> None:
    assert _end(title, country) == end


@pytest.mark.parametrize(
    "title",
    [
        "Canal Esporte",
        "Canal Esporte 2",
        "Canal Esporte 24/7",
        "13:00 - Time A x Time B",
        "Final 2x1",
        "Canal 1/2",
        "Canal 27.12",
        "Tênis Set 2 20:00",
        "Liga 27 dez",
        "Liga 2025/2026",
        "Liga 25/26",
        "Evento 31/02/2026 20:00",
        "Evento 45.12.2026",
        "Evento 99:99",
    ],
)
def test_without_a_reliable_date_there_is_no_answer(title: str) -> None:
    assert _end(title, "BR") is None


def test_invalid_time_falls_back_to_the_whole_day() -> None:
    for title in ("Jogo 27/12/2026 25:00", "Jogo 27/12/2026 13 PM"):
        assert _end(title, "BR") == "2026-12-28 09:00"


def test_day_and_month_order_follows_the_evidence() -> None:
    # 05/12: cinco de dezembro no Brasil, 12 de maio nos EUA.
    assert _end("Jogo 05/12/2026", "BR") == "2026-12-06 09:00"
    assert _end("Game 05/12/2026", "US") == "2026-05-13 11:00"
    assert _end("Time A x Time B 05/12/2026") == "2026-12-06 11:00"
    assert _end("Game 05/12/2026 8:00 PM") == "2026-05-13 07:00"
    # Sem pista, a leitura que termina mais tarde.
    assert _end("Game 05/12/2026") == "2026-12-06 11:00"
    # Só uma leitura existe: vale ela, seja qual for o país.
    assert _end("Game 27/12/2026", "US") == "2026-12-28 11:00"
    assert _end("Jogo 12/27/2026", "BR") == "2026-12-28 09:00"


def test_missing_year_is_the_nearest_across_new_year() -> None:
    new_year = _at("2027-01-01T12:00")
    assert _end("A x B 31/12 21:00", "BR", new_year) == "2027-01-01 06:00"
    assert _end("A x B 02/01 21:00", "BR", new_year) == "2027-01-03 06:00"
    # Lido ainda em dezembro, 02/01 é do ano que vem.
    assert _end("A x B 02/01 21:00", "BR", NOW) == "2027-01-03 06:00"
    # 1h UTC de 1º de janeiro ainda é 31 de dezembro em Brasília.
    assert _end("A x B 31/12", "BR", _at("2027-01-01T01:00")) == "2027-01-01 09:00"


def _card(key: str, *titles: str, genre: str = "esportes", country: str = "BR") -> dict:
    variants = [
        {**_variant(f"{key}-{n}", country=country), "title": title}
        for n, title in enumerate(titles)
    ]
    return {
        "key": key,
        "name": titles[0],
        "brand": key,
        "genre": genre,
        "sports": [],
        "adult": False,
        "logo": "",
        "logo_candidates": [],
        "variants": variants,
    }


def _cards() -> list[dict]:
    return [
        _card("PASSADO", "A x B 26/12 21:00"),
        _card("ANDAMENTO", "C x D 27/12 19:00"),
        _card("FUTURO", "E x F 28/12 21:00"),
        _card("CANAL", "Canal Esporte"),
        # Uma fonte de ontem e outra sem data: o card fica com a segunda.
        _card("MISTO", "G x H 26/12 21:00", "G x H"),
        _card("GRINGO", "Canal de Fora", country="AR"),
        # Data em outro gênero não é jogo.
        _card("FILME", "Estreia 26/12 21:00", genre="filmes"),
    ]


def _load(path: Path) -> ci.ChannelIndex:
    ci.write(path, _cards(), {"run_id": "run-1"})
    loaded = ci.load(path)
    assert loaded is not None
    return loaded


def test_index_hides_only_finished_events(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ci.time, "time", lambda: NOW)
    index = _load(tmp_path / "index.db")
    # Antes de qualquer jogo terminar, é o próprio índice.
    early = _at("2026-12-26T12:00")
    assert index.ongoing(early) is index and index.ongoing(early) is index
    view = index.ongoing(NOW)
    assert {card.key for card in view.cards} == {
        "ANDAMENTO",
        "FUTURO",
        "CANAL",
        "MISTO",
        "GRINGO",
        "FILME",
    }
    mixed = view.lookup("MISTO")
    assert mixed is not None and [v["title"] for v in mixed.variants] == ["G x H"]
    # O mesmo instante reaproveita o recorte; mais um fim troca o ETag.
    assert index.ongoing(NOW + 60) is view
    later = index.ongoing(_at("2026-12-28T04:00"))
    assert later.lookup("ANDAMENTO") is None and later.lookup("FUTURO") is not None
    assert len({index.generation, view.generation, later.generation}) == 3
    # Recorte que já não tinha o jogo: nada a tirar.
    channels = index.view(lambda card, _variant: card.key == "CANAL")
    assert channels.ongoing(NOW) is channels
    assert channels.ongoing(NOW) is channels


@pytest.mark.parametrize("scope", ["", "country=BR", "playlists=functional"])
def test_category_count_is_the_list_total(
    tmp_path: Path, monkeypatch, scope: str
) -> None:
    clock = {"now": NOW}
    monkeypatch.setattr(crs.time, "time", lambda: clock["now"])
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    monkeypatch.setattr(crs, "CURRENT_DIR", tmp_path)
    _load(tmp_path / "channel_index.db")
    monkeypatch.setattr(
        crs.ChannelStore, "_published_run_id", staticmethod(lambda: "run-1")
    )
    monkeypatch.setattr(
        crs, "_CHANNEL_INDEX", ci.IndexHolder(lambda: tmp_path / "channel_index.db")
    )
    with server_for() as (port, _store):

        def load() -> tuple[dict[str, int], dict[str, str]]:
            _status, headers, body = _get(port, f"/api/categories?{scope}")
            tabs = json.loads(body)["categories"]
            return {tab["slug"]: tab["count"] for tab in tabs}, headers

        def total(slug: str) -> tuple[int, set[str]]:
            path = f"/api/channel-groups?category={slug}&limit=60&{scope}"
            page = json.loads(_get(port, path)[2])
            return page["total"], {group["key"] for group in page["groups"]}

        counts, headers = load()
        for slug in ("esportes", "filmes", "todos"):
            assert counts[slug] == total(slug)[0]
        expected = {"ANDAMENTO", "FUTURO", "CANAL", "MISTO", "GRINGO"}
        if scope == "country=BR":
            expected.remove("GRINGO")
        assert total("esportes") == (len(expected), expected)

        # O jogo termina: o ETag antigo não vale, e os dois números caem juntos.
        clock["now"] = _at("2026-12-28T04:00")
        etag = headers["ETag"]
        assert _get(port, f"/api/categories?{scope}", etag)[0] == 200
        counts, _headers = load()
        assert counts["esportes"] == total("esportes")[0] == len(expected) - 1
        # O favorito do jogo encerrado continua abrindo pela chave.
        found = json.loads(_get(port, "/api/channel-groups/lookup?keys=PASSADO")[2])[
            "groups"
        ]
        assert found["PASSADO"]["variant_count"] == 1
