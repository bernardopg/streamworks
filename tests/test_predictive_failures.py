"""P4-FEAT-018: testes de predição determinística de streams propensos a quebrar."""

from __future__ import annotations

import json
from unittest.mock import patch

from conftest import make_m3u
import iptv_pipeline
import iptv_predictive
from iptv_pipeline import Entry, ValidationCache, build_stats, validate_playlist


def _entry(title: str, url: str, source: str = "src", tvg_id: str = "") -> Entry:
    return Entry(
        source=source,
        source_url=f"https://sources.example/{source}.m3u",
        source_group="test",
        source_notes="",
        url=url,
        title=title,
        attrs={"tvg-id": tvg_id} if tvg_id else {},
        extra=[],
        raw_extinf=f'#EXTINF:-1 tvg-id="{tvg_id}",{title}'
        if tvg_id
        else f"#EXTINF:-1,{title}",
    )


def _write_functional(project_env, day: str, *urls: str) -> None:
    out = project_env["archive"] / day
    out.mkdir(parents=True, exist_ok=True)
    lines = ["#EXTM3U"]
    for idx, url in enumerate(urls, 1):
        lines.extend([f"#EXTINF:-1,Canal {idx}", url])
    (out / "functional.m3u").write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_prediction_scores_high_risk_for_slow_sporadic_stream(project_env):
    stable = _entry("Canal Estável", "http://stable.example/a.m3u8", "good", "stable")
    risky = _entry("Canal Instável", "http://risky.example/a.m3u8", "bad", "risky")
    dead = _entry("Canal Morto", "http://dead.example/a.m3u8", "bad", "dead")
    _write_functional(project_env, "2026-05-27", stable.url)
    _write_functional(project_env, "2026-05-26", stable.url, risky.url)
    _write_functional(project_env, "2026-05-25", stable.url)

    report = iptv_predictive.build_prediction_report(
        today="2026-05-28",
        results=[(stable, True, "ok"), (risky, True, "ok"), (dead, False, "timeout")],
        latency_map={stable.url: 250.0, risky.url: 7500.0},
        archive_dir=project_env["archive"],
        history_days=3,
    )

    assert report["scored"] == 2
    assert report["history_days_used"] == 3
    assert report["risk_tiers"]["high"] == 1
    assert report["predictions"][0]["url"] == risky.url
    assert report["predictions"][0]["risk_tier"] == "high"
    assert (
        report["predictions"][0]["risk_score"] > report["predictions"][1]["risk_score"]
    )
    assert "low_historical_availability" in report["predictions"][0]["signals"]
    assert "high_latency" in report["predictions"][0]["signals"]


def test_write_at_risk_playlist_contains_only_threshold_matches(project_env):
    stable = _entry("Canal Estável", "http://stable.example/a.m3u8", "good", "stable")
    risky = _entry("Canal Instável", "http://risky.example/a.m3u8", "bad", "risky")
    report = {
        "predictions": [
            {"url": risky.url, "risk_score": 81.2, "risk_tier": "high"},
            {"url": stable.url, "risk_score": 22.0, "risk_tier": "low"},
        ]
    }

    out = iptv_predictive.write_at_risk_playlist(
        report=report,
        results=[(stable, True, "ok"), (risky, True, "ok")],
        output_path=project_env["current"] / "at_risk.m3u",
        min_risk=70.0,
    )

    content = out.read_text(encoding="utf-8")
    assert risky.raw_extinf in content
    assert risky.url in content
    assert stable.url not in content
    assert "#EXTGRP:Predicted risk high score=81.2" in content


def test_prediction_io_boundaries_and_malformed_rows(project_env, monkeypatch):
    assert (
        iptv_predictive._load_historical_urls(
            project_env["archive"], "data-inválida", 3
        )
        == []
    )
    assert iptv_predictive._latency_risk(None) == 50.0
    assert iptv_predictive._latency_risk(0) == 0.0
    assert iptv_predictive._latency_risk(99_000) == 100.0
    assert iptv_predictive._risk_tier(100) == "high"
    assert iptv_predictive._risk_tier(50) == "medium"
    assert iptv_predictive._risk_tier(0) == "low"
    assert "weak_host_reliability" in iptv_predictive._signals(
        availability=100, latency_ms=100, host_reliability=20, source_success=100
    )

    reports = project_env["reports"]
    monkeypatch.setattr(
        iptv_predictive,
        "_pipeline_globals",
        lambda: (reports, project_env["archive"]),
    )
    assert iptv_predictive.load_prediction_report("2026-05-28") == {}
    path = iptv_predictive.write_prediction_report({"scored": 1}, "2026-05-28")
    assert iptv_predictive.load_prediction_report("2026-05-28") == {"scored": 1}
    path.write_text("inválido", encoding="utf-8")
    assert iptv_predictive.load_prediction_report("2026-05-28") == {}

    entry = _entry("Sem EXTINF", "https://risk.example/live.m3u8")
    entry.raw_extinf = ""
    monkeypatch.setattr(
        iptv_pipeline,
        "render_extinf",
        lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("falha")),
    )
    out = iptv_predictive.write_at_risk_playlist(
        {
            "predictions": [
                None,
                {"url": entry.url, "risk_score": "inválido"},
                {"url": entry.url, "risk_score": 90, "risk_tier": "high"},
            ]
        },
        [(entry, True, "ok")],
        project_env["current"] / "risk-fallback.m3u",
        run_id="r1",
    )
    content = out.read_text(encoding="utf-8")
    assert "# RUN_ID: r1" in content
    assert "#EXTINF:-1,Sem EXTINF" in content

    missing = iptv_predictive.write_at_risk_playlist(
        {"predictions": [{"url": "https://absent.test/x", "risk_score": 99}]},
        [],
        project_env["current"] / "risk-missing.m3u",
    )
    assert "absent.test" not in missing.read_text(encoding="utf-8")


def test_prediction_history_ignores_unreadable_day(tmp_path, monkeypatch):
    day = tmp_path / "2026-05-27"
    day.mkdir()
    path = day / "functional.m3u"
    path.write_text("https://example.test/live\n", encoding="utf-8")
    original = type(path).read_text

    def read_text(self, *args, **kwargs):
        if self == path:
            raise OSError("negado")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(type(path), "read_text", read_text)
    assert iptv_predictive._load_historical_urls(tmp_path, "2026-05-28", 1) == []


def test_build_stats_includes_prediction_summary(project_env):
    today = iptv_pipeline.today_str()
    day = project_env["reports"] / today
    day.mkdir(parents=True)
    (day / "predictions.json").write_text(
        json.dumps(
            {
                "scored": 10,
                "risk_tiers": {"high": 2, "medium": 3, "low": 5},
                "at_risk": [{"url": "http://risky.example/a.m3u8"}],
            }
        ),
        encoding="utf-8",
    )

    stats = build_stats()

    assert stats["predictions"]["scored"] == 10
    assert stats["metrics"]["predicted_high_risk"] == 2
    assert stats["metrics"]["predicted_at_risk"] == 1


def test_validate_playlist_writes_prediction_report_playlist_and_validation_json(
    project_env, monkeypatch
):
    # Fixa "hoje" no pipeline: a predição de risco olha PREDICTION_HISTORY_DAYS
    # (30) dias para trás a partir de today_str() (relógio real do sistema).
    # Sem isso, as datas de arquivo abaixo (fixas em 2026-05-25/26/27) saem da
    # janela histórica assim que o relógio real passa de ~2026-06-24, fazendo
    # a predição nunca ver histórico (availability cai no default 50.0 para
    # todos) e o teste falhar de forma determinística e silenciosa meses
    # depois de escrito. Fixar today_str() torna o teste independente do
    # relógio da máquina que o executa (P0-DESKTOP-TEST-001).
    fixed_today = "2026-05-28"
    monkeypatch.setattr(iptv_pipeline, "today_str", lambda: fixed_today)

    current = project_env["current"]
    urls = [
        "http://stable.example/a.m3u8",
        "http://risky.example/a.m3u8",
        "http://dead.example/a.m3u8",
    ]
    (current / "normalized.m3u").write_text(
        make_m3u(
            ("stable", "Canal Estável", urls[0]),
            ("risky", "Canal Instável", urls[1]),
            ("dead", "Canal Morto", urls[2]),
        ),
        encoding="utf-8",
    )
    _write_functional(project_env, "2026-05-27", urls[0])
    _write_functional(project_env, "2026-05-26", urls[0], urls[1])
    _write_functional(project_env, "2026-05-25", urls[0])

    def fake_timed(url, timeout, user_agent, *, auth=None, limiter=None):
        if "dead" in url:
            return False, "timeout", 9000.0
        if "stable" in url:
            return True, "http=200", 250.0
        return True, "http=200", 7500.0

    cache = ValidationCache(path=project_env["cache"])
    with (
        patch.object(iptv_pipeline, "validate_stream_timed", side_effect=fake_timed),
        patch.object(iptv_pipeline, "ValidationCache", return_value=cache),
    ):
        report = validate_playlist(
            current / "normalized.m3u", timeout=5, workers=2, use_cache=True
        )

    today = fixed_today
    validation_path = project_env["reports"] / today / "validation.json"
    predictions_path = project_env["reports"] / today / "predictions.json"
    at_risk_playlist = current / "at_risk.m3u"
    validation_json = json.loads(validation_path.read_text(encoding="utf-8"))
    predictions_json = json.loads(predictions_path.read_text(encoding="utf-8"))

    assert report["predictions"]["risk_tiers"]["high"] == 1
    assert report["at_risk_playlist"] == str(at_risk_playlist)
    assert validation_json["predictions"]["risk_tiers"]["high"] == 1
    assert validation_json["at_risk_playlist"] == str(at_risk_playlist)
    assert predictions_json["at_risk"][0]["url"] == urls[1]
    assert at_risk_playlist.exists()
    playlist_content = at_risk_playlist.read_text(encoding="utf-8")
    assert urls[1] in playlist_content
    assert urls[0] not in playlist_content
