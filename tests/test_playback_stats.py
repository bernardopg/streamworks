"""AUD-19: sucesso de reprodução relatado pelos clientes, somado por run."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import control_room_server as crs
import device_tokens
import playback_stats
import pytest
import run_funnel
from test_control_room_http_contracts import Store, request, server_for

LIVE_RUN = "c208589e-b445-4885-995e-887a35098608"
VOD_RUN = "58cfffd0-4670-4588-8e0e-f713d2b8e580"
DEFAULTS = {"live": LIVE_RUN, "vod": VOD_RUN}
NOW = datetime(2026, 12, 15, 21, 0, tzinfo=timezone.utc)


def event(index: int, **fields: object) -> dict[str, object]:
    base: dict[str, object] = {
        "id": f"evento-{index:04d}",
        "kind": "vod",
        "outcome": "started",
        "startup_ms": 1500,
        "client": "android",
    }
    base.update(fields)
    return base


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


# ------------------------------------------------------------ parse_event


def test_started_event_keeps_only_kind_outcome_time_and_client() -> None:
    parsed = playback_stats.parse_event(
        event(1, url="http://fonte/x.m3u8", title="Filme"), DEFAULTS
    )
    assert parsed == {
        "id": "evento-0001",
        "kind": "vod",
        "outcome": "started",
        "run_id": VOD_RUN,
        "client": "android",
        "startup_ms": 1500,
    }


def test_failed_event_carries_a_short_error_class() -> None:
    parsed = playback_stats.parse_event(
        event(2, outcome="failed", error="HTTP_403", kind="live"), DEFAULTS
    )
    assert parsed is not None
    assert parsed["error"] == "http_403"
    assert parsed["run_id"] == LIVE_RUN
    assert "startup_ms" not in parsed


@pytest.mark.parametrize(
    "raw",
    [
        "texto",
        event(3, kind="radio"),
        event(3, outcome="buffering"),
        event(3, id="curto"),
        event(3, id="com espaço no id"),
    ],
)
def test_malformed_events_are_refused(raw: object) -> None:
    assert playback_stats.parse_event(raw, DEFAULTS) is None


def test_event_without_any_run_is_refused() -> None:
    assert playback_stats.parse_event(event(4), {"live": "", "vod": ""}) is None


def test_client_run_wins_over_the_published_one() -> None:
    other = "0f94a572-4e5a-43e2-9fec-4781781c305d"
    parsed = playback_stats.parse_event(event(5, run_id=other), DEFAULTS)
    assert parsed is not None and parsed["run_id"] == other
    # Run malformado do cliente cai no publicado.
    parsed = playback_stats.parse_event(event(5, run_id="../x"), DEFAULTS)
    assert parsed is not None and parsed["run_id"] == VOD_RUN


@pytest.mark.parametrize("startup", [-1, "rápido", None, 600_001])
def test_broken_startup_time_is_dropped_but_the_start_counts(startup: object) -> None:
    parsed = playback_stats.parse_event(event(6, startup_ms=startup), DEFAULTS)
    assert parsed is not None and "startup_ms" not in parsed


def test_odd_labels_are_folded_into_fallbacks() -> None:
    parsed = playback_stats.parse_event(
        event(7, outcome="failed", error="<script>", client=""), DEFAULTS
    )
    assert parsed is not None
    assert parsed["error"] == "desconhecido" and parsed["client"] == "outro"


# ----------------------------------------------------------------- record


def test_record_sums_by_kind_and_run_and_ignores_repeats(tmp_path: Path) -> None:
    batch = [
        event(1, startup_ms=400),
        event(2, startup_ms=1800),
        event(3, outcome="failed", error="http_404", client="tv"),
        event(4, kind="live", startup_ms=900, client="hub"),
        {"id": "x"},
    ]
    counts = playback_stats.record(tmp_path, batch, DEFAULTS, now=NOW)
    assert counts == {"accepted": 4, "duplicates": 0, "rejected": 1}

    vod = read(playback_stats.stats_path(tmp_path, "vod", VOD_RUN))
    assert (vod["started"], vod["failed"]) == (2, 1)
    assert vod["errors"] == {"http_404": 1}
    assert vod["clients"] == {
        "android": {"started": 2, "failed": 0},
        "tv": {"started": 0, "failed": 1},
    }
    assert vod["startup_ms_buckets"] == {"500": 1, "2000": 1}
    assert vod["updated_at"] == "2026-12-15T21:00:00+00:00"
    live = read(playback_stats.stats_path(tmp_path, "live", LIVE_RUN))
    assert (live["started"], live["failed"]) == (1, 0)

    # O cliente reenvia o lote porque a resposta se perdeu: nada conta duas vezes.
    again = playback_stats.record(tmp_path, batch[:2], DEFAULTS, now=NOW)
    assert again == {"accepted": 0, "duplicates": 2, "rejected": 0}
    assert read(playback_stats.stats_path(tmp_path, "vod", VOD_RUN))["started"] == 2


def test_seen_ids_are_capped(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(playback_stats, "MAX_SEEN_IDS", 3)
    playback_stats.record(tmp_path, [event(i) for i in range(5)], DEFAULTS, now=NOW)
    stats = read(playback_stats.stats_path(tmp_path, "vod", VOD_RUN))
    assert stats["seen_ids"] == ["evento-0002", "evento-0003", "evento-0004"]
    assert stats["started"] == 5


def test_corrupted_or_old_schema_file_starts_over(tmp_path: Path) -> None:
    path = playback_stats.stats_path(tmp_path, "vod", VOD_RUN)
    path.parent.mkdir(parents=True)
    path.write_text("{quebrado", encoding="utf-8")
    playback_stats.record(tmp_path, [event(1)], DEFAULTS, now=NOW)
    assert read(path)["started"] == 1
    path.write_text(json.dumps({"schema": 99, "started": 50}), encoding="utf-8")
    playback_stats.record(tmp_path, [event(2)], DEFAULTS, now=NOW)
    assert read(path)["started"] == 1


def test_first_event_of_a_new_run_prunes_old_files(tmp_path: Path) -> None:
    folder = tmp_path / playback_stats.STATS_DIRNAME
    folder.mkdir()
    old = folder / "vod-0000aaaa-old.json"
    recent = folder / "live-0000bbbb-recent.json"
    for path in (old, recent):
        path.write_text("{}", encoding="utf-8")
    ancient = NOW.timestamp() - (playback_stats.RETENTION_DAYS + 1) * 86400
    os.utime(old, (ancient, ancient))
    os.utime(recent, (NOW.timestamp(), NOW.timestamp()))
    playback_stats.record(tmp_path, [event(1)], DEFAULTS, now=NOW)
    assert not old.exists() and recent.exists()


# ---------------------------------------------------------------- summary


def test_summary_gives_success_rate_and_startup_percentiles(tmp_path: Path) -> None:
    batch = [event(i, startup_ms=ms) for i, ms in enumerate((300, 700, 900, 2500))]
    batch.append(event(10, outcome="failed", error="timeout"))
    batch.append(event(11, outcome="failed", error="http_404"))
    batch.append(event(12, outcome="failed", error="timeout"))
    batch.append(event(13, startup_ms=45_000))
    playback_stats.record(tmp_path, batch, DEFAULTS, now=NOW)
    section = playback_stats.summary(
        read(playback_stats.stats_path(tmp_path, "vod", VOD_RUN))
    )
    assert section["tentativas"] == 8
    assert (section["iniciadas"], section["falhas"]) == (5, 3)
    assert section["taxa_sucesso"] == 0.625
    # Faixas: 500, 1000, 1000, 3000 e acima de 30 s; p50 cai na faixa de 1 s.
    assert section["abertura_p50_ms"] == 1000
    # O p90 cai na faixa sem teto: não há número honesto para dar.
    assert section["abertura_p90_ms"] is None
    assert list(section["falhas_por_motivo"].items()) == [
        ("timeout", 2),
        ("http_404", 1),
    ]


def test_summary_of_nothing_has_no_rate() -> None:
    section = playback_stats.summary({})
    assert section["tentativas"] == 0
    assert section["taxa_sucesso"] is None
    assert section["abertura_p50_ms"] is None


# ----------------------------------------------------------- funil do run


def write_funnel(path: Path, run_id: str, kind: str = "vod") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"run_id": run_id, "run_kind": kind}), encoding="utf-8")


def test_refresh_writes_the_playback_section_into_the_run_funnel(
    tmp_path: Path,
) -> None:
    funnel = tmp_path / "vod-reports" / "2026-12-13" / f"funnel-{VOD_RUN}.json"
    latest_vod = tmp_path / "run-state" / "latest-funnel-vod.json"
    latest_daily = tmp_path / "run-state" / "latest-funnel-daily.json"
    write_funnel(funnel, VOD_RUN)
    write_funnel(latest_vod, VOD_RUN)
    write_funnel(latest_daily, LIVE_RUN, "daily")
    playback_stats.record(
        tmp_path,
        [event(1), event(2, outcome="failed", error="decoder")],
        DEFAULTS,
        now=NOW,
    )

    assert playback_stats.refresh_funnels(tmp_path) == 2
    section = read(funnel)["playback"]["vod"]
    assert (section["tentativas"], section["taxa_sucesso"]) == (2, 0.5)
    assert read(latest_vod)["playback"]["vod"] == section
    # O funil de outro run não ganha nada.
    assert "playback" not in read(latest_daily)
    # Sem evento novo, nada é regravado.
    assert playback_stats.refresh_funnels(tmp_path) == 0


def test_refresh_skips_broken_files(tmp_path: Path) -> None:
    assert playback_stats.refresh_funnels(tmp_path) == 0
    folder = tmp_path / playback_stats.STATS_DIRNAME
    folder.mkdir()
    (folder / "ruim.json").write_text("{", encoding="utf-8")
    (folder / "lista.json").write_text("[]", encoding="utf-8")
    (folder / "sem-run.json").write_text(
        json.dumps({"kind": "vod", "run_id": "../x"}), encoding="utf-8"
    )
    funnel = tmp_path / "reports" / "2026-12-15" / f"funnel-{LIVE_RUN}.json"
    funnel.parent.mkdir(parents=True)
    funnel.write_text("{", encoding="utf-8")
    playback_stats.record(tmp_path, [event(1, kind="live")], DEFAULTS, now=NOW)
    assert playback_stats.refresh_funnels(tmp_path) == 0


def test_funnel_cli_refreshes_playback(tmp_path: Path, capsys) -> None:
    write_funnel(
        tmp_path / "reports" / "2026-12-15" / f"funnel-{LIVE_RUN}.json", LIVE_RUN
    )
    playback_stats.record(tmp_path, [event(1, kind="live")], DEFAULTS, now=NOW)
    code = run_funnel.main(["--refresh-playback", "--data-dir", str(tmp_path)])
    assert code == 0
    assert "funis atualizados: 1" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        run_funnel.main(["--data-dir", str(tmp_path)])


def test_new_funnel_already_carries_the_playback_of_its_run(
    tmp_path: Path, capsys
) -> None:
    report = tmp_path / "reports" / "2026-12-15" / f"run-{LIVE_RUN}.json"
    report.parent.mkdir(parents=True)
    report.write_text(
        json.dumps({"run_id": LIVE_RUN, "run_kind": "daily", "stages": {}}),
        encoding="utf-8",
    )
    playback_stats.record(tmp_path, [event(1, kind="live")], DEFAULTS, now=NOW)
    assert run_funnel.main([LIVE_RUN, "--data-dir", str(tmp_path), "--stdout"]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["playback"]["live"]["iniciadas"] == 1
    assert "vod" not in printed["playback"]


# ------------------------------------------------------------------- HTTP


class PublishedStore(Store):
    def published_run_id(self):
        return LIVE_RUN


def test_paired_device_reports_playback_with_the_default_token(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    _device, token = device_tokens.create(tmp_path, "tv")
    batch = {"events": [event(1, kind="live"), event(2, kind="live", outcome="failed")]}
    with server_for(PublishedStore()) as (port, _store):
        status, headers, data = request(
            port, "POST", "/api/playback-events", batch, bearer=token
        )
        assert status == 200
        assert json.loads(data) == {
            "ok": True,
            "accepted": 2,
            "duplicates": 0,
            "rejected": 0,
        }
        # O Hub, com o token de controle, também relata.
        status, _, data = request(
            port,
            "POST",
            "/api/playback-events",
            {"events": [event(3, run_id=VOD_RUN)]},
            token=True,
        )
        assert status == 200 and json.loads(data)["accepted"] == 1
        # Sem credencial, nada.
        assert request(port, "POST", "/api/playback-events", batch)[0] == 401
        assert (
            request(port, "POST", "/api/playback-events", batch, bearer="swd_x")[0]
            == 401
        )
    stats = read(playback_stats.stats_path(tmp_path, "live", LIVE_RUN))
    assert (stats["started"], stats["failed"]) == (1, 1)


def test_playback_endpoint_refuses_oversized_or_malformed_batches(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    with server_for(PublishedStore()) as (port, _store):
        too_big = b'{"events": [' + b" " * crs.PLAYBACK_EVENTS_MAX_BYTES + b"]}"
        status, _, _ = request(
            port, "POST", "/api/playback-events", raw=too_big, token=True
        )
        assert status == 413
        for body in (
            {"events": "não"},
            {},
            {"events": [event(i) for i in range(playback_stats.MAX_EVENTS + 1)]},
        ):
            status, _, _ = request(
                port, "POST", "/api/playback-events", body, token=True
            )
            assert status == 400
    assert not (tmp_path / playback_stats.STATS_DIRNAME).exists()


def test_gateway_lets_devices_post_playback_events_only() -> None:
    config = (crs.ROOT / "deploy/docker/Caddyfile").read_text(encoding="utf-8")
    start = config.index("@device_playback {")
    block = config[start : config.index("# Leituras do app", start)]
    assert "path /catalog/api/playback-events" in block
    assert "method POST" in block
    assert "max_size 64KB" in block
    for removed in ("-Cookie", "-X-IPTV-Control-Token", "-Origin"):
        assert f"header_up {removed}" in block


def test_start_without_a_usable_time_counts_but_has_no_bucket(tmp_path: Path) -> None:
    playback_stats.record(tmp_path, [event(1, startup_ms="?")], DEFAULTS, now=NOW)
    stats = read(playback_stats.stats_path(tmp_path, "vod", VOD_RUN))
    assert stats["started"] == 1 and stats["startup_ms_buckets"] == {}


def test_prune_survives_a_file_that_vanishes(tmp_path: Path, monkeypatch) -> None:
    folder = tmp_path / playback_stats.STATS_DIRNAME
    folder.mkdir()
    gone = folder / "vod-0000cccc-gone.json"
    gone.write_text("{}", encoding="utf-8")
    ancient = NOW.timestamp() - (playback_stats.RETENTION_DAYS + 1) * 86400
    os.utime(gone, (ancient, ancient))
    real_unlink = Path.unlink

    def racing_unlink(self: Path, missing_ok: bool = False) -> None:
        if self == gone:
            raise FileNotFoundError(self)
        real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", racing_unlink)
    counts = playback_stats.record(tmp_path, [event(1)], DEFAULTS, now=NOW)
    assert counts["accepted"] == 1


def test_section_ignores_a_file_of_another_run(tmp_path: Path) -> None:
    path = playback_stats.stats_path(tmp_path, "vod", VOD_RUN)
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps({"schema": playback_stats.SCHEMA, "run_id": LIVE_RUN, "started": 3}),
        encoding="utf-8",
    )
    assert playback_stats.section_for_run(tmp_path, VOD_RUN) is None


# ------------------------------------------------ títulos dos addons (AUD-32)

ADDON_RUN = "vod-run-aud32"


def _item(content_id: str, source: str | None = None, kind: str = "movie") -> dict:
    item = {"type": kind, "id": content_id}
    return item if source is None else {**item, "source": source}


def _states(path: str, payload: dict) -> list[str]:
    return sorted(playback_stats.addon_states(path, payload, "streamworks").values())


def test_a_row_says_where_each_title_plays() -> None:
    payload = {
        "items": [
            _item("tt0000001", "own"),
            _item("tt0000002", "none"),
            _item("tt0000003"),
            # Canal e item sem id não são título.
            _item("canal", kind="tv"),
            _item(""),
        ]
    }
    expected = ["casa", "nao_perguntado", "sem_fonte"]

    assert _states("/api/addons/catalog/a/movie/top", payload) == expected
    assert _states("/api/addons/search", {"rows": [payload, {}]}) == expected
    assert _states("/api/addons", {"ok": True}) == []


def test_only_a_playable_stream_counts_as_gained() -> None:
    path = "/api/addons/streams/movie/tt0000003"

    def states(*streams: dict, ok: bool = True) -> list[str]:
        return _states(path, {"ok": ok, "streams": list(streams)})

    addon = {"addon": "x", "playable": True}
    assert states(addon) == ["addon"]
    assert states(addon, {"addon": "streamworks", "playable": True}) == ["casa"]
    assert states({"addon": "x", "playable": False}) == ["sem_fonte"]
    assert states(addon, ok=False) == []
    assert _states("/api/addons/streams/tv/x", {"ok": True}) == []


def test_episodes_count_as_one_title() -> None:
    def key(content_id: str) -> set[str]:
        path = f"/api/addons/streams/series/{content_id}"
        return set(playback_stats.addon_states(path, {"ok": True}, "streamworks"))

    assert key("tt0000009%3A1%3A2") == key("tt0000009:2:1") == key("tt0000009")
    assert key("tmdb:603:1:2") == key("tmdb:603") != key("tmdb:604")


def test_a_title_only_moves_up_and_is_counted_once(tmp_path: Path) -> None:
    def record(states: dict[str, str]) -> int:
        return playback_stats.record_addon_titles(tmp_path, ADDON_RUN, states)

    assert record({"a": "nao_perguntado", "b": "sem_fonte", "c": "casa"}) == 3
    # A fileira aberta de novo não muda nada e não regrava o arquivo.
    assert record({"a": "nao_perguntado", "c": "sem_fonte"}) == 0
    assert record({"a": "addon"}) == 1
    assert record({}) == 0
    assert playback_stats.record_addon_titles(tmp_path, "", {"a": "casa"}) == 0

    section = playback_stats.sections_for_run(tmp_path, ADDON_RUN)["addons"]
    assert section.pop("atualizado_em")
    assert section == {
        "titulos_vistos": 3,
        "tocam_pela_casa": 1,
        "ganhos_via_addon": 1,
        "sem_fonte": 1,
        "nao_perguntados": 0,
    }


def test_the_title_count_has_a_ceiling(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(playback_stats, "MAX_ADDON_TITLES", 1)

    titles = {"a": "sem_fonte", "b": "casa"}
    assert playback_stats.record_addon_titles(tmp_path, ADDON_RUN, titles) == 1
    # No teto, o título já conhecido ainda pode subir.
    assert playback_stats.record_addon_titles(tmp_path, ADDON_RUN, {"a": "casa"}) == 1


def test_refresh_writes_the_addons_section_beside_playback(tmp_path: Path) -> None:
    folder = tmp_path / "vod-reports" / "2026-12-27"
    folder.mkdir(parents=True)
    funnel_path = folder / f"funnel-{ADDON_RUN}.json"
    funnel_path.write_text(
        json.dumps({"run_id": ADDON_RUN, "playback": {"vod": {"tentativas": 1}}}),
        encoding="utf-8",
    )
    playback_stats.record_addon_titles(tmp_path, ADDON_RUN, {"a": "addon"})

    assert playback_stats.refresh_funnels(tmp_path) == 1
    assert playback_stats.refresh_funnels(tmp_path) == 0

    funnel = json.loads(funnel_path.read_text(encoding="utf-8"))
    assert funnel["addons"]["ganhos_via_addon"] == 1
    assert funnel["playback"] == {"vod": {"tentativas": 1}}


# --------------------------------------------- sessões terminadas (PIPE-08)


def ended(index: int, **fields: object) -> dict[str, object]:
    base = event(
        index,
        outcome="ended",
        kind="live",
        watched_ms=3_000_000,
        stalled_ms=600_000,
        stalls=4,
        switches=1,
    )
    del base["startup_ms"]
    return {**base, **fields}


@pytest.mark.parametrize(
    "fields",
    [
        {"stalls": None},
        {"stalls": True},
        {"stalls": "4"},
        {"stalls": -1},
        {"stalled_ms": 1.5},
        {"watched_ms": 86_400_001},
    ],
)
def test_a_session_with_a_broken_number_is_refused(fields: dict) -> None:
    assert playback_stats.parse_event(ended(1, **fields), DEFAULTS) is None


def test_sessions_do_not_count_as_attempts(tmp_path: Path) -> None:
    events = [
        event(1, kind="live"),
        ended(2, url="http://fonte/x"),
        ended(3, client="hub", stalls=0, stalled_ms=0, switches=0),
        ended(3, client="hub"),
    ]
    counts = playback_stats.record(tmp_path, events, DEFAULTS, NOW)
    assert counts == {"accepted": 3, "duplicates": 1, "rejected": 0}

    raw = playback_stats.stats_path(tmp_path, "live", LIVE_RUN).read_text("utf-8")
    assert "http" not in raw
    section = playback_stats.summary(json.loads(raw))
    assert (section["tentativas"], section["taxa_sucesso"]) == (1, 1.0)
    # 4 travadas e 10 min parados em 1h50 com o canal aberto.
    assert section["sessoes"] == {
        "sessoes": 2,
        "horas_assistidas": 1.67,
        "travadas": 4,
        "travadas_por_hora": 2.18,
        "tempo_travado_pct": 9.09,
        "sessoes_sem_travada": 1,
        "trocas_de_fonte": 1,
        "sessoes_com_troca": 1,
    }
    assert section["por_cliente"]["android"]["started"] == 1
    assert section["por_cliente"]["hub"]["sessoes"]["travadas"] == 0


def test_a_session_without_screen_time_has_no_rate(tmp_path: Path) -> None:
    playback_stats.record(
        tmp_path, [ended(1, watched_ms=0, stalled_ms=0)], DEFAULTS, NOW
    )
    section = playback_stats.section_for_run(tmp_path, LIVE_RUN)
    assert section is not None
    assert section["live"]["sessoes"]["travadas_por_hora"] is None
    assert section["live"]["sessoes"]["tempo_travado_pct"] is None
    # Sem tentativa no run: a abertura foi relatada antes da troca do run.
    assert section["live"]["taxa_sucesso"] is None
