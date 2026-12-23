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
        t = threading.Thread(target=origin.serve_forever, daemon=True)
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
