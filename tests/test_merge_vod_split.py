"""O merge separa o VOD em disco e o normalize o reintegra sem perder contrato."""

from __future__ import annotations

import json

import pytest

import iptv_pipeline as pipeline

LIVE = '#EXTINF:-1 tvg-id="canal.br" group-title="Notícias",Canal {n}\nhttps://live{n}.example/canal.m3u8\n'
MOVIE = (
    '#EXTINF:-1 tvg-id="filme" group-title="Filmes",Filme {n}\n'
    "#EXTVLCOPT:http-user-agent=Player\n"
    "https://vod.example/movie/u/p/{n}.mp4\n"
)


def _raw(name: str, body: str) -> None:
    path = pipeline.RAW_DIR / pipeline.today_str() / "mix" / f"{name}.m3u"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#EXTM3U\n" + body, encoding="utf-8")


def _urls(path) -> list[str]:
    return [
        line
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.startswith("https://")
    ]


def test_merge_spills_vod_and_normalize_restores_it(project_env, monkeypatch):
    monkeypatch.setattr(pipeline, "DEFAULT_CATALOG_PERSIST_VOD", False)
    monkeypatch.setattr(pipeline, "DEFAULT_MERGE_SPLIT_VOD", True)
    _raw("a", LIVE.format(n=1) + MOVIE.format(n=1) + MOVIE.format(n=2))
    # Duplicata do filme 1 em outra fonte e um canal novo.
    _raw("b", MOVIE.format(n=1) + LIVE.format(n=2))

    with pipeline.pipeline_run():
        merged = pipeline.merge_playlists()
        normalized = pipeline.normalize_playlist()

    sidecar = pipeline.CURRENT_DIR / pipeline.VOD_MERGED_NAME
    assert _urls(pipeline.CURRENT_DIR / "master.m3u") == [
        "https://live1.example/canal.m3u8",
        "https://live2.example/canal.m3u8",
    ]
    # Primeiro visto vence; a opção de playback acompanha a entrada.
    assert _urls(sidecar) == [
        "https://vod.example/movie/u/p/1.mp4",
        "https://vod.example/movie/u/p/2.mp4",
    ]
    assert "#EXTVLCOPT:http-user-agent=Player" in sidecar.read_text()
    assert not sidecar.with_name(sidecar.name + ".tmp").exists()
    assert merged["entries"] == 2
    assert merged["vod"] == {
        "entries_in": 3,
        "kept": 2,
        "duplicates": 1,
        "output": str(sidecar),
    }
    kept = {
        row["file"].rsplit("/", 1)[-1]: row["kept"] for row in merged["source_files"]
    }
    assert kept == {"a.m3u": 3, "b.m3u": 1}
    dedup = json.loads(
        (pipeline.REPORTS_DIR / pipeline.report_date_str() / "dedup.json").read_text()
    )
    assert dedup["input_entries"] == 5
    assert dedup["vod"]["duplicates"] == 1

    assert normalized["vod_input"] == str(sidecar)
    assert normalized["entries_out"] == 2
    assert normalized["vod_entries"] == 2
    vod_text = (pipeline.CURRENT_DIR / "vod-normalized.m3u").read_text()
    assert vod_text.count('iptv-content-kind="vod"') == 2
    assert 'group-title="VOD · Filmes"' in vod_text
    assert _urls(pipeline.CURRENT_DIR / "normalized.m3u") == [
        "https://live1.example/canal.m3u8",
        "https://live2.example/canal.m3u8",
    ]


def test_merge_dry_run_keeps_published_vod_pair(project_env, monkeypatch):
    monkeypatch.setattr(pipeline, "DEFAULT_CATALOG_PERSIST_VOD", False)
    monkeypatch.setattr(pipeline, "DEFAULT_MERGE_SPLIT_VOD", True)
    sidecar = pipeline.CURRENT_DIR / pipeline.VOD_MERGED_NAME
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    sidecar.write_text("#EXTM3U\n# vigente\n", encoding="utf-8")
    _raw("a", LIVE.format(n=1) + MOVIE.format(n=1))

    report = pipeline.merge_playlists(dry_run=True)

    assert report["vod"]["kept"] == 1
    assert report["vod"]["output"] == ""
    assert sidecar.read_text() == "#EXTM3U\n# vigente\n"
    assert not sidecar.with_name(sidecar.name + ".tmp").exists()


def test_merge_without_split_drops_stale_sidecar(project_env, monkeypatch):
    monkeypatch.setattr(pipeline, "DEFAULT_MERGE_SPLIT_VOD", False)
    sidecar = pipeline.CURRENT_DIR / pipeline.VOD_MERGED_NAME
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    sidecar.write_text("#EXTM3U\n", encoding="utf-8")
    _raw("a", LIVE.format(n=1) + MOVIE.format(n=1))

    report = pipeline.merge_playlists()

    assert "vod" not in report
    assert not sidecar.exists()
    assert "https://vod.example/movie/u/p/1.mp4" in _urls(
        pipeline.CURRENT_DIR / "master.m3u"
    )


def test_merge_failure_discards_partial_vod(project_env, monkeypatch):
    monkeypatch.setattr(pipeline, "DEFAULT_CATALOG_PERSIST_VOD", False)
    monkeypatch.setattr(pipeline, "DEFAULT_MERGE_SPLIT_VOD", True)
    _raw("a", MOVIE.format(n=1))
    _raw("b", MOVIE.format(n=2))
    original = pipeline.iter_playlist_file

    def flaky(path, source=None):
        if path.stem == "b":
            raise RuntimeError("falha de leitura")
        return original(path, source)

    monkeypatch.setattr(pipeline, "iter_playlist_file", flaky)
    with pytest.raises(RuntimeError, match="falha de leitura"):
        pipeline.merge_playlists()
    sidecar = pipeline.CURRENT_DIR / pipeline.VOD_MERGED_NAME
    assert not sidecar.exists()
    assert not sidecar.with_name(sidecar.name + ".tmp").exists()


def test_normalize_ignores_sidecar_for_other_inputs(project_env):
    playlist = pipeline.CURRENT_DIR / "custom.m3u"
    playlist.parent.mkdir(parents=True, exist_ok=True)
    playlist.write_text("#EXTM3U\n" + LIVE.format(n=1), encoding="utf-8")
    (pipeline.CURRENT_DIR / pipeline.VOD_MERGED_NAME).write_text(
        "#EXTM3U\n" + MOVIE.format(n=9), encoding="utf-8"
    )

    report = pipeline.normalize_playlist(playlist)

    assert report["vod_input"] == ""
    assert report["vod_entries"] == 0


# --- Daily só linear (IPTV_DAILY_VOD=0) e normalize do VOD no job semanal ----


def test_linear_daily_ignores_vod_and_vod_job_normalizes_it(project_env, monkeypatch):
    monkeypatch.setattr(pipeline, "DEFAULT_CATALOG_PERSIST_VOD", False)
    monkeypatch.setattr(pipeline, "DEFAULT_MERGE_SPLIT_VOD", True)
    monkeypatch.setenv("IPTV_DAILY_VOD", "0")
    _raw("a", LIVE.format(n=1) + MOVIE.format(n=1) + MOVIE.format(n=2))
    vod_current = pipeline.CURRENT_DIR / "vod-normalized.m3u"
    # Inventário da semana anterior: o daily linear não pode tocá-lo.
    vod_current.write_text("#EXTM3U\n# inventario anterior\n", encoding="utf-8")

    with pipeline.pipeline_run():
        pipeline.merge_playlists()
        daily = pipeline.normalize_playlist()

    assert daily["scope"] == "linear"
    # Só o master entra: o VOD separado no merge fica de fora.
    assert daily["entries_in"] == 1
    assert daily["vod_entries"] == 0
    assert daily["vod_input"] == ""
    assert _urls(pipeline.CURRENT_DIR / "normalized.m3u") == [
        "https://live1.example/canal.m3u8"
    ]
    assert vod_current.read_text(encoding="utf-8") == "#EXTM3U\n# inventario anterior\n"
    report_dir = pipeline.REPORTS_DIR / pipeline.report_date_str()
    assert not (
        pipeline.NORMALIZED_DIR / pipeline.report_date_str() / "vod-normalized.m3u"
    ).exists()

    normalized_before = (pipeline.CURRENT_DIR / "normalized.m3u").read_text(
        encoding="utf-8"
    )
    with pipeline.pipeline_run():
        weekly = pipeline.normalize_playlist(scope="vod")

    assert weekly["scope"] == "vod"
    assert weekly["entries_in"] == 2
    assert weekly["entries_out"] == 0
    assert _urls(vod_current) == [
        "https://vod.example/movie/u/p/1.mp4",
        "https://vod.example/movie/u/p/2.mp4",
    ]
    # O normalize do VOD não reescreve os lineares nem o relatório do daily.
    assert (pipeline.CURRENT_DIR / "normalized.m3u").read_text(
        encoding="utf-8"
    ) == normalized_before
    assert json.loads((report_dir / "normalize.json").read_text())["scope"] == "linear"
    assert json.loads((report_dir / "normalize-vod.json").read_text())["scope"] == "vod"


def test_default_daily_keeps_vod_and_scope_is_validated(project_env, monkeypatch):
    monkeypatch.delenv("IPTV_DAILY_VOD", raising=False)
    assert pipeline.daily_includes_vod() is True
    monkeypatch.setenv("IPTV_DAILY_VOD", "off")
    assert pipeline.daily_includes_vod() is False
    (pipeline.CURRENT_DIR / "master.m3u").write_text(
        "#EXTM3U\n" + LIVE.format(n=1), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="scope"):
        pipeline.normalize_playlist(scope="tudo")


def test_linear_publish_hands_vod_merged_to_current(tmp_path):
    snapshot = tmp_path / "staging"
    snapshot.mkdir()
    for name in ("normalized.m3u", pipeline.VOD_MERGED_NAME, "vod-normalized.m3u"):
        (snapshot / name).write_text(f"#EXTM3U\n# {name} novo\n", encoding="utf-8")
    legacy = tmp_path / "current"
    legacy.mkdir()
    (legacy / "vod-normalized.m3u").write_text(
        "#EXTM3U\n# inventario\n", encoding="utf-8"
    )

    pipeline.sync_legacy_current(snapshot, legacy, include_vod=False)

    assert (
        (legacy / pipeline.VOD_MERGED_NAME)
        .read_text(encoding="utf-8")
        .endswith("novo\n")
    )
    assert (legacy / "vod-normalized.m3u").read_text(
        encoding="utf-8"
    ) == "#EXTM3U\n# inventario\n"

    pipeline.sync_legacy_current(snapshot, legacy)
    assert (
        (legacy / "vod-normalized.m3u").read_text(encoding="utf-8").endswith("novo\n")
    )
