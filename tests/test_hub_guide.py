"""Guia "agora / a seguir" do Hub a partir de XMLTV."""

from __future__ import annotations

import gzip
import io
from datetime import datetime, timezone

import pytest

import control_room_server as crs
import hub_guide
from test_control_room_http_contracts import payload, request, server_for

NOW = datetime(2026, 11, 1, 15, 0, tzinfo=timezone.utc).timestamp()

XMLTV = b"""<?xml version="1.0" encoding="UTF-8"?>
<tv>
  <channel id="Globo.br"><display-name>Globo</display-name></channel>
  <programme channel="Globo.br" start="20261101130000 +0000" stop="20261101140000 +0000">
    <title>Antes</title>
  </programme>
  <programme channel="Globo.br" start="20261101140000 +0000" stop="20261101160000 +0000">
    <title>  Jornal   da Tarde </title><desc>Not\xc3\xadcias</desc>
  </programme>
  <programme channel="Globo.br" start="20261101160000 +0000" stop="20261101170000 +0000">
    <title>Novela</title>
  </programme>
  <programme channel="Globo.br" start="20261103160000 +0000" stop="20261103170000 +0000">
    <title>Longe demais</title>
  </programme>
  <programme channel="Outro.br" start="20261101140000 +0000" stop="20261101160000 +0000">
    <title>Fora do catalogo</title>
  </programme>
  <programme channel="Globo.br" start="20261101170000" stop="20261101160000">
    <title>Invertido</title>
  </programme>
  <programme channel="Globo.br" start="lixo" stop="20261101160000 +0000">
    <title>Sem inicio</title>
  </programme>
  <programme channel="Globo.br" start="20261101170000 +0000" stop="20261101180000 +0000">
    <title></title>
  </programme>
</tv>
"""


def make_index(urls, fetch, *, wanted=("globo.br",), clock=lambda: NOW):
    started: list[object] = []
    index = hub_guide.GuideIndex(
        lambda: list(urls),
        lambda: list(wanted),
        fetch=fetch,
        clock=clock,
        start_thread=lambda target: (started.append(target), target()),
    )
    return index, started


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("20261101150000 +0000", NOW),
        ("20261101120000 -0300", NOW),
        ("20261101150000", NOW),
        ("2026110115", None),
        ("2026x101150000 +0000", None),
        ("20261101150000 +zz", None),
    ],
)
def test_parse_xmltv_time(value, expected) -> None:
    assert hub_guide.parse_xmltv_time(value) == expected


def test_lookup_returns_now_and_next_from_gzip_guide() -> None:
    index, started = make_index(
        ["https://epg.test/a.xml.gz"], lambda _u: gzip.compress(XMLTV)
    )
    assert index.status()["ready"] is False
    index.ensure_fresh()
    assert len(started) == 1
    index.ensure_fresh()  # índice novo: não reindexa
    assert len(started) == 1

    guide = index.lookup(["Globo.br", "Outro.br", "sem-guia"])
    assert set(guide) == {"Globo.br"}
    assert guide["Globo.br"]["now"] == {
        "title": "Jornal da Tarde",
        "description": "Notícias",
        "start": int(NOW - 3600),
        "stop": int(NOW + 3600),
    }
    assert guide["Globo.br"]["next"]["title"] == "Novela"
    status = index.status()
    assert status["ready"] is True and status["channels"] == 1 and not status["loading"]


def test_first_guide_wins_and_bad_guides_are_reported() -> None:
    other = XMLTV.replace(b"Jornal", b"Outro jornal")

    def fetch(url):
        if "quebrado" in url:
            raise OSError("offline")
        return other if "segundo" in url else XMLTV

    index, _ = make_index(
        [
            "https://quebrado.test/x.xml?username=u&password=p",
            "https://primeiro.test/a.xml",
            "https://segundo.test/b.xml",
        ],
        fetch,
    )
    index.rebuild()
    assert index.lookup(["globo.br"])["globo.br"]["now"]["title"] == "Jornal da Tarde"
    assert index.status()["errors"] == ["quebrado.test: OSError"]


def test_lookup_between_programmes_and_before_first() -> None:
    clock = {"now": NOW}
    index, _ = make_index(["u"], lambda _u: XMLTV, clock=lambda: clock["now"])
    index.rebuild()
    clock["now"] = NOW + 3 * 3600  # depois da novela: nada agora, nada depois
    assert index.lookup(["globo.br"]) == {}
    clock["now"] = NOW - 2.5 * 3600  # antes de "Antes": só o próximo
    assert index.lookup(["globo.br"])["globo.br"] == {
        "next": {"title": "Antes", "start": int(NOW - 7200), "stop": int(NOW - 3600)}
    }


def test_without_catalog_ids_every_channel_is_indexed() -> None:
    index, _ = make_index(["u"], lambda _u: XMLTV, wanted=())
    index.rebuild()
    assert "Outro.br" in index.lookup(["Outro.br"])


def test_download_guide_limits_size(monkeypatch) -> None:
    class Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    seen = {}

    def fake_urlopen(req, timeout):
        seen["ua"] = req.get_header("User-agent")
        seen["timeout"] = timeout
        return Response(b"x" * 10)

    monkeypatch.setattr(hub_guide, "urlopen", fake_urlopen)
    assert hub_guide.download_guide("https://epg.test/g.xml", "UA/1") == b"x" * 10
    assert seen == {"ua": "UA/1", "timeout": hub_guide.DOWNLOAD_TIMEOUT_SECONDS}
    monkeypatch.setattr(hub_guide, "MAX_DOWNLOAD_BYTES", 5)
    with pytest.raises(ValueError, match="limite"):
        hub_guide.download_guide("https://epg.test/g.xml", "UA/1")


def test_daemon_thread_runs_target() -> None:
    import threading

    done = threading.Event()
    hub_guide.GuideIndex._daemon_thread(done.set)
    assert done.wait(2)


def test_guide_endpoint_uses_lazy_index(monkeypatch) -> None:
    calls: list[str] = []

    class FakeIndex:
        def ensure_fresh(self):
            calls.append("fresh")

        def status(self):
            return {"ready": True, "loading": False}

        def lookup(self, ids):
            calls.append(",".join(ids))
            return {item: {"now": {"title": "X"}} for item in ids}

    monkeypatch.setattr(crs, "_GUIDE_INDEX", FakeIndex())
    with server_for() as (port, _store):
        status, headers, data = request(port, "GET", "/api/guide?ids=a,,b")
    body = payload(data)
    assert status == 200 and headers["Cache-Control"] == "no-cache"
    assert body["ready"] is True and set(body["guide"]) == {"a", "b"}
    assert calls == ["fresh", "a,b"]


def test_guide_index_factory_and_store_ids(monkeypatch) -> None:
    monkeypatch.setattr(crs, "_GUIDE_INDEX", None)
    store = crs.ChannelStore()
    store._channels = [{"tvg_id": " Globo.BR "}, {"tvg_id": ""}, {}]
    monkeypatch.setattr(store, "refresh", lambda: None)
    assert store.tvg_ids() == frozenset({"globo.br"})
    index = crs._guide_index(store)
    assert crs._guide_index(store) is index
    monkeypatch.setattr(hub_guide, "download_guide", lambda url, ua: (url, ua))
    assert index._fetch("https://epg.test/x") == ("https://epg.test/x", crs.USER_AGENT)
