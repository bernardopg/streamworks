"""Ramos de borda do pipeline: configuração, proxy, cache e ciclo de run."""

from __future__ import annotations

import json
import os
import runpy
import sqlite3
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import iptv_pipeline as pipeline
from iptv_catalog import PipelineRun


@pytest.fixture
def feedback_log(monkeypatch):
    messages: list[tuple[str, str]] = []
    monkeypatch.setattr(
        pipeline,
        "feedback",
        lambda message, level="info", **_kw: messages.append((level, message)),
    )
    return messages


# --- Configuração do módulo ------------------------------------------------------


def test_invalid_numeric_environment_falls_back_to_defaults(monkeypatch):
    monkeypatch.setenv("IPTV_CACHE_REVALIDATE_SAMPLE_PCT", "cinco")
    monkeypatch.setenv("IPTV_FULL_MAX_TRANSIENT_PCT", "vinte")
    namespace = runpy.run_path(pipeline.__file__, run_name="iptv_pipeline_probe")
    assert namespace["DEFAULT_CACHE_REVALIDATE_SAMPLE_PCT"] == 5.0
    assert namespace["DEFAULT_FULL_MAX_TRANSIENT_PCT"] == 20.0


def test_module_main_guard_prints_help(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["iptv_pipeline.py", "--help"])
    with pytest.raises(SystemExit) as exc:
        runpy.run_path(pipeline.__file__, run_name="__main__")
    assert exc.value.code == 0
    assert "usage" in capsys.readouterr().out.lower()


# --- Proxy -----------------------------------------------------------------------


def test_socks_connection_keeps_default_timeout(monkeypatch):
    events: list[tuple] = []

    class FakeSocket:
        def set_proxy(self, *args, **kwargs):
            events.append(("proxy", args))

        def settimeout(self, timeout):
            events.append(("timeout", timeout))

        def connect(self, address):
            events.append(("connect", address))

    monkeypatch.setitem(
        sys.modules,
        "socks",
        SimpleNamespace(SOCKS5=5, SOCKS4=4, socksocket=FakeSocket),
    )
    monkeypatch.setattr(pipeline, "_SOCKET_PATCHED", False)
    monkeypatch.setattr(pipeline, "_socks_settings", lambda: (4, "proxy.test", 1080))
    monkeypatch.setattr(pipeline, "_is_no_proxy_host", lambda _host: False)
    monkeypatch.setattr(
        pipeline.socket, "create_connection", pipeline.socket.create_connection
    )
    pipeline._install_socks_patch()
    pipeline.socket.create_connection(("public.test", 443))
    assert events == [
        ("proxy", (4, "proxy.test", 1080)),
        ("connect", ("public.test", 443)),
    ]


def test_urllib_opener_routes_https_connect_proxy(monkeypatch):
    handlers: list[object] = []
    monkeypatch.setattr(pipeline, "_HTTP_PROXY", "")
    monkeypatch.setattr(pipeline, "_HTTPS_PROXY", "http://proxy.test:3128")
    monkeypatch.setattr(pipeline, "_NO_PROXY", "")
    monkeypatch.setattr(
        pipeline, "build_opener", lambda handler: handlers.append(handler) or "opener"
    )
    assert pipeline._build_urllib_opener() == "opener"
    assert handlers[0].proxies == {"https": "http://proxy.test:3128"}


# --- Cache de validação ----------------------------------------------------------


def test_cache_open_failure_reports_context(tmp_path):
    with pytest.raises(RuntimeError, match="falha ao abrir cache SQLite"):
        pipeline.ValidationCache(path=tmp_path, ttl=60)


def test_cache_migrates_legacy_columns_and_keeps_non_auth_at_sign(tmp_path):
    path = tmp_path / "cache.db"
    url = "https://cdn.example/canal@hd/index.m3u8"
    connection = sqlite3.connect(path)
    connection.execute(
        "CREATE TABLE stream_cache(url TEXT PRIMARY KEY, ok INTEGER NOT NULL, "
        "detail TEXT NOT NULL, checked_at REAL NOT NULL)"
    )
    connection.execute(
        "INSERT INTO stream_cache VALUES(?, 1, 'ok', ?)", (url, time.time())
    )
    connection.commit()
    connection.close()

    cache = pipeline.ValidationCache(path=path, ttl=3600)
    connection = sqlite3.connect(path)
    try:
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(stream_cache)")
        }
        rows = connection.execute("SELECT url FROM stream_cache").fetchall()
    finally:
        connection.close()
    assert {"expires_at", "latency_ms", "cache_key", "fail_count"} <= columns
    assert rows == [(url,)]
    assert url in cache.get_many([url])


def test_disabled_cache_short_circuits_without_database(tmp_path):
    path = tmp_path / "cache.db"
    cache = pipeline.ValidationCache(path=path, ttl=0)
    cache.set_many([("https://a.example/x.ts", True, "ok", 10.0)])
    assert cache.get_many(["https://a.example/x.ts"]) == {}
    assert cache.purge_expired() == 0
    assert not path.exists()


def test_cache_without_hosts_to_shorten(tmp_path):
    cache = pipeline.ValidationCache(path=tmp_path / "cache.db", ttl=60)
    assert cache.shorten_valid_hosts(set(), 10) == 0


def test_cache_backoff_disabled_keeps_base_ttl(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "DEFAULT_CACHE_BACKOFF", False)
    path = tmp_path / "cache.db"
    cache = pipeline.ValidationCache(path=path, ttl=100)
    url = "https://a.example/x.ts"
    before = time.time()
    cache.set_many([(url, False, "http 404", None)])
    cache.set_many([(url, False, "http 404", None)])
    connection = sqlite3.connect(path)
    try:
        fail_count, expires_at = connection.execute(
            "SELECT fail_count, expires_at FROM stream_cache"
        ).fetchone()
    finally:
        connection.close()
    # Sem backoff o contador não é herdado e o TTL não escala.
    assert fail_count == 1
    assert expires_at < before + 150


# --- Ciclo de run ----------------------------------------------------------------


def test_pipeline_run_honours_requested_run_id(project_env, monkeypatch):
    monkeypatch.setenv("STREAMWORKS_RUN_ID", "run-externo")
    monkeypatch.setenv("IPTV_CATALOG_MODE", "off")
    with pipeline.pipeline_run(PipelineRun.create([])) as run:
        assert run.run_id == "run-externo"
        assert pipeline.current_pipeline_run() is run


def test_broken_catalog_never_breaks_run_lifecycle(project_env, feedback_log):
    (project_env["data"] / "catalog.db").write_bytes(b"isto nao e sqlite" * 64)
    with pipeline.pipeline_run(PipelineRun.create([])):
        pass
    warnings = [message for level, message in feedback_log if level == "warn"]
    assert any("fechar runs órfãos" in message for message in warnings)
    assert any("finalizar run" in message for message in warnings)


def test_run_metadata_is_not_attached_outside_a_run():
    report: dict = {"stage": "isolado"}
    assert pipeline.attach_run_metadata(report) == {"stage": "isolado"}


# --- Publicação legada, cofre e quarentena --------------------------------------


def test_legacy_current_receives_profiles_for_the_first_time(tmp_path):
    snapshot = tmp_path / "snapshot"
    (snapshot / "profiles").mkdir(parents=True)
    (snapshot / "profiles" / "kodi.m3u").write_text("#EXTM3U\n", encoding="utf-8")
    legacy = tmp_path / "current"
    legacy.mkdir()
    pipeline.sync_legacy_current(snapshot, legacy)
    assert (legacy / "profiles" / "kodi.m3u").read_text(encoding="utf-8") == (
        "#EXTM3U\n"
    )


def test_vault_release_keeps_other_origins(project_env):
    vault = pipeline.stream_vault_playlist_path()
    vault.parent.mkdir(parents=True)
    entries = [
        pipeline.Entry(
            origin,
            "",
            "g",
            "",
            f"http://{origin}.example/1.m3u8",
            origin,
            attrs={"iptv-vault-origin": origin},
        )
        for origin in ("fraca", "outra")
    ]
    pipeline.write_playlist(vault, entries, "Vault", "teste")
    assert pipeline.release_sources_from_vault(["fraca"]) == 1
    remaining = [
        entry.attrs["iptv-vault-origin"] for entry in pipeline.iter_playlist_file(vault)
    ]
    assert remaining == ["outra"]


def test_vault_wake_by_host_without_catalog(project_env):
    assert pipeline.stream_vault_wake(host="nenhum.example") == 0


def test_vault_seed_counts_stream_ok_once_per_run(project_env):
    from test_stream_vault import _catalog_history

    # Duas variantes (com e sem credencial) do mesmo stream no mesmo run: a
    # chave do cofre descarta a credencial, e um ok basta para o stream contar
    # como funcional mesmo com a outra variante reprovada depois.
    _catalog_history(
        project_env,
        [
            ("http://u:p@dup.example/a.m3u8", "s", [True]),
            ("http://dup.example/a.m3u8", "s", [False]),
        ],
    )
    seeded = pipeline.stream_vault_seed(runs=1)
    assert seeded["states"].get("rejeito", 0) == 0


def test_quarantine_without_matching_line_changes_nothing(project_env):
    from test_stream_vault import _quarantine_setup

    suggestion = _quarantine_setup(project_env)
    suggestion["line"] = "fraca|https://outra.example/l.m3u|country/br|BR"
    sources = project_env["config"] / "sources.txt"
    before = sources.read_text(encoding="utf-8")
    assert pipeline.apply_quarantine([suggestion], date="2026-09-23") == 0
    assert sources.read_text(encoding="utf-8") == before


def test_revival_without_matching_line_changes_nothing(project_env):
    sources = project_env["config"] / "sources.txt"
    sources.write_text("# a|https://a.example/l.m3u|g|n\n", encoding="utf-8")
    assert pipeline.apply_revival([{"line": "# b|https://b.example|g|n"}]) == 0
    assert sources.read_text(encoding="utf-8") == "# a|https://a.example/l.m3u|g|n\n"


def test_reliability_honours_minimum_sample(project_env, monkeypatch):
    from test_stream_vault import _catalog_history

    _catalog_history(project_env, [("http://a.example/1.m3u8", "a", [True, False])])
    assert pipeline.source_reliability(runs=2, min_total=1)
    assert pipeline.source_reliability(runs=2, min_total=5) == []

    monkeypatch.setattr(
        pipeline,
        "source_reliability",
        lambda runs: [{"runs_seen": 1, "uptime_pct": 0.0, "trend_pp": 0.0}],
    )
    assert pipeline.suggest_quarantine_trend(min_runs=4) == []


def test_collapsed_hosts_skip_blocked_small_and_blank_hosts(project_env, monkeypatch):
    from test_ops_hardening import _seed_collapse_catalog

    _seed_collapse_catalog(
        project_env["data"],
        {
            "bloqueado.example": {1: 30, 2: 30, 3: 2, 4: 2},
            "pequeno.example": {1: 3, 2: 3, 3: 1, 4: 1},
            ".": {1: 30, 2: 30, 3: 2, 4: 2},
        },
    )
    monkeypatch.setattr(
        pipeline, "load_blocked_hosts", lambda **_kw: {"bloqueado.example"}
    )
    assert (
        pipeline.suggest_collapsed_hosts(
            runs=2, floor=5, drop_pct=90.0, baseline_runs=10, min_peak=20
        )
        == []
    )


def test_expired_comment_only_line_is_dropped(project_env):
    blocked = project_env["config"] / "blocked_hosts.txt"
    blocked.write_text(
        "# nota antiga expira 2020-01-01\nfica.example\n", encoding="utf-8"
    )
    assert pipeline.expire_blocked_hosts(today="2026-01-01") == []
    assert blocked.read_text(encoding="utf-8") == "fica.example\n"


def test_host_concentration_ignores_bad_state_and_stable_hosts(project_env):
    functional = project_env["current"] / "functional.m3u"
    functional.write_text(
        "#EXTM3U\n" + "".join(f"http://a.example/{n}\n" for n in range(10)),
        encoding="utf-8",
    )
    state = project_env["data"] / "host_counts.json"
    state.write_text('["formato antigo"]', encoding="utf-8")
    assert pipeline.host_concentration_alerts() == []
    # Host grande o bastante para ser vigiado e sem queda: nenhum alerta.
    state.write_text('{"a.example": 10}', encoding="utf-8")
    assert pipeline.host_concentration_alerts(min_streams=5) == []
    # Mesma medição com queda de 50%: o alerta aparece.
    state.write_text('{"a.example": 20}', encoding="utf-8")
    alerts = pipeline.host_concentration_alerts(min_streams=5)
    assert len(alerts) == 1 and "a.example" in alerts[0]


def test_fetch_specs_deduplicate_repeated_urls(project_env):
    (project_env["config"] / "sources.txt").write_text(
        "a|https://a.example/l.m3u|g|n\nb|https://a.example/l.m3u|g|n\n",
        encoding="utf-8",
    )
    specs = pipeline.load_all_fetch_specs()
    assert [spec.name for spec in specs] == ["a"]


def test_urllib_download_sends_basic_auth(monkeypatch, tmp_path):
    from test_pipeline_formats_network import Response

    seen = []

    def open_url(request, timeout):
        seen.append(request)
        return Response(b"#EXTM3U\n")

    monkeypatch.setattr(pipeline.shutil, "which", lambda _name: None)
    monkeypatch.setattr(pipeline, "_build_urllib_opener", lambda: None)
    monkeypatch.setattr(pipeline, "urlopen", open_url)
    ok, _detail, size = pipeline.download_file(
        "https://user:pass@lista.example/l.m3u", tmp_path / "l.m3u"
    )
    assert ok and size == 8
    assert seen[0].get_header("Authorization").startswith("Basic ")


def test_epg_validation_rejects_bad_config_and_bad_backoff_state(
    project_env, monkeypatch
):
    monkeypatch.setattr(
        pipeline,
        "load_epg_specs",
        lambda: [pipeline.SourceSpec("ruim", "ftp://epg.example/g.xml", "epg", "", "")],
    )
    (project_env["data"] / "epg-validation-backoff.json").write_text(
        '{"sources": ["formato antigo"]}', encoding="utf-8"
    )
    monkeypatch.setattr(
        pipeline, "download_file", lambda *_a, **_k: pytest.fail("não baixa")
    )
    report = pipeline.validate_epg_sources(timeout=1, workers=1)
    assert report["invalid"] == 1
    assert report["results"][0]["detail"].startswith("config_esquema_invalido")


# --- Parser, Pluto e discovery ----------------------------------------------------


def test_parser_reports_progress_and_resets_orphan_metadata(tmp_path, monkeypatch):
    seen: list[str] = []
    monkeypatch.setattr(
        pipeline, "feedback", lambda message, **_kw: seen.append(message)
    )
    monkeypatch.setattr(pipeline, "_PARSE_PROGRESS_EVERY", 1)
    path = tmp_path / "lista.m3u"
    path.write_text(
        "#EXTM3U\n#EXTINF:-1,Perdido\nlixo sem url\nhttps://a.example/canal.ts\n",
        encoding="utf-8",
    )
    entries = pipeline.parse_playlist_file(path)
    assert [entry.title for entry in entries] == ["canal.ts"]
    assert any("1 entradas lidas" in message for message in seen)
    streamed = list(pipeline._iter_m3u_file(path))
    assert [entry.title for entry in streamed] == ["canal.ts"]
    assert streamed[0].raw_extinf == ""


def test_xspf_tracks_with_partial_metadata(tmp_path):
    path = tmp_path / "lista.xspf"
    path.write_text(
        '<?xml version="1.0"?><playlist xmlns="http://xspf.org/ns/0/"><trackList>'
        "<track><location>https://a.example/1.ts</location><title>Um</title>"
        "<image>https://a.example/1.png</image></track>"
        "<track><location>https://a.example/2.ts</location>"
        "<creator>Dois</creator></track>"
        "</trackList></playlist>",
        encoding="utf-8",
    )
    source = pipeline.SourceSpec("x", str(path), "g")
    entries = pipeline.parse_xspf(path, source)
    assert entries[0].attrs == {"tvg-logo": "https://a.example/1.png"}
    assert entries[1].attrs == {"tvg-name": "Dois"}
    assert entries[1].title == "Dois"


def test_profile_host_filter_rejects_other_hosts():
    entry = pipeline.Entry("s", "", "g", "", "https://outro.example/1.ts", "Canal")
    assert not pipeline.profile_matches(entry, {"hosts": ["cdn.example"]})
    assert pipeline.profile_matches(entry, {"hosts": ["outro.example"]})


def test_pluto_requires_complete_boot(monkeypatch):
    monkeypatch.setattr(pipeline, "_pluto_boot", lambda: {"servers": {}})
    with pytest.raises(RuntimeError, match="pluto boot incompleto"):
        pipeline.fetch_fast_pluto()


def test_pluto_channel_without_logo_image(monkeypatch, tmp_path):
    monkeypatch.setattr(
        pipeline,
        "_pluto_boot",
        lambda: {
            "servers": {
                "stitcher": "https://st.example",
                "channels": "https://ch.example",
            },
            "sessionToken": "t",
            "stitcherParams": "country=BR",
        },
    )
    guide = [
        {
            "name": "Sem logo",
            "slug": "sem-logo",
            "stitched": {"path": "/c.m3u8"},
            "images": ["texto", {"type": "poster", "url": "https://img/p.png"}],
        }
    ]
    monkeypatch.setattr(pipeline, "http_text", lambda *_a, **_k: json.dumps(guide))
    result = pipeline.fetch_fast_pluto(out_root=tmp_path)
    text = Path(result["output"]).read_text(encoding="utf-8")
    assert 'tvg-logo=""' in text


def test_discover_seed_refreshes_stale_cache_even_if_cache_is_unwritable(
    tmp_path, monkeypatch
):
    seed = pipeline.SourceSpec("Seed", "https://seed.test/index.html", "g")
    out = tmp_path / "out"
    out.mkdir()
    cache = tmp_path / "cache"
    cache.mkdir()
    cache.joinpath("seed.html").write_text("velho", encoding="utf-8")
    cache.joinpath("seed.meta").write_text("0", encoding="utf-8")
    monkeypatch.setattr(pipeline, "_DISCOVER_CACHE_TTL", 60)
    monkeypatch.setattr(pipeline, "http_text", lambda *_a, **_k: "novo")
    real_write = Path.write_text

    def write_text(self, *args, **kwargs):
        if self.parent == cache:
            raise PermissionError("cache somente leitura")
        return real_write(self, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", write_text)
    assert pipeline._discover_fetch_seed(seed, ["seed.test"], out, cache)[1] == "novo"
    assert out.joinpath("seed.html").read_text(encoding="utf-8") == "novo"


def test_discovery_link_extraction_skips_non_playlist_hrefs_and_schemes():
    seed = pipeline.SourceSpec("seed", "https://seed.test/index.html", "g")
    page = '<a href="sobre.html">x</a><a href="ftp://seed.test/lista.m3u">y</a>'
    valid, raw = pipeline._discover_extract_links(seed, page, 10, [])
    assert valid == set()
    assert raw == 1


def test_crashing_seed_keeps_previous_candidates_without_duplicates(
    project_env, monkeypatch, feedback_log
):
    latest = project_env["data"] / "discovered" / "latest"
    latest.mkdir(parents=True)
    latest.joinpath("discovered_sources.txt").write_text(
        "disc_seed-a_001|https://old.test/a.m3u|group-a|seed=seed-a;host=old.test|fetch\n",
        encoding="utf-8",
    )
    crashing = pipeline.SourceSpec("seed-a", "https://seed-a.test", "group-a")
    healthy = pipeline.SourceSpec("seed-b", "https://seed-b.test", "group-b")
    monkeypatch.setattr(pipeline, "load_seed_specs", lambda: [healthy, crashing])
    monkeypatch.setattr(pipeline, "load_allowlist", lambda: [])

    def fetched(seed, *_args):
        if seed is crashing:
            raise ValueError("html inesperado")
        return seed, "https://old.test/a.m3u", None

    monkeypatch.setattr(pipeline, "_discover_fetch_seed", fetched)
    report = pipeline.discover_sources(workers=2)
    output = Path(report["output"]).read_text(encoding="utf-8")
    assert report["preserved_from_previous"] == 0
    assert output.count("https://old.test/a.m3u") == 1
    assert any(
        "seed-a falhou: ValueError: html inesperado" in message
        for _level, message in feedback_log
    )


# --- Fetch -----------------------------------------------------------------------


def test_dedup_keeps_unreadable_duplicate(tmp_path, monkeypatch):
    first = tmp_path / "a.m3u"
    second = tmp_path / "b.m3u"
    for path in (first, second):
        path.write_text("#EXTM3U\n", encoding="utf-8")
    manifest = [
        {"name": "a", "file": str(first), "detail": "", "status": "ok"},
        {"name": "b", "file": str(second), "detail": "", "status": "ok"},
    ]
    real_stat = Path.stat

    def stat(self, *args, **kwargs):
        if self.name == "b.m3u" and not kwargs and not args:
            raise PermissionError("sem acesso")
        return real_stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", stat)
    # No 3.11 ``Path.is_file`` passa por ``Path.stat`` e a falha vazaria antes
    # do hash; no 3.14 ele usa ``os.path.isfile``. Fixar o 3.14 nos dois deixa
    # o erro só no ``stat`` do perdedor, que é o ramo sob teste.
    monkeypatch.setattr(Path, "is_file", lambda self: os.path.isfile(self))
    stats = pipeline._dedup_fetch_manifest(manifest)
    assert stats["duplicate_files_skipped"] == 0
    assert stats["duplicate_groups"] == []
    # O perdedor ilegível fica no disco e segue apontando para o próprio arquivo.
    assert os.path.exists(second)
    assert manifest[1]["file"] == str(second)


def test_newest_cached_raw_skips_unreadable_days(project_env, monkeypatch):
    for day in ("2026-11-01", "2026-11-02"):
        target = project_env["raw"] / day / "g" / "fonte.m3u"
        target.parent.mkdir(parents=True)
        target.write_text("#EXTM3U\nhttps://a.example/1.ts\n", encoding="utf-8")
    real_is_file = Path.is_file

    def is_file(self):
        if "2026-11-02" in str(self) and self.name == "fonte.m3u":
            raise PermissionError("sem acesso")
        return real_is_file(self)

    monkeypatch.setattr(Path, "is_file", is_file)
    found = pipeline._newest_cached_raw("g", "fonte", "2026-12-01", respect_age=False)
    assert found is not None and "2026-11-01" in str(found)


def test_failed_mirror_falls_back_to_cached_raw(project_env, monkeypatch):
    cached = project_env["raw"] / "2026-11-30" / "g" / "fonte.m3u"
    cached.parent.mkdir(parents=True)
    cached.write_text("#EXTM3U\nhttps://a.example/1.ts\n", encoding="utf-8")
    monkeypatch.setattr(
        pipeline, "download_file", lambda *_a, **_k: (False, "mirror fora", 0)
    )
    spec = pipeline.SourceSpec(
        "fonte", "https://a.example/l.m3u", "g", mirror="https://m.example/l.m3u"
    )
    target = project_env["raw"] / "2026-12-01" / "g" / "fonte.m3u"
    recovered = pipeline._recover_failed_fetch(spec, target, "2026-12-01", 5)
    assert recovered is not None
    assert recovered["recovered_from"] == "2026-11-30"


def _identical_batch(*, jobs, **_kwargs):
    results = {}
    for job in jobs:
        job.target.parent.mkdir(parents=True, exist_ok=True)
        job.target.write_text("#EXTM3U\nhttps://s.example/1.ts\n", encoding="utf-8")
        results[job.key] = pipeline.HttpDownloadResult(
            job.key, True, 200, job.target.stat().st_size, "audio/x-mpegurl"
        )
    return results, {}


def _two_sources(monkeypatch):
    specs = [
        pipeline.SourceSpec("a", "https://a.example/l.m3u", "g"),
        pipeline.SourceSpec("b", "https://b.example/l.m3u", "g"),
    ]
    monkeypatch.setattr(pipeline, "load_all_fetch_specs", lambda: specs)
    monkeypatch.setattr(pipeline, "DEFAULT_ASYNC_HTTP", True)
    monkeypatch.setattr(pipeline, "socks_proxy_configured", lambda: False)
    monkeypatch.setattr(pipeline, "run_http_download_batch", _identical_batch)


def test_fetch_dedups_and_survives_catalog_failure(
    project_env, monkeypatch, feedback_log
):
    _two_sources(monkeypatch)

    def broken(*_args, **_kwargs):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(pipeline.CatalogStore, "record_fetch", broken)
    with pipeline.pipeline_run(PipelineRun.create([])):
        report = pipeline.fetch_sources(workers=1)
    assert (report["total"], report["ok"]) == (2, 2)
    messages = [message for _level, message in feedback_log]
    assert any("byte-idênticos removidos" in message for message in messages)
    assert any("nao foi possivel registrar fetch" in message for message in messages)


def test_fetch_without_dedup_backoff_or_catalog(project_env, monkeypatch, feedback_log):
    _two_sources(monkeypatch)
    monkeypatch.setenv("IPTV_FETCH_DEDUP_CONTENT", "0")
    monkeypatch.setenv("IPTV_CATALOG_MODE", "off")
    monkeypatch.setattr(pipeline, "DEFAULT_DISCOVER_FETCH_BACKOFF", False)
    pipeline.fetch_sources(workers=1)
    today = pipeline.report_date_str()
    files = sorted(path.name for path in (project_env["raw"] / today).rglob("*.m3u"))
    assert files == ["a.m3u", "b.m3u"]
    assert not any("byte-idênticos" in message for _level, message in feedback_log)
    # Com o catálogo desligado a proveniência do fetch não é gravada.
    assert not (project_env["data"] / "catalog.db").exists()


def test_fetch_refuses_symlinked_daily_raw(project_env, monkeypatch):
    _two_sources(monkeypatch)
    real = project_env["tmp"] / "fora"
    real.mkdir()
    (project_env["raw"] / pipeline.report_date_str()).symlink_to(real)
    with pytest.raises(RuntimeError, match="não pode ser symlink"):
        pipeline.fetch_sources(workers=1)


def test_ingest_signature_ignores_non_config_files(project_env):
    run = PipelineRun.create([])
    before = pipeline._ingest_signature(run)
    (project_env["config"] / "notas.md").write_text("rascunho", encoding="utf-8")
    (project_env["config"] / "sub").mkdir()
    assert pipeline._ingest_signature(run) == before


# --- Inventário VOD ----------------------------------------------------------------


def _vod_entries():
    from test_incremental_ingest import _entry

    return [_entry(0), _entry(1)]


def test_vod_template_without_body_is_rewritten(project_env):
    import hashlib

    from test_incremental_ingest import _public_body

    path = pipeline.CURRENT_DIR / "vod-normalized.m3u"
    entries = _vod_entries()
    with pipeline.pipeline_run():
        assert not pipeline._write_vod_inventory(path, entries)
    expected = _public_body(path)
    cache_dir = pipeline.DATA_DIR / "cache" / "ingest"
    template = cache_dir / "vod-inventory.m3u"
    template.write_text("#EXTM3U\n# sem corpo\n", encoding="utf-8")
    state_path = cache_dir / "vod-inventory.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    state["sha256"] = hashlib.sha256(template.read_bytes()).hexdigest()
    state_path.write_text(json.dumps(state), encoding="utf-8")
    with pipeline.pipeline_run():
        assert not pipeline._write_vod_inventory(path, entries)
    assert _public_body(path) == expected


def test_unreadable_vod_template_is_rewritten(project_env):
    from test_incremental_ingest import _public_body

    path = pipeline.CURRENT_DIR / "vod-normalized.m3u"
    entries = _vod_entries()
    with pipeline.pipeline_run():
        pipeline._write_vod_inventory(path, entries)
    expected = _public_body(path)
    template = pipeline.DATA_DIR / "cache" / "ingest" / "vod-inventory.m3u"
    template.chmod(0)
    try:
        with pipeline.pipeline_run():
            assert not pipeline._write_vod_inventory(path, entries)
    finally:
        if template.exists():
            template.chmod(0o600)
    assert _public_body(path) == expected


def test_vod_inventory_cache_unavailable_keeps_output(project_env, feedback_log):
    from test_incremental_ingest import _public_body

    (pipeline.DATA_DIR / "cache").write_text("arquivo no lugar do diretório")
    path = pipeline.CURRENT_DIR / "vod-normalized.m3u"
    with pipeline.pipeline_run():
        assert not pipeline._write_vod_inventory(path, _vod_entries())
    assert (
        len([line for line in _public_body(path) if line.startswith("https://")]) == 2
    )
    assert any(
        "inventário de cache indisponível" in message
        for _level, message in feedback_log
    )


# --- Merge e normalize -------------------------------------------------------------


def _raw_playlist(name: str, body: str) -> None:
    path = pipeline.RAW_DIR / pipeline.today_str() / "mix" / f"{name}.m3u"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#EXTM3U\n" + body, encoding="utf-8")


def test_merge_prefers_more_complete_later_duplicate(project_env, monkeypatch):
    monkeypatch.setenv("IPTV_CATALOG_MODE", "off")
    _raw_playlist("a", "#EXTINF:-1,Canal\nhttps://live.example/c.m3u8\n")
    _raw_playlist(
        "b",
        '#EXTINF:-1 tvg-id="canal.br" tvg-logo="https://l.example/c.png",Canal\n'
        "https://live.example/c.m3u8\n",
    )
    report = pipeline.merge_playlists()
    master = (project_env["current"] / "master.m3u").read_text(encoding="utf-8")
    assert 'tvg-id="canal.br"' in master
    assert report["entries"] == 1


def test_merge_without_split_propagates_errors_and_dry_run_keeps_sidecar(
    project_env, monkeypatch
):
    monkeypatch.setenv("IPTV_CATALOG_MODE", "off")
    monkeypatch.setattr(pipeline, "DEFAULT_MERGE_SPLIT_VOD", False)
    _raw_playlist("a", "#EXTINF:-1,Canal\nhttps://live.example/c.m3u8\n")
    sidecar = project_env["current"] / pipeline.VOD_MERGED_NAME
    sidecar.write_text("#EXTM3U\n", encoding="utf-8")

    pipeline.merge_playlists(dry_run=True)
    assert sidecar.exists()

    def broken(*_args, **_kwargs):
        raise RuntimeError("leitura interrompida")

    monkeypatch.setattr(pipeline, "iter_playlist_file", broken)
    with pytest.raises(RuntimeError, match="leitura interrompida"):
        pipeline.merge_playlists()


def test_merge_and_normalize_survive_catalog_failures(
    project_env, monkeypatch, feedback_log
):
    _raw_playlist(
        "a",
        "#EXTINF:-1,Canal\nhttps://live.example/c.m3u8\n"
        '#EXTINF:-1 group-title="Filmes",Filme\n'
        "https://vod.example/movie/u/p/1.mp4\n",
    )

    def broken(*_args, **_kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(pipeline, "_persist_ingest_batch", broken)
    monkeypatch.setattr(pipeline, "_persist_origins", broken)
    with pipeline.pipeline_run(PipelineRun.create([])):
        pipeline.merge_playlists()
        pipeline.normalize_playlist()
    messages = [message for level, message in feedback_log if level == "warn"]
    assert any("registrar proveniencia" in message for message in messages)
    assert any("registrar normalizacao (" in message for message in messages)
    assert "https://live.example/c.m3u8" in (
        project_env["current"] / "normalized.m3u"
    ).read_text(encoding="utf-8")


def test_rendered_structure_missing_playlist_only_warns(project_env, feedback_log):
    with pipeline.pipeline_run(PipelineRun.create([])):
        pipeline._record_rendered_structure(project_env["current"] / "ausente.m3u")
    assert any(
        "registrar normalizacao renderizada" in message
        for _level, message in feedback_log
    )


def test_vod_partition_without_raw_group():
    entry = pipeline.Entry(
        "s", "", "g", "", "https://vod.example/movie/u/p/9.mp4", "Filme"
    )
    streams, vod, _stats = pipeline.partition_normalized_media([entry])
    assert streams == []
    assert "iptv-group-raw" not in vod[0].attrs
    assert vod[0].attrs["iptv-content-kind"] == "vod"


def test_normalize_progress_survives_dropped_milestone_entry(
    project_env, monkeypatch, feedback_log
):
    monkeypatch.setenv("IPTV_CATALOG_MODE", "off")
    monkeypatch.setattr(pipeline, "_NORMALIZE_PROGRESS_EVERY", 2)
    (project_env["current"] / "master.m3u").write_text(
        "#EXTM3U\n"
        "#EXTINF:-1,Um\nhttps://a.example/1.ts\n"
        "#EXTINF:-1,Logo\nhttps://a.example/logo.png\n"
        "#EXTINF:-1,Tres\nhttps://a.example/3.ts\n",
        encoding="utf-8",
    )
    pipeline.normalize_playlist()
    progress = [m for _l, m in feedback_log if "entradas processadas" in m]
    assert progress and progress[0].startswith("normalize: 3 entradas processadas")


# --- Probe -------------------------------------------------------------------------


def test_ffmpeg_probe_without_optional_limits(monkeypatch):
    commands: list[list[str]] = []
    timeouts: list[int] = []
    monkeypatch.setattr(pipeline.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(pipeline, "DEFAULT_HTTP_PREFLIGHT", False)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_PROBE", True)
    monkeypatch.setattr(pipeline, "DEFAULT_ACTIVE_PROBE_TIMEOUT", 0)
    monkeypatch.setattr(pipeline, "DEFAULT_FFMPEG_MEMORY_LIMIT_MIB", 0)
    monkeypatch.setattr(pipeline, "DEFAULT_FFMPEG_MAX_ALLOC_BYTES", 0)
    monkeypatch.setattr(pipeline, "DEFAULT_FFMPEG_PROBESIZE", 0)
    monkeypatch.setattr(pipeline, "DEFAULT_FFMPEG_ANALYZE_DURATION_US", 0)
    monkeypatch.setattr(pipeline, "USE_TORSOCKS_FOR_FFMPEG", False)

    def run(command, **kwargs):
        commands.append(command)
        timeouts.append(kwargs["timeout"])
        return SimpleNamespace(
            returncode=0, stderr="", stdout="out_time_us=6000000\nprogress=end"
        )

    monkeypatch.setattr(pipeline.subprocess, "run", run)
    assert pipeline.validate_stream("https://example.test/live", 9, "t") == (
        True,
        "ok",
    )
    command = commands[0]
    assert command[:3] == ["/usr/bin/prlimit", "--core=0", "--"]
    for option in ("-max_alloc", "-probesize", "-analyzeduration"):
        assert option not in command
    assert timeouts == [9]


def test_curl_probe_forwards_playback_headers(monkeypatch):
    commands: list[list[str]] = []
    monkeypatch.setattr(
        pipeline.shutil,
        "which",
        lambda name: "/usr/bin/curl" if name == "curl" else None,
    )
    monkeypatch.setattr(pipeline, "DEFAULT_HTTP_PREFLIGHT", False)
    monkeypatch.setattr(
        pipeline.subprocess,
        "run",
        lambda cmd, *_a, **_k: (
            commands.append(cmd)
            or SimpleNamespace(stdout="200", stderr="", returncode=0)
        ),
    )
    ok, _detail = pipeline.validate_stream(
        "https://example.test/live", 2, "t", headers={"Referer": "https://site/"}
    )
    assert ok
    assert "Referer: https://site/" in commands[0]


# --- Logos -------------------------------------------------------------------------


def _logo_overrides_setup(project_env, body: str):
    path = project_env["current"] / "normalized.m3u"
    path.write_text("#EXTM3U\n" + body, encoding="utf-8")
    return path


def test_logo_overrides_edge_lines(project_env):
    import shutil

    shutil.rmtree(project_env["profile_current"])
    path = _logo_overrides_setup(
        project_env,
        "https://orfao.example/1.ts\n"
        '#EXTINF:-1 tvg-logo="https://velho/l.png",Mantida\nhttps://a.example/1.ts\n'
        "#EXTINF:sem-separador\nhttps://a.example/2.ts\n",
    )
    other = project_env["current"] / "outra.m3u"
    other.write_text(
        "#EXTM3U\n#EXTINF:-1,X\nhttps://x.example/1.ts\n", encoding="utf-8"
    )
    before = path.read_text(encoding="utf-8")
    overrides = {
        "https://orfao.example/1.ts": "https://n/l.png",
        "https://a.example/1.ts": "https://n/l.png",
        "https://a.example/2.ts": "https://n/l.png",
    }
    assert pipeline._apply_logo_overrides(overrides) == 0
    assert path.read_text(encoding="utf-8") == before


def test_logo_country_from_group_path():
    entry = pipeline.Entry(
        "global", "", "ao vivo/fr", "", "https://a.example/1.ts", "Qualquer"
    )
    assert pipeline._entry_logo_country(entry) == "fr"


def test_logo_alias_suggestions_without_index_or_source_list():
    assert pipeline._logo_alias_suggestions([{"country": "br"}], None) == []
    index = SimpleNamespace(by_country_slug={"pt": {"esportiva": ["p/c.png"]}})
    rows = [{"country": "br", "normalized_title": "esportiva", "sources": "x"}]
    suggestions = pipeline._logo_alias_suggestions(rows, index)
    assert suggestions[0]["file_countries"] == ["pt"]


def test_logo_unmatched_report_skips_empty_and_noise_titles():
    entries = [
        pipeline.Entry(
            "s", "", "g", "", "https://a/1.ts", "", attrs={"tvg-country": "br"}
        ),
        pipeline.Entry(
            "s",
            "",
            "g",
            "",
            "https://a/2.ts",
            "Playlist 2024",
            attrs={"tvg-country": "br"},
        ),
    ]
    report = pipeline._logo_unmatched_report(
        entries, set(), today="2026-12-02", index_source="t", index_tree_sha="s"
    )
    assert report["unmatched_streams"] == 0


def _accessible_scan(seen):
    from iptv_logo import LogoResult

    def scan(*, urls, **_kwargs):
        seen.extend(urls)
        return {url: LogoResult(url, "accessible", "image/png") for url in urls}

    return scan


def test_scan_logos_requires_input(project_env):
    with pytest.raises(FileNotFoundError, match="playlist nao encontrada"):
        pipeline.scan_logos(project_env["current"] / "ausente.m3u")


def test_scan_logos_sibling_adoption_and_catalog_failure(
    project_env, monkeypatch, feedback_log
):
    monkeypatch.setattr(pipeline, "DEFAULT_LOGO_ADOPT", True)
    monkeypatch.setattr(pipeline, "DEFAULT_LOGO_SIBLING_REUSE", True)
    (project_env["config"] / "logo_aliases.txt").write_text(
        "br|outro canal|https://logos.example/alias.png\n", encoding="utf-8"
    )
    path = _logo_overrides_setup(
        project_env,
        '#EXTINF:-1 tvg-id="canal.br" tvg-logo="https://logos.example/ok.png",Canal\n'
        "https://a.example/1.ts\n"
        '#EXTINF:-1 tvg-id="canal.br",Canal Alternativo\nhttps://b.example/2.ts\n'
        "#EXTINF:-1,\nhttps://c.example/3.ts\n",
    )
    seen: list[str] = []
    monkeypatch.setattr(pipeline, "run_logo_scan", _accessible_scan(seen))

    def broken(*_args, **_kwargs):
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr(pipeline.CatalogStore, "record_logo_observation", broken)
    with pipeline.pipeline_run(PipelineRun.create([])):
        report = pipeline.scan_logos(path)
    text = path.read_text(encoding="utf-8")
    assert text.count('tvg-logo="https://logos.example/ok.png"') == 2
    assert report["reused_from_sibling"] == 1
    messages = [message for _level, message in feedback_log]
    assert any("aliases exatos carregados" in message for message in messages)
    assert any("nao foi possivel registrar logos" in message for message in messages)


def test_scan_logos_without_catalog_outside_current(project_env, monkeypatch):
    monkeypatch.setenv("IPTV_CATALOG_MODE", "off")
    monkeypatch.setattr(pipeline, "DEFAULT_LOGO_ADOPT", True)
    elsewhere = project_env["tmp"] / "fora.m3u"
    elsewhere.write_text(
        "#EXTM3U\n"
        '#EXTINF:-1 tvg-id="canal.br" tvg-logo="https://logos.example/ok.png",Canal\n'
        "https://a.example/1.ts\n"
        '#EXTINF:-1 tvg-id="canal.br",Canal Alt\nhttps://b.example/2.ts\n',
        encoding="utf-8",
    )
    seen: list[str] = []
    monkeypatch.setattr(pipeline, "run_logo_scan", _accessible_scan(seen))
    with pipeline.pipeline_run(PipelineRun.create([])):
        report = pipeline.scan_logos(elsewhere)
    assert report["reused_from_sibling"] == 1
    assert "tvg-logo" not in elsewhere.read_text(encoding="utf-8").split("\n")[3]


def test_scan_logos_reuses_recent_rate_limited_observation(project_env, monkeypatch):
    from datetime import datetime, timezone

    path = _logo_overrides_setup(
        project_env,
        '#EXTINF:-1 tvg-logo="https://logos.example/a.png",A\nhttps://a.example/1.ts\n'
        '#EXTINF:-1 tvg-logo="https://logos.example/b.png",B\nhttps://a.example/2.ts\n'
        '#EXTINF:-1 tvg-logo="https://logos.example/c.png",C\nhttps://a.example/3.ts\n'
        '#EXTINF:-1 tvg-logo="https://logos.example/d.png",D\nhttps://a.example/4.ts\n'
        # Sem identidade de título (só pontuação): só o tvg-id agrupa irmãos.
        '#EXTINF:-1 tvg-id="so.id.br",!!!\nhttps://a.example/5.ts\n'
        "#EXTINF:-1,!!!\nhttps://a.example/6.ts\n",
    )
    base = {
        "fresh": True,
        "content_type": "",
        "bytes": 0,
        "sha256": "",
        "http_status": None,
        "error_sanitized": "",
        "duration_ms": 0,
        "final_url_ref": "",
        "etag": "",
        "last_modified": "",
    }
    observations = {
        "https://logos.example/a.png": {
            **base,
            "status": "deferred",
            # Sem fuso: o pipeline interpreta como UTC.
            "checked_at": datetime.now(timezone.utc)
            .replace(tzinfo=None)
            .isoformat(timespec="seconds"),
        },
        "https://logos.example/b.png": {
            **base,
            "status": "rate_limited",
            "http_status": 429,
            "checked_at": "data quebrada",
        },
        "https://logos.example/c.png": {
            **base,
            "status": "deferred",
            # Com fuso explícito: recente, continua valendo.
            "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        },
        "https://logos.example/d.png": {
            **base,
            "status": "deferred",
            # Com fuso explícito, mas fora do TTL de falhas transitórias.
            "checked_at": "2020-01-01T00:00:00+00:00",
        },
    }
    monkeypatch.setattr(
        pipeline.CatalogStore,
        "latest_logo_observations",
        lambda self, urls, **_kw: {
            u: observations[u] for u in urls if u in observations
        },
    )
    seen: list[str] = []
    monkeypatch.setattr(pipeline, "run_logo_scan", _accessible_scan(seen))
    with pipeline.pipeline_run(PipelineRun.create([])):
        pipeline.scan_logos(path)
    assert sorted(seen) == [
        "https://logos.example/b.png",
        "https://logos.example/d.png",
    ]


# --- Telemetria da validação ------------------------------------------------------


def test_baseline_ignores_small_days_and_stable_rates(project_env, feedback_log):
    def write_day(day, payload):
        folder = project_env["reports"] / day
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "validation.json").write_text(json.dumps(payload), encoding="utf-8")

    stable = {"source": "s", "tested": 20, "success_rate": 50.0}
    write_day(
        "2026-12-01",
        {
            "total_checked": 1,
            "valid": 1,
            "source_ranking": ["linha antiga", {"source": "s", "tested": 5}],
        },
    )
    for day in ("2026-11-30", "2026-11-29", "2026-11-28"):
        write_day(day, {"total_checked": 100, "valid": 50, "source_ranking": [stable]})
    pipeline._compute_validation_baseline(
        "2026-12-02",
        [
            {
                "source": "s",
                "valid": 50,
                "total": 100,
                "tested": 100,
                "success_rate": 50.0,
            }
        ],
    )
    assert not [m for level, m in feedback_log if level in {"warn", "error"}]


def test_outcome_summary_caps_invalid_samples():
    results = [
        (pipeline.Entry("s", "", "g", "", f"https://a/{n}.ts", "x"), False, "http=404")
        for n in range(60)
    ]
    summary = pipeline._summarize_validation_outcomes(
        results, published_count=0, held_count=0
    )
    assert summary["invalid_count"] == 60
    assert len(summary["invalid_samples"]) == 50


def test_host_ranking_counts_cached_failures():
    entry = pipeline.Entry("s", "", "g", "", "https://h.example/1.ts", "x")
    rows = pipeline._host_probe_ranking([(entry, False, "[cache] http=404")], {})
    assert rows[0]["cache_hits"] == 1
    assert rows[0]["cached_valid"] == 0


def test_resource_snapshot_degrades_without_proc_details(monkeypatch):
    import builtins

    real_resolve = Path.resolve
    real_read_text = Path.read_text
    real_import = builtins.__import__

    def resolve(self, *args, **kwargs):
        if str(self).startswith("/proc/self/fd/"):
            raise PermissionError("fd fechado")
        return real_resolve(self, *args, **kwargs)

    status_text = {"value": "Name:\tpython\n"}

    def read_text(self, *args, **kwargs):
        if str(self) == "/proc/self/status":
            if status_text["value"] is None:
                raise PermissionError("negado")
            return status_text["value"]
        return real_read_text(self, *args, **kwargs)

    def no_resource(name, *args, **kwargs):
        if name == "resource":
            raise ImportError("sem resource")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", resolve)
    monkeypatch.setattr(Path, "read_text", read_text)
    monkeypatch.setattr(builtins, "__import__", no_resource)
    snapshot = pipeline._validation_resource_snapshot()
    assert snapshot["open_sockets"] == 0
    assert "rss_kib" not in snapshot
    assert "fd_limit_soft" not in snapshot
    status_text["value"] = None
    assert "rss_kib" not in pipeline._validation_resource_snapshot()


def test_resource_sampler_keeps_series_bounded(monkeypatch):
    monkeypatch.setattr(pipeline, "DEFAULT_RESOURCE_MAX_SAMPLES", 1)
    sampler = pipeline._ValidationResourceSampler(interval_seconds=0)
    sampler.sample(active_probes=1, queued_probes=0)
    first = sampler.samples[0]
    sampler.sample(active_probes=2, queued_probes=0)
    assert sampler.samples == [first]
    sampler.sample(active_probes=3, queued_probes=0, force=True)
    assert sampler.samples[0]["active_probes"] == 3
    assert sampler.sample_count == 3


# --- Dashboard ---------------------------------------------------------------------


def test_dashboard_profiles_carry_filters_and_missing_asset_is_skipped(
    project_env, monkeypatch, tmp_path
):
    import shutil

    from test_pipeline_coverage import TestRenderDashboard

    (project_env["config"] / "profiles.json").write_text(
        json.dumps(
            [{"slug": "kids", "section": "Família", "sources": ["a"], "hosts": ["h"]}]
        ),
        encoding="utf-8",
    )
    # Raiz alternativa sem ``styles.css``: o asset ausente é pulado em silêncio.
    fake_root = tmp_path / "root"
    dashboard_src = fake_root / "src" / "reporting" / "dashboard"
    shutil.copytree(
        Path(pipeline.ROOT) / "src" / "reporting" / "dashboard", dashboard_src
    )
    (dashboard_src / "styles.css").unlink()
    monkeypatch.setattr(pipeline, "ROOT", fake_root)
    stats = pipeline.build_stats()
    stats["profiles"] = {
        "profiles": [
            {"slug": "kids", "title": "Kids", "entries": 3},
            {"slug": "sem-config", "entries": 1, "section": "Extra"},
        ]
    }
    path = pipeline.render_dashboard(stats)
    profiles = TestRenderDashboard._payload(path)["profiles"]
    assert profiles[0]["section"] == "Família"
    assert profiles[0]["sources"] == ["a"]
    assert profiles[0]["hosts"] == ["h"]
    assert profiles[1]["title"] == "sem-config"
    assert profiles[1]["section"] == "Extra"
    assert profiles[1]["sources"] == []
    assert (path.parent / "app.js").exists()
    assert not (path.parent / "styles.css").exists()


def test_dashboard_fetch_row_keeps_short_detail_only_when_present():
    assert "detail" not in pipeline._dashboard_fetch_row({"name": "a", "detail": ""})
    row = pipeline._dashboard_fetch_row({"name": "a", "detail": "x" * 300})
    assert row["detail"] == "x" * 120


# --- Manutenção -------------------------------------------------------------------


def test_archive_outputs_with_and_without_profiles(monkeypatch, tmp_path):
    current = tmp_path / "current"
    current.mkdir()
    (current / "functional.m3u").write_text("#EXTM3U\n", encoding="utf-8")
    profiles = current / "profiles"
    monkeypatch.setattr(pipeline, "CURRENT_DIR", current)
    monkeypatch.setattr(pipeline, "PROFILE_CURRENT_DIR", profiles)
    monkeypatch.setattr(pipeline, "ARCHIVE_DIR", tmp_path / "archive")

    # Sem perfis gerados: só os arquivos de topo vão ao arquivo diário.
    result = pipeline.archive_outputs("2026-11-13")
    assert result["files"] == ["functional.m3u"]
    assert not (tmp_path / "archive" / "2026-11-13" / "profiles").exists()

    # Primeiro arquivo do dia com perfis: a pasta de destino nasce agora.
    profiles.mkdir()
    (profiles / "kids.m3u").write_text("#EXTM3U\n", encoding="utf-8")
    result = pipeline.archive_outputs("2026-11-14")
    assert result["files"] == ["functional.m3u", "profiles/"]
    copied = tmp_path / "archive" / "2026-11-14" / "profiles" / "kids.m3u"
    assert copied.read_text(encoding="utf-8") == "#EXTM3U\n"


def test_compress_old_data_without_archive_dir(monkeypatch, tmp_path):
    reports = tmp_path / "reports"
    (reports / "2020-01-01").mkdir(parents=True)
    monkeypatch.setattr(pipeline, "REPORTS_DIR", reports)
    monkeypatch.setattr(pipeline, "ARCHIVE_DIR", tmp_path / "nao-existe")
    result = pipeline.compress_old_data(min_age_days=0, dry_run=True)
    # Só a pasta de relatórios existente entra na varredura.
    assert result["errors"] == []
    assert all("nao-existe" not in path for path in result["skipped"])


def test_prune_snapshots_dry_run_lists_without_removing(monkeypatch, tmp_path):
    import os

    snaps = tmp_path / "snaps"
    for index, name in enumerate(("a", "b", "c")):
        folder = snaps / name
        folder.mkdir(parents=True)
        os.utime(folder, (index, index))
    monkeypatch.setattr(pipeline, "SNAPSHOTS_DIR", snaps)
    monkeypatch.setattr(pipeline, "_pointer_run_ids", set)
    result = pipeline.prune_snapshots(keep=1, apply=False)
    assert result["removed"] == ["b", "a"]
    assert sorted(p.name for p in snaps.iterdir()) == ["a", "b", "c"]


def test_full_run_history_without_any_state(project_env):
    assert pipeline.full_run_history() == []


def test_full_run_history_without_reports_dir_has_no_quality(project_env):
    import shutil

    shutil.rmtree(project_env["data"] / "reports", ignore_errors=True)
    state = project_env["data"] / "run-state"
    state.mkdir(parents=True)
    (state / "run-1.json").write_text(
        json.dumps({"run_id": "run-1", "status": "completed"}), encoding="utf-8"
    )

    rows = pipeline.full_run_history()

    assert [row["run_id"] for row in rows] == ["run-1"]
    assert rows[0]["quality"] is None
