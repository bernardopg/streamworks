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
        ("20261101160000 +01:00", NOW),
        ("20261101150000 Z", NOW),
        ("20261301150000 +0000", None),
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
    # O guia com credencial na URL não mostra nem o host.
    assert index.status()["errors"] == ["guia privado: OSError"]


def test_safe_host_hides_credentialed_guides() -> None:
    assert hub_guide._safe_host("https://u:p@painel.test/guia.xml") == "guia privado"
    assert hub_guide._safe_host("https://epg.test/guia.xml.gz") == "epg.test"
    assert hub_guide._safe_host("guia.xml") == "guia"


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


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("TyC Sports.ar", "tycsportsar"),
        ("TyCSports.ar", "tycsportsar"),
        ("BR - HBO Family HD", "brhbofamily"),
        ("Música Ação [FHD]", "musicaacao"),
        ("TV", ""),
        ("", ""),
    ],
)
def test_guide_key(text, expected) -> None:
    assert hub_guide.guide_key(text) == expected


ALIAS_XMLTV = b"""<?xml version="1.0" encoding="UTF-8"?>
<tv>
  <channel id="TyCSports.ar"><display-name>TyC Sports</display-name></channel>
  <channel id="CAAJ3400006QE"><display-name>The Red Green Channel</display-name></channel>
  <channel id="Canal5.sv"><display-name>Canal 5</display-name></channel>
  <channel id="Vazio.br"><display-name>Canal Vazio</display-name></channel>
  <channel id=""><display-name>Sem id</display-name></channel>
  <programme channel="TyCSports.ar" start="20261101140000 +0000" stop="20261101160000 +0000">
    <title>Futebol</title>
  </programme>
  <programme channel="CAAJ3400006QE" start="20261101140000 +0000" stop="20261101160000 +0000">
    <title>Red Green</title>
  </programme>
  <programme channel="Canal5.sv" start="20261101140000 +0000" stop="20261101160000 +0000">
    <title>Noticiero</title>
  </programme>
  <programme channel="SemDeclaracao.br" start="20261101140000 +0000" stop="20261101160000 +0000">
    <title>Sem channel</title>
  </programme>
  <programme channel="" start="20261101140000 +0000" stop="20261101160000 +0000">
    <title>Sem canal</title>
  </programme>
</tv>
"""


def test_lookup_matches_catalog_ids_by_normalized_key() -> None:
    index, _ = make_index(
        ["u"],
        lambda _u: ALIAS_XMLTV,
        wanted=(
            "tyc sports.ar",
            "theredgreenchannel",
            "canal5.mx",
            "sem declaracao.br",
            "canalvazio",
        ),
    )
    index.rebuild()

    guide = index.lookup(
        [
            "TyC Sports.ar",
            "theredgreenchannel",
            "canal5.mx",
            "Sem Declaracao.br",
            "canalvazio",
        ]
    )

    # A resposta volta na chave que o cliente mandou.
    assert guide["TyC Sports.ar"]["now"]["title"] == "Futebol"
    # Casou pelo display-name: o id do guia é um código opaco.
    assert guide["theredgreenchannel"]["now"]["title"] == "Red Green"
    # Programa de canal sem <channel> declarado casa pelo próprio id.
    assert guide["Sem Declaracao.br"]["now"]["title"] == "Sem channel"
    # País diferente não casa, e canal sem programa não vira apelido.
    assert "canal5.mx" not in guide and "canalvazio" not in guide
    assert index.status()["channels"] == 3


def test_parse_skips_dates_of_channels_outside_the_catalog(monkeypatch) -> None:
    parsed: list[str] = []
    real = hub_guide.parse_xmltv_time
    monkeypatch.setattr(
        hub_guide,
        "parse_xmltv_time",
        lambda value: (parsed.append(value), real(value))[1],
    )

    found = hub_guide.parse_xmltv(
        io.BytesIO(ALIAS_XMLTV),
        {"tycsports.ar"},
        window_start=NOW - 7200,
        window_end=NOW + 7200,
    )

    assert set(found) == {"tycsports.ar"}
    assert len(parsed) == 2  # início e fim do único programa aceito


def test_all_guides_failing_retries_sooner() -> None:
    clock = {"now": NOW}
    calls: list[str] = []

    def fetch(url):
        calls.append(url)
        if clock["now"] == NOW:
            raise OSError("sem rede")
        return XMLTV

    index, started = make_index(["a", "b"], fetch, clock=lambda: clock["now"])
    index.ensure_fresh()
    assert index.status()["errors"] == ["guia: OSError", "guia: OSError"]
    assert index.status()["channels"] == 0

    clock["now"] = NOW + hub_guide.RETRY_SECONDS - 1
    index.ensure_fresh()
    assert len(started) == 1  # ainda dentro da espera curta
    clock["now"] = NOW + hub_guide.RETRY_SECONDS
    index.ensure_fresh()
    assert len(started) == 2 and index.status()["channels"] == 1

    clock["now"] += hub_guide.RETRY_SECONDS  # com guia indexado volta às 6 h
    index.ensure_fresh()
    assert len(started) == 2


def test_parallel_fetch_keeps_declared_preference_and_reports_bad_xml() -> None:
    urls = [f"https://g{i}.test/x.xml" for i in range(1, 7)]

    def fetch(url):
        if "g1." in url:
            return b"<tv><programme"
        return XMLTV.replace(b"Jornal", f"Guia {url[9]}".encode())

    index, _ = make_index(urls, fetch)
    index.rebuild()

    assert index.lookup(["globo.br"])["globo.br"]["now"]["title"] == "Guia 2 da Tarde"
    assert index.status()["errors"] == ["g1.test: ParseError"]


def test_prebuilt_snapshot_is_adopted_instead_of_building(tmp_path) -> None:
    playlist = tmp_path / "functional.m3u"
    playlist.write_text(
        '#EXTM3U\n#EXTINF:-1 tvg-id="Globo.br" group-title="Brasil",Globo\n'
        "http://stream.test/1\n"
        '#EXTINF:-1 tvg-id="" group-title="Brasil",Sem id\nhttp://stream.test/2\n'
        "#EXTINF:-1,Sem atributo\nhttp://stream.test/3\n",
        encoding="utf-8",
    )
    output = tmp_path / "guide" / "index.json.gz"

    status = hub_guide.build_snapshot(
        playlist,
        output,
        urls=lambda: ["https://quebrado.test/x.xml", "https://epg.test/a.xml"],
        fetch=lambda url: (
            XMLTV if "epg.test" in url else (_ for _ in ()).throw(OSError("off"))
        ),
        clock=lambda: NOW,
    )
    assert status["channels"] == 1 and status["errors"] == ["quebrado.test: OSError"]
    built_at = hub_guide.read_snapshot(output).built_at

    # O servidor adota o arquivo e não baixa nem monta nada.
    clock = {"now": NOW}
    fetched: list[str] = []
    started: list[object] = []
    index = hub_guide.GuideIndex(
        lambda: ["https://epg.test/a.xml"],
        lambda: ["globo.br"],
        fetch=lambda url: (fetched.append(url), XMLTV)[1],
        clock=lambda: clock["now"],
        start_thread=lambda target: (started.append(target), target()),
        snapshot_path=output,
    )
    hub_guide.os.utime(output, (built_at, built_at))
    clock["now"] = built_at + 60
    index.ensure_fresh()
    index.ensure_fresh()  # mesmo mtime: não relê
    assert started == [] and fetched == []
    assert index.status()["channels"] == 1
    assert index.status()["errors"] == ["quebrado.test: OSError"]
    assert index.status()["built_at"] == int(built_at)

    # Índice velho (máquina de cálculo fora do ar): o servidor volta a montar.
    clock["now"] = built_at + hub_guide.SNAPSHOT_MAX_AGE_SECONDS
    index.ensure_fresh()
    assert len(started) == 1 and fetched == ["https://epg.test/a.xml"]
    assert index.status()["built_at"] == int(clock["now"])

    # Um arquivo mais antigo do que o índice local não o substitui.
    hub_guide.os.utime(output, (built_at + 5, built_at + 5))
    index.ensure_fresh()
    assert index.status()["built_at"] == int(clock["now"])


def test_snapshot_keeps_previous_file_when_nothing_was_indexed(tmp_path) -> None:
    playlist = tmp_path / "functional.m3u"
    playlist.write_text('#EXTINF:-1 tvg-id="globo.br",Globo\nhttp://s/1\n')
    output = tmp_path / "index.json.gz"
    output.write_bytes(b"anterior")

    status = hub_guide.build_snapshot(
        playlist,
        output,
        urls=lambda: ["https://epg.test/a.xml"],
        fetch=lambda _url: (_ for _ in ()).throw(OSError("off")),
    )

    assert status["channels"] == 0
    assert output.read_bytes() == b"anterior"


@pytest.mark.parametrize(
    "content",
    [
        # ``mtime`` fixo: o nome do teste sai do conteúdo e não pode mudar entre
        # os processos do pytest-xdist.
        b"nao e gzip",
        gzip.compress(b"nao e json", mtime=0),
        gzip.compress(b'{"schema": "outro/v1"}', mtime=0),
        gzip.compress(b'{"schema": "streamworks-guide/v1", "built_at": 1}', mtime=0),
        gzip.compress(
            b'{"schema": "streamworks-guide/v1", "built_at": 1, "errors": [],'
            b' "aliases": {}, "programmes": {"a": [[1, 2]]}}',
            mtime=0,
        ),
        gzip.compress(b"[1, 2]", mtime=0),
    ],
)
def test_invalid_snapshot_falls_back_to_local_build(tmp_path, content) -> None:
    path = tmp_path / "index.json.gz"
    path.write_bytes(content)
    assert hub_guide.read_snapshot(path) is None
    started: list[object] = []
    index = hub_guide.GuideIndex(
        lambda: ["u"],
        lambda: ["globo.br"],
        fetch=lambda _u: XMLTV,
        clock=lambda: NOW,
        start_thread=lambda target: (started.append(target), target()),
        snapshot_path=path,
    )
    index.ensure_fresh()
    assert len(started) == 1 and index.status()["channels"] == 1
    # Sem arquivo também monta sozinho.
    missing = hub_guide.GuideIndex(
        lambda: ["u"],
        lambda: ["globo.br"],
        fetch=lambda _u: XMLTV,
        clock=lambda: NOW,
        start_thread=lambda target: target(),
        snapshot_path=tmp_path / "ausente.json.gz",
    )
    missing.ensure_fresh()
    assert missing.status()["channels"] == 1


def test_build_command_writes_index_and_reports(tmp_path, monkeypatch, capsys) -> None:
    import iptv_pipeline

    playlist = tmp_path / "functional.m3u"
    playlist.write_text('#EXTINF:-1 tvg-id="globo.br",Globo\nhttp://s/1\n')
    output = tmp_path / "index.json.gz"
    urls = ["https://quebrado.test/x.xml", "https://epg.test/a.xml"]
    monkeypatch.setattr(iptv_pipeline, "load_epg_urls", lambda: urls)
    monkeypatch.setattr(
        hub_guide,
        "download_guide",
        lambda url, _agent: (
            XMLTV if "epg.test" in url else (_ for _ in ()).throw(OSError("off"))
        ),
    )
    real_build = hub_guide.build_snapshot
    monkeypatch.setattr(
        hub_guide,
        "build_snapshot",
        lambda *args, **kwargs: real_build(*args, **kwargs, clock=lambda: NOW),
    )
    arguments = ["build", "--playlist", str(playlist), "--output", str(output)]

    assert hub_guide.main(arguments) == 0
    assert hub_guide.read_snapshot(output) is not None
    out = capsys.readouterr().out
    assert "guia: 1 canais indexados" in out
    assert "1 guias com erro (quebrado.test: OSError)" in out

    monkeypatch.setattr(iptv_pipeline, "load_epg_urls", lambda: [])
    assert hub_guide.main(arguments) == 1
    assert "0 guias com erro\n" in capsys.readouterr().out


@pytest.mark.parametrize(
    "title", ["No Data", "no data", "Sem informação", "N/A", "TBA", "---"]
)
def test_placeholder_programmes_are_not_indexed(title) -> None:
    guide = XMLTV.replace("  Jornal   da Tarde ".encode(), title.encode())
    index, _ = make_index(["u"], lambda _u: guide)
    index.rebuild()
    # O programa fictício some; o próximo de verdade continua.
    entry = index.lookup(["globo.br"])["globo.br"]
    assert "now" not in entry and entry["next"]["title"] == "Novela"


def test_real_titles_that_resemble_placeholders_are_kept() -> None:
    guide = XMLTV.replace(b"  Jornal   da Tarde ", b"No Data Left Behind")
    index, _ = make_index(["u"], lambda _u: guide)
    index.rebuild()
    assert index.lookup(["globo.br"])["globo.br"]["now"]["title"] == (
        "No Data Left Behind"
    )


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


def test_wait_ready_and_invalidate_and_programmes_window() -> None:
    now = 1_800_000_000.0
    started: list[object] = []
    xml = (
        '<tv><programme channel="um.br" start="20270115060000 +0000" '
        'stop="20270115070000 +0000"><title>Cedo</title></programme></tv>'
    ).encode()
    index = hub_guide.GuideIndex(
        lambda: ["http://g.exemplo.invalid/a.xml"],
        lambda: ["um.br"],
        fetch=lambda _url: xml,
        clock=lambda: now,
        start_thread=started.append,
        window_before=4 * 3600,
        window_after=0,
    )
    # Ninguém montou ainda: a espera devolve falso no prazo.
    assert index.wait_ready(0.01) is False
    index.ensure_fresh()
    assert len(started) == 1
    index.rebuild()
    assert index.wait_ready(0.01) is True
    shows = index.programmes("UM.BR", now - 4 * 3600, now)
    assert [show.title for show in shows] == ["Cedo"]
    assert index.programmes("outro", now - 4 * 3600, now) == []
    index.invalidate()
    index.ensure_fresh()
    assert len(started) == 2


# ------------------------------------------ guia pelo nome do canal (PIPE-08)


def _programme(channel: str, title: str) -> str:
    return (
        f'<programme channel="{channel}" start="20261101140000 +0000" '
        f'stop="20261101160000 +0000"><title>{title}</title></programme>'
    )


NAMED_GUIDE = (
    "<tv>"
    '<channel id="GloboRJ.br"><display-name>Globo Rio</display-name></channel>'
    '<channel id="Espaco.br"><display-name>Canal Espaço HD</display-name></channel>'
    '<channel id="Desenho.us"><display-name>Desenho</display-name></channel>'
    '<channel id="solto"><display-name>Solto</display-name></channel>'
    + _programme("GloboRJ.br", "Jornal do Rio")
    + _programme("Espaco.br", "Filme da Tarde")
    + _programme("Desenho.us", "Cartoon")
    + _programme("solto", "Sem país")
    + "</tv>"
).encode()


def _extinf(tvg_id: str, name: str, country: str = "BR") -> str:
    place = f' tvg-country="{country}"' if country else ""
    return (
        f'#EXTINF:-1{place} tvg-id="{tvg_id}" tvg-name="{name}",{name} • Abertos\n'
        "http://stream.test/x\n"
    )


def _named_index(tmp_path, *entries: str) -> hub_guide.GuideIndex:
    playlist = tmp_path / "functional.m3u"
    playlist.write_text("#EXTM3U\n" + "".join(entries), encoding="utf-8")
    output = tmp_path / "index.json.gz"
    hub_guide.build_snapshot(
        playlist,
        output,
        urls=lambda: ["https://epg.test/a.xml"],
        fetch=lambda _url: NAMED_GUIDE,
        clock=lambda: NOW,
    )
    # Quem responde é o servidor, com o arquivo pronto e o id original.
    return hub_guide.GuideIndex(
        lambda: [],
        lambda: [],
        fetch=lambda _url: b"",
        clock=lambda: NOW,
        snapshot_path=output,
    )


def _titles(index: hub_guide.GuideIndex, *ids: str) -> dict[str, str]:
    index.ensure_fresh()
    return {key: row["now"]["title"] for key, row in index.lookup(ids).items()}


def test_an_unknown_id_gets_the_guide_of_its_channel_name(tmp_path) -> None:
    index = _named_index(
        tmp_path,
        _extinf("fonte-a-globo-rj-abertos", "Globo RJ [FHD]"),
        _extinf("5161", "Canal Espaço"),
    )

    assert _titles(index, "fonte-a-globo-rj-abertos", "5161") == {
        "fonte-a-globo-rj-abertos": "Jornal do Rio",
        "5161": "Filme da Tarde",
    }
    # Só os dois canais pedidos: o resto do guia não entra de carona.
    assert index.status()["channels"] == 2


def test_the_country_must_agree_and_be_known(tmp_path) -> None:
    index = _named_index(
        tmp_path,
        _extinf("a-desenho", "Desenho"),
        _extinf("a-sem-pais", "Globo RJ", country=""),
        _extinf("a-solto", "Solto"),
        # O número é outro sinal, com outra grade.
        _extinf("a-numerado", "Globo RJ 2"),
    )

    assert _titles(index, "a-desenho", "a-sem-pais", "a-solto", "a-numerado") == {}
    # Nada disso entra no índice: nome sem par não abre a porta para o guia todo.
    assert index.status()["channels"] == 0


def test_an_id_shared_by_different_channels_stays_without_a_guide(tmp_path) -> None:
    index = _named_index(
        tmp_path,
        _extinf("5060", "Globo RJ"),
        _extinf("5060", "Canal Espaço"),
        _extinf("7070", "Globo RJ"),
        _extinf("7070", "Outro Canal"),
        # Dois nomes do mesmo canal levam ao mesmo guia.
        _extinf("8080", "Globo RJ"),
        _extinf("8080", "Globo Rio"),
    )

    assert _titles(index, "5060", "7070", "8080") == {"8080": "Jornal do Rio"}


def test_an_id_the_guide_knows_is_not_renamed(tmp_path) -> None:
    index = _named_index(
        tmp_path,
        _extinf("Espaco.br", "Globo RJ"),
        _extinf("globo_rj.br", "Canal Espaço"),
        # Id sem letra nem número suficiente não tem chave de apelido.
        _extinf("--", "Globo RJ"),
    )

    assert _titles(index, "espaco.br", "globo_rj.br", "--") == {
        "espaco.br": "Filme da Tarde",
        "globo_rj.br": "Jornal do Rio",
    }
