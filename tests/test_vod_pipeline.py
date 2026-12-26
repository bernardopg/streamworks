"""Contratos do pipeline separado de filmes e séries."""

from __future__ import annotations

import json
from pathlib import Path

import iptv_ops
import iptv_pipeline as pipeline
from iptv_catalog import classify_category
from iptv_pipeline import Entry, normalize_playlist, partition_normalized_media
from iptv_vod import build_vod_database, classify_vod, extract_vod_metadata
from iptv_vod_catalog import VodCatalog


def _entry(
    url: str,
    *,
    title: str = "Título",
    source: str = "fixture",
    group: str = "Teste",
    attrs: dict[str, str] | None = None,
) -> Entry:
    return Entry(
        source=source,
        source_url="https://source.example/list.m3u",
        source_group="country/br/test",
        source_notes="",
        url=url,
        title=title,
        attrs={"group-title": group, **(attrs or {})},
    )


def test_classify_vod_uses_structural_signals_without_stealing_linear_channels() -> (
    None
):
    assert (
        classify_vod(_entry("https://cdn.example/series/u/p/show/S01E02.mp4")).kind
        == "series"
    )
    assert (
        classify_vod(_entry("https://cdn.example/movie/u/p/film.mkv")).kind == "movie"
    )
    assert (
        classify_vod(
            _entry("https://cdn.example/files/show.S02E07.mp4", title="Show S02E07")
        ).kind
        == "series"
    )
    assert (
        classify_vod(
            _entry(
                "https://linear.example/universal.m3u8",
                title="Universal TV Séries",
                group="Filmes e Séries",
            )
        )
        is None
    )
    assert (
        classify_vod(
            _entry(
                "https://linear.example/cine.m3u8",
                source="cat-iptvorg-movies",
                group="Movies",
            )
        )
        is None
    )


def test_partition_normalized_media_adds_stable_vod_metadata() -> None:
    live = _entry("https://linear.example/channel.m3u8", title="Canal")
    episode = _entry(
        "https://vod.example/series/u/p/show/S01E01.mp4",
        title="Show S01E01",
        group="Catálogo antigo",
    )
    movie = _entry("https://vod.example/movie/u/p/film.mp4", title="Filme 2025")

    streams, vod, stats = partition_normalized_media([live, episode, movie])

    assert streams == [live]
    assert vod == [episode, movie]
    assert stats["by_kind"] == {"movie": 1, "series": 1}
    assert episode.attrs["group-title"] == "VOD · Séries"
    assert episode.attrs["iptv-group-raw"] == "Catálogo antigo"
    assert episode.attrs["iptv-content-kind"] == "vod"
    assert movie.attrs["iptv-vod-kind"] == "movie"
    assert (
        classify_category(
            movie.title, movie.attrs, movie.source_group, movie.source
        ).content_kind
        == "vod"
    )


def test_normalize_writes_independent_stream_and_vod_inputs(project_env) -> None:
    master = project_env["current"] / "master.m3u"
    master.write_text(
        """#EXTM3U
#EXTINF:-1 group-title="TV",Canal linear
https://linear.example/channel.m3u8
#EXTINF:-1 group-title="Catálogo",Filme
https://media.example/movie/u/p/film.mp4
#EXTINF:-1 group-title="Catálogo",Show S01E01
https://media.example/series/u/p/show/S01E01.mp4
""",
        encoding="utf-8",
    )

    report = normalize_playlist(master)

    stream_text = (project_env["current"] / "normalized.m3u").read_text(
        encoding="utf-8"
    )
    vod_text = (project_env["current"] / "vod-normalized.m3u").read_text(
        encoding="utf-8"
    )
    assert "channel.m3u8" in stream_text
    assert "/movie/" not in stream_text
    assert "/series/" not in stream_text
    assert "/movie/" in vod_text
    assert "/series/" in vod_text
    assert report["entries_out"] == 1
    assert report["vod_entries"] == 2
    assert report["entries_out_total"] == 3


def test_validate_vod_uses_isolated_workspace_and_promotes_vod_playlist(
    project_env, monkeypatch
) -> None:
    source = project_env["current"] / "vod-normalized.m3u"
    source.write_text("#EXTM3U\n", encoding="utf-8")
    original_current = pipeline.CURRENT_DIR
    original_cache_path = pipeline.VALIDATION_CACHE_PATH
    original_policy = pipeline.DEFAULT_CACHE_POLICY
    observed: dict[str, object] = {}

    def fake_validate(input_file, **kwargs):
        observed["input"] = input_file
        observed["kwargs"] = kwargs
        observed["active_probe"] = pipeline.DEFAULT_ACTIVE_PROBE
        observed["cache_path"] = pipeline.VALIDATION_CACHE_PATH
        observed["policy"] = pipeline.DEFAULT_CACHE_POLICY
        pipeline.CURRENT_DIR.mkdir(parents=True, exist_ok=True)
        (pipeline.CURRENT_DIR / "functional.m3u").write_text(
            "#EXTM3U\nhttps://vod.example/movie.mp4\n", encoding="utf-8"
        )
        day = pipeline.today_str()
        report_dir = pipeline.REPORTS_DIR / day
        report_dir.mkdir(parents=True, exist_ok=True)
        (report_dir / "validation.json").write_text("{}", encoding="utf-8")
        dated = pipeline.VALIDATED_DIR / day
        dated.mkdir(parents=True, exist_ok=True)
        (dated / "functional.m3u").write_text("#EXTM3U\n", encoding="utf-8")
        return {"today": day, "valid": 1, "total_checked": 1}

    monkeypatch.setattr(pipeline, "validate_playlist", fake_validate)

    report = pipeline.validate_vod_playlist(source, workers=7)

    assert pipeline.CURRENT_DIR == original_current
    # Cache e TTL próprios durante o VOD, restaurados depois.
    assert observed["cache_path"] == pipeline.VOD_VALIDATION_CACHE_PATH
    assert pipeline.VALIDATION_CACHE_PATH == original_cache_path
    assert observed["policy"].valid_http == pipeline.DEFAULT_VOD_CACHE_TTL_VALID
    assert observed["policy"].valid_hls == pipeline.DEFAULT_VOD_CACHE_TTL_VALID
    assert (
        observed["policy"].valid_tokenized
        == pipeline.DEFAULT_CACHE_POLICY.valid_tokenized
    )
    assert pipeline.DEFAULT_CACHE_POLICY == original_policy
    assert observed["input"] == source.resolve()
    assert observed["active_probe"] is False
    assert observed["kwargs"]["include_auxiliary"] is False
    assert (project_env["current"] / "vod.m3u").is_file()
    assert (project_env["current"] / "vod.db").is_file()
    assert (project_env["current"].parent / "vod-current.json").is_file()
    assert report["validation_kind"] == "vod"
    assert Path(report["archive_output"]).is_file()
    on_disk = json.loads(
        (
            project_env["data"]
            / "vod-reports"
            / pipeline.today_str()
            / "validation.json"
        ).read_text(encoding="utf-8")
    )
    assert on_disk["validation_kind"] == "vod"
    assert on_disk["output"].endswith("/vod.m3u")


def test_validate_vod_requires_intermediate_and_tolerates_enrich_failure(
    project_env, monkeypatch
) -> None:
    source = project_env["current"] / "vod-normalized.m3u"
    source.write_text("#EXTM3U\n", encoding="utf-8")
    monkeypatch.setattr(
        pipeline, "validate_playlist", lambda _input, **_kw: {"today": "2026-11-14"}
    )
    try:
        pipeline.validate_vod_playlist(source)
    except RuntimeError as exc:
        assert "functional.m3u intermediário" in str(exc)
    else:  # pragma: no cover - contrato
        raise AssertionError("esperava RuntimeError sem functional.m3u")

    def fake_validate(_input, **_kwargs):
        (pipeline.CURRENT_DIR / "functional.m3u").write_text(
            "#EXTM3U\nhttps://vod.example/movie.mp4\n", encoding="utf-8"
        )
        report_dir = pipeline.REPORTS_DIR / "2026-11-14"
        report_dir.mkdir(parents=True, exist_ok=True)
        (report_dir / "validation.json").write_text("{", encoding="utf-8")
        return {"today": "2026-11-14", "valid": 1}

    def broken_enrich(*_args, **_kwargs):
        raise TimeoutError("tmdb fora")

    logs: list[str] = []
    monkeypatch.setattr(pipeline, "validate_playlist", fake_validate)
    monkeypatch.setattr(pipeline, "enrich_from_env", broken_enrich)
    monkeypatch.setattr(
        pipeline, "feedback", lambda message, **_kw: logs.append(message)
    )
    monkeypatch.setenv("STREAMWORKS_RUN_ID", "vod-fixo")
    report = pipeline.validate_vod_playlist(source)
    assert report["snapshot"]["run_id"] == "vod-fixo"
    assert any("vod-enrich ignorado" in line for line in logs)
    on_disk = json.loads(
        (
            project_env["data"] / "vod-reports" / "2026-11-14" / "validation.json"
        ).read_text(encoding="utf-8")
    )
    assert on_disk["validation_kind"] == "vod"


def test_vod_metadata_and_sqlite_catalog_group_series(tmp_path: Path) -> None:
    episodes = [
        _entry(
            f"https://vod.example/series/show/S01E0{number}.mp4",
            title=f"Minha Série S01E0{number}",
            group="SERIE",
            attrs={"iptv-vod-kind": "series", "tvg-country": "BR"},
        )
        for number in (1, 2)
    ]
    movie = _entry(
        "https://vod.example/movie/film.mp4",
        title="Meu Filme (2025) FHD",
        attrs={"iptv-vod-kind": "movie", "tvg-country": "PT"},
    )
    metadata = extract_vod_metadata(episodes[0])
    assert (
        metadata.kind,
        metadata.series_title,
        metadata.season,
        metadata.episode,
    ) == (
        "episode",
        "Minha Série",
        1,
        1,
    )

    database = tmp_path / "vod.db"
    report = build_vod_database([*episodes, movie], database, run_id="vod-run")
    assert report == {
        "schema_version": 3,
        "movies": 1,
        "series": 1,
        "recordings": 0,
        "episodes": 2,
        "total": 3,
        "titles": 1,
        "distinct_series": 1,
        "output": str(database),
    }

    catalog = VodCatalog(tmp_path / "missing-pointer.json", database)
    assert catalog.summary()["available"] is True
    assert catalog.movies()["items"][0]["title"] == "Meu Filme (2025) FHD"
    series = catalog.series()["items"][0]
    detail = catalog.episodes(series["id"])
    assert [item["episode"] for item in detail["items"]] == [1, 2]


def test_recorded_program_is_distinct_from_movies() -> None:
    entry = _entry(
        "https://vod.example/files/jornal-de-ontem.mp4",
        title="Jornal de ontem",
        group="Programas gravados",
    )
    result = classify_vod(entry)
    assert result is not None
    assert result.kind == "recording"
    entry.attrs["iptv-vod-kind"] = result.kind
    assert extract_vod_metadata(entry).kind == "recording"


def test_episode_abbreviation_is_classified_as_series() -> None:
    result = classify_vod(
        _entry(
            "https://vod.example/files/assimquefunciona01.mp4",
            title="Assim que funciona ep01",
        )
    )
    assert result is not None
    assert result.kind == "series"


def test_both_shipped_parsers_expose_vod_command() -> None:
    assert iptv_ops.build_parser().parse_args(["vod", "--limit", "2"]).limit == 2
    assert pipeline.build_parser().parse_args(["vod", "--limit", "3"]).limit == 3


def test_classify_vod_declared_kind_short_circuits() -> None:
    result = classify_vod(
        _entry("https://cdn.example/files/x.mp4", attrs={"type": "movie"})
    )
    assert result is not None
    assert (result.kind, result.reason) == ("movie", "declared")


def test_classify_vod_source_vod_marker_wins_over_default_kind() -> None:
    result = classify_vod(
        _entry(
            "https://cdn.example/files/random.mp4",
            title="Random Show",
            source="feed-vod-1",
        )
    )
    assert result is not None
    assert result.reason == "source-vod"


def test_classify_vod_static_video_movie_label() -> None:
    result = classify_vod(
        _entry(
            "https://cdn.example/files/aventura.mp4",
            title="Grande Filme de Aventura",
            group="Cinema",
        )
    )
    assert result is not None
    assert (result.kind, result.reason) == ("movie", "static-video")


def test_quality_labels_cover_4k_hd_and_sd() -> None:
    assert extract_vod_metadata(_entry("x.mp4", title="Filme UHD")).quality == "4K"
    assert extract_vod_metadata(_entry("x.mp4", title="Filme 720p")).quality == "HD"
    assert extract_vod_metadata(_entry("x.mp4", title="Filme SD")).quality == "SD"


def test_series_metadata_falls_back_to_group_without_episode_match() -> None:
    metadata = extract_vod_metadata(
        _entry(
            "https://vod.example/series/show.mp4",
            title="Grande Série Sem Episodio",
            attrs={"type": "series", "iptv-group-raw": "Comédia Nacional"},
        )
    )
    assert metadata.kind == "episode"
    assert metadata.season is None
    assert metadata.episode is None
    assert metadata.series_title == "Comédia Nacional"


def test_genre_prefixed_with_vod_marker_is_normalized() -> None:
    metadata = extract_vod_metadata(
        _entry(
            "https://vod.example/movie/film.mp4",
            title="Grande Aventura",
            attrs={"genre": "VOD · Ação"},
        )
    )
    assert metadata.kind == "movie"
    assert metadata.genre == "Filmes"


def test_build_vod_database_flushes_batch_at_flush_boundary(tmp_path: Path) -> None:
    entries = [
        _entry(f"https://vod.example/movie/film-{i}.mp4", title=f"Filme {i}")
        for i in range(2_000)
    ]
    database = tmp_path / "vod-batch.db"
    report = build_vod_database(entries, database, run_id="vod-batch-run")
    assert report["movies"] == 2_000
    assert report["total"] == 2_000


def _vod_pointer(path: Path, run_id: str, total: int) -> None:
    path.write_text(
        json.dumps({"run_id": run_id, "counts": {"total": total}}), encoding="utf-8"
    )


def test_vod_publish_gate_holds_repeated_drops_until_manual_release(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("IPTV_VOD_FORCE_PUBLISH", raising=False)
    pointer = tmp_path / "vod-current.json"
    state = tmp_path / "gate.json"

    # Sem snapshot publicado (ou pequeno demais) não há base de comparação.
    first = pipeline._vod_publish_gate(
        {"total": 10}, run_id="r0", pointer_path=pointer, state_path=state
    )
    assert first["held"] is False and first["reason"] == "no_baseline"
    _vod_pointer(pointer, "r0", 500)
    small = pipeline._vod_publish_gate(
        {"total": 10}, run_id="r1", pointer_path=pointer, state_path=state
    )
    assert small["reason"] == "no_baseline"

    _vod_pointer(pointer, "pub", 25_137)
    held = pipeline._vod_publish_gate(
        {"total": 5_544}, run_id="r2", pointer_path=pointer, state_path=state
    )
    assert held["held"] is True and held["reason"] == "drop_above_limit"
    assert held["drop_pct"] == 77.9
    saved = json.loads(state.read_text(encoding="utf-8"))
    assert saved["held_run_id"] == "r2" and saved["previous_run_id"] == "pub"

    # Repetir o mesmo run (retentativa) continua retido; outro run também fica retido.
    again = pipeline._vod_publish_gate(
        {"total": 5_544}, run_id="r2", pointer_path=pointer, state_path=state
    )
    assert again["held"] is True
    confirmed = pipeline._vod_publish_gate(
        {"total": 4_000}, run_id="r3", pointer_path=pointer, state_path=state
    )
    assert confirmed["held"] is True
    assert json.loads(state.read_text())["held_run_id"] == "r3"


def test_weekly_drop_and_cache_isolation(tmp_path, monkeypatch):
    pointer = tmp_path / "vod-current.json"
    _vod_pointer(pointer, "last", 562582)
    monkeypatch.delenv("IPTV_VOD_FORCE_PUBLISH", raising=False)
    result = pipeline._vod_publish_gate(
        {"total": 534675},
        run_id="new",
        pointer_path=pointer,
        state_path=tmp_path / "gate",
    )
    assert result["held"] is True
    monkeypatch.setattr(pipeline, "DATA_DIR", tmp_path)
    monkeypatch.setattr(
        pipeline, "VALIDATION_CACHE_PATH", pipeline.VOD_VALIDATION_CACHE_PATH
    )
    assert pipeline._cache_decay_path() == tmp_path / "vod_cache_host_decay.json"
    assert pipeline.DEFAULT_VOD_CACHE_TTL_VALID > 7 * 86400


def test_vod_publish_gate_recovery_clears_state_and_force_overrides(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("IPTV_VOD_FORCE_PUBLISH", raising=False)
    pointer = tmp_path / "vod-current.json"
    state = tmp_path / "gate.json"
    _vod_pointer(pointer, "pub", 20_000)
    assert pipeline._vod_publish_gate(
        {"total": 1_000}, run_id="r1", pointer_path=pointer, state_path=state
    )["held"]
    # A fonte voltou: dentro do limite publica e esquece a retenção pendente.
    back = pipeline._vod_publish_gate(
        {"total": 19_200}, run_id="r2", pointer_path=pointer, state_path=state
    )
    assert back["held"] is False and back["reason"] == "ok"
    assert back["drop_pct"] == 4.0
    assert not state.exists()

    # Retenção contra outro snapshot não conta como confirmação.
    pipeline._vod_publish_gate(
        {"total": 1_000}, run_id="r3", pointer_path=pointer, state_path=state
    )
    _vod_pointer(pointer, "manual", 20_000)
    other = pipeline._vod_publish_gate(
        {"total": 1_000}, run_id="r4", pointer_path=pointer, state_path=state
    )
    assert other["held"] is True

    monkeypatch.setenv("IPTV_VOD_FORCE_PUBLISH", "1")
    forced = pipeline._vod_publish_gate(
        {"total": 1_000}, run_id="r5", pointer_path=pointer, state_path=state
    )
    assert forced["held"] is False and forced["reason"] == "forced"
    assert not state.exists()


def test_validate_vod_keeps_previous_snapshot_when_publish_is_held(
    project_env, monkeypatch
) -> None:
    monkeypatch.delenv("IPTV_VOD_FORCE_PUBLISH", raising=False)
    source = project_env["current"] / "vod-normalized.m3u"
    source.write_text("#EXTM3U\n", encoding="utf-8")
    pointer = project_env["current"].parent / "vod-current.json"
    _vod_pointer(pointer, "publicado", 25_137)
    live_playlist = project_env["current"] / "vod.m3u"
    live_playlist.write_text("#EXTM3U\n# geração publicada\n", encoding="utf-8")

    def fake_validate(_input, **_kwargs):
        (pipeline.CURRENT_DIR / "functional.m3u").write_text(
            "#EXTM3U\nhttps://vod.example/movie.mp4\n", encoding="utf-8"
        )
        (pipeline.REPORTS_DIR / "2026-11-15").mkdir(parents=True, exist_ok=True)
        return {"today": "2026-11-15", "valid": 1}

    enriched: list[object] = []
    logs: list[str] = []
    monkeypatch.setattr(pipeline, "validate_playlist", fake_validate)
    monkeypatch.setattr(pipeline, "enrich_from_env", lambda *a, **k: enriched.append(a))
    monkeypatch.setattr(
        pipeline, "feedback", lambda message, **_kw: logs.append(message)
    )
    monkeypatch.setenv("STREAMWORKS_RUN_ID", "vod-retido")

    report = pipeline.validate_vod_playlist(source)

    assert report["snapshot"] is None
    assert report["publish_gate"]["held"] is True
    assert json.loads(pointer.read_text(encoding="utf-8"))["run_id"] == "publicado"
    assert "geração publicada" in live_playlist.read_text(encoding="utf-8")
    assert not (project_env["current"] / "vod.db").exists()
    assert enriched == []
    assert any("publicação RETIDA" in line for line in logs)
    on_disk = json.loads(
        (
            project_env["data"] / "vod-reports" / "2026-11-15" / "validation.json"
        ).read_text(encoding="utf-8")
    )
    assert on_disk["publish_gate"]["reason"] == "drop_above_limit"

    # Uma segunda falha não autoriza trocar os artefatos.
    monkeypatch.setenv("STREAMWORKS_RUN_ID", "vod-repetido")
    assert pipeline.validate_vod_playlist(source)["publish_gate"]["held"]
    assert "geração publicada" in live_playlist.read_text()
    monkeypatch.setenv("IPTV_VOD_FORCE_PUBLISH", "1")
    monkeypatch.setenv("STREAMWORKS_RUN_ID", "vod-confirmado")
    confirmed = pipeline.validate_vod_playlist(source)
    assert confirmed["publish_gate"]["reason"] == "forced"
    assert confirmed["snapshot"]["run_id"] == "vod-confirmado"
    counts = json.loads(pointer.read_text())["counts"]
    assert counts["distinct_series"] == 0
    assert counts["distinct_titles"] == counts["titles"] == 1
    assert any("URLs" in line and "títulos" in line for line in logs)
    assert (project_env["current"] / "vod.db").is_file()


def test_vod_gate_legacy_snapshot_counts_titles_and_warns_about_copies(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("IPTV_VOD_FORCE_PUBLISH", raising=False)
    snapshot = tmp_path / "vod-snapshots" / "old"
    snapshot.mkdir(parents=True)
    database = snapshot / "vod.db"
    movies = [
        _entry(f"https://vod.example/movie/{i}.mp4", title="Filme Azul (2025)")
        for i in range(2)
    ]
    episodes = [
        _entry(
            f"https://vod.example/series/show/S01E0{i}.mp4",
            title=f"Minha Série S01E0{i}",
            group="SERIE",
        )
        for i in (1, 2)
    ]
    old = build_vod_database(movies + episodes, database, run_id="old")
    pointer = tmp_path / "vod-current.json"
    pointer.write_text(
        json.dumps(
            {
                "run_id": "old",
                "counts": {"total": old["total"], "titles": old["titles"]},
            }
        )
    )
    new = build_vod_database(
        [movies[0], episodes[0]], tmp_path / "new.db", run_id="new"
    )

    def gate():
        return pipeline._vod_publish_gate(
            new,
            run_id="new",
            pointer_path=pointer,
            state_path=tmp_path / "gate",
            min_previous=4,
        )

    result = gate()
    assert not result["held"]
    assert result["previous_titles"] == result["current_titles"] == 2
    assert result["url_drop_pct"] == 50
    assert "redundância" in result["warning"]
    database.write_bytes(b"ilegivel")
    fallback = gate()
    assert fallback["held"] and fallback["metric"] == "urls"
    assert fallback["previous_titles"] is None
    database.unlink()
    assert gate()["held"]
    assert not database.exists()


def test_vod_gate_protects_each_kind_and_allows_manual_release(tmp_path, monkeypatch):
    monkeypatch.delenv("IPTV_VOD_FORCE_PUBLISH", raising=False)
    pointer = tmp_path / "vod-current.json"
    pointer.write_text(
        json.dumps(
            {
                "run_id": "old",
                "counts": {"total": 2000, "titles": 900, "distinct_series": 100},
            }
        )
    )

    def gate(movies, series):
        return pipeline._vod_publish_gate(
            {"total": 2000, "titles": movies, "distinct_series": series},
            run_id="new",
            pointer_path=pointer,
            state_path=tmp_path / "gate",
            max_drop_pct=4,
        )

    assert not gate(864, 96)["held"]
    assert gate(850, 100)["held"]
    loss = gate(905, 95)
    assert loss["held"] and loss["metric"] == "series"
    assert loss["drop_pct"] == 5 and loss["url_drop_pct"] == 0
    monkeypatch.setenv("IPTV_VOD_FORCE_PUBLISH", "1")
    forced = gate(905, 95)
    assert not forced["held"] and forced["reason"] == "forced"
    assert not (tmp_path / "gate").exists()
