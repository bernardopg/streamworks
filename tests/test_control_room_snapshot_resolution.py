"""Resolução de playlist por snapshot publicado e limites do boot do backend.

O ponteiro `current.json` é gerado no droplet com caminho absoluto de lá; a
resolução precisa cair no `run_id` portátil e recusar snapshot inconsistente
antes de servir a playlist ao cliente.
"""

from __future__ import annotations

import threading

import errno
import hashlib
import json
from pathlib import Path

import pytest

import control_room_server as crs
import iptv_catalog


def _write_snapshot(
    root: Path,
    run_id: str,
    *,
    body: str = "#EXTM3U\n",
    artifacts: tuple[str, ...] = ("functional.m3u",),
    digest: str | None = None,
    manifest_run_id: str | None = None,
) -> Path:
    snapshot = root / run_id
    snapshot.mkdir(parents=True, exist_ok=True)
    playlist = snapshot / "functional.m3u"
    playlist.write_text(body, encoding="utf-8")
    manifest = {
        "run_id": manifest_run_id or run_id,
        "artifacts": list(artifacts),
        "sha256": {
            "functional.m3u": digest
            or hashlib.sha256(playlist.read_bytes()).hexdigest()
        },
    }
    (snapshot / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return snapshot


@pytest.fixture()
def snapshot_env(tmp_path, monkeypatch):
    snapshots = tmp_path / "snapshots"
    current = tmp_path / "current"
    current.mkdir(parents=True)
    pointer = tmp_path / "current.json"
    monkeypatch.setattr(crs, "SNAPSHOTS_DIR", snapshots)
    monkeypatch.setattr(crs, "CURRENT_DIR", current)
    monkeypatch.setattr(crs, "CURRENT_SNAPSHOT_POINTER", pointer)
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path / "data")
    return {"snapshots": snapshots, "current": current, "pointer": pointer}


def test_snapshot_resolves_by_run_id_when_absolute_path_is_from_another_host(
    snapshot_env,
):
    _write_snapshot(snapshot_env["snapshots"], "run-a", body="#EXTM3U\nlocal\n")
    snapshot_env["pointer"].write_text(
        json.dumps({"run_id": "run-a", "snapshot": "/opt/streamworks/run-a"}),
        encoding="utf-8",
    )

    resolved = crs.ChannelStore._snapshot_playlist_path("functional.m3u")

    assert resolved == snapshot_env["snapshots"] / "run-a" / "functional.m3u"
    assert crs.ChannelStore()._playlist_path() == resolved
    assert crs.ChannelStore._published_run_id() == "run-a"


def test_snapshot_is_ignored_when_manifest_run_id_diverges(snapshot_env):
    _write_snapshot(snapshot_env["snapshots"], "run-b", manifest_run_id="outro")
    snapshot_env["pointer"].write_text(
        json.dumps({"run_id": "run-b", "snapshot": "run-b"}), encoding="utf-8"
    )

    assert crs.ChannelStore._snapshot_playlist_path("functional.m3u") is None


def test_snapshot_is_ignored_when_artifact_is_absent_from_the_manifest(
    snapshot_env,
):
    _write_snapshot(snapshot_env["snapshots"], "run-c", artifacts=("normalized.m3u",))
    snapshot_env["pointer"].write_text(
        json.dumps({"run_id": "run-c", "snapshot": "run-c"}), encoding="utf-8"
    )

    assert crs.ChannelStore._snapshot_playlist_path("functional.m3u") is None


def test_snapshot_is_ignored_when_the_digest_does_not_match(snapshot_env):
    _write_snapshot(snapshot_env["snapshots"], "run-d", digest="0" * 64)
    snapshot_env["pointer"].write_text(
        json.dumps({"run_id": "run-d", "snapshot": "run-d"}), encoding="utf-8"
    )

    assert crs.ChannelStore._snapshot_playlist_path("functional.m3u") is None


def test_missing_pointer_falls_back_to_functional_then_normalized(snapshot_env):
    assert crs.ChannelStore._snapshot_playlist_path("functional.m3u") is None
    assert crs.ChannelStore._published_run_id() is None

    store = crs.ChannelStore()
    assert store._playlist_path() == snapshot_env["current"] / "normalized.m3u"

    (snapshot_env["current"] / "functional.m3u").write_text(
        "#EXTM3U\n", encoding="utf-8"
    )
    assert store._playlist_path() == snapshot_env["current"] / "functional.m3u"


def test_pointer_with_invalid_json_is_treated_as_absent(snapshot_env):
    snapshot_env["pointer"].write_text("{", encoding="utf-8")

    assert crs.ChannelStore._snapshot_playlist_path("functional.m3u") is None
    assert crs.ChannelStore._published_run_id() is None


def test_profiles_mtime_and_profiles_file_tolerate_missing_paths(tmp_path, monkeypatch):
    profiles_dir = tmp_path / "profiles"
    monkeypatch.setattr(crs.ChannelStore, "_PROFILES_DIR", profiles_dir)
    monkeypatch.setattr(crs, "PROFILES_PATH", tmp_path / "profiles.json")
    store = crs.ChannelStore()

    assert store._get_profiles_mtime() == 0.0
    assert store._load_profiles() == []

    profiles_dir.mkdir()
    generated = profiles_dir / "familia.m3u"
    generated.write_text("#EXTM3U\n", encoding="utf-8")
    assert store._get_profiles_mtime() == generated.stat().st_mtime

    (tmp_path / "profiles.json").write_text('{"nao": "lista"}', encoding="utf-8")
    assert store._load_profiles() == []
    (tmp_path / "profiles.json").write_text('[{"name": "familia"}]', encoding="utf-8")
    assert store._load_profiles() == [{"name": "familia"}]


def test_channel_store_overrides_stale_country_and_reloads_curation(
    snapshot_env, monkeypatch, tmp_path
):
    playlist = snapshot_env["current"] / "functional.m3u"
    playlist.write_text(
        '#EXTM3U\n#EXTINF:-1 iptv-group-raw="US" iptv-source="br-agg",FOX Sports\n'
        "https://stream.example/fox.m3u8\n"
        '#EXTINF:-1 iptv-source="br-agg" tvg-country="BR",Slopes (USA)\n'
        "https://stream.example/slopes.m3u8\n",
        encoding="utf-8",
    )
    curation = tmp_path / "channel_countries.txt"
    curation.write_text("us|slopes\n", encoding="utf-8")
    monkeypatch.setattr(crs, "COUNTRY_CURATION_PATH", curation)
    monkeypatch.setattr(iptv_catalog, "COUNTRY_CURATION_PATH", curation)
    store = crs.ChannelStore()
    monkeypatch.setattr(
        store,
        "_catalog_metadata",
        lambda _run_id, _urls: {"https://stream.example/fox.m3u8": {"country": "br"}},
    )
    store.refresh()
    countries = {ch["raw_title"]: ch["catalog"]["country"] for ch in store._channels}
    assert countries == {"FOX Sports": "US", "Slopes (USA)": "us"}

    store._v2_generations["old"] = {"run_id": "old"}
    curation.write_text("mx|slopes\n# nova curadoria\n", encoding="utf-8")
    store.refresh()
    countries = {ch["raw_title"]: ch["catalog"]["country"] for ch in store._channels}
    assert countries == {"FOX Sports": "US", "Slopes (USA)": "mx"}
    assert not store._v2_generations


def test_catalog_metadata_is_empty_without_run_id_or_database(snapshot_env):
    assert crs.ChannelStore._catalog_metadata(None, ["http://a/1.ts"]) == {}
    assert crs.ChannelStore._catalog_metadata("run-a", ["http://a/1.ts"]) == {}


def test_catalog_metadata_swallows_catalog_failures(snapshot_env, monkeypatch):
    data_dir = snapshot_env["snapshots"].parent / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "catalog.db").write_text("not a database", encoding="utf-8")
    monkeypatch.setattr(crs, "DATA_DIR", data_dir)

    def explode(*_args, **_kwargs):
        raise RuntimeError("catálogo indisponível")

    monkeypatch.setattr(crs, "CatalogStore", explode)

    assert crs.ChannelStore._catalog_metadata("run-a", ["http://a/1.ts"]) == {}


def test_catalog_v2_generation_is_cached_and_bounded_by_run(monkeypatch):
    store = crs.ChannelStore()
    runs = ["r1", "r1", "r2", "r3"]

    def fake_refresh(self):
        self._run_id = runs.pop(0) if runs else "r3"

    snapshots: list[str] = []

    def fake_snapshot(self):
        snapshots.append(str(self._run_id))
        return {"run_id": self._run_id, "groups": []}, []

    monkeypatch.setattr(crs.ChannelStore, "refresh", fake_refresh)
    monkeypatch.setattr(crs.ChannelStore, "_mobile_catalog", fake_snapshot)
    generated: list[str] = []

    def fake_generation(payload, _omitted):
        generated.append(str(payload.get("run_id")))
        return {"run_id": payload.get("run_id"), "chunks": {"c0": b"{}"}}

    monkeypatch.setattr(crs, "_catalog_v2_generation", fake_generation)

    assert store.published_catalog_v2()["run_id"] == "r1"
    assert store.published_catalog_v2()["run_id"] == "r1"
    assert generated == ["r1"]
    # Run já montado: o manifesto não remonta o snapshot v1 (5–9 s no host).
    assert snapshots == ["r1"]

    store.published_catalog_v2()
    store.published_catalog_v2()
    assert generated == ["r1", "r2", "r3"]
    # Só duas gerações ficam retidas: a mais antiga sai do cache.
    assert set(store._v2_generations) == {"r2", "r3"}
    assert store.catalog_v2_chunk("r3", "c0") == b"{}"
    assert store.catalog_v2_chunk("r3", "inexistente") is None
    assert store.catalog_v2_chunk("run-desconhecido", "c0") is None


def test_published_catalog_v2_returns_none_without_snapshot(monkeypatch):
    monkeypatch.setattr(crs.ChannelStore, "_mobile_catalog", lambda _self: None)
    assert crs.ChannelStore().published_catalog_v2() is None


def test_remote_playlist_sync_loop_stops_on_shutdown(monkeypatch, capsys):
    statuses = iter(["atualizado (10 bytes)", "disabled", "not-modified"])

    def fake_once(_state):
        status = next(statuses)
        if status == "not-modified":
            crs._server_shutting_down.set()
        return status

    monkeypatch.setattr(crs, "_sync_remote_playlist_once", fake_once)
    monkeypatch.setattr(crs, "_remote_playlist_settings", lambda: ("", 5))
    monkeypatch.setattr(crs._server_shutting_down, "wait", lambda _timeout: None)
    crs._server_shutting_down.clear()
    try:
        crs._remote_playlist_sync_loop()
    finally:
        crs._server_shutting_down.clear()

    out = capsys.readouterr().out
    assert "[remote-playlist] atualizado (10 bytes)" in out
    assert "disabled" not in out


def test_main_exits_with_dedicated_code_when_the_port_is_busy(monkeypatch, capsys):
    monkeypatch.setattr(crs.sys, "argv", ["control_room_server.py", "--port", "8472"])
    monkeypatch.setattr(crs, "ensure_dashboard", lambda: Path("."))
    monkeypatch.setattr(crs, "MpvController", lambda _socket: object())
    monkeypatch.setattr(
        crs, "HlsRelay", lambda: type("R", (), {"refresh": lambda _s: None})()
    )
    monkeypatch.setattr(
        crs, "ChannelStore", lambda: type("S", (), {"refresh": lambda _s: None})()
    )
    monkeypatch.setattr(
        crs.threading,
        "Thread",
        lambda **_kwargs: type("T", (), {"start": lambda _s: None})(),
    )
    monkeypatch.setattr(crs.iptv_events, "prune", lambda: None)
    events: list[tuple] = []
    monkeypatch.setattr(crs.iptv_events, "emit", lambda *a, **k: events.append((a, k)))

    def busy(*_args, **_kwargs):
        raise OSError(errno.EADDRINUSE, "Address already in use")

    monkeypatch.setattr(crs, "ControlRoomHTTPServer", busy)
    monkeypatch.setattr(crs, "make_handler", lambda *_a: None)

    assert crs.main() == crs.EXIT_PORT_IN_USE
    assert "já está em uso" in capsys.readouterr().err
    assert events and events[-1][1]["error"] == "port_in_use"


def test_main_reraises_bind_errors_that_are_not_port_in_use(monkeypatch):
    monkeypatch.setattr(crs.sys, "argv", ["control_room_server.py"])
    monkeypatch.setattr(crs, "ensure_dashboard", lambda: Path("."))
    monkeypatch.setattr(crs, "MpvController", lambda _socket: object())
    monkeypatch.setattr(
        crs, "HlsRelay", lambda: type("R", (), {"refresh": lambda _s: None})()
    )
    monkeypatch.setattr(
        crs, "ChannelStore", lambda: type("S", (), {"refresh": lambda _s: None})()
    )
    monkeypatch.setattr(
        crs.threading,
        "Thread",
        lambda **_kwargs: type("T", (), {"start": lambda _s: None})(),
    )
    monkeypatch.setattr(crs.iptv_events, "prune", lambda: None)
    monkeypatch.setattr(crs.iptv_events, "emit", lambda *_a, **_k: None)
    monkeypatch.setattr(crs, "make_handler", lambda *_a: None)

    def denied(*_args, **_kwargs):
        raise OSError(errno.EACCES, "Permission denied")

    monkeypatch.setattr(crs, "ControlRoomHTTPServer", denied)

    with pytest.raises(OSError):
        crs.main()


def test_process_rss_is_reported_in_mib(monkeypatch):
    monkeypatch.setattr(crs.sys, "platform", "linux")
    assert crs._process_rss_mib() > 0


def test_catalog_v2_concurrent_requests_build_once(monkeypatch):
    store = crs.ChannelStore()
    monkeypatch.setattr(
        crs.ChannelStore, "refresh", lambda self: setattr(self, "_run_id", "r1")
    )
    monkeypatch.setattr(
        crs.ChannelStore,
        "_mobile_catalog",
        lambda self: ({"run_id": "r1", "groups": []}, []),
    )
    started = threading.Event()
    release = threading.Event()
    builds: list[str] = []

    def slow_generation(payload, _omitted):
        builds.append(str(payload["run_id"]))
        started.set()
        release.wait(5)
        return {"run_id": payload["run_id"], "chunks": {}}

    monkeypatch.setattr(crs, "_catalog_v2_generation", slow_generation)
    results: list[object] = []
    first = threading.Thread(
        target=lambda: results.append(store.published_catalog_v2())
    )
    first.start()
    assert started.wait(5)
    # Segundo aparelho chega com a montagem em curso: espera e reaproveita.
    second = threading.Thread(
        target=lambda: results.append(store.published_catalog_v2())
    )
    second.start()
    release.set()
    first.join(5)
    second.join(5)
    assert builds == ["r1"]
    assert [r["run_id"] for r in results] == ["r1", "r1"]


# --- Orçamento do catálogo móvel ---------------------------------------------


def _group(key: str, *, variants: int = 1, quality: str = "SD", logo: str = "") -> dict:
    return {
        "key": key,
        "display_name": key,
        "quality": quality,
        "logo": logo,
        "variant_count": variants,
        "variants": [
            {"id": f"{key}-{i}", "url": f"https://x.invalid/{key}/{i}"}
            for i in range(variants)
        ],
    }


def test_mobile_budget_keeps_small_catalog_untouched():
    groups = {"noticias": [_group("a")], "todos": [_group("b"), _group("c")]}
    budgeted, stats, omitted = crs._budget_mobile_catalog(groups, 10 * 1024 * 1024)
    assert budgeted is groups
    assert omitted == []
    assert stats == {
        "budget_bytes": 10 * 1024 * 1024,
        "catch_all_total": 2,
        "catch_all_published": 2,
    }


def test_mobile_budget_cuts_only_catch_all_and_keeps_the_best():
    named = [_group(f"n{i}") for i in range(3)]
    catch_all = [_group(f"t{i:03d}") for i in range(200)]
    catch_all.append(_group("popular", variants=6))
    catch_all.append(_group("fhd", quality="FHD", logo="https://x.invalid/l.png"))
    groups = {"noticias": named, "todos": catch_all}
    named_bytes = crs._snapshot_json_bytes(named)
    budget = named_bytes + crs._snapshot_json_bytes(catch_all) // 3

    budgeted, stats, omitted = crs._budget_mobile_catalog(groups, budget)

    # Prateleira nomeada inteira; "todos" cortada e dentro do orçamento.
    assert budgeted["noticias"] == named
    kept = budgeted["todos"]
    assert 0 < len(kept) < len(catch_all)
    assert named_bytes + crs._snapshot_json_bytes(kept) <= budget
    assert stats["catch_all_total"] == len(catch_all)
    assert stats["catch_all_published"] == len(kept)
    # Mais fontes primeiro, depois qualidade; o resto em ordem de chave.
    assert [g["key"] for g in kept[:2]] == ["popular", "fhd"]
    assert [g["key"] for g in kept[2:5]] == ["t000", "t001", "t002"]
    # O que não coube sai inteiro à parte, para o recorte por país (AUD-55).
    assert len(omitted) == len(catch_all) - len(kept)
    assert not {g["key"] for g in omitted} & {g["key"] for g in kept}
    # Determinístico: mesmo run, mesmo catálogo.
    assert crs._budget_mobile_catalog(groups, budget)[0]["todos"] == kept


def test_mobile_budget_without_catch_all_category():
    groups = {"noticias": [_group("a")]}
    budgeted, stats, omitted = crs._budget_mobile_catalog(groups, 1)
    assert budgeted is groups
    assert stats["catch_all_total"] == 0


def test_mobile_budget_one_byte_short_keeps_every_group_that_fits():
    named = [_group("n")]
    catch_all = [_group("a"), _group("b")]
    budget = crs._snapshot_json_bytes(named) + crs._snapshot_json_bytes(catch_all) - 1
    budgeted, stats, omitted = crs._budget_mobile_catalog(
        {"noticias": named, "todos": catch_all}, budget
    )
    # Os colchetes da lista são o byte que falta; todos os grupos cabem.
    assert [g["key"] for g in budgeted["todos"]] == ["a", "b"]
    assert stats["catch_all_published"] == 2


def test_snapshot_group_caps_variants_and_keeps_primary():
    variants = [
        {"id": f"v{i}", "quality": q, "url": f"https://x.invalid/{i}", "catalog": {}}
        for i, q in enumerate(["FHD", "HD", "HD", "SD", "SD", "SD"])
    ]
    group = {
        "key": "k",
        "variant_count": 6,
        "qualities": ["FHD", "HD", "SD"],
        "primary": variants[5],
        "variants": variants,
        "logo_candidates": ["x"],
    }

    capped = crs._snapshot_group(group, 3)

    # Melhores primeiro; a principal entra no lugar da última se ficaria fora.
    assert [v["id"] for v in capped["variants"]] == ["v0", "v1", "v5"]
    assert capped["variant_count"] == 3
    assert capped["qualities"] == ["FHD", "HD", "SD"]
    assert "catalog" not in capped["variants"][0]
    assert "logo_candidates" not in capped
    # Principal já entre as escolhidas: nada é trocado. Fica uma fonte de cada
    # qualidade (o seletor de qualidade precisa delas) antes da segunda HD.
    group["primary"] = variants[1]
    assert [v["id"] for v in crs._snapshot_group(group, 3)["variants"]] == [
        "v0",
        "v1",
        "v3",
    ]
    # Sem teto, o grupo segue íntegro.
    uncapped = crs._snapshot_group(group)
    assert uncapped["variant_count"] == 6
    assert len(uncapped["variants"]) == 6
