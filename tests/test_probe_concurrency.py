"""Controle de concorrência das sondas, sem depender da carga da máquina."""

import time

import pytest

import iptv_pipeline as p


def test_memory_pressure_excludes_disk_cache_and_swap(tmp_path):
    def read():
        return p._validation_memory_pressure(tmp_path, tmp_path)

    assert not read()
    (tmp_path / "memory.max").write_text("100")
    (tmp_path / "memory.current").write_text("95")
    (tmp_path / "memory.stat").write_text("file 94\ninactive_file 2\n")
    assert read()
    (tmp_path / "memory.stat").write_text("inactive_file 45\n")
    (tmp_path / "meminfo").write_text("MemAvailable: 8300000 kB\nSwapFree: 0 kB")
    assert not read()
    (tmp_path / "memory.max").write_text("max")
    (tmp_path / "meminfo").write_text("MemAvailable: 930000 kB")
    assert read()
    (tmp_path / "meminfo").write_text("MemAvailable: 3000000 kB")
    (tmp_path / "pressure").mkdir()
    psi = tmp_path / "pressure/memory"
    psi.write_text("some avg10=7.00\nfull avg10=0.05")
    assert not read()
    psi.write_text("full avg10=2.10")
    assert read()


def test_network_backoff_requires_multiple_hosts_and_recovers(monkeypatch):
    monkeypatch.setenv("IPTV_ADAPTIVE_PROBE_CONCURRENCY", "1")
    gate = p._ProbeConcurrency(16)
    monkeypatch.setattr(p, "_validation_memory_pressure", lambda: False)
    monkeypatch.setattr(
        p, "_validate_stream_timed_compat", lambda *args: (False, "timeout", 1.0)
    )
    for hosts in (1, 4):
        for i in range(16):
            gate.probe(f"https://s{i % hosts}.example/stream", 1, "test", {})
        with gate.condition:
            gate._adjust(gate.next_check)
        assert gate.limit == (16 if hosts == 1 else 12)
    with gate.condition:
        gate._adjust(gate.next_check)
        assert gate.limit == 14
        gate._adjust(gate.next_check)
    assert gate.limit == 16
    assert gate.summary()["adjustments"] == {"network": 1, "recovery": 2}
    assert "example" not in str(gate.summary())


def test_no_leak_on_error_and_deadline(monkeypatch):
    monkeypatch.setenv("IPTV_ADAPTIVE_PROBE_CONCURRENCY", "0")
    gate = p._ProbeConcurrency(1)

    def fail(*args):
        raise OSError("falha de teste")

    monkeypatch.setattr(p, "_validate_stream_timed_compat", fail)
    with pytest.raises(OSError):
        gate.probe("https://s.example/1", 1, "test", {})
    assert not gate.running
    assert gate.probe("https://s.example/2", 1, "test", {}, deadline=0)[1].startswith(
        "[retry-budget]"
    )
    assert gate.summary()["enabled"] is False


def test_pressure_preserves_every_active_candidate(project_env, monkeypatch):
    monkeypatch.setenv("IPTV_ADAPTIVE_PROBE_CONCURRENCY", "1")
    monkeypatch.setattr(p, "_validation_memory_pressure", lambda: True)
    monkeypatch.setattr(p, "DEFAULT_HTTP_PREFLIGHT", False)
    urls = [f"https://s{i}.example/clip.m3u8" for i in range(24)]
    path = project_env["current"] / "normalized.m3u"
    path.write_text(
        "#EXTM3U\n"
        + "".join(f"#EXTINF:-1,Canal {i}\n{url}\n" for i, url in enumerate(urls))
    )

    def probe(*args):
        time.sleep(0.005)
        return True, "ok", 5.0

    monkeypatch.setattr(p, "_validate_stream_timed_compat", probe)
    report = p.validate_playlist(path, workers=8, use_cache=False)
    metrics = report["probe_concurrency"]
    assert metrics["adjustments"] == {"memory": 1}
    assert 1 <= metrics["peak_active"] <= metrics["minimum"] == 4
    assert report["valid"] == len(urls)
    assert set(urls) == {
        e.url for e in p.iter_playlist_file(path.with_name("functional.m3u"))
    }
