"""Classificação local pelo último merge sem alterar a agenda de download."""

import json
import sys

import pytest

import iptv_ops as ops
import iptv_pipeline as pipeline


@pytest.mark.parametrize("split", [True, False])
def test_classify_counts_before_dedup_and_is_read_only(
    project_env, monkeypatch, capsys, split
):
    monkeypatch.setattr(pipeline, "DEFAULT_MERGE_SPLIT_VOD", split)
    monkeypatch.setattr(pipeline, "DEFAULT_CATALOG_PERSIST_VOD", False)
    raw = pipeline.RAW_DIR / pipeline.today_str() / "fixtures"
    raw.mkdir(parents=True)
    live = "#EXTINF:-1,Canal\nhttps://tv.example/live\n"
    film = "#EXTINF:-1,Filme\nhttps://vod.example/movie/a/b/1.mp4\n"
    for name, body in {
        "cinema": film * 9 + live,
        "mix": film * 8 + live * 2,
        "tv": live,
        "empty": "",
    }.items():
        (raw / f"{name}.m3u").write_text("#EXTM3U\n" + body)
    report = pipeline.merge_playlists()
    assert sorted((row["linear"], row["vod"]) for row in report["source_files"]) == [
        (0, 0),
        (1, 0),
        (1, 9),
        (2, 8),
    ]
    config = pipeline.CONFIG_DIR / "sources.txt"
    before = config.read_bytes()
    capsys.readouterr()
    assert ops.main(["sources", "classify", "--json"]) == 0
    output = capsys.readouterr().out
    assert str(raw) not in output and "https://" not in output
    assert json.loads(output)["vod"] == [{"source": "cinema", "linear": 1, "vod": 9}]
    monkeypatch.setattr(sys, "argv", ["streamworks", "sources", "classify"])
    monkeypatch.setattr(
        pipeline, "pipeline_run", lambda: pytest.fail("comando abriu um run")
    )
    assert pipeline.main() == 0
    text = capsys.readouterr().out
    assert "Mistas" in text and "mix" in text and "Lineares" in text and "tv" in text
    assert "empty" in text
    assert config.read_bytes() == before
    for module in (ops, pipeline):
        with pytest.raises(SystemExit) as exc:
            module.build_parser().parse_args(["sources", "classify", "--apply"])
        assert exc.value.code == 2


def test_old_report_is_not_evidence_of_linear_content(project_env, capsys):
    assert ops.main(["sources", "classify"]) == 1
    for day, name in [("2026-01-01", "old"), ("2026-02-01", "new")]:
        folder = pipeline.REPORTS_DIR / day
        folder.mkdir()
        (folder / "merge.json").write_text(
            json.dumps({"source_files": [{"file": name + ".m3u", "parsed": 90}]})
        )
    assert ops.main(["sources", "classify", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["unknown"] == [{"source": "new"}]
    assert data["linear"] == data["mixed"] == data["vod"] == []
