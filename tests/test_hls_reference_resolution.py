"""AUD-05: o preflight HLS resolve a filha como um player e não condena pelo segmento.

O master que redirecionava tinha a filha resolvida contra a URL pedida, o token
do master não chegava aos segmentos e um 4xx só no segmento virava veredito
``[http]``. No daily ``48dc5477`` foram 3.740 reprovações assim (29,6% das
inválidas). Servidores e URLs sintéticos, em 127.0.0.1.
"""

from __future__ import annotations

import asyncio

from aiohttp import web

import iptv_pipeline as pipeline
from conftest import make_m3u
from iptv_http import (
    AdaptiveHostController,
    AsyncHttpClient,
    FailureKind,
    HttpValidationResult,
    StageResult,
    resolve_hls_reference,
)

SEGMENT = b"\x47" * 188


def _serve(routes, check):
    """Sobe um app aiohttp local, roda ``check(base, requested)`` e desliga."""

    async def exercise():
        requested: list[str] = []

        @web.middleware
        async def record(request, handler):
            requested.append(request.path_qs)
            return await handler(request)

        app = web.Application(middlewares=[record])
        for path, handler in routes:
            app.router.add_get(path, handler)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
        try:
            async with AsyncHttpClient(timeout_seconds=3, user_agent="t") as client:
                controller = AdaptiveHostController(failure_threshold=50)
                return await check(f"http://127.0.0.1:{port}", client, controller), (
                    requested
                )
        finally:
            await runner.cleanup()

    return asyncio.run(exercise())


def _m3u(body: str) -> web.Response:
    return web.Response(
        body=body.encode(), content_type="application/vnd.apple.mpegurl"
    )


def test_child_playlist_resolves_against_the_redirect_target() -> None:
    async def redirect(_request):
        raise web.HTTPFound("/b/master.m3u8")

    async def master(_request):
        return _m3u("#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nchild.m3u8\n")

    async def child(_request):
        return _m3u("#EXTM3U\n#EXTINF:4,\nseg.ts\n")

    async def check(base, client, controller):
        return await client.validate_url(f"{base}/a", controller)

    result, requested = _serve(
        [("/a", redirect), ("/b/master.m3u8", master), ("/b/child.m3u8", child)],
        check,
    )

    # Antes: urljoin(".../a", "child.m3u8") pedia /child.m3u8 e dava 404.
    assert "/b/child.m3u8" in requested
    assert "/child.m3u8" not in requested
    assert result.ok, result.detail


def test_master_token_reaches_relative_segments() -> None:
    async def media(_request):
        return _m3u("#EXTM3U\n#EXTINF:4,\nseg.ts\n")

    async def segment(request):
        if request.query.get("token") != "x":
            raise web.HTTPForbidden()
        return web.Response(body=SEGMENT, content_type="video/mp2t")

    async def check(base, client, controller):
        return await client.validate_url(f"{base}/live/m.m3u8?token=x", controller)

    result, requested = _serve(
        [("/live/m.m3u8", media), ("/live/seg.ts", segment)], check
    )

    assert "/live/seg.ts?token=x" in requested
    assert result.ok, result.detail


class TestResolver:
    def test_relative_reference_inherits_query(self) -> None:
        assert (
            resolve_hls_reference("https://cdn.test/a/m.m3u8?t=1&u=2", "s/1.ts")
            == "https://cdn.test/a/s/1.ts?t=1&u=2"
        )

    def test_reference_with_query_or_absolute_keeps_its_own(self) -> None:
        base = "https://cdn.test/a/m.m3u8?t=1"
        assert resolve_hls_reference(base, "1.ts?k=9") == "https://cdn.test/a/1.ts?k=9"
        assert (
            resolve_hls_reference(base, "https://other.test/1.ts")
            == "https://other.test/1.ts"
        )
        assert (
            resolve_hls_reference(base, "//other.test/1.ts")
            == "https://other.test/1.ts"
        )
        assert (
            resolve_hls_reference("https://cdn.test/m.m3u8", "1.ts")
            == "https://cdn.test/1.ts"
        )

    def test_never_builds_url_above_8_kb(self) -> None:
        base = "https://cdn.test/m.m3u8?t=" + "a" * 9000

        resolved = resolve_hls_reference(base, "1.ts")

        assert resolved == "https://cdn.test/1.ts"


def test_segment_only_failure_flag() -> None:
    manifest = StageResult("http_preflight", True, 1.0, status=200)
    segment = StageResult(
        "manifest_or_range", False, 1.0, FailureKind.HTTP_4XX, "x", 404
    )
    assert HttpValidationResult("u", False, (manifest, segment)).segment_only_failure
    server = StageResult(
        "manifest_or_range", False, 1.0, FailureKind.HTTP_5XX, "x", 503
    )
    assert not HttpValidationResult("u", False, (manifest, server)).segment_only_failure
    dead = StageResult("http_preflight", False, 1.0, FailureKind.HTTP_4XX, "x", 404)
    assert not HttpValidationResult("u", False, (dead,)).segment_only_failure
    assert not HttpValidationResult("u", True, (manifest,)).segment_only_failure
    assert not HttpValidationResult("u", False, ()).segment_only_failure


def test_segment_failure_goes_to_the_active_probe(project_env, monkeypatch) -> None:
    url = "https://hls.exemplo.test/live/master.m3u8"
    (project_env["current"] / "normalized.m3u").write_text(
        make_m3u(("id1", "Canal", url)), encoding="utf-8"
    )
    segment_404 = HttpValidationResult(
        url,
        False,
        (
            StageResult("http_preflight", True, 5.0, status=200),
            StageResult(
                "manifest_or_range",
                False,
                5.0,
                FailureKind.HTTP_4XX,
                "segment_http=404",
                404,
            ),
        ),
        FailureKind.HTTP_4XX,
        "segment_http=404",
    )
    monkeypatch.setattr(
        pipeline,
        "run_http_validation_batch",
        lambda **kwargs: ({url: segment_404}, {}),
    )
    probes: list[str] = []

    def fake_probe(probe_url, _timeout, _user_agent, kwargs):
        probes.append(probe_url)
        assert kwargs.get("preflighted") is True
        return True, "ffprobe ok", 1.0

    monkeypatch.setattr(pipeline, "_validate_stream_timed_compat", fake_probe)
    monkeypatch.setattr(pipeline, "socks_proxy_configured", lambda: False)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_PROBE", True)

    report = pipeline.validate_playlist(workers=1, timeout=10, use_cache=False)

    # Antes: "[http] ... segment_http=404" direto, sem ffmpeg.
    assert probes == [url]
    assert report["valid"] == 1
    assert report["segment_deferred_to_probe"] == 1
    assert report["segment_deferred_recovered"] == 1


def test_segment_4xx_is_a_soft_class_not_dead_http() -> None:
    from iptv_vault import SOFT_FAILURE_CLASSES

    entry = pipeline.Entry("s", "", "g", "", "https://x.test/m.m3u8", "Canal")
    detail = "ffmpeg: Server returned 404 | preflight=segment_http=404"

    assert pipeline.classify_validation_outcome(entry, False, detail) == "segment_4xx"
    assert "segment_4xx" in SOFT_FAILURE_CLASSES
    assert (
        pipeline.classify_validation_outcome(entry, False, "[http] http=404")
        == "dead_http"
    )


def test_resolver_invariant_on_random_input() -> None:
    """Mesmo invariante do alvo ``hls`` do Atheris, sem o Atheris."""
    import random
    from urllib.parse import urljoin

    rng = random.Random(20261211)
    alphabet = "ab/?&=.:%[]#@ \t\x00é/" + "x" * 8
    for _ in range(3000):
        base = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 40)))
        if rng.random() < 0.5:
            base = "https://cdn.test/live/m.m3u8?" + base * rng.randint(1, 400)
        ref = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 40)))
        try:
            resolved = resolve_hls_reference(base, ref)
        except ValueError:
            continue
        assert resolved == urljoin(base, ref) or len(resolved) <= 8192
