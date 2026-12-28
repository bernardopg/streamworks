"""Fixtures compartilhadas pelos testes do pipeline IPTV."""

from __future__ import annotations

import itertools
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

# Garante que src/ está no sys.path antes de qualquer import
SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


M3U_HEADER = "#EXTM3U\n"


def make_m3u(*entries: tuple[str, str, str]) -> str:
    """Gera conteúdo M3U simples. entries = [(tvg_id, title, url), ...]"""
    lines = [M3U_HEADER]
    for tvg_id, title, url in entries:
        lines.append(f'#EXTINF:-1 tvg-id="{tvg_id}" group-title="Test",{title}')
        lines.append(url)
    return "\n".join(lines) + "\n"


@pytest.fixture(scope="session")
def _disposable_dir(tmp_path_factory) -> Callable[[str], Path]:
    """Diretório novo a cada chamada, sob uma pasta só deste processo.

    ``tmp_path_factory.mktemp`` lista a pasta base inteira a cada chamada. As
    fixtures automáticas abaixo criam pastas em todos os testes; na base, elas
    deixavam cada ``tmp_path`` seguinte mais lento.
    """
    base = tmp_path_factory.mktemp("disposable")
    numbers = itertools.count()

    def make(name: str) -> Path:
        path = base / f"{name}-{next(numbers)}"
        path.mkdir()
        return path

    return make


@pytest.fixture(autouse=True)
def _process_files_are_disposable(_disposable_dir, monkeypatch):
    """Trava e trilha de eventos por teste, para a suíte rodar em paralelo.

    Os scripts de ``tools/ci`` põem as travas em ``$XDG_RUNTIME_DIR`` ou, sem
    ele, em ``/tmp``: dois processos do pytest-xdist disputavam a mesma trava de
    exportação. A trilha do Control Room ia para ``logs/events/`` do repositório.
    """
    import iptv_events

    monkeypatch.setenv("XDG_RUNTIME_DIR", str(_disposable_dir("runtime")))
    monkeypatch.setattr(iptv_events, "EVENTS_DIR", _disposable_dir("events"))


@pytest.fixture(autouse=True)
def _control_room_state_is_disposable(_disposable_dir, monkeypatch):
    """Impede que qualquer teste publique snapshot dentro do repositório.

    ``control_room_server`` adota a playlist de ``current/`` publicando um
    snapshot e trocando ``playlists/current.json``. Com os globais reais, um
    teste de sync remoto reescrevia o ponteiro do workspace do desenvolvedor e
    deixava diretórios órfãos em ``playlists/snapshots/`` — aconteceu de
    verdade. Cada teste começa apontando para um diretório descartável; quem
    precisa de caminhos próprios continua sobrescrevendo no corpo do teste.
    """
    import control_room_server as crs

    root = _disposable_dir("control-room-state")
    monkeypatch.setattr(crs, "SNAPSHOTS_DIR", root / "snapshots")
    monkeypatch.setattr(crs, "CURRENT_SNAPSHOT_POINTER", root / "current.json")
    monkeypatch.setattr(crs, "REPORTS_DIR", root / "reports")
    # Sessão falsa que um teste esquece aqui seria encerrada por outro: o fim de
    # ``main`` para as conversões vivas.
    monkeypatch.setattr(crs, "_transcode_sessions", {})
    # A API remota (Cinema e guia do servidor) sai da playlist configurada em
    # config/gui_settings.json, que é local e não é versionado: com uma URL
    # real ali, os testes de /api/vod e /api/guide iam à rede. Quem testa a
    # API remota devolve a função original (tests/test_hub_remote_api.py).
    monkeypatch.setattr(crs, "_remote_api_url", lambda _path, _query="": "")
    # O índice do tv-logos vem da API do GitHub; teste que precisa dele passa
    # ``index=`` ou devolve a função original.
    from iptv_logo import TvLogoIndex

    monkeypatch.setattr(crs, "_TV_LOGO_INDEX", (0.0, None))
    # O catálogo de referência sai do cache do pipeline em DATA_DIR/cache; o
    # teste parte sem ele e injeta o seu quando precisa.
    monkeypatch.setattr(crs, "DATA_DIR", root / "data")
    monkeypatch.setattr(
        crs, "CATALOG_V2_STATE_PATH", root / "data" / "catalog_v2_state.json"
    )
    # Fichas do Cinema (AUD-07): o card "Versões" lê o cache; nunca o real.
    monkeypatch.setattr(
        crs, "VOD_METADATA_CACHE", root / "data" / "cache" / "vod_metadata.db"
    )
    monkeypatch.setattr(crs, "_METADATA_SUMMARY", None)
    # AUD-18: o holder real congela o heap do GC a cada índice carregado; no
    # processo do pytest isso prenderia o lixo cíclico de todos os testes.
    monkeypatch.setattr(crs._CHANNEL_INDEX, "_on_load", None)
    # O bloco "versions" de /api/state lê o pipeline-status.json publicado no
    # dashboard; o teste não pode ver o de produção (OPS-03).
    monkeypatch.setattr(
        crs, "DASHBOARD_FILE", root / "data" / "dashboard" / "index.html"
    )
    monkeypatch.setattr(
        crs,
        "_REFERENCE_STATE",
        (
            0.0,
            (-1, -1),
            crs.channel_reference.ReferenceIndex(),
            crs.ChannelLogoIndex.empty(),
        ),
    )
    monkeypatch.setattr(
        crs,
        "load_tv_logo_index",
        lambda *_args, **_kwargs: TvLogoIndex.empty(source="test"),
    )


@pytest.fixture(autouse=True)
def _no_real_torrent_engine(monkeypatch):
    """O shell de quem desenvolve aponta para o motor de torrent de verdade.

    Com a variável herdada, o teste das rotas de addons lia os ajustes do motor
    real e estourava o prazo quando ele demorava.
    """
    monkeypatch.delenv("STREAMWORKS_TORRENT_URL", raising=False)


@pytest.fixture(autouse=True)
def _pipeline_state_is_disposable(_disposable_dir, monkeypatch):
    """Mesma proteção para o estado de produção lido pelo ``iptv_pipeline``.

    ``data/`` e ``playlists/`` do repositório são bind mounts do backend Docker.
    ``FUNCTIONAL_GRACE_PATH`` é calculado no import, então patchar ``DATA_DIR``
    (``project_env``) não o desviava: em 2026-09-25 um ``validate_playlist`` de
    teste gravou 2 entradas em ``data/functional_grace.json`` e o full seguinte
    publicou sem histerese (0 mantidos contra 2.564). O cofre segue ``DATA_DIR``
    na chamada; sem ``project_env`` ele também cairia no ``data/`` real.
    """
    import iptv_pipeline as pip

    root = _disposable_dir("pipeline-state")
    for name, path in {
        "FUNCTIONAL_GRACE_PATH": root / "functional_grace.json",
        "PERFORMANCE_HISTORY_PATH": root / "performance_history.json",
        "SNAPSHOTS_DIR": root / "snapshots",
        "CANDIDATES_DIR": root / "candidates",
        "CURRENT_SNAPSHOT_POINTER": root / "current.json",
        "CATALOG_PROMOTION_POINTER": root / "catalog-promotion.json",
        "CATALOG_ACTIVE_POINTER": root / "catalog-active.json",
        "VOD_PUBLISH_GATE_PATH": root / "vod_publish_gate.json",
        "VOD_VALIDATION_CACHE_PATH": root / "vod_validation_cache.db",
    }.items():
        monkeypatch.setattr(pip, name, path)
    monkeypatch.setattr(pip, "DATA_DIR", root / "data")


@pytest.fixture()
def project_env(tmp_path, monkeypatch):
    """Cria estrutura de diretórios isolada e patcha globais do iptv_pipeline."""
    import iptv_pipeline as pip
    from iptv_logo import ChannelLogoIndex, TvLogoIndex

    # Diretórios
    config_dir = tmp_path / "config"
    data_dir = tmp_path / "data"
    playlist_dir = tmp_path / "playlists"
    current_dir = playlist_dir / "current"

    for d in (config_dir, data_dir, playlist_dir, current_dir):
        d.mkdir(parents=True)

    # Arquivos de config mínimos (sem filtros → nada é descartado por regex)
    (config_dir / "filters.txt").write_text("# sem filtros\n", encoding="utf-8")
    (config_dir / "epgs.txt").write_text("# sem EPGs\n", encoding="utf-8")
    (config_dir / "sources.txt").write_text("# sem fontes\n", encoding="utf-8")
    (config_dir / "discovery_seeds.txt").write_text("# sem seeds\n", encoding="utf-8")
    (config_dir / "source_allowlist.txt").write_text("", encoding="utf-8")

    raw_dir = data_dir / "raw"
    merged_dir = data_dir / "merged"
    normalized_dir = data_dir / "normalized"
    validated_dir = data_dir / "validated"
    reports_dir = data_dir / "reports"
    dashboard_dir = data_dir / "dashboard"
    discovery_dir = data_dir / "discovered"
    archive_dir = playlist_dir / "archive"
    profile_current_dir = current_dir / "profiles"

    for d in (
        raw_dir,
        merged_dir,
        normalized_dir,
        validated_dir,
        reports_dir,
        dashboard_dir,
        discovery_dir,
        archive_dir,
        profile_current_dir,
    ):
        d.mkdir(parents=True)

    cache_path = data_dir / "validation_cache.db"

    # Patch dos globais
    monkeypatch.setattr(pip, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(pip, "DATA_DIR", data_dir)
    monkeypatch.setattr(pip, "RAW_DIR", raw_dir)
    monkeypatch.setattr(pip, "MERGED_DIR", merged_dir)
    monkeypatch.setattr(pip, "NORMALIZED_DIR", normalized_dir)
    monkeypatch.setattr(pip, "VALIDATED_DIR", validated_dir)
    monkeypatch.setattr(pip, "REPORTS_DIR", reports_dir)
    monkeypatch.setattr(pip, "DASHBOARD_DIR", dashboard_dir)
    monkeypatch.setattr(pip, "CURRENT_DIR", current_dir)
    monkeypatch.setattr(pip, "DISCOVERY_DIR", discovery_dir)
    monkeypatch.setattr(pip, "ARCHIVE_DIR", archive_dir)
    monkeypatch.setattr(pip, "PROFILE_CURRENT_DIR", profile_current_dir)
    monkeypatch.setattr(pip, "VALIDATION_CACHE_PATH", cache_path)
    monkeypatch.setattr(
        pip, "FUNCTIONAL_GRACE_PATH", data_dir / "functional_grace.json"
    )
    monkeypatch.setattr(
        pip,
        "load_tv_logo_index",
        lambda *_args, **_kwargs: TvLogoIndex.empty(source="test"),
    )
    monkeypatch.setattr(
        pip,
        "load_channel_logo_index",
        lambda *_args, **_kwargs: ChannelLogoIndex.empty(source="test"),
    )
    # A liberação parcial do cofre sorteia por data: sem zerá-la, um teste de
    # descanso passaria num dia e falharia no outro. Quem a testa liga a fatia.
    monkeypatch.setattr(pip, "DEFAULT_VAULT_PROBATION_PCT", 0.0)
    monkeypatch.setattr(pip, "DEFAULT_VAULT_PROBATION_KNOWN_PCT", 0.0)
    # A etapa de logos renova o catálogo de referência; teste não faz rede.
    monkeypatch.setattr(
        pip.channel_reference, "refresh_cache", lambda *_args, **_kwargs: "test"
    )
    monkeypatch.setattr(
        pip, "PERFORMANCE_HISTORY_PATH", data_dir / "performance_history.json"
    )

    return {
        "tmp": tmp_path,
        "config": config_dir,
        "data": data_dir,
        "raw": raw_dir,
        "merged": merged_dir,
        "normalized": normalized_dir,
        "validated": validated_dir,
        "reports": reports_dir,
        "current": current_dir,
        "archive": archive_dir,
        "profile_current": profile_current_dir,
        "discovery": discovery_dir,
        "cache": cache_path,
    }
