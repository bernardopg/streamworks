"""Cliente único do Pluto TV, usado pelo Hub e pelo pipeline (ADD-20).

A origem é sintética, em loopback; nenhum pedido sai para a rede.
"""

from __future__ import annotations

import functools
import json
import re
from http.client import IncompleteRead
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import addon_fetch
import addon_lists
import fast_pluto
import iptv_pipeline
import pytest
from addon_contract import AddonContractError
from addon_lists import ListStore
from support.fast_origin import TOKEN, fast_origin

FIXTURES = Path(__file__).parent / "fixtures" / "fast"
ANSWER = json.loads((FIXTURES / "pluto-session.json").read_text(encoding="utf-8"))
NOW = 1_800_000_000.0
ONLY_NOTICE = fast_pluto.only_notice
CATALOG = "/v2/channels"
BOOT = "/v4/start"
GUIDE = "/v2/guide/channels"


def catalog_row(number: int) -> dict[str, Any]:
    return {
        "_id": f"{number:024x}",
        "slug": f"canal-{number}",
        "name": f"Canal {number}",
        "category": "Filmes",
        "stitched": {
            "urls": [
                {"url": f"https://fluxo.example.invalid/{number}/master.m3u8?sid="}
            ]
        },
    }


@pytest.fixture
def origin(monkeypatch):
    monkeypatch.setenv("STREAMWORKS_ADDON_ALLOWED_HOSTS", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    with fast_origin() as server:
        monkeypatch.setattr(fast_pluto, "CATALOG_URL", server.base + CATALOG)
        monkeypatch.setattr(fast_pluto, "BOOT_URL", server.base + BOOT)
        # O fluxo sintético não existe; o aviso tem os próprios testes.
        monkeypatch.setattr(fast_pluto, "only_notice", lambda get_text, urls: False)
        server.answers = {
            CATALOG: [catalog_row(1), catalog_row(2)],
            BOOT: {
                **ANSWER["boot"],
                "servers": {
                    "stitcher": "https://fluxo.example.invalid",
                    "channels": server.base,
                },
                "sessionToken": TOKEN,
            },
            GUIDE: ANSWER["guide"],
        }
        yield server


@pytest.fixture
def lists(tmp_path):
    return ListStore(tmp_path, clock=lambda: NOW, start_thread=lambda job: job())


def add(lists: ListStore) -> str:
    return addon_lists.create(
        lists, {"kind": "fast", "name": "Pluto TV", "provider": "pluto"}
    )


def body(lists: ListStore, key: str, path: str) -> dict[str, Any]:
    status, answer = lists.respond(key, path.split("/"))
    assert status == 200, answer
    return answer


# -- a saída do pipeline não muda ------------------------------------------


def m3u_identity(text: str) -> list[tuple[str, ...]]:
    """``tvg-id``, nome, grupo, logo e URL sem os parâmetros de sessão."""
    lines = text.splitlines()
    assert lines[0] == "#EXTM3U"
    found = []
    for info, url in zip(lines[1::2], lines[2::2], strict=True):
        attrs = dict(re.findall(r'([a-z-]+)="([^"]*)"', info))
        found.append(
            (
                attrs["tvg-id"],
                attrs["tvg-name"],
                info.split('",', 1)[1],
                attrs["group-title"],
                attrs["tvg-logo"],
                url.split("?", 1)[0],
            )
        )
    return found


def test_the_pipeline_m3u_keeps_every_channel_identity(origin, tmp_path):
    """``pluto-m3u-before.txt`` foi gravado pelo código anterior à unificação."""
    before = (FIXTURES / "pluto-m3u-before.txt").read_text(encoding="utf-8")
    result = iptv_pipeline.fetch_fast_pluto(out_root=tmp_path)
    after = Path(result["output"]).read_text(encoding="utf-8")
    assert len(m3u_identity(before)) == result["channels"] == 5
    assert m3u_identity(after) == m3u_identity(before)
    # Com a mesma sessão, nem os parâmetros mudam.
    assert after == before
    assert Path(result["output"]) == tmp_path / "fast-pluto" / "pluto_br.m3u"
    assert origin.calls == [(BOOT, None), (GUIDE, f"Bearer {TOKEN}")]
    assert TOKEN not in after


def test_both_origin_formats_become_the_same_channel():
    images = {
        "session": {
            "stitched": {"path": "/1/master.m3u8"},
            "images": [{"type": "logo", "url": "https://img.example.invalid/1.png"}],
        },
        "catalog": {
            "stitched": {"urls": [{"url": "https://f.example.invalid/1/master.m3u8"}]},
            "logo": {"path": "https://img.example.invalid/1.png"},
        },
    }
    base = {"_id": "a1", "slug": "um", "name": "Um", "number": 7, "category": "Filmes"}
    session, catalog = (
        fast_pluto.channel({**base, **extra}) for extra in images.values()
    )
    assert session is not None and catalog is not None
    assert (session.stream, catalog.stream) == (
        "/1/master.m3u8",
        "https://f.example.invalid/1/master.m3u8",
    )
    for field in ("ref", "slug", "name", "number", "category", "logos"):
        assert getattr(session, field) == getattr(catalog, field)


def test_a_channel_cannot_forge_lines_nor_leave_the_stream_server():
    stitched = {"path": "/1.m3u8"}
    forged = fast_pluto.channel(
        {
            "name": "Um\n#EXTINF:-1,Falso\r\nhttps://falso.example.invalid/x",
            "stitched": stitched,
        }
    )
    assert forged is not None and len(forged.name.splitlines()) == 1
    for path in ("@falso.example.invalid/1.m3u8", "/1.m3u8\nhttps://x", 7, ""):
        assert fast_pluto.channel({"name": "Um", "stitched": {"path": path}}) is None


# -- sessão com token --------------------------------------------------------


@pytest.mark.parametrize(
    "server",
    [
        "http://canais.example.invalid",
        "https://usuario@canais.example.invalid",
        "https://canais.example.invalid?x=",
        "https://canais.example.invalid/a b",
        "https://[quebrado",
        "file:///etc/passwd",
        None,
    ],
)
def test_the_token_only_goes_to_a_clean_https_server(server):
    boot = {**ANSWER["boot"], "servers": {**ANSWER["boot"]["servers"]}}
    boot["servers"]["channels"] = server
    with pytest.raises(fast_pluto.PlutoError, match="pluto boot incompleto"):
        fast_pluto.session(boot)


@pytest.mark.parametrize("boot", [None, [], {"servers": []}])
def test_a_boot_out_of_shape_is_refused(boot):
    with pytest.raises(fast_pluto.PlutoError, match="pluto boot incompleto"):
        fast_pluto.session(boot)


def test_a_token_with_a_line_break_is_refused():
    with pytest.raises(fast_pluto.PlutoError, match="token inválido"):
        fast_pluto.session({**ANSWER["boot"], "sessionToken": "a\r\nX: 1"})


@pytest.mark.parametrize("params", ["country=../../fora&sid=1", "sid=1", None])
def test_a_strange_country_never_becomes_a_path(params):
    session = fast_pluto.session({**ANSWER["boot"], "stitcherParams": params})
    assert session.country == "??"


@pytest.mark.parametrize("empty", [[], {"data": []}, {"data": None}, "texto"])
def test_a_country_without_channels_keeps_the_file_of_the_day(origin, tmp_path, empty):
    result = iptv_pipeline.fetch_fast_pluto(out_root=tmp_path)
    before = Path(result["output"]).read_bytes()
    origin.answers[GUIDE] = empty
    with pytest.raises(fast_pluto.PlutoError, match="não entregou canais.*BR"):
        iptv_pipeline.fetch_fast_pluto(out_root=tmp_path)
    assert Path(result["output"]).read_bytes() == before


@pytest.mark.parametrize("path", [BOOT, GUIDE])
def test_invalid_json_in_the_session_does_not_leak_the_token(origin, tmp_path, path):
    origin.answers[path] = f'{{"sessionToken": "{TOKEN}"'.encode()
    with pytest.raises(fast_pluto.PlutoError, match="JSON inválido") as caught:
        iptv_pipeline.fetch_fast_pluto(out_root=tmp_path)
    assert TOKEN not in repr(caught.value) and caught.value.__cause__ is None
    assert list(tmp_path.iterdir()) == []


def test_a_huge_session_answer_is_refused(monkeypatch):
    monkeypatch.setattr(fast_pluto, "MAX_BYTES", 20)
    with pytest.raises(fast_pluto.PlutoError, match="limite de tamanho"):
        fast_pluto.boot(lambda *_a, **_k: "[" + " " * 20 + "]", timeout=5)


def no_retry(monkeypatch):
    """O curl do pipeline insiste três vezes, com espera; aqui basta uma."""
    run = iptv_pipeline.subprocess.run

    def once(cmd, **options):
        cmd = list(cmd)
        cmd[cmd.index("--retry") + 1] = "0"
        return run(cmd, **options)

    monkeypatch.setattr(iptv_pipeline.subprocess, "run", once)


@pytest.mark.parametrize("transport", ["curl", "urllib"])
@pytest.mark.parametrize("failure", [401, 429, b"[" + b" " * 5000 + b"]"])
def test_the_pipeline_transport_refuses_errors_and_huge_answers(
    origin, monkeypatch, tmp_path, transport, failure
):
    if transport == "curl":
        if iptv_pipeline.shutil.which("curl") is None:
            pytest.skip("curl ausente")
        no_retry(monkeypatch)
    else:
        monkeypatch.setattr(iptv_pipeline.shutil, "which", lambda _name: None)
    monkeypatch.setattr(fast_pluto, "MAX_BYTES", 4000)
    # O limite não atrapalha a resposta normal.
    assert iptv_pipeline.fetch_fast_pluto(out_root=tmp_path / "ok")["channels"] == 5
    origin.answers[GUIDE] = failure
    with pytest.raises((RuntimeError, OSError)) as caught:
        iptv_pipeline.fetch_fast_pluto(out_root=tmp_path / "erro")
    error = caught.value
    assert TOKEN not in str(error)
    assert not (tmp_path / "erro").exists()
    if hasattr(error, "close"):
        error.close()


def test_the_pipeline_gives_up_at_the_deadline(origin, monkeypatch):
    if iptv_pipeline.shutil.which("curl") is None:
        pytest.skip("curl ausente")
    no_retry(monkeypatch)
    origin.answers[GUIDE] = "lento"
    session = fast_pluto.session(iptv_pipeline._pluto_boot())
    with pytest.raises(RuntimeError, match="timed out"):
        fast_pluto.session_channels(iptv_pipeline.http_text, session, timeout=1)


# -- aviso no lugar do canal -------------------------------------------------

MASTER = "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\n\nbaixa/playlist.m3u8?sid=1\n"
CHANNEL = "#EXTM3U\n#EXTINF:5,\nhttps://cdn.example.invalid/clip/filme_1500/0.ts\n"
SLATE = CHANNEL.replace("filme_1500", "x_ptv_takedownslates_all_1500")


@pytest.mark.parametrize(
    ("children", "expected"),
    [
        ([SLATE, SLATE, SLATE], True),
        # Só a amostra é lida: o quarto canal não muda a resposta.
        ([SLATE, SLATE, SLATE, CHANNEL], True),
        # Um canal retirado não condena os outros.
        ([SLATE, CHANNEL, SLATE], False),
        # Falha de rede não prova nada, mas não esconde o aviso dos demais.
        ([fast_pluto.addon_fetch.AddonFetchError("timeout"), SLATE], True),
        ([fast_pluto.addon_fetch.AddonFetchError("timeout"), OSError("x")], False),
        # Página de erro, corpo vazio e conexão cortada também não provam nada.
        (["", "<html>manutenção</html>", SLATE], True),
        ([IncompleteRead(b""), SLATE], True),
        ([], False),
    ],
)
def test_a_list_with_only_the_notice_is_recognized(children, expected):
    def download(url: str, target: Any, **_options: Any) -> None:
        number, _, rest = url.removeprefix("https://fluxo.example.invalid/").partition(
            "/"
        )
        if rest == "master.m3u8":
            target.write(MASTER.encode())
            return
        assert rest == "baixa/playlist.m3u8?sid=1"
        answer = children[int(number)]
        if isinstance(answer, Exception):
            raise answer
        target.write(answer.encode())

    urls = (f"https://fluxo.example.invalid/{i}/master.m3u8" for i in range(9))
    urls = [url for url, _child in zip(urls, children, strict=False)]
    assert fast_pluto.only_notice(download, urls) is expected


def test_a_media_playlist_without_variants_is_read_directly():
    def download(_url: str, target: Any, **_options: Any) -> None:
        target.write(SLATE.encode())

    assert fast_pluto.only_notice(download, ["https://a.example.invalid/"])


def test_the_whole_check_has_one_deadline():
    now, given = [0.0], []

    def download(_url: str, _target: Any, *, timeout: float, **_options: Any) -> None:
        given.append(timeout)
        now[0] += timeout
        raise TimeoutError

    urls = [f"https://a.example.invalid/{i}" for i in range(3)]
    assert not fast_pluto.only_notice(download, urls, clock=lambda: now[0])
    assert given == [10.0, 10.0] and now[0] == fast_pluto.NOTICE_SECONDS


@pytest.mark.parametrize("host", ["127.0.0.1", "10.0.0.1", "[::1]"])
def test_a_variant_in_a_private_network_is_never_requested(host, monkeypatch):
    monkeypatch.delenv("STREAMWORKS_ADDON_ALLOWED_HOSTS", raising=False)
    asked: list[str] = []

    def download(url: str, target: Any, **options: Any) -> None:
        asked.append(url)
        if url.startswith("https://a."):
            target.write(MASTER.replace("baixa/", f"http://{host}/baixa/").encode())
            return
        with pytest.raises(addon_fetch.AddonFetchError) as refused:
            addon_fetch.download(url, target, **options)
        assert refused.value.category == "blocked"
        raise refused.value

    assert not fast_pluto.only_notice(download, ["https://a.example.invalid/m.m3u8"])
    assert len(asked) == 2


def test_the_notice_is_an_error_and_keeps_what_was_there(origin, lists, monkeypatch):
    key = add(lists)
    monkeypatch.setattr(fast_pluto, "only_notice", ONLY_NOTICE)
    origin.answers["/canal"] = SLATE.encode()
    monkeypatch.setattr(
        fast_pluto, "with_session", lambda *_args: f"{origin.base}/canal"
    )
    with pytest.raises(AddonContractError, match="mostra um aviso"):
        lists.reload(key)
    info = lists.public()[lists.addon_id(key)]
    assert info["live"] == 2 and info["error"] == fast_pluto.NOTICE
    # E quem ainda não tem a lista não a cria.
    with pytest.raises(AddonContractError, match="mostra um aviso"):
        add(lists)
    assert len(lists.public()) == 1


def test_the_pipeline_does_not_write_a_list_of_notices(origin, tmp_path, monkeypatch):
    monkeypatch.setattr(fast_pluto, "only_notice", ONLY_NOTICE)
    monkeypatch.setattr(
        fast_pluto.Session, "stream_url", lambda self, path: f"{origin.base}/canal"
    )
    origin.answers["/canal"] = SLATE.encode()
    with pytest.raises(fast_pluto.PlutoError, match="mostra um aviso"):
        iptv_pipeline.fetch_fast_pluto(out_root=tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_the_limit_is_checked_on_the_channels_that_would_be_written(
    origin, tmp_path, monkeypatch
):
    monkeypatch.setattr(fast_pluto, "only_notice", ONLY_NOTICE)
    monkeypatch.setattr(
        fast_pluto.Session, "stream_url", lambda self, path: f"{origin.base}{path}"
    )
    paths = [f"/fluxo/{number}" for number in (1, 2)]
    origin.answers[GUIDE] = {
        "data": [
            {"slug": path[-1], "name": path, "stitched": {"path": path}}
            for path in paths
        ]
    }
    origin.answers.update(zip(paths, (SLATE.encode(), CHANNEL.encode()), strict=True))
    assert iptv_pipeline.fetch_fast_pluto(out_root=tmp_path)["channels"] == 2
    with pytest.raises(fast_pluto.PlutoError, match="mostra um aviso"):
        iptv_pipeline.fetch_fast_pluto(limit=1, out_root=tmp_path / "um")


def test_a_full_address_in_the_session_does_not_join_two_servers(origin):
    guide = {"data": [catalog_row(1), {"slug": "b", "stitched": {"path": "/b.m3u8"}}]}
    session = fast_pluto.Session(
        "https://f.invalid", "https://c.invalid", "t", "", "BR"
    )
    channels = fast_pluto.session_channels(
        lambda *_a, **_k: json.dumps(guide), session, timeout=1
    )
    assert [item.stream for item in channels] == ["/b.m3u8"]


# -- o provedor do Hub contra o servidor sintético ---------------------------


def test_each_tap_asks_for_a_new_session(origin, lists):
    key = add(lists)
    (channel, _other) = body(lists, key, "catalog/tv/canais.json")["metas"]
    path = f"stream/tv/{channel['id']}.json"

    def tap() -> tuple[str, dict[str, list[str]]]:
        (stream,) = body(lists, key, path)["streams"]
        # ``expires`` faz o player pedir de novo ao tocar e ao reconectar.
        assert stream["behaviorHints"]["expires"] is True
        address, _, query = stream["url"].partition("?")
        return address, parse_qs(query)

    first, second = tap(), tap()
    assert first[0] == second[0] == "https://fluxo.example.invalid/1/master.m3u8"
    assert first[1]["sid"] != second[1]["sid"]
    assert first[1]["deviceId"] != second[1]["deviceId"]
    # A sessão nova é local: tocar não chama o catálogo outra vez.
    assert [path for path, _auth in origin.calls] == [CATALOG]


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        (401, "HTTP 401"),
        (429, "HTTP 429"),
        (b"<html>", "lista de objetos"),
        (b'[{"name": ', "inválida|incompleta"),
        (b"[" + b" " * 9000 + b"]", "limite de tamanho"),
        ([], "canais reconhecidos"),
        ([{"name": "Sem fluxo", "stitched": {"urls": []}}], "canais reconhecidos"),
        ("lento", "demorou demais"),
    ],
)
def test_a_failed_origin_keeps_the_channels_and_the_other_lists(
    origin, lists, monkeypatch, answer, message
):
    key = add(lists)
    other = add(lists)
    monkeypatch.setattr(fast_pluto, "MAX_BYTES", 8000)
    monkeypatch.setattr(addon_lists, "DOWNLOAD_TIMEOUT_SECONDS", 0.3)
    origin.answers[CATALOG] = answer
    with pytest.raises(AddonContractError, match=message):
        lists.reload(key)
    public = lists.public()
    failed, healthy = public[lists.addon_id(key)], public[lists.addon_id(other)]
    assert failed["live"] == 2 and failed["error"]
    assert healthy["live"] == 2 and not healthy["error"]
    assert len(body(lists, key, "catalog/tv/canais.json")["metas"]) == 2


def test_the_origin_goes_through_the_private_network_guard(origin, lists, monkeypatch):
    monkeypatch.delenv("STREAMWORKS_ADDON_ALLOWED_HOSTS")
    with pytest.raises(AddonContractError, match="rede privada"):
        add(lists)
    assert origin.calls == [] and lists.public() == {}


def test_the_catalog_is_downloaded_before_the_rows_are_read(origin):
    download = functools.partial(addon_fetch.download, allowed=frozenset({"127.0.0.1"}))
    with fast_pluto.catalog_rows(download, NOW, timeout=5) as rows:
        assert [path for path, _auth in origin.calls] == [CATALOG]
        assert [row["name"] for row in rows] == ["Canal 1", "Canal 2"]


def test_a_new_session_replaces_the_old_one_and_keeps_the_rest():
    url = "https://f.example.invalid/1.m3u8?sid=velha&deviceId=velho&marketingRegion=BR"
    query = parse_qs(urlsplit(fast_pluto.with_session(url, "novo", "nova")).query)
    assert (query["sid"], query["deviceId"]) == (["nova"], ["novo"])
    assert query["marketingRegion"] == ["BR"]
