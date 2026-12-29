"""Amostragem VOD sem promover inferências a medições."""

import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace

import control_room_server as server
import iptv_pipeline as pipeline


def inventory(tmp_path, groups):
    source = tmp_path / "inventory.m3u"
    source.write_text(
        "#EXTM3U\n"
        + "".join(
            f'#EXTINF:-1 iptv-vod-kind="{kind}" iptv-source="panel",Title {i}\nhttps://vod.example/{prefix}/user/{account}/{i}.mp4\n'
            for prefix, kind, account, n in groups
            for i in range(n)
        )
    )
    return source


def fake_http(monkeypatch, ok):
    calls = []

    def batch(**kwargs):
        urls = [url for url, _, _ in kwargs["urls"]]
        calls.append(urls)
        return {
            url: SimpleNamespace(ok=ok(url), failure=pipeline.FailureKind.UNKNOWN)
            for url in urls
        }, {}

    monkeypatch.setattr(pipeline, "run_http_validation_batch", batch)
    return calls


def test_sampling_publish(project_env, tmp_path, monkeypatch):
    source = inventory(
        tmp_path,
        [
            ("movie", "movie", "a", 22),
            ("series", "episode", "a", 4),
            ("movie", "movie", "b", 1),
        ],
    )
    monkeypatch.setenv("STREAMWORKS_RUN_KIND", "vod")
    monkeypatch.setattr(pipeline, "enrich_from_env", lambda *a, **k: None)
    calls = fake_http(monkeypatch, lambda url: True)
    report = pipeline.validate_vod_playlist(source)
    assert len(calls) == 1 and len(calls[0]) == 5
    assert report["valid"] == 5 and report["assumed_available"] == 22
    data = pipeline.DATA_DIR
    disk = json.loads(
        (data / "vod-reports" / report["today"] / "validation.json").read_text()
    )
    assert disk["fresh_tested"] == 5 and disk["cache_hits"] == 0
    with closing(
        sqlite3.connect(data / "vod-validated" / report["today"] / "vod.db")
    ) as conn:
        assert dict(
            conn.execute("select validation,count(*) from items group by validation")
        ) == {"verified": 5, "sampled": 22}
    assert not pipeline.VOD_VALIDATION_CACHE_PATH.exists()


def test_expand_and_recheck(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "DATA_DIR", tmp_path)
    monkeypatch.setattr(pipeline, "DATA_DIR", tmp_path)
    monkeypatch.setattr(pipeline, "VALIDATED_DIR", tmp_path / "validated")
    failed = "https://vod.example/movie/user/a/4.mp4"
    server._queue_vod_recheck(failed)
    assert failed not in next((tmp_path / "vod-recheck").glob("*.txt")).read_text()
    source = inventory(
        tmp_path, [("movie", "movie", "a", 6), ("movie", "movie", "b", 12)]
    )
    calls = fake_http(
        monkeypatch, lambda url: "/a/" in url and not url.endswith(("/0.mp4", "/4.mp4"))
    )
    out = tmp_path / "out.m3u"
    report = pipeline._sample_vod(source, out, 2, 3, 2)
    assert list(map(len, calls)) == [5, 9]
    assert report["individual_rechecks"] == 1 and report["expanded_groups"] == 2
    assert report["accepted_groups"] == 1 and report["published"] == 4
    assert failed not in out.read_text() and "/b/" not in out.read_text()


def test_reject_invalid_and_duplicate(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "VALIDATED_DIR", tmp_path / "validated")
    monkeypatch.setattr(pipeline, "DATA_DIR", tmp_path)
    source = inventory(tmp_path, [("movie", "movie", "a", 1)] * 3)
    with source.open("a") as f:
        f.write("https://vod.example:bad/x.mp4\nftp://other.example/item.mp4\n")
    calls = fake_http(monkeypatch, lambda url: True)
    report = pipeline._sample_vod(source, tmp_path / "out.m3u", 1, 1, 1)
    assert len(calls[0]) == 1 and report["accepted_groups"] == 0


def test_query_item_id_is_not_an_account(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "VALIDATED_DIR", tmp_path / "validated")
    monkeypatch.setattr(pipeline, "DATA_DIR", tmp_path)
    source = tmp_path / "source.m3u"
    source.write_text(
        "#EXTM3U\n"
        + "".join(
            f'#EXTINF:-1 iptv-vod-kind="movie",Film {i}\nhttps://vod.example/play?account={account}&id={i}&type=movie\n'
            for account in ("a", "b")
            for i in range(6)
        )
    )
    calls = fake_http(monkeypatch, lambda url: "account=a" in url)
    report = pipeline._sample_vod(source, tmp_path / "out.m3u", 2, 4, 2)
    assert list(map(len, calls)) == [4, 4]
    assert report["published"] == 6 and report["assumed_available"] == 4
    assert "account=b" not in (tmp_path / "out.m3u").read_text()


def test_sampling_http_range_rejects_html(tmp_path, monkeypatch):
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    requests = []

    class Origin(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            html = self.path.startswith("/bad/")
            self.send_response(200)
            self.send_header("Content-Type", "text/html" if html else "video/mp4")
            self.end_headers()
            self.wfile.write(
                b"<html>login</html>"
                if html
                else b"\x00\x00\x00\x18ftypmp42" + bytes(4096)
            )

    monkeypatch.setattr(pipeline, "VALIDATED_DIR", tmp_path / "validated")
    monkeypatch.setattr(pipeline, "DATA_DIR", tmp_path)
    with ThreadingHTTPServer(("127.0.0.1", 0), Origin) as origin:
        t = threading.Thread(target=origin.serve_forever, args=(0.01,), daemon=True)
        t.start()
        try:
            source = tmp_path / "source.m3u"
            source.write_text(
                "#EXTM3U\n"
                + "".join(
                    f'#EXTINF:-1 iptv-vod-kind="{kind}",Film {i}\nhttp://127.0.0.1:{origin.server_port}/{group}/{i}.mp4\n'
                    for group, kind in (("good", "movie"), ("bad", "episode"))
                    for i in range(10)
                )
            )
            report = pipeline._sample_vod(source, tmp_path / "out.m3u", 2, 4, 2)
        finally:
            origin.shutdown()
            t.join()
    assert len(requests) == 10 and report["fresh_valid"] == 2
    assert report["assumed_available"] == 8 and report["published"] == 10
    assert "/bad/" not in (tmp_path / "out.m3u").read_text()


def _published(tmp_path, *entries):
    path = tmp_path / "vod.m3u"
    path.write_text(
        "#EXTM3U\n"
        + "".join(
            f'#EXTINF:-1 iptv-vod-kind="movie" iptv-source="{source}"{extra},{title}\n{url}\n'
            for source, title, url, extra in entries
        ),
        encoding="utf-8",
    )
    return path


def _movies(source, account, count, extra="", host="vod.example"):
    return [
        (source, f"Obra {i}", f"https://{host}/movie/user/{account}/{i}.mp4", extra)
        for i in range(count)
    ]


def _carry_env(tmp_path, monkeypatch, blocked=""):
    config = tmp_path / "config"
    config.mkdir()
    (config / "blocked_hosts.txt").write_text(blocked, encoding="utf-8")
    monkeypatch.setattr(pipeline, "CONFIG_DIR", config)
    monkeypatch.setattr(pipeline, "DATA_DIR", tmp_path)
    monkeypatch.setattr(pipeline, "VALIDATED_DIR", tmp_path / "validated")


def test_missing_origin_is_carried_only_after_passing_the_probe(tmp_path, monkeypatch):
    """Em 2026-12-23 uma fonte ausente levou 289 mil itens que ainda abriam."""
    _carry_env(tmp_path, monkeypatch)
    source = inventory(tmp_path, [("movie", "movie", "a", 4)])
    published = _published(
        tmp_path,
        *_movies("ausente", "b", 5),
        *_movies("morta", "c", 5),
    )
    fake_http(monkeypatch, lambda url: "/c/" not in url)
    out = tmp_path / "out.m3u"

    report = pipeline._sample_vod(source, out, 2, 3, 2, published)

    text = out.read_text(encoding="utf-8")
    assert (report["published"], report["carried_over"]) == (9, 5)
    assert report["total_checked"] == 14
    assert text.count("iptv-vod-carried-since=") == 5
    assert text.count("/user/b/") == 5 and "/user/c/" not in text


def test_present_origin_answers_for_the_titles_it_removed(tmp_path, monkeypatch):
    _carry_env(tmp_path, monkeypatch)
    source = inventory(tmp_path, [("movie", "movie", "a", 4)])
    published = _published(tmp_path, *_movies("panel", "a", 9))
    fake_http(monkeypatch, lambda url: True)
    out = tmp_path / "out.m3u"

    report = pipeline._sample_vod(source, out, 2, 3, 2, published)

    assert (report["published"], report["carried_over"]) == (4, 0)
    assert "/8.mp4" not in out.read_text(encoding="utf-8")


def test_same_url_from_another_source_is_not_duplicated(tmp_path, monkeypatch):
    _carry_env(tmp_path, monkeypatch)
    source = inventory(tmp_path, [("movie", "movie", "a", 4)])
    published = _published(tmp_path, *_movies("espelho", "a", 4))
    fake_http(monkeypatch, lambda url: True)

    report = pipeline._sample_vod(source, tmp_path / "o.m3u", 2, 3, 2, published)

    assert (report["published"], report["carried_over"]) == (4, 0)


def test_carry_over_expires_and_respects_blocked_hosts(tmp_path, monkeypatch):
    _carry_env(tmp_path, monkeypatch, blocked="bloqueado.example\n")
    today = pipeline.datetime.now(pipeline.timezone.utc).date()

    def since(days):
        day = today - pipeline.timedelta(days=days)
        return f' iptv-vod-carried-since="{day.isoformat()}"'

    published = _published(
        tmp_path,
        *_movies("nova", "n", 1, since(27)),
        *_movies("velha", "v", 1, since(28)),
        *_movies("torta", "t", 1, ' iptv-vod-carried-since="ontem"'),
        *_movies("bloqueada", "x", 1, host="cdn.bloqueado.example"),
        ("esquema", "Sem prova", "rtmp://vod.example/live/1", ""),
    )

    def carried():
        return [
            entry.attrs["iptv-source"]
            for entry in pipeline._vod_carry_over(
                pipeline.iter_playlist_file(published), set(), set()
            )
        ]

    assert carried() == ["nova"]
    monkeypatch.setattr(pipeline, "DEFAULT_VOD_CARRY_DAYS", 0)
    assert carried() == []


def test_vod_job_reads_the_published_catalog(project_env, tmp_path, monkeypatch):
    """Dois runs do job padrão: o segundo perde a origem e mantém os títulos."""
    monkeypatch.setenv("STREAMWORKS_RUN_KIND", "vod")
    monkeypatch.setattr(pipeline, "enrich_from_env", lambda *a, **k: None)
    fake_http(monkeypatch, lambda url: True)
    both = inventory(tmp_path, [("movie", "movie", "a", 6), ("movie", "movie", "b", 6)])
    first = pipeline.validate_vod_playlist(both)
    only = inventory(tmp_path, [("movie", "movie", "a", 6)])

    second = pipeline.validate_vod_playlist(only)

    assert (first["published"], first["carried_over"]) == (12, 0)
    assert (second["published"], second["carried_over"]) == (12, 6)
    assert second["publish_gate"]["held"] is False


def test_film_left_in_the_channel_list_reaches_the_vod(tmp_path, monkeypatch):
    """A fonte esvaziou antes de o filme passar ao VOD: só a lista de canais o tem."""
    _carry_env(tmp_path, monkeypatch)
    monkeypatch.setenv("IPTV_TVG_TYPE_VOD", "1")
    channels = tmp_path / "functional.m3u"
    channels.write_text(
        "#EXTM3U\n"
        '#EXTINF:-1 tvg-type="movie" group-title="Geral" iptv-group-raw="Drama",'
        "Filme Preso • Geral\nhttps://so-canal.example/f/1.mp4\n"
        '#EXTINF:-1 group-title="Geral",Canal • Geral\nhttps://tv.example/live.m3u8\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(pipeline, "_published_playlist", lambda: (channels, {}))
    source = inventory(tmp_path, [("movie", "movie", "a", 4)])
    fake_http(monkeypatch, lambda url: True)
    out = tmp_path / "out.m3u"

    report = pipeline._sample_vod(source, out, 2, 3, 2, tmp_path / "sem-vod.m3u")

    text = out.read_text(encoding="utf-8")
    assert report["carried_over"] == 1
    assert "Filme Preso\nhttps://so-canal.example/f/1.mp4" in text
    assert "tv.example" not in text


def test_separate_source_health(project_env, tmp_path, monkeypatch):
    from iptv_source_triage import url_fingerprint

    url = "https://weekly.example/list"
    (pipeline.CONFIG_DIR / "sources-vod.txt").write_text(f"Panel|{url}\n")
    source = inventory(
        tmp_path, [("movie", "movie", "a", 5), ("movie", "movie", "b", 1)]
    )
    monkeypatch.setenv("STREAMWORKS_RUN_KIND", "vod")
    monkeypatch.setattr(pipeline, "enrich_from_env", lambda *a, **kw: None)

    def batch(**kwargs):
        return {
            url: SimpleNamespace(ok=True, failure=pipeline.FailureKind.UNKNOWN)
            for url, _, _ in kwargs["urls"]
            if "/a/" in url
        }, {}

    monkeypatch.setattr(pipeline, "run_http_validation_batch", batch)
    report = pipeline.validate_vod_playlist(source)
    day = report["today"]
    data = json.loads(
        (pipeline.DATA_DIR / "vod-validated" / day / "sources.json").read_text()
    )
    assert data == {url_fingerprint(url): dict(tested=2, valid=2, skipped=1, assumed=3)}
    assert pipeline.suggest_quarantine(vod=True, date=day, vod_min_total=1) == []


def test_sampling_ignores_stale_rechecks_and_invalid_urls(tmp_path, monkeypatch):
    import os
    import hashlib

    _carry_env(tmp_path, monkeypatch)
    source = inventory(tmp_path, [("movie", "movie", "a", 3)])
    with source.open("a") as stream:
        stream.write("https://vod.example:bad/x.mp4\n")
    retry = tmp_path / "vod-recheck" / "old.txt"
    retry.parent.mkdir()
    retry.write_text(
        hashlib.sha256(b"https://vod.example/movie/user/a/0.mp4").hexdigest()
    )
    os.utime(retry, (1, 1))
    monkeypatch.setattr(pipeline, "run_http_validation_batch", lambda **kw: ({}, {}))
    out = tmp_path / "out.m3u"
    report = pipeline._sample_vod(source, out, 1, 1, 1, tmp_path / "missing.m3u")
    assert report["individual_rechecks"] == report["published"] == 0
    assert report["not_tested"] > 0
    assert "vod.example" not in out.read_text()


def test_vod_warning_is_logged_without_blocking_publication(
    project_env, tmp_path, monkeypatch
):
    source = inventory(tmp_path, [("movie", "movie", "a", 3)])
    fake_http(monkeypatch, lambda url: True)
    monkeypatch.setenv("STREAMWORKS_RUN_KIND", "vod")
    monkeypatch.setattr(pipeline, "enrich_from_env", lambda *args, **kw: None)
    gate = pipeline._vod_publish_gate

    def warn(*args, **kwargs):
        return {**gate(*args, **kwargs), "warning": "queda de redundância"}

    monkeypatch.setattr(pipeline, "_vod_publish_gate", warn)
    warnings = []

    def log(message, **kw):
        if kw.get("level") == "warn":
            warnings.append(message)

    monkeypatch.setattr(pipeline, "feedback", log)
    report = pipeline.validate_vod_playlist(source)
    assert report["published"] == 3
    assert report["snapshot"]
    assert "vod: queda de redundância" in warnings
