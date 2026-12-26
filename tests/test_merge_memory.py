"""Proveniência do merge com retenção limitada ao arquivo em curso."""

import json
import contextlib
import sqlite3
import weakref

import iptv_pipeline as pipeline


def test_merge_releases_duplicates_and_preserves_ambiguity(project_env, monkeypatch):
    class Tracked(pipeline.Entry):
        pass

    refs = []
    original = pipeline.iter_playlist_file

    def track(*args, **kwargs):
        for item in original(*args, **kwargs):
            entry = Tracked(**{k: getattr(item, k) for k in pipeline.Entry.__slots__})
            refs.append(weakref.ref(entry))
            yield entry

    monkeypatch.setattr(pipeline, "iter_playlist_file", track)
    raw = pipeline.RAW_DIR / pipeline.today_str() / "group"
    raw.mkdir(parents=True)
    for i in range(6):
        title = "Norte" if i == 0 else "Sul"
        (raw / f"f{i}.m3u").write_text(
            "#EXTM3U\n"
            + (
                f'#EXTINF:-1 tvg-id="shared",{title}\nhttps://tv.example/live?v={i % 2}\n'
                * 30
            )
        )
    live = []
    persist = pipeline._persist_ingest_batch

    def observe(*args, **kwargs):
        live.append(sum(ref() is not None for ref in refs))
        return persist(*args, **kwargs)

    monkeypatch.setattr(pipeline, "_persist_ingest_batch", observe)
    with pipeline.pipeline_run():
        result = pipeline.merge_playlists()
    assert result["literal_duplicates"] == 178
    assert result["entries"] == 2
    assert max(live) <= 34
    with contextlib.closing(sqlite3.connect(pipeline.DATA_DIR / "catalog.db")) as db:
        assert db.execute("SELECT COUNT(*) FROM stream_origins").fetchone() == (180,)
        assert (
            db.execute("SELECT strategy FROM channel_resolutions").fetchall()
            == [("composite",)] * 2
        )
    report = json.loads(
        (pipeline.REPORTS_DIR / pipeline.today_str() / "dedup.json").read_text()
    )
    assert report["query_variants"][0]["variants"] == 2


def test_merge_rejects_replaced_source_with_same_count(project_env, monkeypatch):
    raw = pipeline.RAW_DIR / pipeline.today_str() / "group"
    raw.mkdir(parents=True)
    path = raw / "sample.m3u"
    path.write_text("#EXTM3U\n#EXTINF:-1,Original\nhttps://tv.example/a\n")
    original = pipeline.iter_playlist_file

    def replace_after_read(*args, **kwargs):
        yield from original(*args, **kwargs)
        path.write_text("#EXTM3U\n#EXTINF:-1,Outra\nhttps://tv.example/b\n")

    monkeypatch.setattr(pipeline, "iter_playlist_file", replace_after_read)
    report = pipeline.merge_playlists()
    assert "catalog_ingest" not in report
    assert "Original" in (pipeline.CURRENT_DIR / "master.m3u").read_text()
    with contextlib.closing(sqlite3.connect(pipeline.DATA_DIR / "catalog.db")) as db:
        assert db.execute("SELECT COUNT(*) FROM stream_origins").fetchone() == (0,)
