"""Testes para helpers de config/stats/remoto do control_room_server.

Cobre funções puras e de I/O com clusters de baixa cobertura:
_validate_sources_text, _config_payload, _save_config, latest_run_insights e
as funções de sincronização remota (_remote_playlist_settings, _remote_status_url,
_remote_stats_url, _remote_status_payload, _remote_stats_payload). Segue o padrão
do test_control_room_config.py: header defensivo de sys.path, fixture local
config_env com monkeypatch dos globais, e fakes estilo context manager para
urlopen (à la test_control_room_server.py).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import control_room_server as crs  # noqa: E402

# ---------------------------------------------------------------------------
# Fakes para urlopen (espelham test_control_room_server.py)
# ---------------------------------------------------------------------------


class _FakeHeaders:
    def __init__(self, items: dict[str, str] | None = None) -> None:
        self._items = items or {}

    def get(self, name: str, default: str = "") -> str:
        return self._items.get(name, default)


class _FakeResponse:
    """Context manager que simula a resposta de urlopen()."""

    def __init__(self, body: bytes = b"{}", status: int = 200) -> None:
        self._body = body
        self.status = status
        self.headers = _FakeHeaders()
        self._closed = False

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> None:
        self._closed = True

    def read(self, size: int = -1) -> bytes:
        return self._body if size < 0 else self._body[:size]

    def close(self) -> None:
        self._closed = True


def _capture_request(fake_response):
    """Retorna um callable urlopen que entrega fake_response e captura o Request."""
    captured: list[Request] = []

    def _urlopen(req: Request, *, timeout: int = 10):
        captured.append(req)
        return fake_response

    return _urlopen, captured


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def config_env(tmp_path: Path, monkeypatch):
    """Diretórios isolados + EDITABLE_CONFIGS remontada sob tmp_path."""
    config_dir = tmp_path / "config"
    reports_dir = tmp_path / "reports"
    stats_file = tmp_path / "dashboard" / "latest.json"
    for d in (config_dir, reports_dir, stats_file.parent):
        d.mkdir(parents=True)

    monkeypatch.setattr(crs, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(crs, "REPORTS_DIR", reports_dir)
    monkeypatch.setattr(crs, "LATEST_STATS_FILE", stats_file)
    monkeypatch.setattr(
        crs,
        "EDITABLE_CONFIGS",
        {
            "gui_settings": (config_dir / "gui_settings.json", "json"),
            "sources": (config_dir / "sources.txt", "text"),
            "filters": (config_dir / "filters.txt", "text"),
        },
    )
    return {
        "config": config_dir,
        "reports": reports_dir,
        "latest": stats_file,
        "tmp": tmp_path,
    }


# ---------------------------------------------------------------------------
# _validate_sources_text
# ---------------------------------------------------------------------------


def test_validate_sources_rejects_line_without_pipe() -> None:
    err = crs._validate_sources_text("Globo http://x/feed\n")
    assert err is not None and "linha 1" in err and "formato invalido" in err


def test_validate_sources_rejects_empty_name() -> None:
    err = crs._validate_sources_text("|http://x/feed|grupo\n")
    assert err is not None and "nome vazio" in err and "linha 1" in err


def test_validate_sources_rejects_non_http_url() -> None:
    err = crs._validate_sources_text("Globo|ftp://x/feed|grupo\n")
    assert err is not None and "http://" in err and "linha 1" in err


def test_validate_sources_ignores_comments_and_blanks() -> None:
    text = "# comentário\n\n  \nGlobo|http://x/feed|news|notas\n"
    assert crs._validate_sources_text(text) is None


def test_validate_sources_reports_correct_line_number() -> None:
    text = "# cabeçalho\nGlobo|http://x/feed|news\nBom|ftp://y/feed|news\n"
    err = crs._validate_sources_text(text)
    assert err is not None and "linha 3" in err


def test_validate_sources_accepts_two_fields_minimum() -> None:
    assert crs._validate_sources_text("Globo|https://x/feed\n") is None


# ---------------------------------------------------------------------------
# _config_payload
# ---------------------------------------------------------------------------


def test_config_payload_unknown_returns_error(config_env) -> None:
    result = crs._config_payload("inexistente")
    assert result["ok"] is False
    assert "desconhecida" in result["error"]


def test_config_payload_missing_json_file_returns_empty_object(config_env) -> None:
    result = crs._config_payload("gui_settings")
    assert result["ok"] is True
    assert result["format"] == "json"
    assert result["content"] == {}


def test_config_payload_missing_text_file_returns_empty_string(config_env) -> None:
    result = crs._config_payload("filters")
    assert result["ok"] is True
    assert result["format"] == "text"
    assert result["content"] == ""


def test_config_payload_parses_valid_json(config_env) -> None:
    (config_env["config"] / "gui_settings.json").write_text(
        json.dumps({"remote_playlist": {"interval_minutes": 5}}), encoding="utf-8"
    )
    result = crs._config_payload("gui_settings")
    assert result["ok"] is True
    assert result["content"]["remote_playlist"]["interval_minutes"] == 5


def test_config_payload_reports_invalid_json(config_env) -> None:
    (config_env["config"] / "gui_settings.json").write_text(
        "{invalid json", encoding="utf-8"
    )
    result = crs._config_payload("gui_settings")
    assert result["ok"] is False
    assert "json invalido" in result["error"]


def test_config_payload_returns_raw_text(config_env) -> None:
    (config_env["config"] / "filters.txt").write_text(
        "# filtro\nTS\n", encoding="utf-8"
    )
    result = crs._config_payload("filters")
    assert result["ok"] is True
    assert "TS" in result["content"]


# ---------------------------------------------------------------------------
# _save_config
# ---------------------------------------------------------------------------


def test_save_config_rejects_unknown(config_env) -> None:
    result = crs._save_config("inexistente", "x")
    assert result["ok"] is False
    assert "desconhecida" in result["error"]


def test_save_config_writes_json_from_object(config_env) -> None:
    result = crs._save_config("gui_settings", {"a": 1})
    assert result["ok"] is True
    saved = json.loads(
        (config_env["config"] / "gui_settings.json").read_text(encoding="utf-8")
    )
    assert saved == {"a": 1}


def test_save_config_writes_json_from_string(config_env) -> None:
    result = crs._save_config("gui_settings", '{"a": 2}')
    assert result["ok"] is True
    saved = json.loads(
        (config_env["config"] / "gui_settings.json").read_text(encoding="utf-8")
    )
    assert saved == {"a": 2}


def test_save_config_rejects_invalid_json_string(config_env) -> None:
    result = crs._save_config("gui_settings", "{bad")
    assert result["ok"] is False
    assert "json invalido" in result["error"]


def test_save_config_rejects_non_string_for_text(config_env) -> None:
    result = crs._save_config("filters", 123)
    assert result["ok"] is False
    assert "string" in result["error"]


def test_save_config_validates_sources_text(config_env) -> None:
    # sources.txt exige nome|url|... — url sem http(s) deve ser rejeitada.
    result = crs._save_config("sources", "Globo|ftp://x/feed\n")
    assert result["ok"] is False
    assert "http://" in result["error"]


def test_save_config_appends_trailing_newline_for_text(config_env) -> None:
    crs._save_config("filters", "TS")
    assert (
        (config_env["config"] / "filters.txt")
        .read_text(encoding="utf-8")
        .endswith("\n")
    )


def test_save_config_creates_backup_when_overwriting(config_env) -> None:
    target = config_env["config"] / "filters.txt"
    target.write_text("ANTIGO\n", encoding="utf-8")
    crs._save_config("filters", "NOVO")
    backup = target.with_suffix(target.suffix + ".bak")
    assert backup.read_text(encoding="utf-8") == "ANTIGO\n"
    assert target.read_text(encoding="utf-8") == "NOVO\n"


def test_save_config_reports_byte_count(config_env) -> None:
    result = crs._save_config("filters", "abc")
    assert result["bytes"] == len(b"abc\n")


# ---------------------------------------------------------------------------
# latest_run_insights
# ---------------------------------------------------------------------------


def test_latest_run_insights_empty_when_no_reports(config_env) -> None:
    assert crs.latest_run_insights() == {"ok": False}


def test_latest_run_insights_skips_empty_day_dirs(config_env) -> None:
    (config_env["reports"] / "2026-01-02").mkdir()
    (config_env["reports"] / "2026-01-01").mkdir()
    # Nenhum dia tem arquivos → deve permanecer ok: False.
    assert crs.latest_run_insights() == {"ok": False}


def test_latest_run_insights_reads_logo_and_normalize(config_env) -> None:
    day = config_env["reports"] / "2026-08-07"
    day.mkdir()
    (day / "logo_report.json").write_text(
        json.dumps(
            {
                "sibling_reuse_enabled": True,
                "reused_from_sibling": 3,
                "streams_with_accessible_logo": 10,
                "streams_with_logo_after_reuse": 12,
                "adopted_logos": 2,
            }
        ),
        encoding="utf-8",
    )
    (day / "normalize.json").write_text(
        json.dumps(
            {
                "canonical_groups": True,
                "canonical_groups_applied": 5,
                "canonical_group_counts": {"News": 4, "Sports": 7, "Movies": 1},
            }
        ),
        encoding="utf-8",
    )

    insights = crs.latest_run_insights()
    assert insights["ok"] is True
    assert insights["date"] == "2026-08-07"
    assert insights["logos"]["reused_from_sibling"] == 3
    # top_groups ordena por contagem desc → Sports(7), News(4), Movies(1).
    assert insights["categories"]["top_groups"] == [
        ["Sports", 7],
        ["News", 4],
        ["Movies", 1],
    ]
    assert insights["categories"]["distinct_groups"] == 3


def test_latest_run_insights_picks_most_recent_day(config_env) -> None:
    older = config_env["reports"] / "2026-08-01"
    newer = config_env["reports"] / "2026-08-07"
    for d in (older, newer):
        d.mkdir()
        (d / "normalize.json").write_text(
            json.dumps({"canonical_group_counts": {"X": 1}}), encoding="utf-8"
        )
    insights = crs.latest_run_insights()
    assert insights["date"] == "2026-08-07"


def test_latest_run_insights_silences_corrupt_payload(config_env) -> None:
    day = config_env["reports"] / "2026-08-07"
    day.mkdir()
    (day / "logo_report.json").write_text("não é json", encoding="utf-8")
    (day / "normalize.json").write_text("{bad", encoding="utf-8")
    # Dia com payloads corrompidos é tratado como vazio → ok permanece False.
    assert crs.latest_run_insights() == {"ok": False}


def test_latest_run_insights_caps_top_groups_at_twelve(config_env) -> None:
    day = config_env["reports"] / "2026-08-07"
    day.mkdir()
    counts = {f"g{i:02d}": i for i in range(1, 30)}
    (day / "normalize.json").write_text(
        json.dumps({"canonical_group_counts": counts}), encoding="utf-8"
    )
    insights = crs.latest_run_insights()
    assert len(insights["categories"]["top_groups"]) == 12
    # O maior (g29=29) deve ser o primeiro após ordenação por contagem desc.
    assert insights["categories"]["top_groups"][0] == ["g29", 29]


# ---------------------------------------------------------------------------
# _remote_playlist_settings
# ---------------------------------------------------------------------------


def test_remote_playlist_settings_defaults_when_no_file(config_env) -> None:
    assert crs._remote_playlist_settings() == ("", 15)


def test_remote_playlist_settings_reads_url_and_interval(config_env) -> None:
    (config_env["config"] / "gui_settings.json").write_text(
        json.dumps(
            {
                "remote_playlist": {
                    "url": "https://x/playlists/functional.m3u",
                    "interval_minutes": 7,
                }
            }
        ),
        encoding="utf-8",
    )
    assert crs._remote_playlist_settings() == ("https://x/playlists/functional.m3u", 7)


def test_remote_playlist_settings_clamps_interval_to_minimum_one(config_env) -> None:
    # interval_minutes negativo é clampado para o mínimo de 1 minuto.
    (config_env["config"] / "gui_settings.json").write_text(
        json.dumps({"remote_playlist": {"interval_minutes": -5}}), encoding="utf-8"
    )
    assert crs._remote_playlist_settings() == ("", 1)


def test_remote_playlist_settings_treats_zero_as_default(config_env) -> None:
    # 0 é falsy no "or 15", então vira o default de 15 (não 1).
    (config_env["config"] / "gui_settings.json").write_text(
        json.dumps({"remote_playlist": {"interval_minutes": 0}}), encoding="utf-8"
    )
    assert crs._remote_playlist_settings() == ("", 15)


def test_remote_playlist_settings_handles_corrupt_json(config_env) -> None:
    (config_env["config"] / "gui_settings.json").write_text("{bad", encoding="utf-8")
    assert crs._remote_playlist_settings() == ("", 15)


# ---------------------------------------------------------------------------
# _remote_status_url
# ---------------------------------------------------------------------------


def test_remote_status_url_explicit_overrides_derivation(config_env) -> None:
    (config_env["config"] / "gui_settings.json").write_text(
        json.dumps({"remote_playlist": {"status_url": "https://status/explicit.json"}}),
        encoding="utf-8",
    )
    assert crs._remote_status_url() == "https://status/explicit.json"


def test_remote_status_url_derived_from_playlist(config_env) -> None:
    (config_env["config"] / "gui_settings.json").write_text(
        json.dumps(
            {"remote_playlist": {"url": "https://host/x/playlists/functional.m3u"}}
        ),
        encoding="utf-8",
    )
    assert crs._remote_status_url() == "https://host/x/dashboard/pipeline-status.json"


def test_remote_status_url_empty_when_playlist_missing_suffix(config_env) -> None:
    (config_env["config"] / "gui_settings.json").write_text(
        json.dumps({"remote_playlist": {"url": "https://host/other.m3u"}}),
        encoding="utf-8",
    )
    assert crs._remote_status_url() == ""


def test_remote_stats_url_derives_from_status_url(config_env) -> None:
    (config_env["config"] / "gui_settings.json").write_text(
        json.dumps(
            {
                "remote_playlist": {
                    "status_url": "https://host/path/pipeline-status.json"
                }
            }
        ),
        encoding="utf-8",
    )
    assert crs._remote_stats_url() == "https://host/path/stats.json"


# ---------------------------------------------------------------------------
# _remote_status_payload
# ---------------------------------------------------------------------------


def _settings_with_status(config_env, url: str) -> None:
    (config_env["config"] / "gui_settings.json").write_text(
        json.dumps({"remote_playlist": {"status_url": url}}), encoding="utf-8"
    )


def test_remote_status_payload_not_configured(config_env) -> None:
    payload = crs._remote_status_payload()
    assert payload["ok"] is False
    assert payload["configured"] is False


def test_remote_status_payload_success(config_env, monkeypatch) -> None:
    _settings_with_status(config_env, "https://status/ok.json")
    body = json.dumps({"ok": True, "updated_at": 1234}).encode()
    urlopen, _captured = _capture_request(_FakeResponse(body))
    monkeypatch.setattr(crs, "urlopen", urlopen)

    payload = crs._remote_status_payload()
    assert payload["ok"] is True
    assert payload["configured"] is True
    assert payload["updated_at"] == 1234


def test_remote_status_payload_http_error(config_env, monkeypatch) -> None:
    _settings_with_status(config_env, "https://status/err.json")

    def _raise(*_a, **_k):
        raise HTTPError("https://status/err.json", 503, "down", {}, None)

    monkeypatch.setattr(crs, "urlopen", _raise)

    payload = crs._remote_status_payload()
    assert payload["ok"] is False
    assert payload["configured"] is True
    assert "503" in payload["error"]


def test_remote_status_payload_network_error(config_env, monkeypatch) -> None:
    _settings_with_status(config_env, "https://status/net.json")

    def _raise(*_a, **_k):
        raise URLError("offline")

    monkeypatch.setattr(crs, "urlopen", _raise)

    payload = crs._remote_status_payload()
    assert payload["ok"] is False
    assert payload["configured"] is True
    assert "consultar" in payload["error"]


def test_remote_status_payload_timeout(config_env, monkeypatch) -> None:
    _settings_with_status(config_env, "https://status/slow.json")

    def _raise(*_a, **_k):
        raise TimeoutError("timed out")

    monkeypatch.setattr(crs, "urlopen", _raise)

    payload = crs._remote_status_payload()
    assert payload["ok"] is False
    assert payload["configured"] is True


def test_remote_status_payload_oversized(config_env, monkeypatch) -> None:
    _settings_with_status(config_env, "https://status/big.json")
    # 1 byte acima do limite → excede 1 MiB.
    big = b"{" + b" " * (crs.REMOTE_STATUS_MAX_BYTES)
    urlopen, _c = _capture_request(_FakeResponse(big))
    monkeypatch.setattr(crs, "urlopen", urlopen)

    payload = crs._remote_status_payload()
    assert payload["ok"] is False
    assert payload["configured"] is True
    assert "1 MiB" in payload["error"]


def test_remote_status_payload_invalid_json(config_env, monkeypatch) -> None:
    _settings_with_status(config_env, "https://status/bad.json")
    urlopen, _c = _capture_request(_FakeResponse("não é json".encode()))
    monkeypatch.setattr(crs, "urlopen", urlopen)

    payload = crs._remote_status_payload()
    assert payload["ok"] is False
    assert "inválido" in payload["error"]


def test_remote_status_payload_non_mapping(config_env, monkeypatch) -> None:
    _settings_with_status(config_env, "https://status/list.json")
    urlopen, _c = _capture_request(_FakeResponse(b"[1, 2, 3]"))
    monkeypatch.setattr(crs, "urlopen", urlopen)

    payload = crs._remote_status_payload()
    assert payload["ok"] is False
    assert "formato inválido" in payload["error"]


# ---------------------------------------------------------------------------
# _remote_stats_payload
# ---------------------------------------------------------------------------


def test_remote_stats_payload_none_when_not_configured(config_env) -> None:
    assert crs._remote_stats_payload() is None


def test_remote_stats_payload_success(config_env, monkeypatch) -> None:
    _settings_with_status(config_env, "https://host/pipeline-status.json")
    body = json.dumps(
        {"ok": True, "stats": {"channels": 100}, "latest_validation": {"passed": 90}}
    ).encode()
    urlopen, _c = _capture_request(_FakeResponse(body))
    monkeypatch.setattr(crs, "urlopen", urlopen)

    payload = crs._remote_stats_payload()
    assert payload["source"] == "remote"
    assert payload["stats"] == {"channels": 100}
    assert payload["latest_validation"] == {"passed": 90}


def test_remote_stats_payload_none_on_http_error(config_env, monkeypatch) -> None:
    _settings_with_status(config_env, "https://host/pipeline-status.json")

    def _raise(*_a, **_k):
        raise HTTPError("u", 500, "x", {}, None)

    monkeypatch.setattr(crs, "urlopen", _raise)
    assert crs._remote_stats_payload() is None


def test_remote_stats_payload_none_on_network_error(config_env, monkeypatch) -> None:
    _settings_with_status(config_env, "https://host/pipeline-status.json")

    def _raise(*_a, **_k):
        raise URLError("offline")

    monkeypatch.setattr(crs, "urlopen", _raise)
    assert crs._remote_stats_payload() is None


def test_remote_stats_payload_none_when_ok_false(config_env, monkeypatch) -> None:
    _settings_with_status(config_env, "https://host/pipeline-status.json")
    urlopen, _c = _capture_request(_FakeResponse(b'{"ok": false}'))
    monkeypatch.setattr(crs, "urlopen", urlopen)
    assert crs._remote_stats_payload() is None


def test_remote_stats_payload_none_when_stats_not_mapping(
    config_env, monkeypatch
) -> None:
    _settings_with_status(config_env, "https://host/pipeline-status.json")
    urlopen, _c = _capture_request(_FakeResponse(b'{"ok": true, "stats": [1, 2]}'))
    monkeypatch.setattr(crs, "urlopen", urlopen)
    assert crs._remote_stats_payload() is None


def test_remote_stats_payload_none_when_oversized(config_env, monkeypatch) -> None:
    """Status remoto > 1 MiB → None (linha 4133)."""
    _settings_with_status(config_env, "https://host/pipeline-status.json")
    big = b"{" + b" " * (crs.REMOTE_STATUS_MAX_BYTES)
    urlopen, _c = _capture_request(_FakeResponse(big))
    monkeypatch.setattr(crs, "urlopen", urlopen)
    assert crs._remote_stats_payload() is None


def test_remote_stats_payload_none_when_invalid_json(config_env, monkeypatch) -> None:
    """JSON inválido no status remoto → None (linhas 4136-4137)."""
    _settings_with_status(config_env, "https://host/pipeline-status.json")
    urlopen, _c = _capture_request(_FakeResponse(b"not json at all"))
    monkeypatch.setattr(crs, "urlopen", urlopen)
    assert crs._remote_stats_payload() is None


# ---------------------------------------------------------------------------
# _save_config — TypeError (não-serializável) e OSError (backup best-effort)
# ---------------------------------------------------------------------------


def test_save_config_rejects_non_serializable_json(config_env) -> None:
    """Objeto não-serializável como JSON → TypeError tratado (linhas 3805-3806)."""
    result = crs._save_config("gui_settings", {object()})
    assert result["ok"] is False
    assert "nao serializa" in result["error"]


def test_save_config_succeeds_when_backup_fails(config_env, monkeypatch) -> None:
    """Backup .bak falhando (OSError) é best-effort: o save prossegue (linhas 3823-3824)."""
    target = config_env["config"] / "filters.txt"
    target.write_text("ANTIGO\n", encoding="utf-8")
    original_write_text = Path.write_text

    def failing_backup(self, data, *args, **kwargs):
        # Faz só o arquivo .bak falhar; a escrita do alvo real prossegue.
        if self.suffix == ".bak":
            raise OSError("disk full")
        return original_write_text(self, data, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", failing_backup)
    result = crs._save_config("filters", "NOVO")
    assert result["ok"] is True
    assert target.read_text(encoding="utf-8") == "NOVO\n"


# ---------------------------------------------------------------------------
# _tor_proxy_environment — preset Tor sem proxy SOCKS e config corrompida
# ---------------------------------------------------------------------------


def test_tor_proxy_environment_without_socks_returns_error(config_env) -> None:
    """Sem proxy SOCKS configurado → mensagem de erro orientando o usuário (linha 2957)."""
    env, message = crs._tor_proxy_environment()
    assert env == {}
    assert "SOCKS" in message


def test_tor_proxy_environment_corrupt_settings_falls_back(config_env) -> None:
    """gui_settings.json corrompido → usa só variáveis de ambiente (linhas 2936-2937)."""
    (config_env["config"] / "gui_settings.json").write_text(
        "{bad json", encoding="utf-8"
    )
    env, message = crs._tor_proxy_environment()
    # Sem SOCKS no env de teste → mesma mensagem de erro.
    assert "SOCKS" in message
    assert env == {}


def test_tor_proxy_environment_returns_proxy_when_configured(config_env) -> None:
    (config_env["config"] / "gui_settings.json").write_text(
        json.dumps({"proxy": {"all_proxy": "socks5://127.0.0.1:9050"}}),
        encoding="utf-8",
    )
    env, message = crs._tor_proxy_environment()
    assert message is None
    # socks5:// é normalizado para socks5h:// (resolve DNS via Tor).
    assert env["ALL_PROXY"] == "socks5h://127.0.0.1:9050"
    assert env["all_proxy"] == "socks5h://127.0.0.1:9050"
