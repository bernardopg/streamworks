"""Roteamento da CLI consolidada para os estágios públicos do pipeline."""

from __future__ import annotations

import argparse
import contextlib
import json
from pathlib import Path

import iptv_pipeline


def test_parser_routes_simple_commands(monkeypatch, tmp_path: Path) -> None:
    parser = iptv_pipeline.build_parser()
    calls = []

    def invoke(argv, target):
        calls.clear()

        def fake(*args, **kwargs):
            calls.append((args, kwargs))
            return {"target": target}

        monkeypatch.setattr(iptv_pipeline, target, fake)
        args = parser.parse_args(argv)
        assert args.func(args) == {"target": target}
        assert calls
        return calls[0]

    assert invoke(["discover-fast", "--limit", "2"], "fetch_fast_pluto") == (
        (),
        {"limit": 2},
    )
    assert invoke(
        [
            "fetch",
            "--timeout",
            "3",
            "--workers",
            "4",
            "--progress-every",
            "5",
            "--limit",
            "6",
        ],
        "fetch_sources",
    )[0] == (3, 4, 5, 6)
    assert invoke(["merge"], "merge_playlists")[0] == ()
    assert invoke(["merge", "--input-dir", str(tmp_path)], "merge_playlists")[0] == (
        tmp_path,
    )
    assert invoke(["normalize"], "normalize_playlist")[0] == ()
    input_file = tmp_path / "input.m3u"
    assert invoke(["normalize", "--input", str(input_file)], "normalize_playlist")[
        0
    ] == (input_file,)
    assert invoke(["stats"], "build_stats")[0] == ()
    assert invoke(["catalog-stats"], "catalog_stats")[0] == ()
    assert invoke(["catalog-verify"], "catalog_verify")[0] == ()
    assert invoke(["catalog-compact"], "catalog_compact")[1] == {"dry_run": True}
    assert invoke(["catalog-compact", "--apply"], "catalog_compact")[1] == {
        "dry_run": False
    }
    assert invoke(["runs", "--limit", "3"], "runs_list")[0] == (3,)
    assert invoke(
        ["catalog-cutover-status", "--required-runs", "2"], "catalog_cutover_status"
    )[0] == (2,)
    for command, target in (
        ("catalog-export", "catalog_export_candidate"),
        ("catalog-backfill-structure", "catalog_backfill_structure"),
        ("catalog-backfill-legacy-structure", "catalog_backfill_legacy_structure"),
        ("catalog-compare", "catalog_compare_candidate"),
    ):
        assert invoke([command, "--run-id", "r1"], target)[0] == ("r1",)
    assert invoke(
        ["catalog-promote", "--run-id", "r1", "--required-runs", "2"],
        "catalog_promote",
    ) == (("r1",), {"required_runs": 2})
    assert invoke(
        ["catalog-activate", "--run-id", "r1", "--required-runs", "3"],
        "catalog_activate",
    ) == (("r1",), {"required_runs": 3})
    assert invoke(["catalog-active-status"], "catalog_active_status")[0] == ()
    assert invoke(["catalog-rollback"], "catalog_rollback")[0] == ()
    assert invoke(
        ["catalog-advance", "--run-id", "r1", "--required-runs", "4"],
        "catalog_cutover_advance",
    ) == (("r1",), {"required_runs": 4})
    assert invoke(
        ["epgs", "--timeout", "3", "--workers", "2", "--max-bytes", "65536"],
        "validate_epg_sources",
    )[1] == {"timeout": 3, "workers": 2, "max_bytes": 65536}
    assert invoke(["logos"], "scan_logos")[0] == (None,)
    assert invoke(["logos", "--input", str(input_file)], "scan_logos")[0] == (
        input_file,
    )
    assert invoke(
        ["compare", "--date-a", "2026-01-01", "--date-b", "2026-01-02"],
        "compare_validations",
    )[0] == ("2026-01-01", "2026-01-02")
    assert invoke(["profiles"], "build_profiles")[0] == ()
    assert invoke(["archive"], "archive_outputs")[0] == ()
    assert invoke(["search", "--query", "cnn", "--limit", "7"], "search_entries")[
        0
    ] == (
        "cnn",
        None,
        7,
    )
    assert invoke(["parse", "--input", str(input_file)], "parse_cli_playlist")[0] == (
        input_file,
    )


def test_parser_validate_presets_proxy_and_cache(monkeypatch, tmp_path: Path) -> None:
    parser = iptv_pipeline.build_parser()
    calls = []
    messages = []
    monkeypatch.setattr(
        iptv_pipeline,
        "validate_playlist",
        lambda *args, **kwargs: calls.append((args, kwargs)) or {"ok": True},
    )
    monkeypatch.setattr(
        iptv_pipeline, "feedback", lambda message, **_k: messages.append(message)
    )
    monkeypatch.setattr(iptv_pipeline, "is_socks_proxy_configured", lambda: True)
    input_file = tmp_path / "input.m3u"
    args = parser.parse_args(
        [
            "validate",
            "--input",
            str(input_file),
            "--preset",
            "fast",
            "--limit",
            "9",
            "--progress-every",
            "2",
            "--no-cache",
        ]
    )
    assert args.func(args) == {"ok": True}
    preset = iptv_pipeline.VALIDATION_PRESETS["fast"]
    assert calls[0] == (
        (input_file, preset["timeout"], preset["workers"], 9, 2),
        {"use_cache": False},
    )
    assert any("preset=fast" in message for message in messages)
    assert any("proxy SOCKS/Tor ativo" in message for message in messages)

    # Sem preset e sem proxy: os valores da linha de comando seguem intactos e
    # nenhum aviso de preset ou de Tor é emitido.
    calls.clear()
    messages.clear()
    monkeypatch.setattr(iptv_pipeline, "is_socks_proxy_configured", lambda: False)
    args = parser.parse_args(["validate", "--workers", "3", "--timeout", "4"])
    args.func(args)
    assert calls[0][0][1:3] == (4, 3)
    assert calls[0][1] == {"use_cache": True}
    assert messages == []


def test_parser_discover_profile_daily_and_dashboard(
    monkeypatch, tmp_path: Path
) -> None:
    parser = iptv_pipeline.build_parser()
    monkeypatch.setattr(
        iptv_pipeline,
        "discover_sources",
        lambda links, workers: {"args": [links, workers]},
    )
    profile = tmp_path / "discover.prof"
    args = parser.parse_args(
        ["discover", "--max-links", "8", "--workers", "2", "--profile", str(profile)]
    )
    assert args.func(args) == {"args": [8, 2]}
    assert profile.exists()
    args = parser.parse_args(["discover", "--max-links", "5", "--workers", "1"])
    assert args.func(args) == {"args": [5, 1]}

    monkeypatch.setattr(
        iptv_pipeline,
        "daily_refresh",
        lambda **kwargs: {"daily": kwargs},
    )
    monkeypatch.setattr(iptv_pipeline, "daily_cli_summary", lambda report: report)
    args = parser.parse_args(["daily", "--preset", "moderate", "--no-discover"])
    assert args.func(args) == {
        "daily": {"validation_preset": "moderate", "include_discovery": False}
    }

    monkeypatch.setattr(iptv_pipeline, "build_stats", lambda: {"stats": True})
    monkeypatch.setattr(
        iptv_pipeline, "render_dashboard", lambda stats: ("dashboard", stats)
    )
    args = parser.parse_args(["dashboard"])
    assert args.func(args) == ("dashboard", {"stats": True})


def test_main_serializes_path_dict_list_and_none(
    monkeypatch, tmp_path: Path, capsys
) -> None:
    class Parser:
        def __init__(self, result):
            self.result = result

        def parse_args(self):
            return argparse.Namespace(func=lambda _args: self.result)

    @contextlib.contextmanager
    def run_context():
        yield object()

    monkeypatch.setattr(iptv_pipeline, "pipeline_run", run_context)
    for result, expected in (
        (tmp_path / "out", str(tmp_path / "out")),
        ({"ok": True}, json.dumps({"ok": True}, ensure_ascii=False, indent=2)),
        ([{"id": 1}], json.dumps([{"id": 1}], ensure_ascii=False, indent=2)),
        (None, ""),
    ):
        monkeypatch.setattr(
            iptv_pipeline, "build_parser", lambda result=result: Parser(result)
        )
        assert iptv_pipeline.main() == 0
        assert capsys.readouterr().out.strip() == expected


def test_operational_commands_are_reachable_from_the_shipped_entrypoint() -> None:
    """O entrypoint `streamworks` usa o parser de iptv_ops, não o do pipeline.

    Um comando registrado só em `iptv_pipeline.build_parser` existe nos testes
    e não existe no droplet. Este contrato prende os comandos que o cron chama.
    """
    import iptv_ops

    parser = iptv_ops.build_parser()
    choices = set()
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            choices |= set(action.choices)

    for command in (
        "catalog-prune",
        "catalog-compact",
        "hosts-block",
        "quarantine-check",
        "snapshots-prune",
        "compress-old",
        "epgs",
    ):
        assert command in choices, f"{command} não chega ao entrypoint"


def test_parser_routes_vod_only_normalize(monkeypatch):
    calls: list[tuple[tuple, dict]] = []
    monkeypatch.setattr(
        iptv_pipeline, "normalize_playlist", lambda *a, **k: calls.append((a, k)) or {}
    )
    args = iptv_pipeline.build_parser().parse_args(["normalize", "--vod-only"])
    args.func(args)
    assert calls == [((), {"scope": "vod"})]
