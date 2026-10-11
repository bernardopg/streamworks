"""Validação ativa e sanitizada de todas as fontes XMLTV/EPG."""

from __future__ import annotations

import gzip
import json

import iptv_pipeline as pipeline


def test_validate_epg_sources_checks_plain_gzip_and_invalid(project_env, monkeypatch):
    (project_env["config"] / "epgs.txt").write_text(
        "plain|https://epg.example/plain.xml|epg|Plain\n"
        "gzip|https://epg.example/guide.xml.gz|epg|Gzip\n"
        "broken|https://epg.example/not-xml|epg|Broken\n",
        encoding="utf-8",
    )

    def download(url, target, **_kwargs):
        if url.endswith("plain.xml"):
            payload = b'<?xml version="1.0"?><tv><channel id="one"/></tv>'
        elif url.endswith(".gz"):
            payload = gzip.compress(b'<tv><channel id="two"/></tv>')
        else:
            payload = b"<html>not an XMLTV guide</html>"
        target.write_bytes(payload)
        return True, "ok", len(payload)

    monkeypatch.setattr(pipeline, "download_file", download)

    report = pipeline.validate_epg_sources(timeout=2, workers=2, max_bytes=4096)

    assert report["status"] == "completed"
    assert report["total"] == report["tested"] == 3
    assert report["valid"] == 2
    assert report["invalid"] == 1
    assert [row["name"] for row in report["results"]] == [
        "broken",
        "gzip",
        "plain",
    ]
    assert {row["name"] for row in report["results"] if row["compressed"]} == {"gzip"}
    serialized = json.dumps(report)
    assert "https://" not in serialized
    saved = json.loads(
        (project_env["reports"] / pipeline.today_str() / "epg_report.json").read_text(
            encoding="utf-8"
        )
    )
    assert saved["valid"] == 2


def test_validate_epg_sources_reports_download_failure_without_leaking_url(
    project_env, monkeypatch
):
    (project_env["config"] / "epgs.txt").write_text(
        "private|https://user:secret@epg.example/guide.xml?token=secret|epg|Private\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        pipeline,
        "download_file",
        lambda *_args, **_kwargs: (False, "secret URL failed", 0),
    )

    report = pipeline.validate_epg_sources(timeout=1, workers=1)

    assert report["valid"] == 0
    assert report["invalid"] == 1
    assert report["results"] == [
        {
            "name": "private",
            "status": "invalid",
            "detail": "download_failed",
            "bytes": 0,
            "compressed": False,
        }
    ]
    assert "secret" not in json.dumps(report)


def test_daily_epg_validation_backs_off_repeated_failures(project_env, monkeypatch):
    (project_env["config"] / "epgs.txt").write_text(
        "down|https://epg.example/down.xml|epg|Down\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("STREAMWORKS_RUN_KIND", "daily")
    monkeypatch.setattr(pipeline, "DEFAULT_EPG_BACKOFF_FAILURES", 2)
    calls = 0

    def fail_download(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        return False, "offline", 0

    monkeypatch.setattr(pipeline, "download_file", fail_download)

    first = pipeline.validate_epg_sources(timeout=1, workers=1)
    second = pipeline.validate_epg_sources(timeout=1, workers=1)
    third = pipeline.validate_epg_sources(timeout=1, workers=1)

    assert first["invalid"] == 1
    assert second["invalid"] == 1
    assert third["tested"] == 0
    assert third["backoff"] == 1
    assert third["results"][0]["status"] == "backoff"
    assert calls == 2
    state = json.loads(
        (project_env["data"] / "epg-validation-backoff.json").read_text(
            encoding="utf-8"
        )
    )
    assert len(state["sources"]) == 1
    assert "https://" not in json.dumps(state)
