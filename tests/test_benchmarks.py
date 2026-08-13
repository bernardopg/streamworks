"""Testes de performance com fixtures grandes (10k+ streams).

Medem tempo de wall-clock para parse, merge e normalize.
Não são testes de corretude — falham se excederem thresholds razoáveis
para hardware de desenvolvimento médio.

Executar isolado:
    pytest tests/test_benchmarks.py -v --tb=short
"""

from __future__ import annotations

import gc
import json
import statistics
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import urlopen

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import control_room_server as crs  # noqa: E402
import iptv_pipeline  # noqa: E402
from iptv_pipeline import SourceSpec  # noqa: E402

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_M3U_GROUPS = [
    "News",
    "Sports",
    "Movies",
    "Entertainment",
    "Kids",
    "Music",
    "Documentary",
]
_M3U_LANGS = ["Portuguese", "English", "Spanish", "French"]


def _make_large_m3u(n: int, source: str = "bench") -> str:
    """Gera string M3U com n entradas sintéticas."""
    lines = ["#EXTM3U"]
    for i in range(n):
        group = _M3U_GROUPS[i % len(_M3U_GROUPS)]
        lang = _M3U_LANGS[i % len(_M3U_LANGS)]
        lines.append(
            f'#EXTINF:-1 tvg-id="ch{i}" tvg-name="Canal {i}" '
            f'group-title="{group}" tvg-language="{lang}" '
            f'tvg-country="BR",Canal {i}'
        )
        lines.append(f"https://stream{i}.bench.test/{source}/live.m3u8")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def large_m3u_10k(tmp_path_factory) -> Path:
    p = tmp_path_factory.mktemp("bench") / "large_10k.m3u"
    p.write_text(_make_large_m3u(10_000), encoding="utf-8")
    return p


@pytest.fixture(scope="module")
def large_m3u_50k(tmp_path_factory) -> Path:
    p = tmp_path_factory.mktemp("bench") / "large_50k.m3u"
    p.write_text(_make_large_m3u(50_000), encoding="utf-8")
    return p


# ---------------------------------------------------------------------------
# parse_playlist_file benchmarks
# ---------------------------------------------------------------------------


def test_control_room_state_concurrent_p95_under_250ms():
    class _StateMpv:
        @staticmethod
        def state() -> dict:
            return {"running": False, "socket": "/tmp/benchmark.sock"}

    server = crs.ControlRoomHTTPServer(
        ("127.0.0.1", 0), crs.make_handler(_StateMpv(), object(), object())
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_address[1]}/api/state"

    def request_state(_index: int) -> float:
        started = time.monotonic()
        with urlopen(url, timeout=2) as response:
            payload = json.load(response)
        assert payload["api_version"] == crs.CONTROL_API_VERSION
        return (time.monotonic() - started) * 1000

    try:
        with ThreadPoolExecutor(max_workers=20) as pool:
            samples = sorted(pool.map(request_state, range(100)))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    p95_ms = samples[94]
    assert p95_ms < 250, (
        f"/api/state concurrent p95 {p95_ms:.2f}ms exceeds 250ms; "
        f"median={statistics.median(samples):.2f}ms max={max(samples):.2f}ms"
    )


class TestParsePerformance:
    def test_parse_10k_under_2s(self, large_m3u_10k):
        t0 = time.monotonic()
        entries = iptv_pipeline.parse_playlist_file(
            large_m3u_10k, SourceSpec("bench", "https://bench.test/bench.m3u", "Bench")
        )
        elapsed = time.monotonic() - t0
        assert len(entries) == 10_000, f"esperado 10000 entries, got {len(entries)}"
        assert elapsed < 2.0, f"parse 10k levou {elapsed:.2f}s (limite 2s)"

    def test_parse_50k_under_8s(self, large_m3u_50k):
        src = SourceSpec("bench", "https://bench.test/bench.m3u", "Bench")
        t0 = time.monotonic()
        entries = iptv_pipeline.parse_playlist_file(large_m3u_50k, src)
        elapsed = time.monotonic() - t0
        assert len(entries) == 50_000, f"esperado 50000 entries, got {len(entries)}"
        assert elapsed < 8.0, f"parse 50k levou {elapsed:.2f}s (limite 8s)"

    def test_parse_scales_linearly(self, large_m3u_10k, large_m3u_50k):
        """50k não deve ser mais que 8x mais lento que 10k (escala ~linear).

        O parse de 10k dura dezenas de milissegundos: uma única amostra é
        dominada por ruído de agendamento em runner compartilhado e já reprovou
        a tag v1.2.1 com 9,2x sem regressão real. Warmup mais mediana de três
        execuções mantêm o sinal de escala sem a flutuação.
        """
        src = SourceSpec("bench", "https://bench.test/bench.m3u", "Bench")

        def _median_seconds(path: Path) -> float:
            iptv_pipeline.parse_playlist_file(path, src)  # warmup: cache de I/O
            samples = []
            # O GC geracional pode cair só nas amostras de 50k e adicionar
            # centenas de ms sem representar complexidade do parser. Colete
            # antes e suspenda apenas durante cada medição; produção permanece
            # inalterada e o teste continua medindo alocação/parse completos.
            for _ in range(3):
                gc.collect()
                gc.disable()
                try:
                    t0 = time.monotonic()
                    iptv_pipeline.parse_playlist_file(path, src)
                    samples.append(time.monotonic() - t0)
                finally:
                    gc.enable()
            return statistics.median(samples)

        t_10k = _median_seconds(large_m3u_10k)
        t_50k = _median_seconds(large_m3u_50k)

        ratio = t_50k / max(t_10k, 0.001)
        assert ratio < 8.0, (
            f"ratio 50k/10k = {ratio:.1f}x (limite 8x) — regressão de escala; "
            f"medianas 10k={t_10k * 1000:.0f}ms 50k={t_50k * 1000:.0f}ms"
        )


# ---------------------------------------------------------------------------
# merge_playlists benchmark
# ---------------------------------------------------------------------------


class TestMergePerformance:
    def test_merge_5_sources_10k_each_under_10s(self, tmp_path, monkeypatch):
        import iptv_pipeline as pip

        raw_dir = tmp_path / "raw" / "2099-01-01"
        raw_dir.mkdir(parents=True)
        current_dir = tmp_path / "current"
        current_dir.mkdir()
        reports_dir = tmp_path / "reports"
        reports_dir.mkdir()

        monkeypatch.setattr(pip, "RAW_DIR", tmp_path / "raw")
        monkeypatch.setattr(pip, "CURRENT_DIR", current_dir)
        monkeypatch.setattr(pip, "REPORTS_DIR", reports_dir)
        # Este benchmark mede merge/serialização; catálogo tem benchmark e
        # armazenamento próprios e não pode tocar no estado operacional local.
        monkeypatch.setenv("IPTV_CATALOG_MODE", "off")

        # 5 fontes × 10k entradas cada = 50k (com sobreposição parcial)
        for i in range(5):
            src_dir = raw_dir / f"source{i}"
            src_dir.mkdir()
            content = _make_large_m3u(10_000, source=f"s{i}")
            (src_dir / "playlist.m3u").write_text(content, encoding="utf-8")

        t0 = time.monotonic()
        result = pip.merge_playlists(raw_dir)
        elapsed = time.monotonic() - t0

        assert result.get("entries", 0) > 0, "merge gerou 0 entradas"
        assert elapsed < 10.0, f"merge 5×10k levou {elapsed:.2f}s (limite 10s)"


# ---------------------------------------------------------------------------
# normalize_playlist benchmark
# ---------------------------------------------------------------------------


class TestNormalizePerformance:
    def test_normalize_10k_under_3s(self, large_m3u_10k, tmp_path, monkeypatch):
        import iptv_pipeline as pip

        config_dir = tmp_path / "config"
        config_dir.mkdir()
        (config_dir / "filters.txt").write_text("# sem filtros\n", encoding="utf-8")
        current_dir = tmp_path / "current"
        current_dir.mkdir()
        reports_dir = tmp_path / "reports"
        reports_dir.mkdir()

        normalized_dir = tmp_path / "normalized"
        normalized_dir.mkdir()

        monkeypatch.setattr(pip, "CONFIG_DIR", config_dir)
        monkeypatch.setattr(pip, "CURRENT_DIR", current_dir)
        monkeypatch.setattr(pip, "REPORTS_DIR", reports_dir)
        monkeypatch.setattr(pip, "NORMALIZED_DIR", normalized_dir)
        monkeypatch.setenv("IPTV_CATALOG_MODE", "off")

        t0 = time.monotonic()
        result = pip.normalize_playlist(large_m3u_10k)
        elapsed = time.monotonic() - t0

        assert result.get("entries_out", 0) > 0, "normalize descartou todas as entradas"
        assert elapsed < 3.0, f"normalize 10k levou {elapsed:.2f}s (limite 3s)"
