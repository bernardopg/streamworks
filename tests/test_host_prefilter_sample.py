"""AUD-01: amostra do host-prefilter estratificada, com semente e resgate.

Até 2026-12-11 a amostra era ``host_entries[:sample_size]``: as primeiras URLs
da playlist, quase sempre da mesma fonte e conta Xtream. Um host cujo começo
de lista estava morto saía inteiro sem teste. Fixtures sintéticas: nenhum
host, fonte ou credencial real.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

import iptv_pipeline
from iptv_pipeline import (
    Entry,
    prefilter_credential,
    prefilter_sample,
    prefilter_strata,
    prefilter_verdict,
    validate_playlist,
)

HOST = "painel.exemplo.test"


def _entry(source: str, url: str) -> Entry:
    return Entry(
        source=source,
        source_url="",
        source_group="g",
        source_notes="",
        url=url,
        title=url.rsplit("/", 1)[-1],
    )


def _xtream(user: str, index: int) -> str:
    return f"http://{HOST}/movie/{user}/senha-{user}/{index}.mp4"


def _write_sources(current: Path, rows: list[tuple[str, str]]) -> None:
    lines = ["#EXTM3U"]
    for i, (source, url) in enumerate(rows):
        lines.append(f'#EXTINF:-1 tvg-id="id{i}" iptv-source="{source}",Filme {i}')
        lines.append(url)
    (current / "normalized.m3u").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _prefilter_patches(sample: int = 6):
    return (
        patch.object(iptv_pipeline, "DEFAULT_HOST_PREFILTER", True),
        patch.object(iptv_pipeline, "DEFAULT_HOST_PREFILTER_MIN_URLS", 5),
        patch.object(iptv_pipeline, "DEFAULT_HOST_PREFILTER_SAMPLE", sample),
        patch.object(iptv_pipeline, "DEFAULT_HOST_PREFILTER_SAMPLE_LARGE", sample),
        patch.object(iptv_pipeline, "DEFAULT_HOST_PREFILTER_MIN_SUCCESS_PCT", 2.0),
        patch.object(iptv_pipeline, "DEFAULT_HOST_PREFILTER_TIMEOUT", 0),
        patch.object(iptv_pipeline, "DEFAULT_HOST_CIRCUIT_BREAKER", False),
        patch.object(iptv_pipeline, "DEFAULT_STREAM_VAULT", False),
    )


def _run(current: Path, validate, *, sample: int = 6, timeout: int = 12) -> dict:
    patches = _prefilter_patches(sample)
    for item in patches:
        item.start()
    try:
        with patch.object(iptv_pipeline, "validate_stream", side_effect=validate):
            return validate_playlist(
                current / "normalized.m3u", timeout=timeout, workers=2, use_cache=False
            )
    finally:
        for item in reversed(patches):
            item.stop()


class TestCredential:
    def test_xtream_paths_and_query(self):
        assert prefilter_credential(f"http://{HOST}/movie/u1/p1/9.mp4") == "u1:p1"
        assert prefilter_credential(f"http://{HOST}/live/u1/p1/9.ts") == "u1:p1"
        assert prefilter_credential(f"http://{HOST}/u2/p2/123.ts") == "u2:p2"
        assert prefilter_credential(f"http://{HOST}/u2/p2/123") == "u2:p2"
        assert (
            prefilter_credential(f"http://{HOST}/get.php?username=u3&password=p3")
            == "u3:p3"
        )

    def test_url_without_account_has_empty_credential(self):
        assert prefilter_credential(f"http://{HOST}/hls/canal/index.m3u8") == ""
        assert prefilter_credential(f"http://{HOST}/a.m3u8") == ""


class TestSample:
    def test_every_stratum_is_sampled_when_size_allows(self):
        entries = [
            _entry(source, _xtream(user, i))
            for source, user in (("a", "u1"), ("a", "u2"), ("b", "u3"), ("c", "u4"))
            for i in range(30)
        ]
        sample = prefilter_sample(entries, 4, "run-1:host")

        assert len(sample) == 4
        assert {(e.source, prefilter_credential(e.url)) for e in sample} == set(
            prefilter_strata(entries)
        )

    def test_same_seed_same_sample_and_different_seed_differs(self):
        entries = [_entry("a", _xtream("u1", i)) for i in range(200)]

        first = [e.url for e in prefilter_sample(entries, 10, "run-1:host")]
        again = [e.url for e in prefilter_sample(entries, 10, "run-1:host")]
        other = [e.url for e in prefilter_sample(entries, 10, "run-2:host")]

        assert first == again
        assert first != other
        # Não é mais o começo da playlist.
        assert first != [e.url for e in entries[:10]]

    def test_size_larger_than_host_returns_everything_once(self):
        entries = [_entry("a", _xtream("u1", i)) for i in range(3)]

        sample = prefilter_sample(entries, 10, "s")

        assert sorted(e.url for e in sample) == sorted(e.url for e in entries)
        assert prefilter_sample(entries, 0, "s") == []
        assert prefilter_sample([], 5, "s") == []


class TestVerdict:
    def test_cut_only_when_no_stratum_answers(self):
        dead = [(_entry("a", _xtream("u1", i)), False) for i in range(5)]

        verdict, cut = prefilter_verdict(
            dead, min_success_pct=2.0, stratum_min_sample=3
        )

        assert verdict == "cut"
        assert cut == {("a", "u1:senha-u1")}

    def test_dead_stratum_beside_live_one_is_cut_alone(self):
        rows = [(_entry("a", _xtream("u1", i)), False) for i in range(3)]
        rows += [(_entry("b", _xtream("u2", i)), True) for i in range(3)]

        verdict, cut = prefilter_verdict(
            rows, min_success_pct=2.0, stratum_min_sample=3
        )

        assert verdict == "partial"
        assert cut == {("a", "u1:senha-u1")}

    def test_thin_dead_stratum_is_not_cut(self):
        rows = [(_entry("a", _xtream("u1", 0)), False)]
        rows += [(_entry("b", _xtream("u2", i)), True) for i in range(3)]

        assert prefilter_verdict(rows, min_success_pct=2.0, stratum_min_sample=3) == (
            "keep",
            set(),
        )
        assert prefilter_verdict([], min_success_pct=2.0, stratum_min_sample=3) == (
            "keep",
            set(),
        )

    def test_zero_threshold_never_cuts(self):
        dead = [(_entry("a", _xtream("u1", i)), False) for i in range(5)]

        assert prefilter_verdict(dead, min_success_pct=0.0, stratum_min_sample=3) == (
            "keep",
            set(),
        )


def test_host_with_dead_first_source_keeps_the_live_ones(project_env):
    """Regressão: com ``host_entries[:6]`` a amostra só via a fonte morta."""
    current = project_env["current"]
    rows = [("morta", _xtream("u1", i)) for i in range(20)]
    rows += [("viva-1", _xtream("u2", i)) for i in range(10)]
    rows += [("viva-2", _xtream("u3", i)) for i in range(10)]
    _write_sources(current, rows)

    def validate(url, timeout, user_agent, *, auth=None, limiter=None, **_):
        if "/u1/" in urlparse(url).path:
            return False, "http=404"
        return True, "http=200"

    # 9 amostras em rodízio: 3 por estrato, o mínimo para cortar um estrato.
    report = _run(current, validate, sample=9)

    assert report["valid"] == 20
    assert report["host_prefilter_skipped"] == 20
    [host] = report["host_prefilter_hosts"]
    assert host["decision"] == "partial"
    assert host["strata"] == 3
    assert host["strata_sampled"] == 3
    assert host["strata_approved"] == 2
    assert host["strata_cut"] == 1
    # A credencial nunca vai para o relatório.
    assert "senha-" not in json.dumps(report["host_prefilter_hosts"])


def test_prefilter_uses_the_validation_timeout(project_env):
    current = project_env["current"]
    _write_sources(current, [("a", _xtream("u1", i)) for i in range(8)])
    timeouts: list[int] = []

    def validate(url, timeout, user_agent, *, auth=None, limiter=None, **_):
        timeouts.append(timeout)
        return True, "http=200"

    report = _run(current, validate, timeout=12)

    # A amostra (6 primeiras sondagens) usa o timeout da validação, não 5 s.
    assert timeouts[:6] == [12] * 6
    assert report["host_prefilter_hosts"][0]["probe_timeout"] == 12


def test_positive_prefilter_timeout_still_caps_the_sample(project_env):
    current = project_env["current"]
    _write_sources(current, [("a", _xtream("u1", i)) for i in range(8)])
    timeouts: list[int] = []

    def validate(url, timeout, user_agent, *, auth=None, limiter=None, **_):
        timeouts.append(timeout)
        return True, "http=200"

    with patch.object(iptv_pipeline, "DEFAULT_HOST_PREFILTER_TIMEOUT", 5):
        patches = _prefilter_patches()[:5] + _prefilter_patches()[6:]
        for item in patches:
            item.start()
        try:
            with patch.object(iptv_pipeline, "validate_stream", side_effect=validate):
                validate_playlist(
                    current / "normalized.m3u", timeout=12, workers=1, use_cache=False
                )
        finally:
            for item in reversed(patches):
                item.stop()

    # Amostra limitada a 5 s; a validação normal segue com 12 s.
    assert timeouts[:6] == [5] * 6
    assert 5 not in timeouts[6:]


def test_reliable_source_gets_a_rescue_sample_before_the_cut(project_env):
    current = project_env["current"]
    rows = [("confiavel", _xtream("u1", i)) for i in range(30)]
    _write_sources(current, rows)
    phase = {"rescue": False}

    def reliable(_min_uptime):
        phase["rescue"] = True
        return {"confiavel"}

    def validate(url, timeout, user_agent, *, auth=None, limiter=None, **_):
        return (True, "http=200") if phase["rescue"] else (False, "timeout")

    with patch.object(iptv_pipeline, "_prefilter_reliable_sources", reliable):
        report = _run(current, validate)

    [host] = report["host_prefilter_hosts"]
    assert host["decision"] == "keep"
    assert host["rescue_success"] == 6
    assert host["sample_size"] == 12
    assert report["host_prefilter_skipped"] == 0


def test_unreliable_source_is_cut_without_rescue(project_env):
    current = project_env["current"]
    _write_sources(current, [("ruim", _xtream("u1", i)) for i in range(30)])

    def validate(url, timeout, user_agent, *, auth=None, limiter=None, **_):
        return False, "timeout"

    with patch.object(iptv_pipeline, "_prefilter_reliable_sources", lambda _p: set()):
        report = _run(current, validate)

    [host] = report["host_prefilter_hosts"]
    assert host["decision"] == "cut"
    assert host["rescue_success"] == 0
    assert report["host_prefilter_skipped"] == 30
    assert report["not_tested"] == 30


def test_reliable_sources_come_from_source_reliability():
    history = [
        {"name": "boa", "uptime_pct": 80.0},
        {"name": "fraca", "uptime_pct": 50.0},
    ]
    with patch.object(iptv_pipeline, "source_reliability", return_value=history):
        assert iptv_pipeline._prefilter_reliable_sources(50.0) == {"boa"}


def test_reliable_sources_survive_a_broken_catalog():
    import sqlite3

    with patch.object(
        iptv_pipeline, "source_reliability", side_effect=sqlite3.OperationalError("x")
    ):
        assert iptv_pipeline._prefilter_reliable_sources(50.0) == set()
