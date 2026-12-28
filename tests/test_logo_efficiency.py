"""O cache não pode confundir um fragmento da resposta com a imagem completa."""

import asyncio
import hashlib
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from conftest import make_m3u
import iptv_logo as logo
import iptv_pipeline as pipeline
from iptv_catalog import CatalogStore


@pytest.mark.parametrize("limit", [64, 9])
def test_logo_body_read_to_eof_or_limit(tmp_path, limit):
    url = "https://logos.example/test.png"
    data = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\x00IEND\xaeB`\x82"

    async def run():
        reader = asyncio.StreamReader()
        reader.feed_data(data[:8])
        asyncio.get_running_loop().call_soon(reader.feed_data, data[8:])
        asyncio.get_running_loop().call_soon(reader.feed_eof)
        response = MagicMock(
            status=200, headers={"Content-Type": "image/png"}, content=reader
        )
        session = MagicMock(get=AsyncMock(return_value=response))
        return await logo._scan_one(session, url, limit, cache_dir=tmp_path)

    result = asyncio.run(run())
    body = tmp_path / (logo.logo_cache_key(url) + ".bin")
    if limit < len(data):
        assert result.status == "too_large"
        assert not body.exists()
    else:
        assert result.status == "accessible"
        assert result.sha256 == hashlib.sha256(data).hexdigest()
        assert body.read_bytes() == data


def test_host_interleaving_keeps_order_and_unique_urls(monkeypatch):
    urls = [f"https://{host}.example/{n}" for host in "ab" for n in range(3)]
    calls = []

    async def scan(_session, url, *args):
        calls.append(url)
        return logo.LogoResult(url, "accessible")

    monkeypatch.setattr(logo, "_scan_one", scan)
    results = logo.run_logo_scan(urls=urls + urls, concurrency=1)
    assert calls == [urls[i] for i in (0, 3, 1, 4, 2, 5)]
    assert set(results) == set(urls)


@pytest.mark.parametrize("same", [True, False])
def test_stable_logo_revalidation_preserves_expiry_on_hits(
    project_env, monkeypatch, same
):
    url = "https://logos.example/channel.png"
    source = project_env["current"] / "normalized.m3u"
    source.write_text(
        make_m3u(("one", "Canal", "https://stream.example/live.m3u8")).replace(
            'group-title="Test"', f'group-title="Test" tvg-logo="{url}"'
        )
    )
    digest = "c" * 64

    def scan(**kwargs):
        return {url: logo.LogoResult(url, "accessible", "image/png", 12, digest, 200)}

    monkeypatch.setattr(pipeline, "run_logo_scan", scan)
    monkeypatch.setattr(pipeline, "DEFAULT_LOGO_TTL", 86400)
    monkeypatch.setattr(pipeline, "DEFAULT_LOGO_STABLE_TTL", 259200)
    assert pipeline.scan_logos(source)["stable_revalidations"] == 0
    db = project_env["data"] / "catalog.db"
    with CatalogStore(db) as store:
        store.connection.execute(
            "UPDATE logo_observations SET expires_at='2000-01-01T00:00:00+00:00', checked_at='2000-01-01T00:00:00+00:00'"
        )
    if not same:
        digest = "b" * 64
    assert pipeline.scan_logos(source)["stable_revalidations"] == int(same)
    with CatalogStore(db) as store:
        row = store.latest_logo_observations([url])[url]
        ttl = (
            datetime.fromisoformat(row["expires_at"])
            - datetime.fromisoformat(row["checked_at"])
        ).total_seconds()
        assert (172798 <= ttl <= 259202) if same else (86398 <= ttl <= 86402)
    monkeypatch.setattr(
        pipeline,
        "run_logo_scan",
        lambda **kwargs: pytest.fail("revalidação antecipada"),
    )
    assert pipeline.scan_logos(source)["stable_revalidations"] == 0
    with CatalogStore(db) as store:
        assert (
            store.latest_logo_observations([url])[url]["expires_at"]
            == row["expires_at"]
        )


def test_malformed_host_cannot_abort_other_queues():
    from iptv_logo import _interleave_logo_hosts

    urls = ["https://[invalid/logo", "https://tv.example/image"]
    assert list(_interleave_logo_hosts(urls)) == urls


_MARKER = "https://fonte.example/marcador.jpg"
_UNRELATED = [
    "Alpha TV",
    "Beira Rio",
    "Cozinha Livre",
    "Doc Mundo",
    "Esporte Norte",
    "Fazenda 24h",
    "Gospel Sul",
    "Horizonte",
]


def test_shared_logo_is_a_placeholder_only_across_unrelated_names():
    network = "https://rede.example/rede.png"
    rows = [(f"{name} • Brasil", _MARKER) for name in _UNRELATED]
    rows += [
        (f"Rede Fixture {city}", network)
        for city in "Recife Natal Belém Manaus".split()
    ]
    rows += [
        (f"Fixture {city} HD", network) for city in "Bauru Santos Sorocaba Jau".split()
    ]
    # Poucos nomes não provam nada, e o mesmo nome repetido conta uma vez só.
    rows += [(name, "https://fonte.example/poucos.png") for name in _UNRELATED[:7]]
    rows += [("Canal Único", "https://fonte.example/um.png")] * 20
    # Só palavras genéricas também é um nome: não derruba a contagem.
    rows += [("TV Brasil HD", _MARKER)]

    assert logo.shared_placeholder_logos(rows) == {_MARKER}


def test_scan_drops_placeholder_logo_and_adopts_the_real_one(project_env, monkeypatch):
    current = project_env["current"]
    lines = ["#EXTM3U"]
    for number, name in enumerate(_UNRELATED):
        lines.append(f'#EXTINF:-1 tvg-id="c{number}.br" tvg-logo="{_MARKER}",{name}')
        lines.append(f"https://stream.example/{number}.m3u8")
    lines.append(
        '#EXTINF:-1 tvg-id="p.br" tvg-logo="https://fonte.example/p.png",Próprio'
    )
    lines.append("https://stream.example/proprio.m3u8")
    playlist = current / "normalized.m3u"
    playlist.write_text("\n".join(lines) + "\n", encoding="utf-8")

    index = logo.TvLogoIndex.from_paths(
        ["countries/brazil/horizonte-br.png"], tree_sha="sha"
    )
    monkeypatch.setattr(pipeline, "load_tv_logo_index", lambda *_a, **_k: index)
    asked: set[str] = set()

    def fake_scan(**kwargs):
        urls = set(kwargs["urls"])
        asked.update(urls)
        return {
            url: logo.LogoResult(url, "accessible", "image/png", 9, "a" * 64, 200)
            for url in urls
        }

    monkeypatch.setattr(pipeline, "run_logo_scan", fake_scan)
    run = pipeline.PipelineRun.create([])
    monkeypatch.setattr(pipeline, "current_pipeline_run", lambda: run)

    report = pipeline.scan_logos(playlist)

    assert (report["placeholder_logos"], report["placeholder_logo_streams"]) == (1, 8)
    assert _MARKER not in asked
    rewritten = playlist.read_text(encoding="utf-8")
    assert _MARKER not in rewritten
    assert '#EXTINF:-1 tvg-id="c0.br",Alpha TV' in rewritten
    assert 'tvg-logo="https://fonte.example/p.png",Próprio' in rewritten
    horizon = next(line for line in rewritten.splitlines() if "Horizonte" in line)
    assert "horizonte-br.png" in horizon
