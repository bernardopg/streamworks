"""Contratos de probes ativos, fallbacks e amostragem de fontes."""

from __future__ import annotations

import subprocess
from contextlib import contextmanager
from types import SimpleNamespace

import iptv_pipeline as pipeline
from conftest import make_m3u


class _RecordingLimiter:
    def __init__(self) -> None:
        self.urls: list[str] = []

    @contextmanager
    def borrow(self, url: str):
        self.urls.append(url)
        yield


def test_validate_stream_preflight_rejection_and_timeout(monkeypatch) -> None:
    monkeypatch.setattr(pipeline.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(pipeline, "DEFAULT_HTTP_PREFLIGHT", True)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_PROBE", False)
    limiter = _RecordingLimiter()
    monkeypatch.setattr(
        pipeline.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            stdout="403", stderr="", returncode=0
        ),
    )
    assert pipeline.validate_stream(
        "https://user:secret@example.test/live",
        2,
        "test",
        limiter=limiter,
    ) == (False, "preflight_http=403")
    assert limiter.urls == ["https://example.test/live"]

    monkeypatch.setattr(
        pipeline.subprocess,
        "run",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            subprocess.TimeoutExpired("curl", 2)
        ),
    )
    assert pipeline.validate_stream("https://example.test/live", 2, "test") == (
        False,
        "preflight_timeout",
    )


def test_validate_stream_active_ffmpeg_uses_auth_and_torsocks(monkeypatch) -> None:
    commands: list[list[str]] = []
    timeouts: list[int] = []
    monkeypatch.setattr(pipeline.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(pipeline, "DEFAULT_HTTP_PREFLIGHT", False)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_PROBE", True)
    monkeypatch.setattr(pipeline, "DEFAULT_FFMPEG_MEMORY_LIMIT_MIB", 640)
    monkeypatch.setattr(pipeline, "DEFAULT_FFMPEG_MAX_ALLOC_BYTES", 134_217_728)
    monkeypatch.setattr(pipeline, "DEFAULT_FFMPEG_THREADS", 1)
    monkeypatch.setattr(pipeline, "USE_TORSOCKS_FOR_FFMPEG", True)
    monkeypatch.setattr(pipeline, "_TORSOCKS_BIN", "/usr/bin/torsocks")

    envs: list[dict] = []

    def run(command, **kwargs):
        commands.append(command)
        timeouts.append(kwargs["timeout"])
        envs.append(kwargs["env"])
        return SimpleNamespace(
            returncode=0, stderr="", stdout="out_time_us=6000000\nprogress=end"
        )

    monkeypatch.delenv("MALLOC_ARENA_MAX", raising=False)
    monkeypatch.setattr(pipeline.subprocess, "run", run)
    assert pipeline.validate_stream(
        "https://example.test/live",
        3,
        "test",
        auth="Bearer private",
    ) == (True, "ok")
    command = commands[0]
    assert command[:5] == [
        "/usr/bin/prlimit",
        "--core=0",
        "--as=671088640",
        "--",
        "/usr/bin/torsocks",
    ]
    assert command[5] == "--isolate"
    assert "-max_alloc" in command
    assert "134217728" in command
    # -threads antes do -i (decoder) e depois (saída).
    input_at = command.index("-i")
    assert command[input_at - 2 : input_at] == ["-threads", "1"]
    assert command.count("-threads") == 2
    assert "Authorization: Bearer private\r\n" in command
    assert timeouts == [3]
    # ffmpeg 7 sob prlimit --as: sem limitar arenas, threads esgotam o espaço
    # de endereço (A/B bookworm->trixie de 2026-11-14).
    assert envs[0]["MALLOC_ARENA_MAX"] == "2"

    monkeypatch.setattr(
        pipeline.subprocess,
        "run",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            subprocess.TimeoutExpired("ffmpeg", 3)
        ),
    )
    assert pipeline.validate_stream("rtsp://camera/live", 3, "test") == (
        False,
        "timeout",
    )


def test_active_probe_waits_for_memory_headroom_before_spawning(monkeypatch) -> None:
    """Um host com muitos streams malformados satura os workers ao mesmo tempo.

    O teto por processo limita cada ffmpeg, mas oito probes pesados simultâneos
    ainda somavam mais do que o droplet tem. A folga é verificada antes de gastar
    memória nova, nunca transformando pressão em veredito de stream.
    """
    readings = iter([120, 130, 900])
    sleeps: list[float] = []
    monkeypatch.setattr(
        pipeline.shutil,
        "which",
        lambda name: "/usr/bin/ffmpeg" if name == "ffmpeg" else None,
    )
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_PROBE", True)
    monkeypatch.setattr(pipeline, "DEFAULT_FFMPEG_MIN_AVAILABLE_MIB", 512)
    monkeypatch.setattr(pipeline, "_memory_available_mib", lambda: next(readings))
    monkeypatch.setattr(pipeline.time, "sleep", sleeps.append)
    monkeypatch.setattr(
        pipeline.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=0, stderr="", stdout="out_time_us=6000000\nprogress=end"
        ),
    )

    assert pipeline.validate_stream("https://example.test/live", 5, "test") == (
        True,
        "ok",
    )
    assert len(sleeps) == 2, "deve aguardar enquanto a folga estiver abaixo do piso"


def test_active_probe_never_turns_memory_pressure_into_a_verdict(monkeypatch) -> None:
    """Pressão sustentada não pode marcar um stream como inválido nem pulá-lo."""
    commands: list[list[str]] = []
    clock = iter([0.0, 0.0, 10.0, 20.0, 999.0, 999.0])
    monkeypatch.setattr(
        pipeline.shutil,
        "which",
        lambda name: "/usr/bin/ffmpeg" if name == "ffmpeg" else None,
    )
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_PROBE", True)
    monkeypatch.setattr(pipeline, "DEFAULT_FFMPEG_MIN_AVAILABLE_MIB", 512)
    monkeypatch.setattr(pipeline, "_memory_available_mib", lambda: 32)
    monkeypatch.setattr(pipeline.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(pipeline.time, "monotonic", lambda: next(clock))

    def run(command, **_kwargs):
        commands.append(command)
        return SimpleNamespace(
            returncode=0, stderr="", stdout="out_time_us=6000000\nprogress=end"
        )

    monkeypatch.setattr(pipeline.subprocess, "run", run)

    assert pipeline.validate_stream("https://example.test/live", 5, "test") == (
        True,
        "ok",
    )
    assert commands, "o probe real precisa acontecer mesmo sob pressão"


def test_active_probe_has_independent_timeout_budget(monkeypatch) -> None:
    seen: list[int] = []
    monkeypatch.setattr(
        pipeline.shutil,
        "which",
        lambda name: "/usr/bin/ffmpeg" if name == "ffmpeg" else None,
    )
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_PROBE", True)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_PROBE_TIMEOUT", 30)

    def run(_command, **kwargs):
        seen.append(kwargs["timeout"])
        return SimpleNamespace(
            returncode=0, stderr="", stdout="out_time_us=6000000\nprogress=end"
        )

    monkeypatch.setattr(pipeline.subprocess, "run", run)

    assert pipeline.validate_stream("rtsp://camera/live", 60, "test") == (True, "ok")
    assert seen == [30]


def test_curl_probes_cap_the_downloaded_body(monkeypatch) -> None:
    """Probe de status não pode baixar o filme inteiro até o --max-time."""
    monkeypatch.setattr(
        pipeline.shutil,
        "which",
        lambda name: "/usr/bin/curl" if name == "curl" else None,
    )
    commands: list[list[str]] = []

    def run(cmd, *_args, **_kwargs):
        commands.append(cmd)
        return SimpleNamespace(stdout="200", stderr="", returncode=63)

    monkeypatch.setattr(pipeline.subprocess, "run", run)
    monkeypatch.setattr(pipeline, "DEFAULT_HTTP_PREFLIGHT", True)
    assert pipeline.validate_stream("https://vod.test/movie/1.mp4", 2, "t") == (
        True,
        "http=200",
    )
    monkeypatch.setattr(pipeline, "DEFAULT_HTTP_PREFLIGHT", False)
    assert pipeline.validate_stream("https://vod.test/movie/2.mp4", 2, "t") == (
        True,
        "http=200",
    )
    assert len(commands) == 2
    for cmd in commands:
        index = cmd.index("--max-filesize")
        assert cmd[index + 1] == str(pipeline.CURL_PROBE_MAX_FILESIZE)


def test_validate_stream_curl_fallback_success_failure_and_timeout(monkeypatch) -> None:
    monkeypatch.setattr(
        pipeline.shutil,
        "which",
        lambda name: "/usr/bin/curl" if name == "curl" else None,
    )
    monkeypatch.setattr(pipeline, "DEFAULT_HTTP_PREFLIGHT", False)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_PROBE", True)
    monkeypatch.setattr(
        pipeline.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            stdout="302", stderr="", returncode=0
        ),
    )
    assert pipeline.validate_stream(
        "https://example.test/live", 2, "test", auth="Bearer x"
    ) == (True, "http=302")
    assert pipeline.validate_stream(
        "https://example.test/live", 2, "test", preflighted=True
    ) == (True, "http=None")

    monkeypatch.setattr(
        pipeline.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            stdout="500", stderr="", returncode=0
        ),
    )
    assert pipeline.validate_stream("https://example.test/live", 2, "test") == (
        False,
        "http=500",
    )
    monkeypatch.setattr(
        pipeline.subprocess,
        "run",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            subprocess.TimeoutExpired("curl", 2)
        ),
    )
    assert pipeline.validate_stream("https://example.test/live", 2, "test") == (
        False,
        "timeout",
    )


def test_validate_stream_urllib_timeout_and_unsupported_protocol(monkeypatch) -> None:
    monkeypatch.setattr(pipeline.shutil, "which", lambda _name: None)
    monkeypatch.setattr(pipeline, "_build_urllib_opener", lambda: None)
    monkeypatch.setattr(
        pipeline,
        "urlopen",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(TimeoutError("slow")),
    )
    assert pipeline.validate_stream(
        "https://example.test/live", 2, "test", auth="Bearer x"
    ) == (False, "timeout")
    assert pipeline.validate_stream("udp://239.1.1.1:5000", 2, "test") == (
        False,
        "protocolo requer ffmpeg ou curl",
    )


def test_probe_playlist_health_handles_download_and_empty_playlist(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        pipeline,
        "download_file",
        lambda *_args, **_kwargs: (False, "offline", 0),
    )
    failed = pipeline.probe_playlist_health("https://source.test/list.m3u")
    assert failed["error"] == "offline"

    def empty_download(_url, target, **_kwargs):
        target.write_text("#EXTM3U\nrtsp://camera/live\n", encoding="utf-8")
        return True, "ok", target.stat().st_size

    monkeypatch.setattr(pipeline, "download_file", empty_download)
    empty = pipeline.probe_playlist_health("https://source.test/list.m3u")
    assert empty["error"] == "sem URLs http na amostra"


def test_probe_playlist_health_samples_distributed_urls(monkeypatch) -> None:
    content = make_m3u(
        *[
            (f"id-{index}", f"Canal {index}", f"https://stream.test/{index}.m3u8")
            for index in range(10)
        ]
    )

    def download(_url, target, **_kwargs):
        target.write_text(content, encoding="utf-8")
        return True, "ok (truncado)", len(content)

    tested: list[str] = []

    def validate(url, *_args, **_kwargs):
        tested.append(url)
        return url.endswith(("0.m3u8", "4.m3u8", "8.m3u8")), "result"

    monkeypatch.setattr(pipeline, "download_file", download)
    monkeypatch.setattr(pipeline, "validate_stream", validate)
    result = pipeline.probe_playlist_health(
        "https://source.test/list.m3u", sample_size=5, source_name="fixture"
    )
    assert result["entries"] == 10
    assert result["truncated"] is True
    assert result["sample_total"] == 5
    assert result["sample_ok"] == 3
    assert result["success_pct"] == 60.0
    assert tested == [
        "https://stream.test/0.m3u8",
        "https://stream.test/2.m3u8",
        "https://stream.test/4.m3u8",
        "https://stream.test/6.m3u8",
        "https://stream.test/8.m3u8",
    ]


def _batch_entry(url: str) -> SimpleNamespace:
    return SimpleNamespace(url=url)


def test_host_balanced_batches_stride_spreads_heavy_hosts() -> None:
    entries = [_batch_entry(f"https://heavy.example/{i}") for i in range(400)]
    entries += [_batch_entry(f"https://h{i}.example/0") for i in range(200)]
    batches = list(pipeline._host_balanced_batches(entries, 100))
    assert len(batches) == 6
    sizes = [len(batch) for batch in batches]
    assert max(sizes) - min(sizes) <= 40
    for batch in batches:
        hosts = {entry.url.split("/")[2] for entry in batch}
        assert "heavy.example" in hosts


def test_host_balanced_batches_single_and_empty() -> None:
    entries = [_batch_entry(f"https://a.example/{i}") for i in range(5)]
    single = list(pipeline._host_balanced_batches(entries, 100))
    assert len(single) == 1
    assert len(single[0]) == 5
    assert list(pipeline._host_balanced_batches([], 10)) == []


def test_fetch_dedup_removes_byte_identical_files(tmp_path) -> None:
    content = "#EXTM3U\n#EXTINF:-1,A\nhttp://a.test/1\n"
    winner = tmp_path / "aaa.m3u"
    dup = tmp_path / "zzz.m3u"
    other = tmp_path / "outro.m3u"
    winner.write_text(content, encoding="utf-8")
    dup.write_text(content, encoding="utf-8")
    other.write_text(content + "#EXTINF:-1,B\nhttp://a.test/2\n", encoding="utf-8")
    failed = tmp_path / "falha.m3u"
    failed.write_text(content, encoding="utf-8")
    manifest = [
        {"name": "zzz", "status": "ok", "file": str(dup), "detail": "http=200"},
        {"name": "aaa", "status": "ok", "file": str(winner), "detail": "http=200"},
        {"name": "outro", "status": "ok", "file": str(other), "detail": "http=200"},
        {"name": "falha", "status": "fail", "file": str(failed), "detail": "timeout"},
    ]
    stats = pipeline._dedup_fetch_manifest(manifest)
    assert stats["duplicate_files_skipped"] == 1
    assert stats["duplicate_bytes_saved"] == len(content.encode("utf-8"))
    assert not dup.exists()
    assert winner.exists()
    assert other.exists()
    # Vencedor = menor nome (replica o desempate do rank no merge).
    assert manifest[0]["file"] == str(winner)
    assert "duplicate_of=aaa" in manifest[0]["detail"]
    assert manifest[0]["status"] == "ok"
    assert manifest[3]["status"] == "fail"


def test_validate_stream_reports_ffmpeg_signal_as_transient(monkeypatch) -> None:
    monkeypatch.setattr(pipeline.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(
        pipeline.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=-11, stderr="", stdout=""),
    )

    ok, detail = pipeline.validate_stream(
        "https://stream.test/live.m3u8", 5, "test", preflighted=True
    )

    assert ok is False
    assert detail == "[transient] ffmpeg_signal=SIGSEGV"
    assert pipeline._is_transient_for_retry(detail) is True


def test_validate_stream_decodes_subprocess_output_with_replace(monkeypatch) -> None:
    """stderr do ffmpeg com bytes não-UTF8 (metadados Latin-1) não pode
    derrubar o probe com UnicodeDecodeError (observado em run real)."""
    monkeypatch.setattr(pipeline.shutil, "which", lambda name: f"/usr/bin/{name}")
    seen: dict = {}

    def fake_run(*args, **kwargs):
        seen.update(kwargs)
        return SimpleNamespace(
            returncode=0, stderr="ok", stdout="out_time_us=6000000\nprogress=end"
        )

    monkeypatch.setattr(pipeline.subprocess, "run", fake_run)
    ok, detail = pipeline.validate_stream(
        "https://stream.test/live.m3u8", 5, "test", preflighted=True
    )
    assert ok is True
    assert seen.get("errors") == "replace"
    assert seen.get("text") is True
