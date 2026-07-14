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
