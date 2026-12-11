"""AUD-23: todo bloqueio tem prazo e motivo, e o custo dele é medido.

Bloqueios manuais (serviços inteiros) ficavam para sempre, e o normalize só
contava o total descartado: 39.973 URLs no daily ``48dc5477`` sem saber de
quais hosts nem quantos canais. Hosts e URLs sintéticos.
"""

from __future__ import annotations

import json
from unittest.mock import patch

import iptv_ops
import iptv_pipeline as pipeline

BLOCKLIST = """# cabeçalho
manual.exemplo.test            # 300 streams, 0 ok em 3 runs
sem-motivo.exemplo.test
auto.exemplo.test  # auto: colapso 10->0 (2026-12-01 expira 2026-12-15; escopo canais)
"""


def _blocklist(project_env, text: str = BLOCKLIST):
    path = project_env["config"] / "blocked_hosts.txt"
    path.write_text(text, encoding="utf-8")
    return path


def test_stamp_gives_ttl_and_reason_to_manual_blocks(project_env) -> None:
    path = _blocklist(project_env)

    dry = pipeline.stamp_blocked_hosts_ttl(30, today="2026-12-11")

    assert [row["host"] for row in dry] == [
        "manual.exemplo.test",
        "sem-motivo.exemplo.test",
    ]
    assert dry[1]["reason"] == "manual sem motivo registrado"
    assert path.read_text(encoding="utf-8") == BLOCKLIST

    pipeline.stamp_blocked_hosts_ttl(30, apply=True, today="2026-12-11")

    text = path.read_text(encoding="utf-8")
    assert (
        "manual.exemplo.test  # manual: 300 streams, 0 ok em 3 runs (expira 2027-01-10)"
        in text
    )
    assert (
        "sem-motivo.exemplo.test  # manual: manual sem motivo registrado (expira 2027-01-10)"
        in text
    )
    # O auto-bloqueio já tinha prazo e fica como estava.
    assert "expira 2026-12-15; escopo canais" in text
    assert text.startswith("# cabeçalho\n")
    assert pipeline.stamp_blocked_hosts_ttl(30, apply=True) == []


def test_stamp_without_file_or_days_does_nothing(project_env) -> None:
    assert pipeline.stamp_blocked_hosts_ttl(30) == []
    _blocklist(project_env)
    assert pipeline.stamp_blocked_hosts_ttl(0, apply=True) == []


def test_expired_manual_block_stops_filtering(project_env) -> None:
    _blocklist(project_env, "manual.exemplo.test  # Plex inteiro\n")
    pipeline.stamp_blocked_hosts_ttl(1, apply=True, today="2026-01-01")
    pipeline.CURRENT_DIR.mkdir(parents=True, exist_ok=True)
    (pipeline.CURRENT_DIR / "master.m3u").write_text(
        "#EXTM3U\n#EXTINF:-1,Canal\nhttps://manual.exemplo.test/a.m3u8\n",
        encoding="utf-8",
    )

    report = pipeline.normalize_playlist(scope="linear")

    # O prazo (2026-01-02) passou: o host volta ao teste.
    assert report["dropped_blocked_host"] == 0
    assert report["entries_out"] == 1
    assert "manual.exemplo.test" not in pipeline.load_blocked_hosts()


def test_normalize_reports_drops_per_host_and_channel(project_env) -> None:
    _blocklist(project_env, "bloqueado.exemplo.test\noutro.exemplo.test\n")
    pipeline.CURRENT_DIR.mkdir(parents=True, exist_ok=True)
    (pipeline.CURRENT_DIR / "master.m3u").write_text(
        "#EXTM3U\n"
        "#EXTINF:-1,Canal A\nhttps://bloqueado.exemplo.test/1.m3u8\n"
        "#EXTINF:-1,Canal A\nhttps://cdn.bloqueado.exemplo.test/2.m3u8\n"
        "#EXTINF:-1,Canal B\nhttps://bloqueado.exemplo.test/3.m3u8\n"
        "#EXTINF:-1,Canal C\nhttps://outro.exemplo.test/1.m3u8\n"
        "#EXTINF:-1,Livre\nhttps://livre.exemplo.test/1.m3u8\n",
        encoding="utf-8",
    )

    report = pipeline.normalize_playlist(scope="linear")

    assert report["dropped_blocked_host"] == 4
    assert report["dropped_blocked_hosts_total"] == 3
    assert report["dropped_blocked_by_host"][0] == {
        "host": "bloqueado.exemplo.test",
        "urls": 2,
        "canais": 2,
    }


def test_canary_samples_each_blocked_host(project_env) -> None:
    _blocklist(project_env, "voltou.exemplo.test\nmorto.exemplo.test\n")
    merged = project_env["data"] / "merged" / "2026-12-11"
    merged.mkdir(parents=True)
    lines = ["#EXTM3U"]
    for host in ("voltou.exemplo.test", "morto.exemplo.test", "livre.exemplo.test"):
        for i in range(8):
            lines += [
                f'#EXTINF:-1 iptv-source="f{i % 2}",Canal {i}',
                f"https://{host}/c{i}.m3u8",
            ]
    (merged / "master.m3u").write_text("\n".join(lines) + "\n", encoding="utf-8")
    probed: list[str] = []

    def probe(url, timeout, user_agent, **_kwargs):
        probed.append(url)
        return ("voltou" in url, "http=200" if "voltou" in url else "timeout")

    with patch.object(pipeline, "validate_stream", side_effect=probe):
        report = pipeline.blocked_host_canary(sample=3, timeout=5, workers=2)

    assert report["hosts_seen"] == 2
    assert report["probed"] == 6
    assert report["unblock_candidates"] == ["voltou.exemplo.test"]
    assert report["hosts"]["morto.exemplo.test"] == {
        "entries": 8,
        "sample": 3,
        "ok": 0,
    }
    assert not any("livre" in url for url in probed)
    saved = pipeline.REPORTS_DIR / pipeline.today_str() / "blocked-canary.json"
    assert json.loads(saved.read_text(encoding="utf-8"))["merged"] == "2026-12-11"


def test_canary_without_merge_or_blocklist_is_empty(project_env) -> None:
    report = pipeline.blocked_host_canary()

    assert report["hosts_seen"] == 0
    assert report["probed"] == 0
    assert report["merged"] is None


def test_ops_subcommands_are_wired(project_env) -> None:
    _blocklist(project_env)
    parser = iptv_ops.build_parser()

    args = parser.parse_args(["hosts-block-ttl", "--days", "10"])
    result = args.func(args)
    assert result["mode"] == "dry-run"
    assert len(result["hosts"]) == 2

    args = parser.parse_args(["hosts-block-canary", "--sample", "2"])
    with patch.object(iptv_ops, "blocked_host_canary", return_value={"ok": 1}) as fn:
        assert args.func(args) == {"ok": 1}
    fn.assert_called_once_with(sample=2, timeout=12, workers=8)
