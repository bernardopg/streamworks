"""P1-TEST-003: Testes de integração merge → normalize → validate."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from conftest import make_m3u
import iptv_pipeline
from iptv_pipeline import merge_playlists, normalize_playlist, validate_playlist

# ─────────────────────────────── helpers ─────────────────────────────────────


def _raw_source(raw_dir: Path, name: str, entries: list[tuple[str, str, str]]) -> Path:
    src_dir = raw_dir / name
    src_dir.mkdir(parents=True, exist_ok=True)
    path = src_dir / f"{name}.m3u"
    path.write_text(make_m3u(*entries), encoding="utf-8")
    return path


def _ok_validate(url, timeout, user_agent, *, auth=None, limiter=None):
    return True, "http=200"


def _fail_validate(url, timeout, user_agent, *, auth=None, limiter=None):
    return False, "http=404"


# ──────────────────────────────── merge_playlists ────────────────────────────


class TestMergePlaylists:
    def test_single_source(self, project_env):
        raw = project_env["raw"] / iptv_pipeline.today_str()
        _raw_source(raw, "src1", [("id1", "Canal 1", "http://a.example.com/1.m3u8")])

        report = merge_playlists(raw)

        assert report["entries"] == 1
        assert report["files"] == 1
        master = project_env["current"] / "master.m3u"
        assert master.exists()
        assert "http://a.example.com/1.m3u8" in master.read_text(encoding="utf-8")

    def test_multiple_sources(self, project_env):
        raw = project_env["raw"] / iptv_pipeline.today_str()
        _raw_source(raw, "src1", [("id1", "Canal 1", "http://a.example.com/1.m3u8")])
        _raw_source(
            raw,
            "src2",
            [
                ("id2", "Canal 2", "http://b.example.com/2.m3u8"),
                ("id3", "Canal 3", "http://b.example.com/3.m3u8"),
            ],
        )

        report = merge_playlists(raw)

        assert report["files"] == 2
        assert report["entries"] == 3

    def test_deduplication(self, project_env):
        raw = project_env["raw"] / iptv_pipeline.today_str()
        url = "http://dup.example.com/stream.m3u8"
        _raw_source(raw, "src1", [("id1", "Canal A", url)])
        _raw_source(raw, "src2", [("id1", "Canal A Copy", url)])  # mesma URL

        report = merge_playlists(raw)

        assert report["entries"] == 1, "URL duplicada deve ser removida"

    def test_empty_raw_dir(self, project_env):
        raw = project_env["raw"] / iptv_pipeline.today_str()
        raw.mkdir(parents=True, exist_ok=True)

        report = merge_playlists(raw)

        assert report["files"] == 0
        assert report["entries"] == 0

    def test_master_m3u_written_to_current(self, project_env):
        raw = project_env["raw"] / iptv_pipeline.today_str()
        _raw_source(raw, "src1", [("id1", "Canal 1", "http://a.example.com/1.m3u8")])

        merge_playlists(raw)

        master = project_env["current"] / "master.m3u"
        assert master.exists()
        assert master.stat().st_size > 0

    def test_merge_report_json_written(self, project_env):
        raw = project_env["raw"] / iptv_pipeline.today_str()
        _raw_source(raw, "src1", [("id1", "Canal 1", "http://a.example.com/1.m3u8")])

        report = merge_playlists(raw)

        import json

        today = iptv_pipeline.today_str()
        path = project_env["reports"] / today / "merge.json"
        assert path.exists()
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["entries"] == report["entries"]

    def test_source_stats_in_report(self, project_env):
        raw = project_env["raw"] / iptv_pipeline.today_str()
        _raw_source(raw, "src1", [("id1", "Canal 1", "http://a.example.com/1.m3u8")])
        _raw_source(raw, "src2", [("id2", "Canal 2", "http://b.example.com/2.m3u8")])

        report = merge_playlists(raw)

        assert len(report["source_files"]) == 2
        assert all("file" in f and "kept" in f for f in report["source_files"])

    def test_source_kept_counts_track_replaced_candidates(self, project_env):
        raw = project_env["raw"] / iptv_pipeline.today_str()
        duplicate = "http://dup.example.com/live.m3u8"
        _raw_source(
            raw,
            "src1",
            [
                ("id1", "Canal A", duplicate),
                ("id2", "Canal B", "http://one.example.com/live.m3u8"),
            ],
        )
        _raw_source(
            raw,
            "src2",
            [
                ("id1", "Canal A copy", duplicate),
                ("id3", "Canal C", "http://two.example.com/live.m3u8"),
            ],
        )

        report = merge_playlists(raw)
        kept = {
            Path(str(row["file"])).parent.name: row["kept"]
            for row in report["source_files"]
        }

        assert report["entries"] == 3
        assert kept == {"src1": 2, "src2": 1}
        assert sum(kept.values()) == report["entries"]

    def test_nonexistent_raw_dir_returns_empty(self, project_env):
        raw = project_env["raw"] / "2000-01-01"  # não existe

        report = merge_playlists(raw)

        assert report["files"] == 0
        assert report["entries"] == 0


# ──────────────────────────────── normalize_playlist ─────────────────────────


class TestNormalizePlaylist:
    def _make_master(self, current: Path, entries):
        path = current / "master.m3u"
        path.write_text(make_m3u(*entries), encoding="utf-8")
        return path

    def test_basic_normalization(self, project_env):
        current = project_env["current"]
        self._make_master(
            current, [("id1", "Canal 1", "http://ok.legit-host.net/1.m3u8")]
        )

        report = normalize_playlist(current / "master.m3u")

        assert report["entries_out"] == 1
        assert report["dropped"] == 0

    def test_block_patterns_applied(self, project_env):
        current = project_env["current"]
        # BLOCK_PATTERNS inclui "example.com" e "placeholder"
        self._make_master(
            current,
            [
                ("id1", "Ok Channel", "http://ok.real-stream.net/live.m3u8"),
                (
                    "id2",
                    "Bad",
                    "http://ok.example.com/token=***",
                ),  # token=*** bloqueado
                (
                    "id3",
                    "Bad2",
                    "http://placeholder.example.com/stream.m3u8",
                ),  # placeholder
            ],
        )

        report = normalize_playlist(current / "master.m3u")

        assert report["dropped"] >= 1
        normalized = project_env["current"] / "normalized.m3u"
        content = normalized.read_text(encoding="utf-8")
        assert "http://ok.real-stream.net/live.m3u8" in content

    def test_dedup_same_url(self, project_env):
        current = project_env["current"]
        url = "http://unique.example.net/stream.m3u8"
        self._make_master(
            current,
            [
                ("id1", "Canal A", url),
                ("id2", "Canal A Dup", url),
            ],
        )

        report = normalize_playlist(current / "master.m3u")

        assert report["entries_out"] == 1
        assert report["dropped"] == 1

    def test_normalized_m3u_written(self, project_env):
        current = project_env["current"]
        self._make_master(current, [("id1", "Canal", "http://ok.net/s.m3u8")])

        normalize_playlist(current / "master.m3u")

        normalized = current / "normalized.m3u"
        assert normalized.exists()
        assert "http://ok.net/s.m3u8" in normalized.read_text(encoding="utf-8")

    def test_custom_filter_applied(self, project_env):
        current = project_env["current"]
        config = project_env["config"]
        (config / "filters.txt").write_text("blocked-host\n", encoding="utf-8")
        self._make_master(
            current,
            [
                ("id1", "Good", "http://good.net/s.m3u8"),
                ("id2", "Bad", "http://blocked-host.net/s.m3u8"),
            ],
        )

        report = normalize_playlist(current / "master.m3u")

        assert report["entries_out"] == 1
        assert report["dropped"] == 1

    def test_normalize_report_json_written(self, project_env):
        import json

        current = project_env["current"]
        self._make_master(current, [("id1", "Canal", "http://ok.net/s.m3u8")])

        report = normalize_playlist(current / "master.m3u")

        today = iptv_pipeline.today_str()
        path = project_env["reports"] / today / "normalize.json"
        assert path.exists()
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["entries_in"] == report["entries_in"]
        assert data["entries_out"] == report["entries_out"]

    def test_missing_master_raises(self, project_env):
        current = project_env["current"]
        with pytest.raises(FileNotFoundError):
            normalize_playlist(current / "nonexistent.m3u")

    def test_output_sorted(self, project_env):
        current = project_env["current"]
        # Entradas fora de ordem; normalize deve ordenar por (group, source, title)
        self._make_master(
            current,
            [
                ("id3", "Zebra", "http://z.net/z.m3u8"),
                ("id1", "Alpha", "http://a.net/a.m3u8"),
                ("id2", "Mango", "http://m.net/m.m3u8"),
            ],
        )

        normalize_playlist(current / "master.m3u")

        entries = iptv_pipeline.parse_playlist_file(current / "normalized.m3u")
        titles = [e.title.split(" •")[0].strip() for e in entries]
        assert titles == sorted(titles, key=str.lower)


# ──────────────────── pipeline completo merge → normalize → validate ──────────


class TestFullPipeline:
    def test_merge_normalize_validate_chain(self, project_env):
        """Fluxo completo: raw files → master → normalized → functional."""
        raw = project_env["raw"] / iptv_pipeline.today_str()
        _raw_source(
            raw,
            "src1",
            [
                ("id1", "Canal A", "http://good.net/a.m3u8"),
                ("id2", "Canal B", "http://good.net/b.m3u8"),
                ("id3", "Canal Dead", "http://dead.net/x.m3u8"),
            ],
        )
        _raw_source(
            raw,
            "src2",
            [
                ("id4", "Canal C", "http://good.net/c.m3u8"),
                ("id5", "Canal A Dup", "http://good.net/a.m3u8"),  # URL duplicada
            ],
        )

        merge_report = merge_playlists(raw)
        assert merge_report["entries"] == 4  # dup removido

        normalize_report = normalize_playlist(project_env["current"] / "master.m3u")
        assert normalize_report["entries_out"] == 4

        def selective_validate(url, timeout, user_agent, *, auth=None, limiter=None):
            return ("dead" not in url), "ok" if "dead" not in url else "http=503"

        with patch.object(
            iptv_pipeline, "validate_stream", side_effect=selective_validate
        ):
            val_report = validate_playlist(
                project_env["current"] / "normalized.m3u",
                timeout=5,
                workers=2,
                use_cache=False,
            )

        assert val_report["valid"] == 3
        assert val_report["invalid"] == 1

        functional = project_env["current"] / "functional.m3u"
        assert functional.exists()
        content = functional.read_text(encoding="utf-8")
        assert "dead.net" not in content
        assert "good.net/a.m3u8" in content

    def test_normalize_respects_merge_dedup(self, project_env):
        """Entries deduped no merge não reaparecem no normalize."""
        raw = project_env["raw"] / iptv_pipeline.today_str()
        url = "http://only.one/stream.m3u8"
        _raw_source(raw, "src1", [("id1", "Canal", url)])
        _raw_source(raw, "src2", [("id1", "Canal Copy", url)])

        merge_playlists(raw)
        report = normalize_playlist(project_env["current"] / "master.m3u")

        assert report["entries_out"] == 1

    def test_empty_pipeline_produces_valid_outputs(self, project_env):
        """Pipeline com zero entradas não deve travar nem lançar exceção."""
        raw = project_env["raw"] / iptv_pipeline.today_str()
        raw.mkdir(parents=True, exist_ok=True)

        merge_report = merge_playlists(raw)
        assert merge_report["entries"] == 0

        master = project_env["current"] / "master.m3u"
        assert master.exists()

        normalize_report = normalize_playlist(master)
        assert normalize_report["entries_out"] == 0

        normalized = project_env["current"] / "normalized.m3u"
        assert normalized.exists()
