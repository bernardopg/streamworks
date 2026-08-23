"""Fixtures compartilhadas pelos testes do pipeline IPTV."""

from __future__ import annotations

import sys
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


@pytest.fixture(autouse=True)
def _control_room_state_is_disposable(tmp_path_factory, monkeypatch):
    """Impede que qualquer teste publique snapshot dentro do repositório.

    ``control_room_server`` adota a playlist de ``current/`` publicando um
    snapshot e trocando ``playlists/current.json``. Com os globais reais, um
    teste de sync remoto reescrevia o ponteiro do workspace do desenvolvedor e
    deixava diretórios órfãos em ``playlists/snapshots/`` — aconteceu de
    verdade. Cada teste começa apontando para um diretório descartável; quem
    precisa de caminhos próprios continua sobrescrevendo no corpo do teste.
    """
    import control_room_server as crs

    root = tmp_path_factory.mktemp("control-room-state")
    monkeypatch.setattr(crs, "SNAPSHOTS_DIR", root / "snapshots")
    monkeypatch.setattr(crs, "CURRENT_SNAPSHOT_POINTER", root / "current.json")
    monkeypatch.setattr(crs, "REPORTS_DIR", root / "reports")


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
        pip,
        "load_tv_logo_index",
        lambda *_args, **_kwargs: TvLogoIndex.empty(source="test"),
    )
    monkeypatch.setattr(
        pip,
        "load_channel_logo_index",
        lambda *_args, **_kwargs: ChannelLogoIndex.empty(source="test"),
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
