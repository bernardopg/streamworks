"""Portal Stalker (``addon_stalker``) contra um portal sintético local (ADD-09).

O portal é um servidor HTTP em ``127.0.0.1``, liberado como host da rede local;
a rede, o banco e o agregador são os de verdade.
"""

from __future__ import annotations

import html
import io
import json
import threading
import time
import unicodedata
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

import addon_fetch
import addon_hub
import addon_lists
import addon_stalker
import control_room_server as crs
import pytest
from addon_contract import AddonContractError
from addon_fetch import AddonFetchError
from addon_lists import ListStore
from addon_registry import AddonRegistry
from support.stalker_portal import MAC, NOW, Portal, channel, stalker_portal
from test_catalog_contracts import request, server_for


@pytest.fixture
def portal(monkeypatch: pytest.MonkeyPatch) -> Iterator[Portal]:
    monkeypatch.setenv("STREAMWORKS_ADDON_ALLOWED_HOSTS", "127.0.0.1")
    with stalker_portal() as running:
        yield running


class Clock:
    now = float(NOW)

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def lists(tmp_path: Path, clock: Clock) -> ListStore:
    # O índice de guia monta na própria chamada, para o teste não esperar.
    return ListStore(tmp_path, clock=clock, start_thread=lambda target: target())


@pytest.fixture
def hub(tmp_path: Path, lists: ListStore) -> Iterator[addon_hub.AddonHub]:
    fetch = lists.wrap(addon_fetch.fetch)
    registry = AddonRegistry(tmp_path, fetch=fetch)
    lists.enabled = lambda: [addon.key for addon in registry.active()]
    instance = addon_hub.AddonHub(registry, fetch=fetch, stream_guard=lambda _url: True)
    yield instance
    instance.close()


def session(portal: Portal, **options: Any) -> addon_stalker.Portal:
    return addon_stalker.Portal(
        addon_stalker.account_url(portal.url, MAC), addon_fetch.download, **options
    )


def create(lists: ListStore, hub: addon_hub.AddonHub, portal: Portal, **fields: Any):
    payload = {
        "kind": "stalker",
        "name": "Meu portal",
        "portal": portal.url,
        "mac": MAC,
        **fields,
    }
    return addon_lists.handle_post(lists, hub, addon_lists.POST_PATH, payload)


def enable(lists: ListStore, hub: addon_hub.AddonHub, addon_id: str, on: bool = True):
    status, _body = addon_lists.handle_post(
        lists, hub, "/api/addons/update", {"id": addon_id, "enabled": on}
    )
    assert status == 200


def names(portal: Portal) -> list[str]:
    return [item["name"] for item in session(portal).channels("0123456789")]


# -- endereço e MAC ----------------------------------------------------------


def test_mac_and_portal_address_are_checked() -> None:
    for typed in ("00:1a:79:ab:cd:ef", " 00-1A-79-AB-CD-EF ", "001a79abcdef"):
        assert addon_stalker.normalize_mac(typed) == MAC
    for bad in (None, "", "00:1A:79:AB:CD", "00:1A:79:AB:CD:EG", MAC + ":00"):
        assert addon_stalker.normalize_mac(bad) == ""
    built = addon_lists.stalker_url(
        " http://portal.exemplo.invalid:8080 ", "001a79abcdef"
    )
    assert built == f"http://portal.exemplo.invalid:8080/#mac={MAC}"
    for address in (
        "portal.exemplo.invalid",
        "http://portal.exemplo.invalid/?a=1",
        "http://portal.exemplo.invalid/#a",
        "http://u:p@portal.exemplo.invalid/",
    ):
        with pytest.raises(AddonContractError):
            addon_lists.stalker_url(address, MAC)
    with pytest.raises(AddonContractError, match="MAC inválido"):
        addon_lists.stalker_url("http://portal.exemplo.invalid/c/", "x")


def test_api_address_is_guessed_from_what_the_user_pastes() -> None:
    host = "http://portal.exemplo.invalid"
    assert addon_stalker.endpoints(f"{host}/c/") == [
        f"{host}/portal.php",
        f"{host}/server/load.php",
        f"{host}/stalker_portal/server/load.php",
    ]
    assert addon_stalker.endpoints(f"{host}/stalker_portal/c") == [
        f"{host}/stalker_portal/server/load.php",
        f"{host}/stalker_portal/portal.php",
    ]
    assert addon_stalker.endpoints(f"{host}/x/portal.php") == [f"{host}/x/portal.php"]


# -- sessão ------------------------------------------------------------------


def test_handshake_profile_genres_and_pages(portal: Portal) -> None:
    items = list(session(portal).channels("0123456789"))
    assert portal.actions() == [
        "handshake",
        "get_profile",
        "get_genres",
        *["get_ordered_list"] * 3,
    ]
    assert [query.get("p") for _a, query, _h in portal.calls[3:]] == ["1", "2", "3"]
    # O MAC vai no cookie e o token no cabeçalho, nunca na URL.
    assert "mac=00%3A1A%3A79%3AAB%3ACD%3AEF;" in portal.calls[0][2]["Cookie"]
    assert "Authorization" not in portal.calls[0][2]
    assert portal.calls[1][2]["Authorization"] == "Bearer TOKEN-0001"
    assert MAC not in json.dumps([query for _a, query, _h in portal.calls])
    assert [(item["name"], item["grp"]) for item in items] == [
        ("Canal Um HD", "Notícias"),
        ("Canal Dois", "Notícias"),
        # Gênero censurado vira grupo adulto, que as listas escondem.
        ("Canal Reservado", "Noite 18+ XXX"),
        ("Canal Três", "Notícias"),
        ("Canal Cinco", "Notícias"),
    ]
    assert items[0]["tvg_id"] == "um.br"
    assert items[3]["tvg_id"] == "portal.0123456789c720"
    # O id não depende da ordem nem do endereço do portal.
    assert items[0]["id"] == list(session(portal).channels("x" * 10))[0]["id"]


def test_the_working_api_address_is_found_and_remembered(portal: Portal) -> None:
    portal.path = "/stalker_portal/portal.php"
    client = session(portal)
    assert client.link("ffmpeg http://localhost/ch/1_").endswith("/play/1?play_token=4")
    assert portal.actions() == ["handshake", "handshake", "get_profile", "create_link"]
    portal.expire()
    client.link("ffmpeg http://localhost/ch/1_")
    # A renovação já começa pelo endereço que respondeu.
    assert portal.actions()[4:] == [
        "create_link",
        "handshake",
        "get_profile",
        "create_link",
    ]


@pytest.mark.parametrize("answer", [b"Authorization failed.", 401, 403, b"", []])
def test_expired_token_is_renewed_once(portal: Portal, answer: Any) -> None:
    client = session(portal)
    client.link("ffmpeg http://localhost/ch/1_")
    portal.answers["create_link"], portal.times["create_link"] = answer, 1
    assert "/play/2?" in client.link("ffmpeg http://localhost/ch/2_")
    assert portal.tokens == 2


def test_expired_token_in_the_middle_of_the_pages(portal: Portal) -> None:
    channels = session(portal).channels("0123456789")
    first = [next(channels), next(channels)]
    portal.expire()
    assert len([*first, *channels]) == 5
    assert portal.tokens == 2


def test_a_token_renewed_by_another_request_is_kept(portal: Portal) -> None:
    client = session(portal)
    client.link("ffmpeg http://localhost/ch/1_")
    original = client._download

    def racing(url: str, target: Any, **options: Any) -> None:
        # Enquanto este pedido falha, outro já trocou o token.
        client._download = original
        client._token = portal.valid = "NOVO"
        raise AddonFetchError("http_401")

    client._download = racing
    assert "/play/2?" in client.link("ffmpeg http://localhost/ch/2_")
    assert portal.tokens == 1


@pytest.mark.parametrize(
    ("action", "answer", "category"),
    [
        ("handshake", b"<html>", "portal_invalid"),
        ("handshake", [], "portal_invalid"),
        ("handshake", {"token": "a\r\nX: 1"}, "portal_invalid"),
        ("handshake", {"token": None}, "portal_invalid"),
        ("handshake", 403, "portal_refused"),
        ("handshake", 500, "http_500"),
        ("handshake", b" " * (addon_stalker._SMALL_BYTES + 1), "too_large"),
        ("get_profile", {"blocked": "1"}, "portal_refused"),
        ("get_profile", {"status": 2, "msg": f"MAC {MAC}"}, "portal_refused"),
        ("get_profile", False, "portal_invalid"),
        ("get_genres", {}, "portal_invalid"),
        ("get_genres", b"[" * 100_000, "portal_invalid"),
        ("get_genres", b"[]", "portal_invalid"),
        ("get_ordered_list", {"data": None}, "portal_invalid"),
        ("get_ordered_list", b"Authorization failed.", "portal_refused"),
        ("get_ordered_list", 500, "http_500"),
    ],
)
def test_bad_answers_become_a_short_category(
    portal: Portal, action: str, answer: Any, category: str
) -> None:
    portal.answers[action] = answer
    if action == "handshake" and category != "too_large":
        # O segundo endereço responde 404, que não esconde o motivo melhor.
        assert len(session(portal)._endpoints) == 2
    with pytest.raises(AddonFetchError) as error:
        names(portal)
    assert error.value.category == category
    assert MAC not in str(error.value) and "127.0.0.1" not in str(error.value)


def test_a_refusal_wins_over_a_malformed_answer(portal: Portal) -> None:
    client = session(portal)
    client._endpoints.reverse()
    portal.path = "/stalker_portal/portal.php"
    portal.answers["handshake"] = b"<html>"
    original = client._download

    def second_refuses(url: str, target: Any, **options: Any) -> None:
        if "/server/load.php" in url:
            raise AddonFetchError("http_403")
        original(url, target, **options)

    client._download = second_refuses
    with pytest.raises(AddonFetchError, match="portal_refused"):
        client.link("ffmpeg http://localhost/ch/1_")


def test_status_without_a_message_is_a_good_account(portal: Portal) -> None:
    portal.profile = {"status": 1}
    assert len(names(portal)) == 5


def test_private_network_stays_blocked(
    portal: Portal, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STREAMWORKS_ADDON_ALLOWED_HOSTS", "")
    with pytest.raises(AddonFetchError, match="blocked"):
        names(portal)
    assert portal.calls == []


def test_the_whole_load_has_a_deadline(portal: Portal) -> None:
    now = [0.0]
    channels = session(portal, clock=lambda: now[0]).channels("0123456789")
    assert [next(channels)["name"], next(channels)["name"]] == [
        "Canal Um HD",
        "Canal Dois",
    ]
    now[0] = addon_stalker.LOAD_SECONDS + 1
    with pytest.raises(AddonFetchError, match="timeout"):
        next(channels)


# -- páginas e canais --------------------------------------------------------


def test_an_empty_page_ends_the_list(portal: Portal) -> None:
    portal.answers["get_ordered_list"] = {"total_items": 9, "data": []}
    assert names(portal) == []
    assert portal.actions().count("get_ordered_list") == 1


def test_a_portal_that_repeats_the_page_does_not_loop(portal: Portal) -> None:
    portal.answers["get_ordered_list"] = {
        "total_items": "muitos",
        "data": portal.channels[:2],
    }
    assert names(portal) == ["Canal Um HD", "Canal Dois"]
    assert portal.actions().count("get_ordered_list") == 2


def test_pages_have_a_ceiling(portal: Portal, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(addon_stalker, "MAX_PAGES", 1)
    with pytest.raises(AddonFetchError, match="too_large"):
        names(portal)


def test_odd_rows_are_skipped_and_credentials_leave_the_texts(portal: Portal) -> None:
    portal.genres = ["x", {"id": 1, "title": f"Conta {MAC}"}]
    rows = [
        "lixo",
        channel("abc", "Id estranho"),
        channel(1, None),
        channel(2, "Sem comando", cmd=None),
        channel(3, "Comando longo", cmd="x" * 2001),
        channel(4, "Canal 00-1a-79-ab-cd-ef de 127.0.0.1", logo="1.png"),
        channel(5, "Logo do portal", logo="http://127.0.0.1/misc/5.png"),
        channel(6, "Logo com MAC", logo=f"https://img.exemplo.invalid/{MAC}.png"),
        channel(7, "Logo bom", logo="https://img.exemplo.invalid/7.png"),
        channel(8, "Censurado", "99", censored=1),
    ]
    portal.answers["get_ordered_list"] = {"total_items": len(rows), "data": rows}
    items = {i["name"]: i for i in session(portal).channels("0123456789")}
    assert list(items) == [
        "Canal de",
        "Logo do portal",
        "Logo com MAC",
        "Logo bom",
        "Censurado",
    ]
    assert items["Canal de"]["grp"] == "Conta"
    assert [item["logo"] for item in items.values()] == [
        # Caminho relativo é descartado por quem grava (só ``http(s)``).
        "1.png",
        "",
        "",
        "https://img.exemplo.invalid/7.png",
        "",
    ]
    assert items["Censurado"]["grp"] == "18+ XXX"


def test_censored_channel_in_a_censored_genre_keeps_one_group(portal: Portal) -> None:
    portal.channels = [channel(1, "A", "2", censored="1"), channel(2, "B", "2")]
    groups = {item["grp"] for item in session(portal).channels("0123456789")}
    assert groups == {"Noite 18+ XXX"}


def test_the_token_of_the_answering_session_leaves_every_text(
    lists: ListStore, hub: addon_hub.AddonHub, portal: Portal
) -> None:
    portal.genres = [{"id": "1", "title": "Grupo {token}"}]
    portal.channels = [
        channel(1, "Um {token}", logo="https://img.exemplo.invalid/1?t={token}"),
        channel(
            2,
            "Dois &amp;#84;OKEN-0001",
            logo="https://img.exemplo.invalid/%54OKEN-0001",
        ),
        channel(3, "Três {token}", logo="https://img.exemplo.invalid/3.png"),
    ]
    portal.guide = {
        "1": [
            {
                "name": "Programa {token}",
                "start_timestamp": NOW - 60,
                "stop_timestamp": NOW + 60,
            }
        ]
    }
    addon_id = create(lists, hub, portal)[1]["addon"]["id"]
    enable(lists, hub, addon_id)
    page = hub.catalog(addon_id, "tv", "canais")
    assert "TOKEN" not in json.dumps([page, hub.catalogs()])
    assert [item["name"] for item in page["items"]] == ["Um", "Dois", "Três"]
    assert [item["poster"] for item in page["items"]] == [
        "",
        "",
        "https://img.exemplo.invalid/3.png",
    ]
    first = page["items"][0]["id"]
    assert lists.guide_lookup([first])[first]["now"]["title"] == "Programa"  # type: ignore[index]


def test_a_renewed_token_is_filtered_from_its_own_answers(portal: Portal) -> None:
    portal.channels = [channel(n, f"C{n} {{token}}") for n in range(1, 6)]
    channels = session(portal).channels("0123456789")
    found = [next(channels), next(channels)]
    portal.expire()
    found += channels
    assert portal.tokens == 2
    assert [item["name"] for item in found] == ["C1", "C2", "C3", "C4", "C5"]


@pytest.mark.parametrize(
    "token", ["AB123", "1234567", "%41%42%43", "&#65;BCDEF", "%" + "25" * 9]
)
def test_a_short_token_is_refused(
    lists: ListStore, hub: addon_hub.AddonHub, portal: Portal, token: str
) -> None:
    portal.answers["handshake"] = {"token": token}
    status, body = create(lists, hub, portal)
    assert status == 400
    assert body["error"] == (
        "o portal usa um token de sessão com menos de 8 caracteres"
    )
    assert lists.public() == {}


TOKEN = "Ab+/123=xyz"


@pytest.mark.parametrize(
    "written",
    [
        "News-{}HD",
        "c_{}.png",
        "x{}",
        "https://img.exemplo.invalid/a_{}b.png",
    ],
)
@pytest.mark.parametrize(
    "form",
    [
        TOKEN,
        TOKEN.lower(),
        quote(TOKEN, safe=""),
        quote(quote(TOKEN, safe=""), safe=""),
        "".join(f"%{ord(ch):02x}" for ch in TOKEN),
        "".join(f"&#{ord(ch)};" for ch in TOKEN),
        "".join(f"&amp;#x{ord(ch):x};" for ch in TOKEN),
        "".join(f"%26%23{ord(ch)}%3B" for ch in TOKEN),
        "\u200b".join(TOKEN),
        # Entidade inválida some na decodificação e junta os pedaços.
        TOKEN[:5] + "&#38;#5;" + TOKEN[5:],
        "".join(f"&#{ord(ch)} " for ch in TOKEN).replace(" ", "\u200b"),
        "".join(chr(ord(ch) + 0xFEE0) for ch in TOKEN),
        TOKEN[:4] + TOKEN + TOKEN[4:],
    ],
)
def test_the_token_is_filtered_inside_words_and_in_any_encoding(
    written: str, form: str
) -> None:
    secrets = addon_stalker.Secrets("http://p.exemplo.invalid/#mac=" + MAC, TOKEN)
    text = written.format(form)
    assert secrets.reveals(text)
    clean = secrets.text(f"Canal {text}", 200)
    assert clean.startswith("Canal")
    seen = clean
    for _turn in range(5):
        seen = unicodedata.normalize("NFKC", html.unescape(unquote(seen)))
        assert TOKEN.lower() not in seen.replace("\u200b", "").lower()


def test_ordinary_text_is_untouched() -> None:
    secrets = addon_stalker.Secrets("http://nas/#mac=" + MAC, TOKEN)
    for name in ("Canal 100% Esporte", "Filmes %20 & Séries", "Canal nascente ²"):
        assert secrets.text(name, 60) == name
    # Host sem ponto só sai como palavra; o corte não pode criar uma.
    assert secrets.text("Rede nas_1 nas", 60) == "Rede _1"
    assert secrets.text("Rede nascente", 8) == "Rede"
    assert not secrets.reveals("https://img.exemplo.invalid/nascente.png")


@pytest.mark.parametrize(
    ("portal_url", "text"),
    [
        ("http://127.0.0.1/", "x127.0.0.1x"),
        ("http://portal.exemplo.invalid/", "HDportal.exemplo.invalidHD"),
        ("http://portal.exemplo.invalid/", "portal%2Eexemplo%2Einvalid"),
        ("http://televisão.invalid/", "http://{IDN}/1.png"),
        ("http://{IDN}/", "Canal televisão.invalid"),
    ],
)
def test_the_host_is_filtered_inside_words_and_in_both_idn_forms(
    portal_url: str, text: str
) -> None:
    ascii_form = "televisão.invalid".encode("idna").decode()
    portal_url, text = (
        part.replace("{IDN}", ascii_form) for part in (portal_url, text)
    )
    secrets = addon_stalker.Secrets(f"{portal_url}#mac={MAC}")
    assert secrets.reveals(text)
    assert not secrets.reveals(secrets.text(text, 200))


def test_the_previous_token_is_still_filtered(portal: Portal) -> None:
    portal.channels = [channel(n, f"C{n} TOKEN-0001") for n in range(1, 6)]
    channels = session(portal).channels("0123456789")
    found = [next(channels), next(channels)]
    portal.expire()
    assert [i["name"] for i in [*found, *channels]] == ["C1", "C2", "C3", "C4", "C5"]
    assert portal.tokens == 2


@pytest.mark.parametrize(
    "written",
    [
        "00 1A 79 AB CD EF",
        "00:1a:79:ab:cd:ef",
        "001A.79AB.CDEF",
        "0 0 - 1 A : 79AB CD\u00a0EF",
        "00&#58;1A&#58;79&#58;AB&#58;CD&#58;EF",
        "00&amp;#58;1A&amp;#58;79:AB:CD:EF",
        "00:1A:79:00:1A:79:AB:CD:EFAB:CD:EF",
    ],
)
def test_every_accepted_form_of_the_mac_is_filtered(written: str) -> None:
    secrets = addon_stalker.Secrets("http://p.exemplo.invalid/#mac=" + MAC)
    # O corte vem depois do filtro: um MAC no limite não sobra pela metade.
    assert secrets.text(f"Conta {written}", 12) == "Conta"
    assert secrets.reveals(written)


@pytest.mark.parametrize(
    "written",
    [
        "TV <b>Local</b> https://example.invalid/a",
        "TV &lt;b&gt;Local&lt;/b&gt;",
        "TV Local HTTP://example.invalid/<i>x</i>",
        '<img src="x" onerror="y">TV Local',
    ],
)
def test_markup_and_links_leave_the_labels(written: str) -> None:
    secrets = addon_stalker.Secrets("http://portal.invalid/c/#mac=00:1A:79:00:00:01")
    assert secrets.text(written, 60) == "TV Local"
    assert secrets.text("Canal <3 & 5 > 4", 60) == "Canal <3 & 5 > 4"


def test_text_that_never_settles_is_dropped() -> None:
    secrets = addon_stalker.Secrets("http://p.exemplo.invalid/#mac=" + MAC)
    nested = "&" + "amp;" * 40 + "#58;"
    assert secrets.text(nested, 60) == ""
    assert secrets.reveals(nested)
    assert addon_stalker.normalize_mac("00:1A:79:AB:CD:E\ufb00") == ""


def test_limits_apply_while_reading_and_keep_the_old_list(
    lists: ListStore,
    hub: addon_hub.AddonHub,
    portal: Portal,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    addon_id = create(lists, hub, portal)[1]["addon"]["id"]
    portal.channels = [channel(n, f"Novo {n}") for n in range(1, 41)]
    for name, value in (("MAX_ITEMS", 5), ("LIST_MAX_BYTES", 1000)):
        portal.calls.clear()
        with monkeypatch.context() as patch:
            patch.setattr(addon_lists, name, value)
            status, body = addon_lists.handle_post(
                lists, hub, "/api/addons/refresh", {"id": addon_id}
            )
        assert (status, body["error"]) == (502, "a lista passou do limite de tamanho")
        # Parou cedo: não leu as 20 páginas para só então descartar.
        assert portal.actions().count("get_ordered_list") <= 5
        assert lists.public()[addon_id]["live"] == 5
    _status, listed = lists.respond(
        lists.key_of(addon_id), ["catalog", "tv", "canais.json"]
    )
    assert listed["metas"][0]["name"] == "Canal Um HD"


@pytest.mark.parametrize("bad", [b"{" * 300, b"Authorization failed." * 15, []])
def test_discarded_answers_count_in_the_byte_budget(portal: Portal, bad: Any) -> None:
    received: list[int] = []

    def counting(url: str, target: Any, **options: Any) -> None:
        body = io.BytesIO()
        try:
            addon_fetch.download(url, body, **options)
        finally:
            received.append(len(body.getvalue()))
        target.write(body.getvalue())

    account = addon_stalker.account_url(portal.url, MAC)
    portal.channels = [channel(n, f"Canal {n}") for n in range(1, 40)]
    portal.answers["get_genres"], portal.times["get_genres"] = bad, 1
    portal.answers["get_ordered_list"], portal.times["get_ordered_list"] = bad, 1
    with pytest.raises(AddonFetchError, match="too_large"):
        list(
            addon_stalker.Portal(account, counting).channels(
                "0123456789", max_bytes=1000
            )
        )
    # Inclui handshake, perfil e as respostas que a renovação descartou.
    assert portal.tokens == (2 if bad == [] else 3)
    assert sum(received) <= 1000


def test_waiting_for_another_handshake_has_a_deadline(
    portal: Portal, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(addon_stalker, "LINK_SECONDS", 0.05)
    client = session(portal)
    with client._lock:
        started = time.monotonic()
        with pytest.raises(AddonFetchError, match="timeout"):
            client.link("ffmpeg http://localhost/ch/1_")
    assert time.monotonic() - started < 0.3


def test_the_limit_itself_is_accepted(portal: Portal) -> None:
    assert len(list(session(portal).channels("0123456789", max_items=5))) == 5


def test_invalid_unicode_is_refused(
    lists: ListStore, hub: addon_hub.AddonHub, portal: Portal
) -> None:
    bad = "\ud800"
    portal.channels = [channel(1, "Só este", cmd=f"ffmpeg http://localhost/{bad}")]
    status, body = create(lists, hub, portal)
    assert (status, body["error"]) == (400, "a lista não tem canais reconhecidos")
    assert lists.public() == {}
    portal.channels += [
        channel(
            2, f"Nome{bad}", logo=f"https://img.exemplo.invalid/{bad}", xmltv_id=bad
        )
    ]
    status, body = create(lists, hub, portal, name=f"Meu{bad}portal")
    assert (status, body["error"]) == (400, "nome da lista com caractere inválido")
    assert lists.public() == {}
    status, body = create(lists, hub, portal)
    assert status == 200
    ((only,),) = [
        lists.respond(lists.key_of(body["addon"]["id"]), p)[1]["metas"]
        for p in [["catalog", "tv", "canais.json"]]
    ]
    assert only["name"] == "Nome" and "poster" not in only


def test_json_list_skips_the_entry_with_invalid_unicode(lists: ListStore) -> None:
    rows = [
        {"name": "Ruim \ud800", "url": "http://live.exemplo.invalid/1.ts"},
        {"name": "Bom", "url": "http://live.exemplo.invalid/2.ts"},
    ]
    key = lists.add_file("Arquivo", io.BytesIO(json.dumps(rows).encode()))
    _status, listed = lists.respond(key, ["catalog", "tv", "canais.json"])
    assert [meta["name"] for meta in listed["metas"]] == ["Bom"]


def test_any_failure_while_creating_leaves_no_credential(
    lists: ListStore,
    hub: addon_hub.AddonHub,
    portal: Portal,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*_args: object, **_options: object) -> None:
        raise RuntimeError("disco cheio")

    upload = ({"name": "Arquivo"}, "#EXTINF:-1,Um\nhttp://x.exemplo.invalid/1.ts\n")
    for owner, method in (
        (lists, "_index_images"),
        (hub.registry, "install"),
    ):
        with monkeypatch.context() as patch:
            patch.setattr(owner, method, broken)
            with pytest.raises(RuntimeError):
                create(lists, hub, portal)
            with pytest.raises(RuntimeError):
                addon_lists.handle_upload(
                    lists, hub, upload[0], io.BytesIO(upload[1].encode())
                )
        assert lists.public() == {}
    assert create(lists, hub, portal)[0] == 200


@pytest.mark.parametrize("mark", [True, 1, "1", "true", "True"])
def test_censored_accepts_booleans(portal: Portal, mark: Any) -> None:
    portal.genres = [
        {"id": "1", "title": "Geral", "censored": False},
        {"id": "2", "title": "Noite", "censored": mark},
    ]
    portal.channels = [
        channel(1, "Livre", censored="false"),
        channel(2, "Do gênero", "2"),
        channel(3, "Do canal", censored=mark),
    ]
    items = session(portal).channels("0123456789")
    assert [item["grp"] for item in items] == [
        "Geral",
        "Noite 18+ XXX",
        "Geral 18+ XXX",
    ]


# -- link e guia -------------------------------------------------------------


@pytest.mark.parametrize(
    "command", [None, "", "ffmpeg", "rtmp://x/1", "http://x/" + "a" * 2000]
)
def test_channel_without_a_link(portal: Portal, command: Any) -> None:
    portal.answers["create_link"] = {"cmd": command}
    with pytest.raises(AddonFetchError, match="portal_no_link"):
        session(portal).link("ffmpeg http://localhost/ch/1_")
    assert portal.tokens == 2


def test_guide_becomes_xmltv(portal: Portal) -> None:
    portal.guide["1"] += [
        "lixo",
        {"name": "", "start_timestamp": NOW, "stop_timestamp": NOW + 1},
        {"name": "Ao contrário", "start_timestamp": NOW, "stop_timestamp": NOW - 1},
        {"name": "Longe", "start_timestamp": NOW, "stop_timestamp": 10**11},
        {"name": "Só texto", "time": "2027-01-15 08:00:00"},
    ]
    portal.guide["5"] = "lixo"
    text = (
        session(portal)
        .xmltv([("1", "um.br"), ("2", "dois"), ("720", "um.br"), ("5", "cinco")])
        .decode()
    )
    assert text.count("<programme ") == 1
    assert (
        '<programme start="20270115075000 +0000" stop="20270115081000 +0000" '
        'channel="um.br"><title>Jornal &lt;Um&gt;</title>'
        "<desc>Notícias &amp; tempo</desc></programme>"
    ) in text
    # O PHP devolve ``[]`` quando não há guia.
    portal.guide = []  # type: ignore[assignment]
    assert session(portal).has_guide() is False
    assert b"<programme" not in session(portal).xmltv([("1", "um.br")])


# -- como addon --------------------------------------------------------------


def test_portal_enters_disabled_and_plays_after_the_user_enables_it(
    lists: ListStore, hub: addon_hub.AddonHub, portal: Portal, tmp_path: Path
) -> None:
    status, body = create(lists, hub, portal)
    assert status == 200, body
    addon = body["addon"]
    assert addon["enabled"] is False
    assert addon["description"].startswith("Portal Stalker: 5 canais")
    key = lists.key_of(addon["id"])
    assert lists.public()[addon["id"]] == {
        "kind": "stalker",
        "live": 5,
        "movies": 0,
        "series": 0,
        "refreshed_at": NOW,
        "error": "",
        "guide": True,
        "catchup": 0,
    }

    # Desligado: nenhuma fileira, nenhum stream, nenhum guia, nenhum pedido.
    _status, listed = lists.respond(key, ["catalog", "tv", "canais.json"])
    first = listed["metas"][0]["id"]
    portal.calls.clear()
    assert hub.catalogs()["catalogs"] == []
    assert hub.streams("tv", first)["streams"] == []
    assert lists.guide_lookup([first]) == {}
    assert portal.calls == []

    enable(lists, hub, addon["id"])
    page = hub.catalog(addon["id"], "tv", "canais")
    assert [item["name"] for item in page["items"]] == [
        "Canal Um HD",
        "Canal Dois",
        "Canal Três",
        "Canal Cinco",
    ]
    assert page["items"][0]["id"] == first
    # O link nasce a cada pedido: não fica em cache.
    assert "create_link" not in portal.actions()
    links = [hub.streams("tv", first)["streams"][0] for _turn in range(2)]
    assert portal.actions().count("create_link") == 2
    assert links[0]["url"] != links[1]["url"]
    assert links[0]["expires"] is True and links[0]["playable"] is True
    assert (links[0]["name"], links[0]["title"]) == ("Meu portal", "Canal Um HD")

    third = page["items"][2]["id"]
    guide = lists.guide_lookup([first, third])
    assert guide[first]["now"]["title"] == "Jornal <Um>"  # type: ignore[index]
    assert guide[third]["now"]["title"] == "Filme"  # type: ignore[index]

    enable(lists, hub, addon["id"], on=False)
    assert lists.guide_lookup([first]) == {}

    # Remover apaga os canais, a sessão e a credencial.
    status, _body = addon_lists.handle_post(
        lists, hub, "/api/addons/remove", {"id": addon["id"]}
    )
    assert status == 200 and lists.public() == {} and lists._portals == {}
    with pytest.raises(AddonFetchError, match="invalid"):
        lists._portal_guide(key)


def test_offline_channel_does_not_pause_the_portal(
    lists: ListStore, hub: addon_hub.AddonHub, portal: Portal
) -> None:
    addon_id = create(lists, hub, portal)[1]["addon"]["id"]
    enable(lists, hub, addon_id)
    channel_id = hub.catalog(addon_id, "tv", "canais")["items"][0]["id"]
    portal.answers["create_link"] = {"error": "nothing_to_play", "cmd": ""}
    answer = hub.streams("tv", channel_id)
    assert answer["streams"] == [] and answer["addons"][0]["status"] == "ok"
    assert hub.registry.get(addon_id).failures == 0
    # Já a recusa do portal aparece como falha, com o motivo.
    portal.answers["create_link"] = 403
    report = hub.streams("tv", channel_id)["addons"][0]
    assert report["message"] == "o portal recusou este MAC ou a conta está bloqueada"
    assert hub.registry.get(addon_id).failures == 1
    unknown = channel_id[:-16] + "0" * 16
    assert hub.streams("tv", unknown)["addons"][0]["status"] == "http_404"


def test_failed_creation_and_failed_reload(
    lists: ListStore, hub: addon_hub.AddonHub, portal: Portal
) -> None:
    portal.answers["get_ordered_list"] = {"total_items": 0, "data": []}
    status, body = create(lists, hub, portal)
    assert (status, body["error"]) == (400, "a lista não tem canais reconhecidos")
    portal.profile = {"blocked": 1}
    status, body = create(lists, hub, portal)
    assert body["error"] == "o portal recusou este MAC ou a conta está bloqueada"
    assert lists.public() == {} and hub.registry.all() == []

    portal.answers.clear()
    portal.profile = {}
    addon_id = create(lists, hub, portal)[1]["addon"]["id"]
    for answer, message in (
        (b"{", "o portal respondeu algo que não é o esperado"),
        ({"data": []}, "a lista não tem canais reconhecidos"),
    ):
        portal.answers["get_ordered_list"] = answer
        status, body = addon_lists.handle_post(
            lists, hub, "/api/addons/refresh", {"id": addon_id}
        )
        assert (status, body["error"]) == (502, message)
        # O conteúdo anterior continua valendo.
        assert lists.public()[addon_id]["live"] == 5
        assert lists.public()[addon_id]["error"] == message


def test_guide_is_optional(
    lists: ListStore, hub: addon_hub.AddonHub, portal: Portal
) -> None:
    portal.answers["get_epg_info"] = 404
    addon_id = create(lists, hub, portal)[1]["addon"]["id"]
    assert lists.public()[addon_id]["guide"] is False
    refresh = ("/api/addons/refresh", {"id": addon_id})
    portal.answers.clear()
    assert addon_lists.handle_post(lists, hub, *refresh)[0] == 200
    assert lists.public()[addon_id]["guide"] is True
    # Falha passageira não tira o guia; o portal dizer que não tem, tira.
    portal.answers["get_epg_info"] = 404
    assert addon_lists.handle_post(lists, hub, *refresh)[0] == 200
    assert lists.public()[addon_id]["guide"] is True
    portal.answers["get_epg_info"] = {"data": []}
    assert addon_lists.handle_post(lists, hub, *refresh)[0] == 200
    assert lists.public()[addon_id]["guide"] is False


def test_label_with_a_credential_is_refused(
    lists: ListStore, hub: addon_hub.AddonHub, portal: Portal
) -> None:
    for name in (
        f"Conta {MAC.lower()}",
        "Portal 127.0.0.1",
        MAC.replace(":", "&#58;"),
        MAC.replace(":", "&amp;#x3a;"),
        MAC.replace(":", " "),
        "a" * 50 + " 127.0.0.1x",
        "a" * 50 + "127.0.0.1",
        "a" * 80 + MAC,
        "x127%2E0%2E0%2E1x",
    ):
        status, body = create(lists, hub, portal, name=name)
        assert status == 400 and "não ponha nele" in body["error"]
        assert MAC not in body["error"] and "127.0.0.1" not in body["error"]
    assert create(lists, hub, portal, name=None)[1]["error"] == "dê um nome à lista"
    assert portal.calls == []


def test_credentials_stay_out_of_responses_and_logs(
    tmp_path: Path,
    portal: Portal,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    monkeypatch.setattr(crs, "_ADDON_HUB", None)
    monkeypatch.setattr(crs, "_ADDON_LISTS", None)
    monkeypatch.setattr(crs, "_log_requests_enabled", lambda: True)
    monkeypatch.setattr(crs._addon_hub(), "_stream_guard", lambda _url: True)
    payload = {
        "kind": "stalker",
        "name": "Meu portal",
        "portal": portal.url,
        "mac": MAC,
    }
    seen = b""
    try:
        with server_for() as (port, _store):

            def call(method: str, path: str, body: Any = None) -> dict[str, Any]:
                nonlocal seen
                status, _headers, data = request(port, method, path, body, token=True)
                assert status == 200, data
                seen += data
                return json.loads(data)

            addon_id = call("POST", "/api/addons/lists", payload)["addon"]["id"]
            call("POST", "/api/addons/update", {"id": addon_id, "enabled": True})
            assert call("GET", "/api/addons")["lists"][addon_id]["live"] == 5
            catalog = call("GET", f"/api/addons/catalog/{addon_id}/tv/canais")
            channel_id = catalog["items"][0]["id"]
            call("GET", f"/api/addons/meta/tv/{channel_id}")
            assert call("GET", f"/api/addons/streams/tv/{channel_id}")["streams"]
            call("POST", "/api/addons/refresh", {"id": addon_id})
            portal.profile = {"blocked": 1}
            portal.expire()
            status, _headers, data = request(
                port, "POST", "/api/addons/refresh", {"id": addon_id}, token=True
            )
            assert status == 502
            seen += data
    finally:
        crs._addon_hub().close()
    output = capfd.readouterr()
    assert "/api/addons/lists" in output.err
    address = portal.url.split("/")[2]
    for text in (seen.decode(), output.err, output.out):
        assert MAC not in text and MAC.replace(":", "%3A") not in text
        assert address not in text and "TOKEN" not in text
    # A credencial mora só no banco das listas, que nasce 0600.
    holders = {
        path.name
        for path in tmp_path.rglob("*")
        if path.is_file() and MAC.encode() in path.read_bytes()
    }
    assert holders == {addon_lists.DB_NAME}
    assert (tmp_path / addon_lists.DB_NAME).stat().st_mode & 0o777 == 0o600


def test_access_log_hides_the_stream_address() -> None:
    line = f'"GET /hls-proxy?url=http%3A%2F%2Fx%2F1%3Fmac%3D{MAC}&sid=1 HTTP/1.1" 200'
    assert crs._redact_path_token(line) == (
        '"GET /hls-proxy?url=[url]&sid=1 HTTP/1.1" 200'
    )


def test_the_label_is_checked_as_it_will_be_stored(lists: ListStore) -> None:
    payload = {"kind": "stalker", "portal": "http://nas/c/", "mac": MAC}
    # Inteiro é outra palavra; cortado em 60 sobra o host.
    label = "a" * 56 + " nascente"
    with pytest.raises(AddonContractError, match="não ponha nele"):
        addon_lists.create(lists, {**payload, "name": label})
    assert lists.public() == {}


# -- cabeçalhos com credencial na rede ---------------------------------------


def test_same_service() -> None:
    same = addon_fetch._same_service
    assert same("http://a.invalid/x", "http://a.invalid/y")
    assert same("http://a.invalid/x", "https://a.invalid/x")
    assert not same("https://a.invalid/x", "http://a.invalid/x")
    assert not same("http://a.invalid:8080/x", "https://a.invalid/x")
    assert not same("http://a.invalid/x", "https://a.invalid:8443/x")
    assert not same("http://a.invalid/x", "http://b.invalid/x")


def test_redirect_to_another_server_loses_the_credentials(portal: Portal) -> None:
    seen: list[str | None] = []

    class Redirect(BaseHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            pass

        def do_GET(self) -> None:
            seen.append(self.headers.get("Cookie"))
            target = "/fim" if self.path == "/inicio" else portal.url
            self.send_response(302)
            self.send_header("Location", target)
            self.send_header("Content-Length", "0")
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    try:
        with pytest.raises(AddonFetchError, match="http_404"):
            addon_fetch.download(
                f"http://127.0.0.1:{server.server_address[1]}/inicio",
                io.BytesIO(),
                limit=1000,
                timeout=5,
                headers={"Cookie": "mac=x"},
            )
    finally:
        server.shutdown()
        server.server_close()
    assert seen == ["mac=x", "mac=x"]
    assert "Cookie" not in portal.calls[-1][2]
