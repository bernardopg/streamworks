"""Uma diretiva HLS isolada não transforma o catálogo inteiro em um canal."""

from pathlib import Path

import pytest

import iptv_pipeline as pipeline


@pytest.mark.parametrize(
    "catalog",
    [
        "#EXTINF:-1,Canal A\nhttps://example.invalid/a\n"
        "#EXT-X-STREAM-INF:BANDWIDTH=1000\nhttps://example.invalid/b\n",
        "#EXT-X-STREAM-INF:BANDWIDTH=1000\nhttps://example.invalid/a\n"
        '#EXTINF:0 tvg-id="Teste.br",Canal B\nhttps://example.invalid/b\n',
    ],
)
def test_mixed_catalog_survives_fetch(tmp_path: Path, catalog: str) -> None:
    target = tmp_path / "mixed.m3u"
    spec = pipeline.SourceSpec("test", "https://example.invalid/mixed", "test")
    data = ("#EXTM3U\n" + catalog).encode()
    target.write_bytes(data)
    result = pipeline._fetch_manifest_entry(spec, target, True, "ok", len(data))
    assert result["status"] == "ok"
    assert target.read_bytes() == data
    assert [e.url for e in pipeline.iter_playlist_file(target, spec)] == [
        "https://example.invalid/a",
        "https://example.invalid/b",
    ]


@pytest.mark.parametrize(
    "manifest",
    [
        "#EXT-X-STREAM-INF:BANDWIDTH=1000\nvariant.m3u8\n",
        "#EXT-X-TARGETDURATION:6\n#EXTINF:5.5,\na.ts\n#EXTINF:5,\nb.ts\n",
    ],
)
def test_direct_hls_still_materialized(tmp_path: Path, manifest: str) -> None:
    target = tmp_path / "direct.m3u"
    spec = pipeline.SourceSpec("test", "https://example.invalid/direct", "test")
    data = ("#EXTM3U\n" + manifest).encode()
    target.write_bytes(data)
    pipeline._fetch_manifest_entry(spec, target, True, "ok", len(data))
    assert [e.url for e in pipeline.iter_playlist_file(target, spec)] == [spec.url]
