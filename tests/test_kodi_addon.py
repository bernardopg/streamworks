"""ADD-13: addon do Kodi contra um Control Room sintético, com stubs de ``xbmc``."""

from __future__ import annotations

import json
import re
import runpy
import socket
import ssl
import struct
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import parse_qs, parse_qsl, urlsplit

import pytest
from support import kodi_stubs
from support.kodi_server import TOKEN, _send, control_room, fixture

kodi_stubs.install()

from resources.lib import client as http  # noqa: E402
from resources.lib import app, kodi, models, playback  # noqa: E402

BASE = "plugin://plugin.video.streamworks/"
SECRET = "segredo-da-fonte"
SERIES = "series_358771498bcb5680fb9e"
HEADERS = {
    "User-Agent": "UA Sintético/1",
    "referer": "https://origem.example.test/a?b=c&d",
    "Authorization": "Bearer nao-pode",
    "X-Outro": "nao",
}


@pytest.fixture
def room():
    with control_room() as value:
        yield value


@pytest.fixture
def run(room, tmp_path):
    """Executa uma ação do addon já configurado e devolve o que ele fez."""
    settings = {
        "server": room.base,
        "token": TOKEN,
        "insecure_confirmed": room.base,
    }

    def execute(query="", state=None, handle="1", **overrides):
        prepared = kodi_stubs.reset(tmp_path, {**settings, **overrides})
        for name, value in (state or {}).items():
            setattr(prepared, name, value)
        kodi.run([BASE, handle, "?" + query if query else ""])
        return prepared

    return execute


def labels(state):
    return [item.label for _url, item, _folder in state.items]


def queries(state):
    return [dict(parse_qsl(urlsplit(url).query)) for url, _item, _folder in state.items]


def text(name):
    return kodi_stubs.strings("pt_br")[app.TEXT[name]]


def variant(url, media="HLS", **extra):
    base = fixture("channel-groups")["groups"][0]["variants"][0]
    return {**base, "url": url, "format": media, **extra}


def set_channel(room, *variants):
    lookup = fixture("channel-groups-lookup")
    lookup["groups"]["NEWS"]["variants"] = list(variants)
    room.answers["/api/channel-groups/lookup"] = lookup


# --- Listas -------------------------------------------------------------------


def test_root_lists_sections_without_network(room, run):
    state = run()
    assert labels(state) == [
        text(name) for name in ("live", "cinema", "favorites", "search", "settings")
    ]
    assert state.finished == [(True, True)] and room.calls == []
    # Ação desconhecida ou parâmetro estranho não derruba o addon.
    assert labels(run("action=nada&x=1")) == labels(state)


def test_live_categories_and_channels_show_what_is_on(room, run):
    assert labels(run("action=live")) == [
        "Em Destaque (24)",
        "Notícias (1)",
        "Todos os Canais (1)",
    ]
    state = run("action=channels&category=noticias")
    [(url, item, folder)] = state.items
    assert item.label == "Jornal · Jornal" and not folder
    assert item.properties == {"IsPlayable": "true"}
    assert item.tag.values["Title"] == "Jornal"
    assert item.tag.values["Plot"].startswith(text("now") + ": ")
    assert dict(parse_qsl(urlsplit(url).query)) == {
        "action": "play_channel",
        "key": "NEWS",
    }
    # Guia muda com o relógio: o Kodi não pode reaproveitar a lista.
    assert state.finished == [(True, False)] and state.content == "videos"


def test_channels_survive_a_broken_guide(room, run):
    room.answers["/api/guide"] = 500
    state = run("action=channels&category=noticias")
    assert labels(state) == ["Jornal"]
    assert state.log == ["[plugin.video.streamworks] guide: server"]


def test_guide_shows_next_programme_when_nothing_is_on(room, run):
    room.answers["/api/guide"] = {
        "guide": {"news.br": {"next": {"title": "Tarde", "start": 0, "stop": 60}}}
    }
    [(_url, item, _folder)] = run("action=channels&category=noticias").items
    assert item.label == "Jornal"
    assert item.tag.values["Plot"].startswith(text("next"))


def test_channel_pagination(room, run):
    page = fixture("channel-groups")
    page["total"] = 130
    room.answers["/api/channel-groups"] = page
    state = run("action=channels&category=noticias&offset=60")
    assert labels(state)[-1] == text("next_page") + " (3/3)"
    assert queries(state)[-1] == {
        "action": "channels",
        "offset": "120",
        "category": "noticias",
    }
    assert room.calls[0][1]["offset"] == "60" and room.calls[0][1]["limit"] == "60"
    # Última página, "destaque" (que ignora offset) e deslocamento inválido.
    assert len(run("action=channels&category=noticias&offset=120").items) == 1
    assert len(run("action=channels&category=destaque").items) == 1
    run("action=channels&category=noticias&offset=-5")
    assert [c for c in room.calls if c[0] == "/api/channel-groups"][-1][1][
        "offset"
    ] == "0"


def test_cinema_movies_series_seasons_and_episodes(room, run):
    summary = fixture("vod-summary")
    summary["genres_by"] = {"movies": [{"value": "Drama", "count": 7}], "series": []}
    room.answers["/api/vod/summary"] = summary
    assert labels(run("action=cinema")) == [
        text("movies"),
        text("series"),
        text("movies_by_genre"),
    ]
    genres = run("action=genres&kind=movies")
    assert labels(genres) == ["Drama (7)"]
    assert queries(genres) == [{"action": "movies", "genre": "Drama"}]
    assert run("action=genres&kind=series").notices == [text("empty")]

    movies = run("action=movies&genre=Drama")
    assert labels(movies) == ["Lua"] and movies.content == "movies"
    assert room.calls[-1][1]["genre"] == "Drama"
    assert room.calls[-1][1]["view"] == "titles"

    [(url, item, folder)] = run("action=series").items
    assert folder and item.label == "Minha Série (2020)"
    assert item.art["poster"] == models.TMDB_IMAGE + "w500/capa-da-serie.jpg"
    assert item.art["fanart"] == models.TMDB_IMAGE + "w1280/fundo-da-serie.jpg"
    assert item.tag.values["Duration"] == 45 * 60
    assert item.tag.values["Genres"] == ["Drama"]
    assert parse_qs(urlsplit(url).query)["id"] == [SERIES]

    seasons = run("action=seasons&id=" + SERIES)
    assert labels(seasons) == [text("season") + " 1 (1)", text("season") + " 2 (1)"]
    episodes = run(f"action=episodes&id={SERIES}&season=1")
    assert room.calls[-1][1]["season"] == "1"
    assert labels(episodes) == ["1x01 · A Chegada"]
    assert episodes.items[0][1].tag.values["TvShowTitle"] == "Minha Série"


def test_single_season_goes_straight_to_episodes(room, run):
    path = f"/api/vod/series/{SERIES}/episodes"
    page = fixture("vod-series-episodes")
    page["seasons"] = page["seasons"][:1]
    room.answers[path] = page
    assert labels(run("action=seasons&id=" + SERIES)) == ["1x01 · A Chegada"]


def test_series_that_left_the_catalog_is_empty_and_id_is_escaped(room, run):
    state = run("action=seasons&id=..%2Fpreferences")
    assert state.notices == [text("empty")] and state.alerts == []
    assert room.paths() == ["/api/vod/series/..%2Fpreferences/episodes"]
    room.answers[f"/api/vod/series/{SERIES}/episodes"] = 500
    assert run("action=seasons&id=" + SERIES).notices == [text("error_server")]


def test_empty_catalog_and_missing_vod_have_clear_messages(room, run):
    room.answers["/api/channel-groups"] = {"groups": [], "total": 0}
    state = run("action=channels&category=noticias")
    assert state.notices == [text("empty")] and state.finished[0][0]
    room.answers["/api/vod/summary"] = {"available": False}
    room.answers["/api/vod/movies"] = {"available": False, "items": [], "total": 0}
    for query in ("action=cinema", "action=movies"):
        state = run(query)
        assert state.notices == [text("cinema_unavailable")]
        assert state.finished == [(False, True)]


def test_search_groups_results_and_skips_empty_ones(room, run):
    room.answers["/api/vod/series"] = {"items": [], "total": 0}
    state = run("action=search", {"typed": "  jornal "})
    assert labels(state) == [text("channels") + " (1)", text("movies") + " (1)"]
    assert queries(state)[0] == {"action": "channels", "q": "jornal"}
    assert {query.get("q") for _p, query, _h in room.calls} == {"jornal"}
    # O termo já na URL não abre o teclado de novo; sem termo, nada acontece.
    assert len(run("action=search&q=lua").items) == 2
    before = len(room.calls)
    assert run("action=search").finished == [(False, True)]
    assert len(room.calls) == before


# --- Favoritos ----------------------------------------------------------------


def favorite(key, **channel):
    return {"key": key, "channel": {"id": "x", "title": key, **channel}}


def test_favorites_use_current_data_and_keep_missing_ones(room, run):
    room.answers["/api/preferences"] = {
        "preferences": {
            "favorites": [
                favorite("NEWS", id="news", country="BR"),
                favorite("SUMIU", title="Canal Antigo", country="BR"),
                favorite("vod:vod_1", title="Filme Salvo"),
                favorite("NEWS", id="news"),
                {"key": ""},
            ],
            "workspace": {
                "saved": [
                    {"kind": "series", "item": {"id": SERIES, "title": "Minha Série"}},
                    {"kind": "movie", "item": {"id": "vod_1", "title": "Repetido"}},
                    {"kind": "addon", "item": {"id": "tt1", "name": "De addon"}},
                ]
            },
        }
    }
    state = run("action=favorites")
    assert labels(state) == [
        "Jornal · Jornal",
        "Canal Antigo",
        "Filme Salvo",
        "Minha Série",
    ]
    assert [query["action"] for query in queries(state)] == [
        "play_channel",
        "play_channel",
        "play_item",
        "seasons",
    ]
    assert queries(state)[2]["id"] == "vod_1"


@pytest.mark.parametrize(
    ("key", "channel", "found", "expected"),
    [
        # Chave antiga sem país: a edição do país salvo, nunca outra.
        ("ESPN", {"country": "US"}, {"ESPN": "BR", "ESPN@US": "US"}, "ESPN@US"),
        ("ESPN", {"country": "US"}, {"ESPN": "BR"}, None),
        ("ESPN", {"catalog": {"country": "us"}}, {"ESPN@US": "US"}, "ESPN@US"),
        ("ESPN@US", {}, {"ESPN": "BR"}, None),
        ("ESPN@ZZ", {}, {"ESPN": ""}, "ESPN"),
        ("ESPN", {"country": ""}, {"ESPN@ZZ": ""}, "ESPN@ZZ"),
        ("ESPN", {}, {"ESPN": "BR"}, "ESPN"),
        ("fonte", {"id": "fonte"}, {"fonte": "BR"}, "fonte"),
        ("ESPN", {}, {}, None),
    ],
)
def test_favorite_never_changes_country(key, channel, found, expected):
    document = {"preferences": {"favorites": [favorite(key, **channel)]}}
    [entry] = models.favorite_list(document)
    lookup = models.channel_lookup(
        {
            "groups": {
                name: {"key": name, "country": country, "variants": [{"id": "v"}]}
                for name, country in found.items()
            }
        }
    )
    current = models.resolve_favorite(entry, lookup)
    assert (current and current["key"]) == expected


def test_favorite_prefers_the_card_that_has_its_source():
    entry = {
        "id": "A",
        "keys": ["A", "A@US"],
        "strict": False,
        "country": "",
        "source_id": "fonte-2",
    }
    cards = {
        "A": {"key": "A", "ids": ["fonte-1"], "country": ""},
        "A@US": {"key": "A@US", "ids": ["fonte-2"], "country": "US"},
    }
    assert models.resolve_favorite(entry, cards)["key"] == "A@US"


def test_playing_a_favorite_falls_back_to_edition_then_saved_copy(room, run):
    url = room.base + "/media/a.mp4"
    saved = favorite("ESPN", country="US", url=url + "?copia", format="MP4")
    room.answers["/api/preferences"] = {"preferences": {"favorites": [saved]}}
    room.answers["/api/channel-groups/lookup"] = {"groups": {}}
    assert run("action=play_channel&key=ESPN").played == [url + "?copia"]

    card = {"key": "ESPN@US", "country": "US", "variants": [variant(url, "MP4")]}

    def lookup(handler, query):
        found = {"ESPN@US": card} if "ESPN@US" in query["keys"] else {}
        _send(handler, 200, json.dumps({"groups": found}).encode())

    room.answers["/api/channel-groups/lookup"] = lookup
    assert run("action=play_channel&key=ESPN").played[0].startswith(url + "|")
    state = run("action=play_channel&key=OUTRO")
    assert state.resolved[0][0] is False and state.notices == [text("no_source")]


# --- Reprodução ---------------------------------------------------------------


def test_hls_uses_adaptive_with_encoded_headers(room, run):
    set_channel(room, variant(room.base + "/media/a.m3u8", headers=HEADERS))
    state = run("action=play_channel&key=NEWS")
    [(ok, item)] = state.resolved
    encoded = (
        "User-Agent=UA%20Sint%C3%A9tico%2F1"
        "&Referer=https%3A%2F%2Forigem.example.test%2Fa%3Fb%3Dc%26d"
    )
    assert ok and item.path == room.base + "/media/a.m3u8"
    assert item.mime == "application/vnd.apple.mpegurl" and item.lookup is False
    assert item.tag.values["Title"] == "Jornal"
    assert item.properties == {
        "inputstream": "inputstream.adaptive",
        "inputstream.adaptive.manifest_headers": encoded,
        "inputstream.adaptive.stream_headers": encoded,
    }
    # Uma fonte só: a sonda gastaria a única conexão do provedor.
    assert "/media/a.m3u8" not in room.paths()
    # Sem o inputstream.adaptive, o player nativo lê os cabeçalhos do caminho.
    [(_ok, item)] = run("action=play_channel&key=NEWS", {"adaptive": False}).resolved
    assert item.path.endswith("a.m3u8|" + encoded) and item.properties == {}


def test_movie_plays_natively(room, run):
    sources = fixture("vod-sources")
    sources["items"][0]["url"] = room.base + "/media/lua.mp4"
    room.answers["/api/vod/sources"] = sources
    [(ok, item)] = run("action=play_item&id=vod_1").resolved
    assert ok and item.path == room.base + "/media/lua.mp4"
    assert item.mime == "" and item.lookup is True


def test_next_source_when_the_first_fails(room, run):
    room.media["/dead.m3u8"] = (404, "text/plain", b"x")
    room.media["/empty.m3u8"] = (200, "text/plain", b"")
    room.media["/broken"] = (200, "video/mp4", b"nao e video")
    room.media["/good"] = (200, "application/dash+xml", b"<MPD/>")
    urls = [room.base + p for p in ("/dead.m3u8", "/empty.m3u8", "/broken", "/good")]
    set_channel(room, *(variant(url, "", headers={"Cookie": "a=1"}) for url in urls))
    state = run("action=play_channel&key=NEWS", {"outcomes": ["broken", "ok"]})
    # Duas caem na sonda; a terceira só o player recusa; a quarta toca.
    assert state.played == [urls[2] + "|Cookie=a%3D1", urls[3]]
    assert len(state.resolved) == 1
    assert state.builtins == ["Dialog.Close(okdialog)"] and state.notices == []
    probes = [headers for path, _q, headers in room.calls if path == "/good"]
    assert probes[0]["Cookie"] == "a=1" and "Authorization" not in probes[0]


def test_every_source_failing_ends_with_a_message(room, run):
    set_channel(room, variant(room.base + "/a.mp4", "MP4"))
    state = run("action=play_channel&key=NEWS", {"outcomes": ["error"]})
    assert state.notices == [text("no_source")] and len(state.resolved) == 1
    set_channel(room, *(variant(f"{room.base}/{n}.mp4") for n in range(12)))
    state = run("action=play_channel&key=NEWS")
    assert state.resolved[0][0] is False and state.played == []
    probed = [path for path in room.paths() if path.endswith(".mp4")]
    assert len(probed) == playback.MAX_SOURCES


@pytest.mark.parametrize("outcome", ["user", "ended", "other", "silent"])
def test_giving_up_does_not_open_another_source(room, run, outcome):
    for name in ("/a", "/b"):
        room.media[name] = (200, "video/mp4", b"video")
    set_channel(room, *(variant(room.base + n, "MP4") for n in ("/a", "/b")))
    state = run("action=play_channel&key=NEWS", {"outcomes": [outcome]})
    assert len(state.played) == 1 and state.notices == []


def test_kodi_closing_interrupts_the_wait(room, run):
    set_channel(room, variant(room.base + "/a.mp4", "MP4"))
    for outcome in ("silent", "user"):

        def close():
            kodi_stubs.state.abort = True

        state = run(
            "action=play_channel&key=NEWS", {"outcomes": [outcome], "on_wait": close}
        )
        assert state.waits == 1 and state.notices == []


def test_vanished_title_and_server_error_when_playing(room, run):
    room.answers["/api/vod/sources"] = 404
    state = run("action=play_item&id=vod_1")
    assert state.notices == [text("no_source")] and state.resolved[0][0] is False
    room.answers["/api/vod/sources"] = 500
    state = run("action=play_item&id=vod_1")
    assert state.notices == [text("error_server")] and state.finished == []
    assert state.resolved[0][0] is False


@pytest.mark.parametrize(
    "url",
    [
        "plugin://plugin.video.outro/?x=1",
        "file:///etc/passwd",
        "smb://nas.example.test/a.mp4",
        "http://",
        "http://host.example.test:porta/a",
        "http://host.example.test/a b",
        "http://host.example.test/a\nb",
        "http://[::1/a",
        None,
    ],
)
def test_unsafe_urls_never_reach_the_player(url):
    assert playback.safe_url(url) == ""


def test_source_cannot_choose_player_options():
    url = playback.safe_url("https://a.example.test/x.mp4|verifypeer=false")
    assert url == "https://a.example.test/x.mp4%7Cverifypeer=false"
    headers = playback.safe_headers(
        {"User-Agent": "a\r\nX: 1", "Cookie": "", "Origin": "o" * 3000, "Referer": "r"}
    )
    assert headers == {"Referer": "r"}
    assert playback.encode_headers({"Cookie": "a&b|c"}) == "Cookie=a%26b%7Cc"


def test_media_kind_from_format_content_type_and_extension():
    kind = playback.media_kind
    source = models.Source
    assert kind(source("https://a.test/x", media="dash")) == playback.DASH
    assert kind(source("https://a.test/x.MPD?y")) == playback.DASH
    assert kind(source("https://a.test/x.m3u8?y")) == playback.HLS
    assert kind(source("https://a.test/x"), "audio/x-mpegURL") == playback.HLS
    assert kind(source("https://a.test/m3u8"), "video/mp4") == playback.OTHER
    # Cabeçalho HTTP não existe em RTMP: o caminho fica limpo.
    rtmp = source("rtmp://a.test/live", {"User-Agent": "x"})
    assert playback.prepare(rtmp, True).path == "rtmp://a.test/live"
    assert playback.probe(rtmp, None) == (True, "")


def test_guard_blocks_private_addresses():
    def guard(address, **options):
        return playback.Guard(
            "https://casa.example.test/catalog", resolve=lambda _h: [address], **options
        )

    url = "http://fonte.example.test/a"
    for address in (
        "192.168.0.1",
        "127.0.0.1",
        "169.254.169.254",
        "100.64.0.1",
        "::1",
        "::ffff:10.0.0.1",
        "fe80::1%eth0",
        "224.0.0.1",
        "lixo",
    ):
        assert not guard(address).allows(url), address
        assert guard(address, allow_local=True).allows(url)
        assert guard(address).allows("http://CASA.example.test/a")
    assert guard("93.184.216.34").allows(url)

    def no_dns(_host):
        raise socket.gaierror

    assert not playback.Guard("https://a.test", resolve=no_dns).allows(url)
    assert playback.is_local("127.0.0.1")


def test_local_stream_needs_the_setting(room, run, monkeypatch):
    monkeypatch.setattr(playback, "is_local", lambda *_a: True)
    port = urlsplit(room.base).port
    set_channel(room, variant(f"http://localhost:{port}/a.mp4", "MP4"))
    assert run("action=play_channel&key=NEWS").notices == [text("no_source")]
    state = run("action=play_channel&key=NEWS", allow_local_streams="true")
    assert len(state.played) == 1


def test_probe_checks_redirects_and_leaves_tls_to_the_player(room, monkeypatch):
    def redirect(target):
        return lambda handler, _q: _send(handler, 302, b"", {"Location": target})

    room.media["/video"] = (200, "video/mp4", b"abc")
    room.answers["/ok"] = redirect("/video")
    room.answers["/lan"] = redirect("http://10.0.0.1/admin")
    room.answers["/file"] = redirect("ftp://a.example.test/x")
    room.answers["/loop"] = redirect("/loop")
    guard = playback.Guard(room.base, resolve=lambda host: [host])

    def probe(path):
        return playback.probe(models.Source(room.base + path), guard, seconds=2)

    assert probe("/ok") == (True, "video/mp4")
    assert not probe("/lan")[0] and not probe("/file")[0] and not probe("/loop")[0]

    def broken(*_a, **_k):
        raise playback.urllib.error.URLError(ssl.SSLError("certificado"))

    monkeypatch.setattr(playback.urllib.request.OpenerDirector, "open", broken)
    assert probe("/ok") == (True, "")


def test_probe_gives_up_on_a_silent_source(room):
    room.answers["/lento"] = lambda _handler, _q: room.release.wait(5)
    source = models.Source(room.base + "/lento")
    started = time.monotonic()
    assert playback.probe(source, playback.Guard(room.base), 0.2) == (False, "")
    assert time.monotonic() - started < 2


def test_playable_stops_on_cancel_and_deadline():
    guard = playback.Guard("https://a.test", allow_local=True)
    sources = [models.Source("https://b.test/a.mp4")]
    assert len(list(playback.playable(sources, guard, True))) == 1
    assert not list(playback.playable(sources, guard, True, lambda: True))
    assert not list(playback.playable(sources, guard, True, seconds=-1))


# --- Configuração e erros -----------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (" https://casa.example.test/catalog/ ", "https://casa.example.test/catalog"),
        ("casa.example.test", "https://casa.example.test"),
        ("http://192.168.0.10:8472/app/#/live", "http://192.168.0.10:8472"),
        ("http://[fd00::1]:8472", "http://[fd00::1]:8472"),
        ("https://bücher.example.test", "https://xn--bcher-kva.example.test"),
    ],
)
def test_server_address_is_normalized(raw, expected):
    assert http.normalize_server(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "ftp://a.test",
        "https://user:senha@a.test",
        "https://a.test/?token=x",
        "https://a.test:porta",
        "https://",
        "https://a.test/a b",
        "https://a..test",
    ],
)
def test_bad_server_address(raw):
    with pytest.raises(http.ApiError, match="^bad_address$"):
        http.normalize_server(raw)


def test_missing_configuration_opens_the_settings(room, run):
    state = run("action=live", server="")
    assert state.alerts == [text("error_not_configured")]
    assert state.settings_opened == 1 and state.finished == [(False, True)]
    assert run("action=settings").settings_opened == 1


def test_plain_http_needs_confirmation_per_address(room, run):
    for query in ("action=live", "action=play_channel&key=NEWS"):
        state = run(query, {"answer_yes": False}, insecure_confirmed="http://outro")
        assert state.questions == [(text("insecure_title"), text("insecure_body"))]
        assert state.notices == [text("insecure_refused")]
        assert room.calls == [] and "swd_" not in repr(state.questions)
        assert state.settings["insecure_confirmed"] == "http://outro"
    assert state.resolved[0][0] is False
    state = run("action=live", insecure_confirmed="")
    assert state.settings["insecure_confirmed"] == room.base and room.calls
    assert run("action=live").questions == []


def test_https_is_not_questioned(run):
    kodi_stubs.reset("", {"server": "https://casa.example.test"})
    ui = kodi.KodiUi(BASE, 1)
    assert app.App(ui).client().server == "https://casa.example.test"
    assert kodi_stubs.state.questions == []


@pytest.mark.parametrize(
    ("status", "kind", "dialog"),
    [
        (401, "unauthorized", True),
        (403, "forbidden", True),
        (404, "not_found", True),
        (429, "rate_limited", False),
        (500, "server", False),
        (503, "server", False),
        (302, "redirect", True),
    ],
)
def test_http_errors_have_their_own_message(room, run, status, kind, dialog):
    room.answers["/api/categories"] = status
    state = run("action=live")
    assert (state.alerts if dialog else state.notices) == [text("error_" + kind)]
    assert state.finished == [(False, True)]
    assert state.log == [f"[plugin.video.streamworks] live: {kind}"]


def test_redirect_never_carries_the_token(room, run):
    room.answers["/api/categories"] = lambda handler, _q: _send(
        handler, 302, b"", {"Location": room.base + "/roubo"}
    )
    assert run("action=live").alerts == [text("error_redirect")]
    assert room.paths() == ["/api/categories"]


@pytest.mark.parametrize("body", [b"{", b"[1]", b"[" * 200_000, b"\xff\xfe"])
def test_invalid_json(room, run, body):
    room.answers["/api/categories"] = body
    assert run("action=live").notices == [text("error_invalid")]


def test_corrupt_gzip_is_invalid(room, run):
    room.answers["/api/categories"] = lambda handler, _q: _send(
        handler, 200, b"nao e gzip", {"Content-Encoding": "gzip"}
    )
    assert run("action=live").notices == [text("error_invalid")]


def test_huge_answers_stop_early_even_compressed(room):
    # O servidor sintético comprime: 4 MB de zeros viram uns 4 KB na rede.
    room.answers["/api/categories"] = b" " * 4_000_000
    client = http.Client(room.base, TOKEN, max_bytes=100_000)
    with pytest.raises(http.ApiError, match="^too_large$"):
        client.get("/api/categories")


def test_deadline_covers_the_whole_answer(room):
    def drip(handler, _query):
        handler.send_response(200)
        handler.end_headers()
        while not room.release.wait(0.02):
            handler.wfile.write(b" ")

    room.answers["/api/categories"] = drip
    client = http.Client(room.base, TOKEN, total_seconds=0.3)
    started = time.monotonic()
    with pytest.raises(http.ApiError, match="^timeout$"):
        client.get("/api/categories")
    assert time.monotonic() - started < 3


def test_silent_server_times_out(room):
    room.answers["/api/categories"] = lambda _h, _q: room.release.wait(5)
    client = http.Client(room.base, TOKEN, socket_seconds=0.2)
    with pytest.raises(http.ApiError, match="^timeout$"):
        client.get("/api/categories")


def test_cancelled_request_is_silent(room, run):
    state = run("action=live", {"abort": True})
    assert state.alerts == state.notices == [] and state.finished == [(False, True)]


def test_server_down_and_reset(run):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        base = f"http://127.0.0.1:{probe.getsockname()[1]}"
        state = run("action=live", server=base, insecure_confirmed=base)
    assert state.notices == [text("error_offline")]


def test_connection_dropped_mid_answer(room):
    def drop(handler, _query):
        handler.send_response(200)
        handler.send_header("Content-Length", "100")
        handler.end_headers()
        handler.wfile.write(b"{")
        handler.wfile.flush()
        linger = struct.pack("ii", 1, 0)
        handler.connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, linger)
        handler.connection.close()

    room.answers["/api/categories"] = drop
    with pytest.raises(http.ApiError, match="^(offline|invalid)$"):
        http.Client(room.base, TOKEN).get("/api/categories")


def test_tls_failure_has_its_own_message(room, run):
    # Endereço https numa porta que fala HTTP puro.
    state = run("action=live", server=room.base.replace("http:", "https:"))
    assert state.alerts == [text("error_tls")] and room.calls == []


def test_proxy_from_the_environment_never_sees_the_token(room, monkeypatch):
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    monkeypatch.setenv("no_proxy", "")
    assert http.Client(room.base, TOKEN).get("/api/categories")["ok"]


def test_connection_check(room, run):
    state = run("action=test", handle="-1")
    assert state.alerts == [text("test_ok") % 1 + "\n" + text("test_favorites_ok")]
    assert state.finished == []
    room.answers["/api/preferences"] = 401
    room.answers["/api/categories"] = {
        "categories": [{"slug": "destaque", "count": 24}]
    }
    assert run("action=test").alerts == [
        text("test_empty") + "\n" + text("test_favorites_denied")
    ]
    room.answers["/api/preferences"] = 500
    state = run("action=test", handle="-1")
    assert state.alerts == [] and state.notices == [text("error_server")]


# --- Cache --------------------------------------------------------------------


def cached(tmp_path):
    folder = tmp_path / "addon_data/plugin.video.streamworks/cache"
    return sorted(folder.glob("*")) if folder.exists() else []


def test_cache_revalidates_with_etag(room, run, tmp_path):
    first = labels(run("action=live"))
    assert "If-None-Match" not in room.calls[-1][2] and len(cached(tmp_path)) == 1
    assert labels(run("action=live")) == first
    assert room.calls[-1][2]["If-None-Match"]
    # Catálogo novo entra na hora; outro token não herda a lista.
    room.answers["/api/categories"] = {"categories": [{"slug": "a", "count": 1}]}
    assert labels(run("action=live")) == ["a (1)"]
    room.token = "outro"
    run("action=live", token="outro")
    assert "If-None-Match" not in room.calls[-1][2]
    # Entrada estragada é ignorada.
    for path in cached(tmp_path):
        path.write_text("[]", encoding="utf-8")
    assert labels(run("action=live", token="outro")) == ["a (1)"]


def test_revoked_token_does_not_show_the_cached_list(room, run):
    run("action=live")
    room.token = "trocado"
    state = run("action=live")
    assert state.items == [] and state.alerts == [text("error_unauthorized")]


def test_cache_is_bounded_and_tolerates_a_read_only_disk(tmp_path):
    cache = http.Cache(str(tmp_path / "cache"))
    for index in range(cache.MAX_FILES + 5):
        cache.save(f"k{index}", "e", index)
    assert len(list((tmp_path / "cache").iterdir())) == cache.MAX_FILES
    cache.save("grande", "e", "x" * cache.MAX_ENTRY)
    assert cache.load("grande") is None
    (tmp_path / "arquivo").write_text("x", encoding="utf-8")
    http.Cache(str(tmp_path / "arquivo")).save("k", "e", 1)
    assert (tmp_path / "arquivo").read_text(encoding="utf-8") == "x"


def test_failed_replace_leaves_no_temporary_file(tmp_path, monkeypatch):
    def full(*_args):
        raise OSError("disco cheio")

    monkeypatch.setattr(http.os, "replace", full)
    http.Cache(str(tmp_path)).save("k", "e", 1)
    assert list(tmp_path.iterdir()) == []


# --- Segredos -----------------------------------------------------------------


def test_no_secret_in_listing_log_dialog_or_disk(room, run, tmp_path):
    page = fixture("channel-groups")
    leaky = variant(f"{room.base}/a.m3u8?senha={SECRET}", headers={"Cookie": SECRET})
    page["groups"][0]["variants"] = [leaky, {**leaky, "url": leaky["url"] + "2"}]
    page["groups"][0]["primary"] = leaky
    lookup = {"groups": {"NEWS": page["groups"][0]}}
    preferences = fixture("preferences")
    preferences["preferences"]["favorites"][0]["channel"].update(leaky)
    room.answers.update(
        {
            "/api/channel-groups": page,
            "/api/channel-groups/lookup": lookup,
            "/api/preferences": preferences,
        }
    )
    room.media["/a.m3u8"] = (200, "video/mp4", b"abc")
    visible = []
    for query in (
        "",
        "action=live",
        "action=channels&category=noticias",
        "action=favorites",
        "action=search&q=jornal",
        "action=test",
        "action=play_channel&key=NEWS",
    ):
        state = run(query, {"outcomes": ["broken", "broken"]})
        visible += state.log + state.alerts + state.notices + state.builtins
        visible += [url + item.label + repr(item.art) for url, item, _f in state.items]
    assert len(state.played) == 2 and SECRET in state.played[0]
    disk = "".join(path.read_text(encoding="utf-8") for path in cached(tmp_path))
    assert len(cached(tmp_path)) >= 3
    for secret in (SECRET, TOKEN, urlsplit(room.base).netloc):
        assert secret not in "".join(visible) + disk
    assert TOKEN not in "".join(p + repr(q) for p, q, _h in room.calls)
    source = models.Source("https://a.test/" + SECRET, {"Cookie": SECRET})
    assert SECRET not in repr(source) + repr(playback.prepare(source, True))


def test_bad_token_never_reaches_an_exception_text(room, run):
    state = run("action=live", token="swd_segredo\nquebrado")
    assert state.alerts == [text("error_bad_token")] and room.calls == []
    with pytest.raises(http.ApiError) as caught:
        http.Client(room.base, "swd_segredo\nquebrado")
    assert "swd_" not in str(caught.value) and caught.value.__cause__ is None


def test_catalog_opens_without_token_on_the_local_network(room, run):
    run("action=live", token="")
    assert "Authorization" not in room.calls[-1][2]


# --- Modelos com dado ruim ----------------------------------------------------


def test_models_ignore_malformed_fields():
    assert models.number(True) == 0 and models.number(float("nan")) == 0
    assert models.text("a\x00\nb") == "a b" and models.text(3) == ""
    assert models.image("https://a.test/x.png") == "https://a.test/x.png"
    for value in (
        "plugin://x/y",
        "/etc/x.png",
        "https://a.test/x|y",
        "http://[x",
        None,
    ):
        assert models.image(value) == ""
    assert models.category_list({"categories": ["x", {"title": "sem slug"}]}) == []
    assert models.channel_page({"groups": "x", "total": "9"}) == {
        "total": 0,
        "items": [],
    }
    assert (
        models.channel_page({"groups": [{"display_name": "sem chave"}]})["items"] == []
    )
    assert models.guide_now({"guide": {"a": 1, "b": {"now": {"title": ""}}}}) == {}
    [title] = models.title_page(
        {
            "items": [
                {"id": "a", "meta": {"genres": "x", "vote": "9", "poster_path": "x"}}
            ]
        }
    )["items"]
    assert title["genres"] == [] and title["rating"] == 0 and title["poster"] == ""
    assert models.episode_page({"items": [{"title": "sem id"}]})["items"] == []
    assert models.favorite_list({"preferences": []}) == []
    lookup = {"groups": {"A": {"primary": {"url": 3, "headers": {"a": 1}}}}}
    assert models.group_sources(lookup, "A") == []


# --- Pacote -------------------------------------------------------------------


def test_every_text_exists_in_both_languages():
    pt, en = kodi_stubs.strings("pt_br"), kodi_stubs.strings("en_gb")
    assert pt.keys() == en.keys() and all(pt.values()) and all(en.values())
    settings = (kodi_stubs.ADDON / "resources/settings.xml").read_text("utf-8")
    used = {int(value) for value in re.findall(r"\b30\d{3}\b", settings)}
    assert used | set(app.TEXT.values()) == set(pt)
    for number, value in pt.items():
        assert value.count("%d") == en[number].count("%d")
    kinds = set(
        re.findall(r'ApiError\("(\w+)"\)', Path(http.__file__).read_text("utf-8"))
    )
    assert {f"error_{kind}" for kind in kinds - {"cancelled"}} <= set(app.TEXT)


def test_settings_hide_the_token_and_match_the_code():
    root = ET.parse(kodi_stubs.ADDON / "resources/settings.xml").getroot()
    settings = {item.get("id"): item for item in root.iter("setting")}
    assert settings["token"].find("control/hidden").text == "true"
    assert settings["allow_local_streams"].find("default").text == "false"
    assert settings["insecure_confirmed"].find("visible").text == "false"
    assert settings["test"].find("data").text == f"RunPlugin({BASE}?action=test)"


def test_main_runs_the_plugin(monkeypatch, tmp_path):
    state = kodi_stubs.reset(tmp_path, {})
    monkeypatch.setattr(sys, "argv", [BASE, "7", ""])
    runpy.run_path(str(kodi_stubs.ADDON / "main.py"), run_name="__main__")
    assert len(state.items) == 5
