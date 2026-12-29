"""Placas de aviso ("OFFLINE", serviço encerrado) não são canal no ar.

Vídeos e playlists sintéticos, servidos em 127.0.0.1.
"""

from __future__ import annotations

import asyncio

import pytest
from aiohttp import web

import iptv_http
import iptv_pipeline as pipeline
import notice_slates as slates
import publish_guard as guard
import validation_outcome
from iptv_http import AsyncHttpClient, FailureKind
from iptv_vault import SOFT_FAILURE_CLASSES
from test_hls_reference_resolution import _m3u, _serve

VIDEO_PID = 0x100
TAKEDOWN = "/clip/0a1b_ptv_takedownslates_all/hls/seg-1.ts"


def _packet(pid: int, data: bytes, *, start: bool = False) -> bytes:
    """Pacote TS com enchimento no campo de adaptação quando falta dado."""
    head = bytes([0x47, (0x40 if start else 0) | pid >> 8, pid & 0xFF])
    room = 184 - len(data)
    if room == 0:
        return head + b"\x10" + data
    return head + b"\x30" + bytes([room - 1]) + b"\xff" * (room - 1) + data


def _video(picture: int, *, tables: int = 1, size: int = 3000) -> bytes:
    """Um quadro-chave num TS com ``tables`` pacotes de tabela antes dele."""
    frame = b"\x00\x00\x01\x65" + bytes((picture + i * i) % 251 for i in range(size))
    pes = b"\x00\x00\x01\xe0\x00\x00\x80\x00\x00" + frame
    out = b"".join(_packet(0, bytes([n]) * 184) for n in range(tables))
    out += _packet(0x101, b"\x00\x00\x01\xc0\x00\x00\x80\x00\x00audio", start=True)
    for offset in range(0, len(pes), 180):
        out += _packet(VIDEO_PID, pes[offset : offset + 180], start=offset == 0)
    return out


@pytest.fixture
def offline(monkeypatch) -> bytes:
    body = _video(7)
    monkeypatch.setitem(slates._KEYFRAMES, slates.keyframe_digest(body), "teste")
    return body


def _validate(routes, path):
    async def check(base, client, controller):
        return await client.validate_url(base + path, controller)

    return _serve(routes, check)[0]


def _ts(body: bytes):
    async def handler(_request):
        return web.Response(body=body, content_type="video/mp2t")

    return handler


def _playlist(text: str):
    async def handler(_request):
        return _m3u(text)

    return handler


# ── reconhecimento ─────────────────────────────────────────────────────────


def test_same_picture_in_another_packaging_is_the_same_slate(offline):
    repacked = _video(7, tables=4)
    assert repacked != offline
    assert slates.slate_in_video(repacked) == "teste"
    assert slates.slate_in_video(_video(8)) == ""


def test_video_without_a_whole_keyframe_has_no_digest():
    assert slates.keyframe_digest(b"") == ""
    assert slates.keyframe_digest(b"ID3" + b"\x00" * 900) == ""
    assert slates.keyframe_digest(_video(7)[: 188 * 4]) == "", "cortado"
    assert slates.keyframe_digest(b"\x47" * 188 + b"x" * 188) == "", "sem sincronia"
    lost = _packet(0, b"\x00" * 184) * 2 + b"x" * 188 + _video(7)
    assert slates.keyframe_digest(lost) == "", "sincronia perdida no meio"
    # Pacote só com adaptação não traz dado de vídeo.
    empty = bytes([0x47, 0x01, 0x00, 0x20, 183]) + b"\xff" * 183
    assert slates.keyframe_digest(empty + _video(7)) == slates.keyframe_digest(
        _video(7)
    )


def test_known_slates_are_full_digests():
    assert set(slates._KEYFRAMES.values()) == {"canal_fora_do_ar", "stream_not_on_air"}
    assert all(len(digest) == 64 for digest in slates._KEYFRAMES)


def test_the_provider_names_its_own_takedown_clip():
    live = "#EXTM3U\n#EXTINF:5,\nhttps://cdn.invalid{}\n"
    assert slates.slate_in_playlist(live.format(TAKEDOWN)) == "servico_encerrado"
    assert slates.slate_in_playlist(live.format("/clip/novela/seg-1.ts")) == ""
    # Comentário não é segmento.
    assert slates.slate_in_playlist(f"#EXTM3U\n# {TAKEDOWN}\n") == ""


# ── preflight ──────────────────────────────────────────────────────────────


def test_offline_video_is_refused_and_the_real_one_passes(offline):
    routes = [("/fora.ts", _ts(offline)), ("/canal.ts", _ts(_video(8)))]
    refused = _validate(routes, "/fora.ts")
    assert not refused.ok and refused.failure is FailureKind.CONTENT_INVALID
    assert refused.detail == "notice_slate=teste"
    assert _validate(routes, "/canal.ts").ok


def test_takedown_is_found_in_the_playlist_and_behind_a_master():
    media = f"#EXTM3U\n#EXTINF:5,\n{TAKEDOWN}\n"
    master = "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\n/media.m3u8\n"
    routes = [("/media.m3u8", _playlist(media)), ("/m.m3u8", _playlist(master))]
    for path in ("/media.m3u8", "/m.m3u8"):
        result = _validate(routes, path)
        assert not result.ok, path
        assert result.detail == "notice_slate=servico_encerrado"
        assert result.failure is FailureKind.CONTENT_INVALID


def test_offline_segment_is_refused(offline):
    media = "#EXTM3U\n#EXTINF:5,\n/seg.ts\n"
    routes = [("/m.m3u8", _playlist(media)), ("/seg.ts", _ts(offline))]
    assert _validate(routes, "/m.m3u8").detail == "notice_slate=teste"


def test_finished_playlist_without_segments_is_empty():
    ended = [("/m.m3u8", _playlist("#EXTM3U\n#EXT-X-ENDLIST\n"))]
    result = _validate(ended, "/m.m3u8")
    assert not result.ok and result.detail == "empty_hls_playlist"
    assert validation_outcome.classify(False, result.compact_detail()) == (
        "content_invalid"
    )
    # Sem o fim declarado, a leitura pode ter parado no cabeçalho.
    started = [("/m.m3u8", _playlist("#EXTM3U\n#EXT-X-TARGETDURATION:5\n"))]
    assert _validate(started, "/m.m3u8").ok


class _Content:
    """Corpo que chega em pedaços; uma exceção na fila é levantada."""

    def __init__(self, *chunks):
        self.chunks = list(chunks)

    async def read(self, _size):
        chunk = self.chunks.pop(0) if self.chunks else b""
        if isinstance(chunk, Exception):
            raise chunk
        return chunk


@pytest.mark.parametrize(
    ("chunks", "expected"),
    [
        ((b"b" * 3000, b"c" * 3000), 6100),
        ((b"b" * 50,), 150),
        ((b"b" * 50, TimeoutError()), 150),
        ((iptv_http.aiohttp.ClientPayloadError(),), 100),
    ],
)
def test_short_first_read_is_completed_without_failing(chunks, expected):
    class Response:
        content = _Content(*chunks)

    async def run():
        async with AsyncHttpClient(timeout_seconds=1, user_agent="t") as client:
            return await client._fill(Response(), b"G" * 100, slates.HEAD_BYTES)

    assert len(asyncio.run(run())) == expected


def test_video_arriving_in_pieces_is_still_recognised(offline):
    async def slow(request):
        response = web.StreamResponse(headers={"Content-Type": "video/mp2t"})
        await response.prepare(request)
        for start in (0, 1000):
            await response.write(
                offline[start : start + 1000] if not start else offline[1000:]
            )
            await asyncio.sleep(0.05)
        return response

    assert _validate([("/a.ts", slow)], "/a.ts").detail == "notice_slate=teste"


def _in_pieces(*pieces, pause=0.05):
    """Playlist que o servidor manda aos pedaços."""

    async def handler(request):
        response = web.StreamResponse(
            headers={"Content-Type": "application/vnd.apple.mpegurl"}
        )
        await response.prepare(request)
        for piece in pieces:
            await response.write(piece.encode())
            await asyncio.sleep(pause)
        return response

    return handler


def test_playlist_that_stopped_at_the_header_still_shows_the_slate():
    route = _in_pieces("#EXTM3U\n#EXT-X-VERSION:3\n", f"#EXTINF:5,\n{TAKEDOWN}\n")
    result = _validate([("/m.m3u8", route)], "/m.m3u8")
    assert result.detail == "notice_slate=servico_encerrado"


def test_segment_address_cut_in_half_is_not_a_false_404():
    route = _in_pieces("#EXTM3U\n#EXTINF:5,\n/seg", "mento.ts\n")
    routes = [("/m.m3u8", route), ("/segmento.ts", _ts(b"G" * 5000))]
    result = _validate(routes, "/m.m3u8")
    assert result.ok, result.detail


def test_playlist_that_never_ends_is_judged_by_its_whole_lines():
    # O prazo vence com a segunda linha pela metade; vale a primeira.
    route = _in_pieces(
        "#EXTM3U\n#EXTINF:5,\n/a.ts\n#EXTINF:5,\n/me", "tade.ts", pause=2
    )
    routes = [("/m.m3u8", route), ("/a.ts", _ts(b"G" * 5000))]
    result = _validate(routes, "/m.m3u8")
    assert result.ok, result.detail


# ── classe, descanso e segunda leitura ─────────────────────────────────────


def test_slate_is_a_soft_class_read_from_the_last_test():
    detail = "[http] failure=content_invalid; stages=x; notice_slate=teste"
    assert validation_outcome.classify(False, detail) == "notice_slate"
    assert "notice_slate" in SOFT_FAILURE_CLASSES
    assert not validation_outcome.is_inconclusive(detail)
    later = f"http=404 | published_retry=1; first={detail}"
    assert validation_outcome.classify(False, later) != "notice_slate"


def _entry(url: str) -> pipeline.Entry:
    return pipeline.Entry("", "fonte", "", "", url, url)


def test_second_reading_keeps_only_who_still_shows_the_slate(monkeypatch):
    assert pipeline._recheck_notice_slates([], 5) == set()
    seen = {}

    def batch(**kwargs):
        seen.update(kwargs)

        def result(url, ok, detail):
            return iptv_http.HttpValidationResult(url, ok, (), detail=detail)

        return {
            "http://a.invalid/fica": result(
                "http://a.invalid/fica", False, "notice_slate=x"
            ),
            "http://a.invalid/volta": result(
                "http://a.invalid/volta", True, "http=200"
            ),
        }, {}

    monkeypatch.setattr(pipeline, "run_http_validation_batch", batch)
    urls = [f"http://a.invalid/{name}" for name in ("fica", "volta", "prazo")]
    still = pipeline._recheck_notice_slates([_entry(url) for url in urls], 5)
    # Quem o prazo do lote não alcançou fica com a primeira leitura.
    assert still == {urls[0], urls[2]}
    assert seen["max_per_host"] == 1 and len(seen["urls"]) == 3
    # Sem o modo contínuo, o prazo do lote não interrompe os pedidos.
    assert asyncio.run(seen["on_live"](None)) is None


# ── trava de publicação ────────────────────────────────────────────────────


def _snapshot(tmp_path, total, slate, dead, lost=0):
    old, new = tmp_path / "old", tmp_path / "new"
    urls = [f"http://a.invalid/{i}" for i in range(total)]

    def write(path, chosen):
        path.parent.mkdir(exist_ok=True)
        path.write_text(
            "#EXTM3U\n" + "".join(f"#EXTINF:-1,C\n{url}\n" for url in chosen)
        )

    write(old / guard.PUBLISHED_FILE, urls)
    write(new / guard.PUBLISHED_FILE, urls[slate + dead + lost :])
    write(new / guard.POOL_FILE, urls)
    guard.write_confirmed_dead(new, urls[:slate], guard.NOTICE_SLATE_FILE)
    # Uma prova repetida nos dois arquivos só conta uma vez.
    guard.write_confirmed_dead(new, urls[: slate + dead])
    return guard.evaluate(old, new, limit_pct=1)


def test_slates_do_not_use_up_the_allowance_for_deaths(tmp_path):
    result = _snapshot(tmp_path, 100, slate=8, dead=7)
    assert result["held"] is False
    assert result["slates"]["confirmed"] == 8 and result["dead"]["confirmed"] == 7
    assert result["dead"]["eligible"] == 85 and result["dead"]["missing"] == 0
    assert "Placas de aviso no lugar do canal: 8" in guard.message("run", result)


def test_too_many_slates_or_an_unproven_loss_still_hold(tmp_path):
    many = _snapshot(tmp_path, 100, slate=11, dead=0)
    assert many["held"] is True and many["slates"]["accepted"] is False
    assert _snapshot(tmp_path, 100, slate=5, dead=0, lost=3)["held"] is True
