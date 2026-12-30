"""Classificação local pelo último merge sem alterar a agenda de download."""

import json
import sys

import pytest

import iptv_ops as ops
import iptv_pipeline as pipeline
from tests.support.config_lock import watch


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
        args = module.build_parser().parse_args(["sources", "classify", "--apply"])
        assert args.apply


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


def test_split_retains_exclusive_entries(project_env, monkeypatch):
    from iptv_vod_sources import migrate, refresh

    monkeypatch.setenv("STREAMWORKS_PIPELINE_LOCK", str(project_env["tmp"] / "lock"))
    monkeypatch.setattr(pipeline, "DEFAULT_MERGE_SPLIT_VOD", True)
    monkeypatch.setattr(pipeline, "DEFAULT_CATALOG_PERSIST_VOD", False)
    monkeypatch.setattr(pipeline, "DEFAULT_ASYNC_HTTP", False)
    config = pipeline.CONFIG_DIR / "sources.txt"
    dest = config.with_name("sources-vod.txt")
    line = "A | https://a.example/list | mix | nota | fetch | https://mirror.example/list\r\n"
    other = "# comentário\r\nB|https://b.example/list|mix\r\n"
    config.write_bytes((other + line).encode())
    calls = []

    def download(url, target, **kwargs):
        calls.append(url)
        target.parent.mkdir(parents=True, exist_ok=True)
        n = 9 if "a.example" in url else 1
        body = (
            "#EXTM3U\n"
            + "".join(
                f"#EXTINF:-1,Filme {i}\n{url}/movie/u/p/{i}.mp4\n" for i in range(n)
            )
            + f"#EXTINF:-1,Canal exclusivo\n{url}/live.m3u8\n"
        )
        target.write_text(body)
        return True, "http=200", len(body)

    monkeypatch.setattr(pipeline, "download_file", download)
    pipeline.fetch_sources()
    pipeline.merge_playlists()
    pipeline.normalize_playlist(scope="vod")
    playlist = pipeline.CURRENT_DIR / "vod-normalized.m3u"

    def titles():
        return {
            (e.url, e.title, e.source, pipeline._vod_sample_key(e))
            for e in pipeline.iter_playlist_file(playlist)
        }

    previous = titles()
    assert len(previous) == 10
    assert migrate(False)["move"] == ["A"]
    assert not dest.exists()
    assert migrate(True)["move"] == ["A"]
    assert config.read_bytes() == other.encode() and dest.read_bytes() == line.encode()
    assert migrate(True)["move"] == []
    monkeypatch.setattr(
        pipeline, "load_discovered_specs", lambda: pipeline.load_specs(dest)
    )
    calls.clear()
    pipeline.fetch_sources()
    assert calls == ["https://b.example/list"]
    pipeline.merge_playlists()
    assert (
        "a.example/list/live.m3u8" in (pipeline.CURRENT_DIR / "master.m3u").read_text()
    )
    calls.clear()
    refresh()
    assert calls == ["https://a.example/list"]
    assert titles() == previous
    before = playlist.read_text()
    assert (
        "a.example/list/movie/u/p/8" in before
        and "b.example/list/movie/u/p/0" in before
    )
    monkeypatch.setattr(
        pipeline, "download_file", lambda *a, **kw: (False, "offline", 0)
    )
    with pytest.raises(ValueError):
        refresh()
    assert playlist.read_text() == before


@pytest.mark.parametrize(
    "vod,kind", [(0, "stream"), (1, "mixed"), (89, "mixed"), (90, "vod"), (100, "vod")]
)
def test_measured_type(vod, kind):
    from iptv_vod_sources import measured_type

    row = dict(linear=100 - vod, vod=vod, measured_at="2026-12-27", file="privado")
    assert measured_type(row) == dict(
        type=kind, linear=100 - vod, vod=vod, measured_at="2026-12-27"
    )
    for bad in [{"capped_at": 9}, {"linear": None}, {"linear": -1}]:
        assert measured_type(row | bad) == {"type": "unknown"}
    assert measured_type({"linear": 0, "vod": 0}) == {"type": "unknown"}
    assert measured_type({}) == {"type": "unknown"}


def test_latest_measurement_comes_from_merge_or_weekly_fetch(project_env):
    import iptv_vod_sources as vs

    for day, linear in [("2026-12-20", 1), ("2026-12-21", 2)]:
        report = pipeline.REPORTS_DIR / day / "merge.json"
        report.parent.mkdir(parents=True)
        rows = [{"id": "a", "linear": linear, "measured_at": day}, {"linear": 9}]
        report.write_text(json.dumps({"source_files": rows}))
    root = pipeline.DATA_DIR / "vod-sources"
    root.mkdir(parents=True)
    index = {
        "a": {"linear": 7, "measured_at": "2026-12-19"},
        "b": {"linear": 8, "measured_at": "2026-12-19"},
    }
    (root / "current.json").write_text(json.dumps(index))
    assert {k: v["linear"] for k, v in vs.measurements().items()} == {"a": 2, "b": 8}
    index["a"]["measured_at"] = "2026-12-22"
    (root / "current.json").write_text(json.dumps(index))
    assert vs.measurements()["a"]["linear"] == 7


@pytest.fixture
def measured(project_env, monkeypatch):
    import iptv_vod_sources as vs

    monkeypatch.setenv("STREAMWORKS_PIPELINE_LOCK", str(project_env["tmp"] / "lock"))
    src = pipeline.CONFIG_DIR / vs.LINEAR
    dst = pipeline.CONFIG_DIR / vs.VOD
    src.write_text("Panel|https://x.example/list|mix\n")
    raw = pipeline.RAW_DIR / pipeline.today_str() / "mix" / "panel.m3u"
    raw.parent.mkdir(parents=True)
    raw.write_text("#EXTM3U\n#EXTINF:-1,Filme\nhttps://x.example/movie/u/p/1.mp4\n")
    report = pipeline.REPORTS_DIR / pipeline.today_str() / "merge.json"
    report.parent.mkdir(parents=True)
    row = dict(
        id=vs.url_fingerprint("https://x.example/list"),
        file=str(raw),
        linear=0,
        vod=1,
        sha256=vs.digest(raw),
        revision=vs.revision(),
        measured_at=pipeline.today_str(),
    )
    report.write_text(json.dumps({"source_files": [row]}))
    return vs, src, dst, report, row


def test_the_move_writes_both_lists_in_one_turn(measured, monkeypatch):
    vs, src, dst, _, _ = measured
    seen = watch(monkeypatch, vs, "_write", pipeline.CONFIG_DIR)
    assert vs.migrate(True)["move"] == ["Panel"]
    # As duas cópias de segurança e as duas listas.
    assert seen == [True] * 4
    assert src.read_bytes() == b"" and dst.read_text().startswith("Panel")


def test_resume(measured, monkeypatch):
    vs, src, dst, report, _ = measured
    before = src.read_bytes()
    original = vs._write

    def interrupted(path, data):
        if path == src:
            raise OSError("interrupção")
        original(path, data)

    with monkeypatch.context() as patch:
        patch.setattr(vs, "_write", interrupted)
        with pytest.raises(OSError):
            vs.migrate(True)
    assert src.read_bytes() == dst.read_bytes() == before
    backup = next((pipeline.DATA_DIR / "vod-sources").glob("backup-*/sources.txt"))
    assert backup.read_bytes() == before and backup.stat().st_mode & 0o777 == 0o600
    report.unlink()
    assert vs.migrate(True)["move"] == ["Panel"]
    assert src.read_bytes() == b"" and dst.read_bytes() == before
    assert vs.migrate(True)["move"] == []


@pytest.mark.parametrize(
    "change",
    [
        {"measured_at": "2000-01-01"},
        {"capped_at": 1},
        {"sha256": "old"},
        {"revision": "old"},
        {"linear": 1, "vod": 9},
    ],
)
def test_refuse_stale(measured, change):
    vs, src, dst, report, row = measured
    report.write_text(json.dumps({"source_files": [row | change]}))
    with pytest.raises(ValueError):
        vs.migrate(True)
    assert src.read_text().startswith("Panel") and not dst.exists()


def test_missing_and_ambiguous(measured, capsys):
    vs, src, dst, _, _ = measured
    src.write_text(src.read_text() * 2)
    with pytest.raises(ValueError, match="ambígua"):
        vs.migrate(True)
    src.unlink()
    assert vs.refresh() == {} and vs.migrate(True)["move"] == []
    assert not dst.exists()
    dst.write_text("# comentada\n")
    assert vs.inventories("linear") == []
    dst.write_text("X|https://x.example/list\n")
    assert vs.inventories("linear") == []
    assert "sem inventário" in capsys.readouterr().err
    with pytest.raises(ValueError, match="sem inventário"):
        vs.inventories("linear", strict=True)


def test_origin_filters():
    from iptv_vod_sources import origins

    row = dict(
        file="foo",
        id="hash",
        version=[],
        revision="rev",
        measured_at="2026-12-27",
        sha256="hash",
        status="ok",
    )
    for bad in [
        dict(status="recovered"),
        dict(detail="(truncado)"),
        dict(detail="cache"),
        dict(truncated=True),
    ]:
        assert origins([row | bad]) == {}
    assert origins([row, row]) == {}


def test_quarantine_vod(measured):
    vs, src, dst, _, _ = measured
    dst.write_text(
        "# lista\nPanel|https://weekly.example/list\nBoa|https://boa.example/list\n"
    )
    before = src.read_bytes()
    for d in ["2026-09-01", "2026-09-08"]:
        vs.record_health(
            dict(
                today=d,
                source_ranking=[
                    dict(
                        source="panel",
                        fresh_valid=0,
                        fresh_tested=8,
                        assumed=500,
                        not_tested=10,
                    )
                ],
            )
        )
    assert not pipeline.suggest_quarantine(vod=True, date=d, vod_min_total=9)
    rows = pipeline.suggest_quarantine(vod=True, date=d)
    assert rows[0]["success_rate"] == 0 and "https" not in str(rows)
    assert pipeline.suggest_quarantine_trend(vod=True, min_runs=2)[0]["runs"] == 2
    with pytest.raises(ValueError):
        pipeline.apply_quarantine(rows + [{}])
    assert pipeline.apply_quarantine(rows) == 1
    assert src.read_bytes() == before
    assert dst.read_text() == (
        "# lista\n# Panel|https://weekly.example/list|ungrouped|"
        f"(quarentena: 0% valido {pipeline.today_str()})\n"
        "Boa|https://boa.example/list\n"
    )
    assert pipeline.apply_quarantine(rows) == 0


def test_source_cli_and_lock(measured, monkeypatch, capsys):
    import fcntl
    import os

    vs, src, dst, _, _ = measured
    assert ops.main(["sources", "classify", "--dry-run", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["move"] == ["Panel"]
    with open(os.environ["STREAMWORKS_PIPELINE_LOCK"], "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        with pytest.raises(ValueError, match="ocupado"):
            vs.migrate(True)
    assert not dst.exists()
    original = vs._stage

    def race(*args):
        original(*args)
        dst.write_text("# alterado\n")

    monkeypatch.setattr(vs, "_stage", race)
    with pytest.raises(ValueError, match="alterada"):
        vs.migrate(True)
    assert dst.read_text() == "# alterado\n" and src.read_text().startswith("Panel")


def test_vod_cli(measured):
    vs, _, dst, _, _ = measured
    dst.write_text("Panel|https://weekly.example/list\n")
    parser = ops.build_parser()
    args = parser.parse_args(["quarantine-check", "--vod", "--trend"])
    assert args.func(args)["suggested"] == 0
    args = parser.parse_args(["quarantine-check", "--vod", "--revive"])
    with pytest.raises(ValueError, match="linear"):
        args.func(args)
    args = parser.parse_args(
        ["quarantine-check", "--vod", "--min-success-pct", "50", "--vod-min-total", "1"]
    )
    vs.record_health(
        dict(
            today=pipeline.today_str(),
            source_ranking=[dict(source="panel", fresh_tested=1, fresh_valid=0)],
        )
    )
    assert args.func(args)["suggested"] == 1


def test_missing_inventory_and_destination_conflict(measured, monkeypatch):
    vs, src, dst, _, _ = measured
    dst.write_bytes(src.read_bytes())
    with pytest.raises(ValueError, match="divergente"):
        vs.migrate(True)
    monkeypatch.setattr(pipeline, "load_allowlist", lambda: ["outro.example"])
    with pytest.raises(ValueError, match="nenhuma fonte VOD"):
        vs.refresh()
    dst.write_text("# cabeçalho")
    vs.migrate(True)
    assert dst.read_text().startswith("# cabeçalho\nPanel|")
    vs.inventories("linear")[0].unlink()
    with pytest.raises(ValueError, match="sem inventário"):
        vs.inventories("linear", strict=True)
    assert vs.origins({}) == {}


def test_discovery_measures_content(project_env, monkeypatch):
    from iptv_vod_sources import url_fingerprint

    monkeypatch.setattr(pipeline, "DEFAULT_ASYNC_HTTP", False)
    monkeypatch.setenv("IPTV_FETCH_DEDUP_CONTENT", "0")
    (pipeline.CONFIG_DIR / "sources.txt").write_text("")
    spec = pipeline.SourceSpec("vod", "https://x.example/list", "mix", discovered=True)
    monkeypatch.setattr(pipeline, "load_discovered_specs", lambda: [spec])

    def download(url, target, **kw):
        target.parent.mkdir(parents=True, exist_ok=True)
        body = "#EXTM3U\n#EXTINF:-1,Canal\nhttps://x.example/live.m3u8\n"
        target.write_text(body)
        return True, "http=200", len(body)

    monkeypatch.setattr(pipeline, "download_file", download)
    pipeline.fetch_sources()
    row = pipeline.merge_playlists()["source_files"][0]
    assert (row["id"], row["linear"], row["vod"]) == (url_fingerprint(spec.url), 1, 0)


def test_89_percent_remains_linear_schedule(measured):
    vs, src, dst, report, row = measured
    row.update(linear=11, vod=89)
    report.write_text(json.dumps({"source_files": [row]}))
    assert vs.migrate(True)["move"] == []
    assert src.read_text().startswith("Panel") and not dst.exists()


def test_changed_before_source_removal(measured, monkeypatch):
    vs, src, dst, _, _ = measured
    original = vs._write

    def race(path, data):
        original(path, data)
        if path == dst:
            src.write_text(src.read_text() + "# edição\n")

    monkeypatch.setattr(vs, "_write", race)
    with pytest.raises(ValueError, match="transferência"):
        vs.migrate(True)
    assert src.read_text() == dst.read_text() + "# edição\n"
    with pytest.raises(ValueError, match="divergente"):
        vs.migrate(True)


def test_refresh_never_prunes_backup(measured):
    vs, _, _, _, row = measured
    root = pipeline.DATA_DIR / "vod-sources"
    previous = root / "backup-original"
    previous.mkdir(parents=True)
    (previous / "sources.txt").write_text("# cópia\n")
    (root / "current.json").write_text(
        json.dumps({row["id"]: dict(generation=previous.name)})
    )
    vs.migrate(True)
    assert (previous / "sources.txt").read_text() == "# cópia\n"
    assert vs.inventories("vod")[0].is_file()


def test_weekly_failure_keeps_the_previous_inventory_of_that_source(
    measured, monkeypatch, capsys
):
    vs, _, dst, _, _ = measured
    dst.write_text(
        "Um|https://um.example/list|mix\nDois|https://dois.example/list|mix\n"
        "Nova|https://nova.example/list|mix\n"
    )
    offline = {"nova.example"}

    def download(url, target, **kwargs):
        host = url.split("/")[2]
        if host in offline:
            return False, "offline", 0
        target.parent.mkdir(parents=True, exist_ok=True)
        # Uma lista que responde só canais também conta como falha de VOD.
        kind = "live" if host in empty else "movie"
        body = f"#EXTM3U\n#EXTINF:-1,Filme\nhttps://{host}/{kind}/u/p/{edition}.mp4\n"
        if kind == "live":
            body = f"#EXTM3U\n#EXTINF:-1,Canal\nhttps://{host}/live.m3u8\n"
        target.write_text(body)
        return True, "http=200", len(body)

    monkeypatch.setattr(pipeline, "download_file", download)
    empty: set[str] = set()
    edition = 1
    vs.refresh()
    assert "sem coleta anterior" in capsys.readouterr().err
    assert [path.stem for path in vs.inventories("vod")] == ["um", "dois"]

    edition = 2
    for failing in (offline, empty):
        failing.add("um.example")
        vs.refresh()
        assert "mantida a coleta de" in capsys.readouterr().err
        published = (pipeline.CURRENT_DIR / "vod-normalized.m3u").read_text()
        assert "um.example/movie/u/p/1.mp4" in published
        assert "dois.example/movie/u/p/2.mp4" in published
        failing.discard("um.example")
    # O download bruto não fica guardado ao lado das duas metades.
    assert not list((pipeline.DATA_DIR / "vod-sources").glob("generation-*/raw"))
