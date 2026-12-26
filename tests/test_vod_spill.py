"""Contrato e retenção de objetos no caminho semanal do VOD."""

import hashlib

import iptv_pipeline as pipeline


def test_vod_bytes(project_env, monkeypatch):
    monkeypatch.setenv("STREAMWORKS_RUN_ID", "fixture")
    monkeypatch.setattr(pipeline, "now_iso", lambda: "2026-12-26T00:00:00Z")
    monkeypatch.setattr(pipeline, "DEFAULT_CATALOG_PERSIST_VOD", False)
    monkeypatch.setattr(pipeline, "DEFAULT_MERGE_SPLIT_VOD", True)
    monkeypatch.setattr(pipeline, "DEFAULT_CANONICAL_GROUPS", True)
    path = pipeline.RAW_DIR / pipeline.today_str() / "mix" / "a.m3u"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "#EXTM3U\n"
        + "".join(
            f'#EXTINF:-1 group-title="Filmes",Filme {i}\n'
            "#EXTVLCOPT:http-user-agent=Player\n#KODIPROP:inputstream=test\n"
            f"https://vod.example/movie/u/p/{i}.mp4\n"
            for i in (2, 1, 2)
        )
    )
    pipeline.merge_playlists()
    pipeline.normalize_playlist(scope="vod")
    # Bytes de a9633a46 com data e run fixos, incluindo ordem e opções.
    expected = {
        "vod-merged.m3u": "1b75fb735a1d3b4143eb10979f208d608eeb25beec50fec58ed8df2f77182e9c",
        "vod-normalized.m3u": "d0ab4027703577abd91297cf2a8b6b40141366f59e59c3b29ebf1fe30be5d87e",
    }
    for name, digest in expected.items():
        data = (pipeline.CURRENT_DIR / name).read_bytes()
        assert hashlib.sha256(data).hexdigest() == digest
        assert b"#KODIPROP:inputstream=test" in data


def _track_lifetime(monkeypatch):
    import weakref

    class Tracked(pipeline.Entry):
        pass

    active = []
    original = pipeline.iter_playlist_file

    def track(*args, **kwargs):
        for item in original(*args, **kwargs):
            entry = Tracked(**{k: getattr(item, k) for k in pipeline.Entry.__slots__})
            active.append(weakref.ref(entry))
            if len(active) == 64:
                assert sum(ref() is not None for ref in active) < 8
                active.clear()
            yield entry

    monkeypatch.setattr(pipeline, "iter_playlist_file", track)


def test_normalize_releases_entries(project_env, monkeypatch):
    _track_lifetime(monkeypatch)
    source = pipeline.CURRENT_DIR / pipeline.VOD_MERGED_NAME
    source.write_text(
        "#EXTM3U\n"
        + "".join(
            f"#EXTINF:-1,Filme {i}\nhttps://vod.example/movie/u/p/{i}.mp4\n"
            for i in range(256)
        )
    )
    assert pipeline.normalize_playlist(scope="vod")["vod_entries"] == 256


def test_weekly_streams_many_accounts(project_env, monkeypatch, tmp_path):
    from types import SimpleNamespace

    _track_lifetime(monkeypatch)
    source = tmp_path / "accounts.m3u"
    with source.open("w") as handle:
        handle.write("#EXTM3U\n")
        for i in range(2010):
            handle.write(
                f"#EXTINF:-1,Filme {i}\nhttps://vod.example/movie/u/{i}/1.mp4\n"
            )
    calls = []

    def probe(**kwargs):
        calls.append(len(kwargs["urls"]))
        return {
            url: SimpleNamespace(ok=True, failure=None) for url, *_ in kwargs["urls"]
        }, {}

    monkeypatch.setattr(pipeline, "run_http_validation_batch", probe)
    out = tmp_path / "out.m3u"
    report = pipeline._sample_vod(source, out, 1, 2, 2)
    assert calls == [2000, 10]
    assert report["published"] == report["sample_groups"] == 2010
    assert report["accepted_groups"] == report["assumed_available"] == 0
    assert [entry.title for entry in pipeline.iter_playlist_file(out)] == [
        f"Filme {i}" for i in range(2010)
    ]
    assert not list(pipeline.DATA_DIR.glob(".vod-*"))


def test_weekly_carry_365_days(project_env, monkeypatch, tmp_path):
    from types import SimpleNamespace

    monkeypatch.setattr(pipeline, "DEFAULT_VOD_CARRY_DAYS", 365)

    def probe(**kwargs):
        return {
            url: SimpleNamespace(ok=True, failure=None) for url, *_ in kwargs["urls"]
        }, {}

    monkeypatch.setattr(pipeline, "run_http_validation_batch", probe)
    source = tmp_path / "empty.m3u"
    source.write_text("#EXTM3U\n")
    previous = tmp_path / "previous.m3u"
    today = pipeline.datetime.now(pipeline.timezone.utc).date()
    previous.write_text(
        "#EXTM3U\n"
        + "".join(
            f'#EXTINF:-1 iptv-vod-carried-since="{today - pipeline.timedelta(days=i)}",Filme {i}\nhttps://vod.example/movie/u/p/{i}.mp4\n'
            for i in (364, 365, 364)
        )
    )
    out = tmp_path / "out.m3u"
    report = pipeline._sample_vod(source, out, 1, 2, 2, previous)
    assert report["carried_over"] == report["published"] == 1
    assert [entry.title for entry in pipeline.iter_playlist_file(out)] == ["Filme 364"]
