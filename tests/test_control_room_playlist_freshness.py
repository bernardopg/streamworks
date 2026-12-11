"""A playlist servida acompanha a gerada no droplet, e o proxy concorda com ela.

Dois defeitos reais motivam este arquivo:

1. O sync remoto grava apenas ``playlists/current/functional.m3u``, mas todo o
   catálogo servido resolve pelo snapshot apontado por ``current.json``. Sem
   adotar a playlist nova, o Hub continuava servindo a geração anterior
   indefinidamente — 23 dias, no caso observado.
2. A allowlist do proxy lia ``current/`` enquanto a UI listava o snapshot. Com
   as gerações divergindo, ~21% dos canais visíveis respondiam 403.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

import control_room_server as crs

PLAYLIST = (
    "#EXTM3U\n"
    '#EXTINF:-1 tvg-id="sportv2",Sport TV 02 FHD\n'
    "http://origem.test/sportv2.m3u8\n"
    '#EXTINF:-1 tvg-id="premiere",Premiere 01 Clubes FHD\n'
    "http://origem.test/premiere.m3u8\n"
)
PLAYLIST_ANTIGA = (
    "#EXTM3U\n"
    '#EXTINF:-1 tvg-id="antigo",Canal Que Saiu do Ar\n'
    "http://origem.test/antigo.m3u8\n"
)


@pytest.fixture()
def workspace(tmp_path, monkeypatch):
    """Workspace isolado com os globais que a adoção de snapshot toca."""
    current = tmp_path / "playlists" / "current"
    current.mkdir(parents=True)
    monkeypatch.setattr(crs, "CURRENT_DIR", current)
    monkeypatch.setattr(crs, "SNAPSHOTS_DIR", tmp_path / "playlists" / "snapshots")
    monkeypatch.setattr(
        crs, "CURRENT_SNAPSHOT_POINTER", tmp_path / "playlists" / "current.json"
    )
    monkeypatch.setattr(crs, "REPORTS_DIR", tmp_path / "data" / "reports")
    return {"tmp": tmp_path, "current": current}


def _stale_pointer(run_id: str = "run-antigo") -> Path:
    """Publica um snapshot antigo e aponta ``current.json`` para ele."""
    snapshot = crs.SNAPSHOTS_DIR / run_id
    snapshot.mkdir(parents=True)
    playlist = snapshot / "functional.m3u"
    playlist.write_text(PLAYLIST_ANTIGA, encoding="utf-8")
    manifest = {
        "run_id": run_id,
        "artifacts": ["functional.m3u"],
        "sha256": {"functional.m3u": hashlib.sha256(playlist.read_bytes()).hexdigest()},
    }
    (snapshot / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    crs.CURRENT_SNAPSHOT_POINTER.write_text(
        json.dumps({**manifest, "snapshot": str(snapshot)}), encoding="utf-8"
    )
    return playlist


def test_playlist_recem_sincronizada_e_adotada_como_snapshot(workspace):
    """O caso do usuário: current/ novo, ponteiro parado numa geração anterior."""
    antiga = _stale_pointer()
    nova = workspace["current"] / "functional.m3u"
    nova.write_text(PLAYLIST, encoding="utf-8")
    # Garante que a playlist nova é estritamente mais recente que o snapshot.
    os.utime(antiga, (1_000_000, 1_000_000))
    os.utime(nova, (2_000_000, 2_000_000))

    assert crs._active_playlist_path() == antiga  # antes: geração velha

    status = crs._ensure_active_snapshot()

    assert status.startswith("snapshot publicado (current-")
    resolvido = crs._active_playlist_path()
    assert resolvido.read_text(encoding="utf-8") == PLAYLIST
    assert "Sport TV 02 FHD" in resolvido.read_text(encoding="utf-8")
    # O ponteiro passou a descrever a geração nova, com run_id derivado do conteúdo.
    pointer = json.loads(crs.CURRENT_SNAPSHOT_POINTER.read_text(encoding="utf-8"))
    assert pointer["run_id"].startswith(crs.ADOPTED_SNAPSHOT_PREFIX)
    assert pointer["artifacts"] == ["functional.m3u"]


def test_adocao_e_idempotente_para_o_mesmo_conteudo(workspace):
    """Republicar os mesmos bytes não cria snapshot novo a cada ciclo de sync."""
    (workspace["current"] / "functional.m3u").write_text(PLAYLIST, encoding="utf-8")

    primeiro = crs._ensure_active_snapshot()
    assert primeiro.startswith("snapshot publicado (")
    # Segunda passada: o snapshot já cobre a playlist, nada a fazer.
    assert crs._ensure_active_snapshot() == "snapshot atual"
    assert len(list(crs.SNAPSHOTS_DIR.iterdir())) == 1


def test_ponteiro_atrasado_para_snapshot_existente_e_reparado(workspace):
    """Falha entre gravar o snapshot e trocar o ponteiro não trava o catálogo."""
    (workspace["current"] / "functional.m3u").write_text(PLAYLIST, encoding="utf-8")
    crs._ensure_active_snapshot()
    run_id = json.loads(crs.CURRENT_SNAPSHOT_POINTER.read_text(encoding="utf-8"))[
        "run_id"
    ]

    # Simula o ponteiro perdido com o snapshot íntegro no disco.
    crs.CURRENT_SNAPSHOT_POINTER.unlink()
    assert crs._ensure_active_snapshot() == f"snapshot publicado ({run_id})"
    assert crs._active_playlist_path() == crs.SNAPSHOTS_DIR / run_id / "functional.m3u"


def test_adocao_nao_derruba_o_servidor_quando_nao_consegue_publicar(
    workspace, monkeypatch
):
    """Publicar é melhor-esforço: falhar não pode apagar o catálogo em uso."""
    antiga = _stale_pointer()
    nova = workspace["current"] / "functional.m3u"
    nova.write_text(PLAYLIST, encoding="utf-8")
    os.utime(antiga, (1_000_000, 1_000_000))
    os.utime(nova, (2_000_000, 2_000_000))

    def explode(*_args, **_kwargs):
        raise OSError("disco cheio")

    monkeypatch.setattr(crs, "publish_snapshot", explode)

    assert crs._ensure_active_snapshot().startswith("falha ao publicar snapshot:")
    # Continua servindo a geração anterior em vez de ficar sem catálogo.
    assert crs._active_playlist_path() == antiga


def test_sem_functional_a_adocao_e_um_no_op(workspace):
    assert crs._ensure_active_snapshot() == "sem functional.m3u em current/"


def test_allowlist_do_proxy_cobre_exatamente_o_catalogo_servido(workspace):
    """Regressão do 403: proxy e UI não podem resolver playlists diferentes."""
    _stale_pointer()
    (workspace["current"] / "functional.m3u").write_text(PLAYLIST, encoding="utf-8")
    crs._ensure_active_snapshot()

    relay = crs.HlsRelay()
    store = crs.ChannelStore()
    store.refresh()

    servidas = {canal["url"] for canal in store.get_channels(limit=50)["channels"]}
    assert servidas == {
        "http://origem.test/sportv2.m3u8",
        "http://origem.test/premiere.m3u8",
    }
    # Toda URL que a UI mostra é reproduzível pelo proxy.
    for url in servidas:
        assert relay.is_allowed(url) is True
    # O canal que só existia na geração antiga saiu dos dois lados juntos.
    assert relay.is_allowed("http://origem.test/antigo.m3u8") is False


def test_relay_e_catalogo_resolvem_o_mesmo_arquivo(workspace):
    """Trava o invariante: uma única resolução para os dois consumidores."""
    (workspace["current"] / "functional.m3u").write_text(PLAYLIST, encoding="utf-8")

    assert crs.HlsRelay()._current_library() == crs.ChannelStore()._playlist_path()
    crs._ensure_active_snapshot()
    assert crs.HlsRelay()._current_library() == crs.ChannelStore()._playlist_path()


def test_allowlist_libera_vod_do_catalogo_e_memoriza(workspace):
    """Regressão do 403 em todo VOD no Safari: filmes vivem no vod.db, não na
    playlist live, e o proxy web só consultava a playlist live."""
    (workspace["current"] / "functional.m3u").write_text(PLAYLIST, encoding="utf-8")
    consultas: list[str] = []

    def lookup(url: str) -> bool:
        consultas.append(url)
        return url == "https://vod.test/filme.mp4"

    assert crs.HlsRelay().is_allowed("https://vod.test/filme.mp4") is False
    relay = crs.HlsRelay(catalog_lookup=lookup)
    assert relay.is_allowed("https://vod.test/filme.mp4") is True
    # Range seguintes não voltam ao banco.
    assert relay.is_allowed("https://vod.test/filme.mp4") is True
    assert relay.is_allowed("https://intruso.test/x.mp4") is False
    assert consultas == ["https://vod.test/filme.mp4", "https://intruso.test/x.mp4"]


def test_content_range_da_origem_xtream_e_alinhado_ao_corpo() -> None:
    # Safari/iOS aborta o MP4 quando o fim do Content-Range não bate com o
    # Content-Length; painéis Xtream sempre anunciam o arquivo até o fim.
    fix = crs._consistent_content_range
    assert fix("bytes 0-1195527928/1195527929", "2") == "bytes 0-1/1195527929"
    assert fix("bytes 1000-1999/5000", "1000") == "bytes 1000-1999/5000"
    assert fix("bytes 10-99/*", "5") == "bytes 10-14/*"
    assert fix("bytes 0-9/10", None) == "bytes 0-9/10"
    assert fix("bytes 0-9/10", "0") == "bytes 0-9/10"
    assert fix("bytes */10", "3") == "bytes */10"
    assert fix(None, "3") is None


def test_relay_rejects_malformed_ipv6_url_without_raising(workspace):
    """Achado do fuzzing (Atheris hls, 2026-12-11): ValueError do urlparse."""
    relay = crs.HlsRelay()
    for url in ("http://[::1", "https://[zz]/x.m3u8", "http://]/"):
        assert relay.is_allowed(url) is False
