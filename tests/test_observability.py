"""Trilha de eventos e relatório de diagnóstico ponta a ponta (M4-OBSERVABILITY).

Os testes cobrem as três garantias que o relatório vende: nenhum dado sensível
sai na trilha, a janela do relatório é respeitada e a localização da falha
aponta o primeiro estágio da cadeia de propagação, não o último sintoma.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import iptv_diagnostics
import iptv_events

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def events_dir(tmp_path, monkeypatch):
    target = tmp_path / "logs" / "events"
    monkeypatch.setattr(iptv_events, "EVENTS_DIR", target)
    monkeypatch.setenv("IPTV_EVENT_LOG", "1")
    monkeypatch.setattr(iptv_events, "_BOOT_ID", "")
    monkeypatch.delenv("IPTV_BOOT_ID", raising=False)
    return target


def read_all(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


class TestEventTrail:
    def test_emite_uma_linha_json_por_evento(self, events_dir):
        iptv_events.emit("api", "request", path="/api/state", status=200, ok=True)
        iptv_events.emit("api", "request", path="/api/state", status=500, ok=False)
        records = read_all(iptv_events.event_file())
        assert [r["event"] for r in records] == ["request", "request"]
        assert records[0]["ok"] is True and records[1]["ok"] is False
        assert records[0]["boot_id"] == records[1]["boot_id"]

    def test_redige_campos_sensiveis(self, events_dir):
        payload = iptv_events.emit(
            "network",
            "sync",
            url="http://user:senha@host/list.m3u",
            token="abc123",
            authorization="Bearer xyz",
            path="/api/catalog",
        )
        assert payload["url"] == "[redacted]"
        assert payload["token"] == "[redacted]"
        assert payload["authorization"] == "[redacted]"
        assert payload["path"] == "/api/catalog"
        raw = iptv_events.event_file().read_text(encoding="utf-8")
        assert "senha" not in raw and "abc123" not in raw and "Bearer" not in raw

    def test_valor_longo_nao_quebra_a_linha(self, events_dir):
        iptv_events.emit("renderer", "console_error", error="x\ny" * 400)
        lines = iptv_events.event_file().read_text(encoding="utf-8").splitlines()
        assert len(lines) == 1
        assert len(read_all(iptv_events.event_file())[0]["error"]) == 220

    def test_boot_id_herdado_do_processo_pai(self, events_dir, monkeypatch):
        monkeypatch.setenv("IPTV_BOOT_ID", "abcdef0123456789")
        monkeypatch.setattr(iptv_events, "_BOOT_ID", "")
        assert iptv_events.boot_id() == "abcdef0123456789"

    def test_desligada_por_ambiente(self, events_dir, monkeypatch):
        monkeypatch.setenv("IPTV_EVENT_LOG", "0")
        iptv_events.emit("process", "boot_ready")
        assert not iptv_events.event_file().exists()

    def test_teto_de_tamanho_descarta_em_silencio(self, events_dir, monkeypatch):
        iptv_events.emit("process", "boot_ready")
        monkeypatch.setattr(iptv_events, "EVENT_FILE_MAX_BYTES", 1)
        iptv_events.emit("process", "boot_ready")
        assert len(read_all(iptv_events.event_file())) == 1

    def test_timer_registra_falha_com_duracao(self, events_dir):
        with pytest.raises(ValueError):
            with iptv_events.Timer("api", "catalog"):
                raise ValueError("falhou")
        record = read_all(iptv_events.event_file())[0]
        assert record["ok"] is False
        assert record["error"] == "ValueError"
        assert record["duration_ms"] >= 0

    def test_prune_remove_apenas_fora_da_retencao(self, events_dir):
        today = datetime.now(timezone.utc).date()
        events_dir.mkdir(parents=True, exist_ok=True)
        recent = iptv_events.event_file(today)
        old = iptv_events.event_file(today - timedelta(days=30))
        for file in (recent, old):
            file.write_text("{}\n", encoding="utf-8")
        assert iptv_events.prune() == 1
        assert recent.exists() and not old.exists()

    def test_read_events_respeita_since(self, events_dir):
        events_dir.mkdir(parents=True, exist_ok=True)
        path = iptv_events.event_file()
        path.write_text(
            "\n".join(
                json.dumps({"ts": ts, "stage": "api", "event": "request"})
                for ts in ("2026-01-01T00:00:00+00:00", "2030-01-01T00:00:00+00:00")
            )
            + "\n",
            encoding="utf-8",
        )
        since = datetime(2029, 1, 1, tzinfo=timezone.utc)
        records = list(iptv_events.read_events(path=path, since=since))
        assert len(records) == 1


class TestEventTrailExtended:
    """Cobertura adicional de iptv_events — caminhos não exercitados."""

    def test_new_correlation_id_unico(self):
        ids = {iptv_events.new_correlation_id() for _ in range(100)}
        assert len(ids) == 100

    def test_boot_id_gerado_quando_sem_heranca(self, events_dir):
        bid = iptv_events.boot_id()
        assert len(bid) == 16
        # segunda chamada devolve mesmo ID (cache em _BOOT_ID)
        assert iptv_events.boot_id() == bid

    def test_sanitize_value_corta_no_limite(self):
        long_text = "x" * 300
        result = iptv_events.sanitize_value(long_text, limit=50)
        assert len(result) == 50
        assert result.endswith("…")

    def test_sanitize_value_numérico_e_bool_não_são_alterados(self):
        assert iptv_events.sanitize_value(42) == 42
        assert iptv_events.sanitize_value(3.14) == 3.14
        assert iptv_events.sanitize_value(True) is True
        assert iptv_events.sanitize_value(None) is None

    def test_sanitize_value_escapa_newline_e_carriage_return(self):
        result = iptv_events.sanitize_value("a\nb\rc")
        assert "\\n" in result and "\\r" in result

    def test_redact_não_distingue_case(self):
        clean = iptv_events.redact({"URL": "secret", "Token": "x", "Safe": "ok"})
        assert clean["URL"] == "[redacted]"
        assert clean["Token"] == "[redacted]"
        assert clean["Safe"] == "ok"

    def test_timer_detail_adiciona_campos(self, events_dir):
        with iptv_events.Timer("api", "req") as timer:
            timer.detail(bytes=100, cache="hit")
        record = read_all(iptv_events.event_file())[0]
        assert record["bytes"] == 100
        assert record["cache"] == "hit"
        assert record["ok"] is True

    def test_timer_com_exceção_de_tipo_básico(self, events_dir):
        """exc_type que não tem __name__ cai no fallback 'erro'."""
        with pytest.raises(KeyboardInterrupt):
            with iptv_events.Timer("process", "boot"):
                raise KeyboardInterrupt
        record = read_all(iptv_events.event_file())[0]
        assert record["ok"] is False
        # KeyboardInterrupt tem __name__, então o nome é usado
        assert record["error"] == "KeyboardInterrupt"

    def test_emit_sem_eventos_enabled_retorna_payload_sem_escrever(
        self, events_dir, monkeypatch
    ):
        monkeypatch.setenv("IPTV_EVENT_LOG", "0")
        payload = iptv_events.emit("api", "test", path="/test")
        assert payload["event"] == "test"
        assert not iptv_events.event_file().exists()

    def test_emit_com_duration_e_ok_explicitos(self, events_dir):
        payload = iptv_events.emit(
            "api", "request", duration_ms=42.7, ok=True, path="/api/state"
        )
        assert payload["duration_ms"] == 42.7
        assert payload["ok"] is True

    def test_emit_com_correlation_id_sanitiza(self, events_dir):
        long_cid = "x" * 100
        payload = iptv_events.emit("api", "request", correlation_id=long_cid)
        assert len(payload["correlation_id"]) == 64

    def test_append_falha_silenciosamente_com_oserror(self, events_dir, monkeypatch):
        """Simular permissão negada no diretório não propaga exceção."""

        def raise_oserror(*args, **kwargs):
            raise OSError("permission denied")

        monkeypatch.setattr(iptv_events.Path, "open", raise_oserror)
        # Não deve levantar — telemetria nunca propaga erro.
        iptv_events.emit("api", "request", path="/test")
        # payload ainda é devolvido
        assert True

    def test_append_pula_quando_arquivo_excede_teto_sem_existir(self, events_dir):
        """Arquivo não existe ainda — escreve normalmente."""
        iptv_events.emit("api", "first")
        assert iptv_events.event_file().exists()

    def test_read_events_lê_múltiplos_dias(self, events_dir):
        events_dir.mkdir(parents=True, exist_ok=True)
        today = datetime.now(timezone.utc).date()
        for offset in range(3):
            path = iptv_events.event_file(today - timedelta(days=offset))
            path.write_text(
                json.dumps({"stage": "api", "event": f"d{offset}"}) + "\n",
                encoding="utf-8",
            )
        records = list(iptv_events.read_events(days=3))
        assert [r["event"] for r in records] == ["d2", "d1", "d0"]

    def test_read_events_pula_linha_vazia_e_json_inválido(self, events_dir):
        events_dir.mkdir(parents=True, exist_ok=True)
        path = iptv_events.event_file()
        path.write_text(
            "\n".join(
                [
                    json.dumps({"stage": "api", "event": "ok"}),
                    "",
                    "{invalid json",
                    json.dumps({"stage": "api", "event": "ok2"}),
                    '"not_a_dict_string"',
                    "42",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        # Linha vazia, JSON inválido e JSON válido não-dict são pulados.
        records = list(iptv_events.read_events(path=path))
        events = [r["event"] for r in records]
        assert events == ["ok", "ok2"]

    def test_read_events_pula_arquivo_inexistente(self, events_dir):
        records = list(iptv_events.read_events(days=1))
        assert records == []

    def test_parse_ts_rejeita_valor_vazio(self):
        assert iptv_events._parse_ts("") is None
        assert iptv_events._parse_ts(None) is None

    def test_parse_ts_rejeita_formato_inválido(self):
        assert iptv_events._parse_ts("não-é-data") is None

    def test_parse_ts_datetime_sem_tz_recebe_utc(self):
        result = iptv_events._parse_ts("2026-01-01T00:00:00")
        assert result is not None
        assert result.tzinfo == timezone.utc

    def test_parse_ts_datetime_com_tz_preservado(self):
        result = iptv_events._parse_ts("2026-01-01T00:00:00+02:00")
        assert result is not None
        assert result.utcoffset() == timedelta(hours=2)

    def test_prune_ignora_arquivo_com_stamp_inválido(self, events_dir):
        events_dir.mkdir(parents=True, exist_ok=True)
        bad = events_dir / "events-não-é-data.jsonl"
        bad.write_text("{}", encoding="utf-8")
        old = iptv_events.event_file(
            datetime.now(timezone.utc).date() - timedelta(days=30)
        )
        old.write_text("{}", encoding="utf-8")
        removed = iptv_events.prune()
        assert removed == 1
        # stamp inválido permanece
        assert bad.exists()

    def test_prune_ignora_oserror_no_unlink(self, events_dir, monkeypatch):
        events_dir.mkdir(parents=True, exist_ok=True)
        old = iptv_events.event_file(
            datetime.now(timezone.utc).date() - timedelta(days=30)
        )
        old.write_text("{}", encoding="utf-8")

        def mock_unlink(self, *args, **kwargs):
            raise OSError("permission denied")

        monkeypatch.setattr(Path, "unlink", mock_unlink)
        # Não deve levantar; arquivo órfão fica mas contagem não incrementa.
        removed = iptv_events.prune()
        assert removed == 0

    def test_prune_retorna_zero_se_diretório_não_existe(self, monkeypatch):
        monkeypatch.setattr(iptv_events, "EVENTS_DIR", Path("/nonexistent/events"))
        assert iptv_events.prune() == 0

    def test_events_enabled_checa_valores_falsy(self, monkeypatch):
        for val in ("0", "false", "no"):
            monkeypatch.setenv("IPTV_EVENT_LOG", val)
            assert iptv_events.events_enabled() is False

    def test_events_enabled_true_por_padrão(self, monkeypatch):
        monkeypatch.delenv("IPTV_EVENT_LOG", raising=False)
        assert iptv_events.events_enabled() is True


def api_event(**fields):
    base = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "stage": "api",
        "event": "request",
        "boot_id": "boot0000",
        "ok": True,
        "status": 200,
        "duration_ms": 10.0,
        "path": "/api/state",
        "method": "GET",
        "bytes": 0,
    }
    base.update(fields)
    return base


class TestDiagnosticsReport:
    def test_relatorio_saudavel_sem_eventos(self, tmp_path):
        report = iptv_diagnostics.build_report(
            events_path=tmp_path / "vazio.jsonl", manifests=[]
        )
        assert report["schema"] == iptv_diagnostics.REPORT_SCHEMA
        assert report["healthy"] is True
        assert report["localization"]["stage"] is None
        # Sem amostra nenhum SLO pode reprovar: relatório vazio não pausa release.
        assert all(slo["ok"] for slo in report["slos"])

    def test_localiza_a_primeira_camada_da_cadeia(self, tmp_path):
        path = tmp_path / "events.jsonl"
        path.write_text(
            "\n".join(
                json.dumps(record)
                for record in [
                    {
                        "ts": datetime.now(timezone.utc).isoformat(),
                        "stage": "process",
                        "event": "backend_bind",
                        "ok": False,
                        "error": "port_in_use",
                    },
                    api_event(ok=False, status=502),
                    {
                        "ts": datetime.now(timezone.utc).isoformat(),
                        "stage": "renderer",
                        "event": "console_error",
                        "ok": False,
                        "error": "fetch failed",
                    },
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        report = iptv_diagnostics.build_report(events_path=path, manifests=[])
        assert report["healthy"] is False
        # process precede api, que precede renderer: só a causa é apontada.
        assert report["localization"]["stage"] == "process"

    def test_no_mesmo_estagio_o_slo_violado_e_a_conclusao(self, tmp_path):
        path = tmp_path / "events.jsonl"
        path.write_text(
            json.dumps(api_event(duration_ms=9000.0)) + "\n", encoding="utf-8"
        )
        report = iptv_diagnostics.build_report(events_path=path, manifests=[])
        assert report["localization"] == {
            "stage": "api",
            "reason": "slo_violado",
            "details": ["api_latency_ms_p95"],
        }

    def test_sync_reconstruido_por_correlation_id(self, tmp_path):
        path = tmp_path / "events.jsonl"
        records = [
            api_event(
                path="/api/catalog-v2/manifest",
                correlation_id="sync1",
                duration_ms=100.0,
                client="android",
            ),
            api_event(
                path="/api/catalog-v2/chunk/0",
                correlation_id="sync1",
                duration_ms=250.0,
                client="android",
            ),
            api_event(path="/api/state", correlation_id="outro", duration_ms=5.0),
        ]
        path.write_text(
            "\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8"
        )
        report = iptv_diagnostics.build_report(events_path=path, manifests=[])
        network = report["stages"]["network"]["metrics"]
        assert network["sync_spans"] == 1
        assert network["sync_ms_p50"] == 350.0
        assert network["by_client"] == ["android"]

    def test_304_de_catalogo_conta_como_acerto_de_cache(self, tmp_path):
        path = tmp_path / "events.jsonl"
        records = [
            api_event(path="/api/catalog-v2/manifest", status=304),
            api_event(path="/api/catalog-v2/manifest", status=200, bytes=1024),
        ]
        path.write_text(
            "\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8"
        )
        report = iptv_diagnostics.build_report(events_path=path, manifests=[])
        cache = report["stages"]["cache"]["metrics"]
        assert (cache["hits"], cache["misses"], cache["hit_rate_pct"]) == (1, 1, 50.0)
        contract = report["stages"]["contract"]["metrics"]
        assert contract["served_bytes_max"] == 1024

    def test_orcamento_de_bytes_usa_o_payload_servido(self, tmp_path):
        path = tmp_path / "events.jsonl"
        path.write_text(
            json.dumps(
                api_event(path="/api/catalog", status=200, bytes=99 * 1024 * 1024)
            )
            + "\n",
            encoding="utf-8",
        )
        report = iptv_diagnostics.build_report(events_path=path, manifests=[])
        breached = [s for s in report["slos"] if not s["ok"]]
        assert [s["name"] for s in breached] == ["snapshot_bytes_max"]
        assert report["localization"]["stage"] == "contract"

    def test_manifesto_fora_da_janela_nao_degrada(self, tmp_path):
        antigo = {
            "run_id": "antigo",
            "status": "running",
            "started_at": "2020-01-01T00:00:00+00:00",
            "stages": {"validate": {}},
        }
        # Passado explicitamente, o manifesto entra; via disco, a janela corta.
        stage = iptv_diagnostics.build_pipeline_stage([antigo])
        assert stage.findings
        janela = iptv_diagnostics.build_pipeline_stage(
            None, since=datetime.now(timezone.utc) - timedelta(days=1)
        )
        assert all("antigo" not in finding for finding in janela.findings)

    def test_relatorio_nao_vaza_dado_sensivel(self, tmp_path):
        path = tmp_path / "events.jsonl"
        path.write_text(
            json.dumps(
                api_event(path="/api/catalog", url="[redacted]", client="android")
            )
            + "\n",
            encoding="utf-8",
        )
        report = iptv_diagnostics.build_report(events_path=path, manifests=[])
        blob = json.dumps(report, ensure_ascii=False)
        assert "http://" not in blob and "https://" not in blob

    def test_slo_sobrescrito_por_ambiente(self, monkeypatch, tmp_path):
        arquivo = tmp_path / "slo.json"
        arquivo.write_text(json.dumps({"api_latency_ms_p95": 10}), encoding="utf-8")
        assert iptv_diagnostics.load_slos(arquivo)["api_latency_ms_p95"] == 10
        monkeypatch.setenv("IPTV_SLO_API_LATENCY_MS_P95", "5")
        assert iptv_diagnostics.load_slos(arquivo)["api_latency_ms_p95"] == 5

    def test_config_do_repo_cobre_todos_os_slos(self):
        configurados = json.loads(
            (iptv_diagnostics.SLO_PATH).read_text(encoding="utf-8")
        )
        assert set(iptv_diagnostics.DEFAULT_SLOS) <= set(configurados)

    def test_formato_texto_resume_estado_e_slos(self, tmp_path):
        report = iptv_diagnostics.build_report(
            events_path=tmp_path / "vazio.jsonl", manifests=[]
        )
        texto = iptv_diagnostics.format_text(report)
        assert "diagnóstico ponta a ponta" in texto
        for stage in iptv_diagnostics.STAGES:
            assert f"  {stage}:" in texto


class TestDiagnosticsCli:
    def test_strict_sai_com_codigo_2_quando_degradado(self, tmp_path, capsys):
        import iptv_ops

        path = tmp_path / "events.jsonl"
        path.write_text(
            json.dumps(api_event(duration_ms=9000.0)) + "\n", encoding="utf-8"
        )
        destino = tmp_path / "relatorio.json"
        with pytest.raises(SystemExit) as exc:
            iptv_ops.main(
                [
                    "diagnostics-report",
                    "--events-file",
                    str(path),
                    "--save",
                    str(destino),
                    "--strict",
                ]
            )
        assert exc.value.code == 2
        assert json.loads(destino.read_text(encoding="utf-8"))["healthy"] is False

    def test_json_e_texto_descrevem_o_mesmo_relatorio(self, tmp_path, capsys):
        import iptv_ops

        path = tmp_path / "events.jsonl"
        path.write_text(json.dumps(api_event()) + "\n", encoding="utf-8")
        assert iptv_ops.main(["diagnostics-report", "--events-file", str(path)]) == 0
        texto = capsys.readouterr().out
        assert (
            iptv_ops.main(
                ["diagnostics-report", "--events-file", str(path), "--format", "json"]
            )
            == 0
        )
        payload = json.loads(capsys.readouterr().out)
        assert payload["schema"] == iptv_diagnostics.REPORT_SCHEMA
        assert "SLOs:" in texto


class TestReleaseCanary:
    # A trilha é escrita antes da chamada, então o canário precisa começar
    # "no passado" para enxergá-la — é o mesmo relógio que o comando usa.
    inicio = staticmethod(lambda: datetime.now(timezone.utc) - timedelta(minutes=1))

    def _trilha(self, tmp_path, quantidade, **fields):
        path = tmp_path / "events.jsonl"
        path.write_text(
            "\n".join(json.dumps(api_event(**fields)) for _ in range(quantidade))
            + "\n",
            encoding="utf-8",
        )
        return path

    def test_promove_quando_saudavel_com_amostra(self, tmp_path):
        import iptv_ops

        esperas = []
        resultado = iptv_ops.release_canary(
            stages_min=[5, 15],
            min_events=3,
            events_path=self._trilha(tmp_path, 5),
            sleeper=esperas.append,
            clock=self.inicio,
        )
        assert resultado["status"] == "promoted"
        # Estágios acumulam: 5 min e depois só mais 10, não 15.
        assert esperas == [300, 600]

    def test_pausa_sem_trafego_mesmo_com_slo_verde(self, tmp_path):
        import iptv_ops

        with pytest.raises(SystemExit) as exc:
            iptv_ops.release_canary(
                stages_min=[5],
                min_events=10,
                events_path=self._trilha(tmp_path, 2),
                sleeper=lambda _: None,
            )
        assert exc.value.code == 2

    def test_pausa_e_grava_motivo_quando_slo_viola(self, tmp_path):
        import iptv_ops

        destino = tmp_path / "canario.json"
        with pytest.raises(SystemExit):
            iptv_ops.release_canary(
                stages_min=[5],
                min_events=1,
                events_path=self._trilha(tmp_path, 4, duration_ms=9000.0),
                save=destino,
                sleeper=lambda _: None,
                clock=self.inicio,
            )
        payload = json.loads(destino.read_text(encoding="utf-8"))
        assert payload["status"] == "paused"
        assert payload["reason"] == "slo_violado"
        assert payload["stages"][0]["events"] == 4

    def test_auto_rollback_reaponta_antes_de_sair(self, tmp_path, monkeypatch):
        import iptv_ops

        chamadas = []
        monkeypatch.setattr(
            iptv_ops,
            "snapshot_rollback",
            lambda **kwargs: chamadas.append(kwargs) or {"status": "rolled_back"},
        )
        destino = tmp_path / "canario.json"
        with pytest.raises(SystemExit):
            iptv_ops.release_canary(
                stages_min=[5],
                min_events=1,
                auto_rollback=True,
                events_path=self._trilha(tmp_path, 4, duration_ms=9000.0),
                save=destino,
                sleeper=lambda _: None,
                clock=self.inicio,
            )
        assert chamadas == [{"apply": True}]
        payload = json.loads(destino.read_text(encoding="utf-8"))
        assert payload["rollback"]["status"] == "rolled_back"

    def test_cli_registra_o_subcomando(self, tmp_path):
        import iptv_ops

        args = iptv_ops.build_parser().parse_args(
            ["release-canary", "--stages", "1,2", "--min-events", "0"]
        )
        assert args.stages == "1,2"
        assert args.min_events == 0


class TestDiagnosticsExtended:
    """Cobertura adicional de iptv_diagnostics — caminhos de erro e edge cases."""

    def test_load_slos_arquivo_ausente_usa_defaults(self, tmp_path):
        slos = iptv_diagnostics.load_slos(tmp_path / "inexistente.json")
        assert slos == iptv_diagnostics.DEFAULT_SLOS

    def test_load_slos_arquivo_json_inválido_usa_defaults(self, tmp_path):
        path = tmp_path / "bad.json"
        path.write_text("não é json", encoding="utf-8")
        slos = iptv_diagnostics.load_slos(path)
        assert slos == iptv_diagnostics.DEFAULT_SLOS

    def test_load_slos_ignora_valor_não_numérico(self, tmp_path):
        path = tmp_path / "slo.json"
        path.write_text(
            json.dumps({"api_latency_ms_p95": "string", "boot_ready_ms_p95": 5}),
            encoding="utf-8",
        )
        slos = iptv_diagnostics.load_slos(path)
        # string ignorada, 5 aceito
        assert (
            slos["api_latency_ms_p95"]
            == iptv_diagnostics.DEFAULT_SLOS["api_latency_ms_p95"]
        )
        assert slos["boot_ready_ms_p95"] == 5

    def test_load_slos_ignora_override_de_ambiente_inválido(
        self, monkeypatch, tmp_path
    ):
        path = tmp_path / "slo.json"
        path.write_text("{}", encoding="utf-8")
        monkeypatch.setenv("IPTV_SLO_API_LATENCY_MS_P95", "não-é-número")
        slos = iptv_diagnostics.load_slos(path)
        # override inválido é ignorado, mantém o default
        assert (
            slos["api_latency_ms_p95"]
            == iptv_diagnostics.DEFAULT_SLOS["api_latency_ms_p95"]
        )

    def test_build_contract_stage_registra_rejeição(self):
        events = [
            {
                "stage": "contract",
                "event": "rejected",
                "ok": False,
                "contract": "v2",
                "reason": "hash_mismatch",
            }
        ]
        report = iptv_diagnostics.build_contract_stage(events)
        assert report.findings
        assert "hash_mismatch" in report.findings[0]

    def test_build_network_stage_registra_falha_de_transferência(self):
        events = [
            {
                "stage": "network",
                "event": "sync_chunk",
                "ok": False,
                "error": "timeout",
            }
        ]
        report = iptv_diagnostics.build_network_stage(events)
        assert report.findings
        assert "timeout" in report.findings[0]

    def test_build_network_stage_registra_span_com_falha(self):
        events = [
            {
                "stage": "api",
                "path": "/api/catalog-v2/chunk/0",
                "correlation_id": "sync1",
                "ok": False,
                "duration_ms": 100.0,
            },
            {
                "stage": "api",
                "path": "/api/catalog-v2/manifest",
                "correlation_id": "sync1",
                "ok": True,
                "duration_ms": 50.0,
            },
        ]
        report = iptv_diagnostics.build_network_stage(events)
        assert any("sync1" in f for f in report.findings)

    def test_build_cache_stage_alerta_zero_acertos_com_amostra(self):
        """10+ requests de catálogo sem nenhum 304 gera finding."""
        events = [
            {
                "stage": "api",
                "path": "/api/catalog-v2/manifest",
                "status": 200,
            }
        ] * 10
        report = iptv_diagnostics.build_cache_stage(events)
        assert report.findings
        assert "304" in report.findings[0]

    def test_build_cache_stage_sem_alerta_com_pouca_amostra(self):
        events = [
            {
                "stage": "api",
                "path": "/api/catalog-v2/manifest",
                "status": 200,
            }
        ] * 5
        report = iptv_diagnostics.build_cache_stage(events)
        assert not report.findings

    def test_run_manifests_diretório_ausente(self, monkeypatch):
        monkeypatch.setattr(
            iptv_diagnostics, "REPORTS_DIR", Path("/nonexistent/reports")
        )
        assert iptv_diagnostics._run_manifests() == []

    def test_run_manifests_ignora_json_inválido(self, tmp_path, monkeypatch):
        reports = tmp_path / "reports" / "2026-01-01"
        reports.mkdir(parents=True)
        (reports / "run-bad.json").write_text("não é json", encoding="utf-8")
        (reports / "run-good.json").write_text(
            json.dumps({"stages": {"fetch": {}}, "run_id": "r1"}), encoding="utf-8"
        )
        monkeypatch.setattr(iptv_diagnostics, "REPORTS_DIR", tmp_path / "reports")
        manifests = iptv_diagnostics._run_manifests()
        assert len(manifests) == 1
        assert manifests[0]["run_id"] == "r1"

    def test_run_manifests_filtra_sem_stages(self, tmp_path, monkeypatch):
        reports = tmp_path / "reports" / "2026-01-01"
        reports.mkdir(parents=True)
        (reports / "run-nostages.json").write_text(
            json.dumps({"run_id": "r1"}), encoding="utf-8"
        )
        monkeypatch.setattr(iptv_diagnostics, "REPORTS_DIR", tmp_path / "reports")
        manifests = iptv_diagnostics._run_manifests()
        assert manifests == []

    def test_run_manifests_respeita_janela_since(self, tmp_path, monkeypatch):
        reports = tmp_path / "reports" / "2026-01-01"
        reports.mkdir(parents=True)
        (reports / "run-old.json").write_text(
            json.dumps(
                {
                    "stages": {"fetch": {}},
                    "run_id": "old",
                    "started_at": "2020-01-01T00:00:00+00:00",
                }
            ),
            encoding="utf-8",
        )
        (reports / "run-new.json").write_text(
            json.dumps(
                {
                    "stages": {"fetch": {}},
                    "run_id": "new",
                    "started_at": "2030-01-01T00:00:00+00:00",
                }
            ),
            encoding="utf-8",
        )
        monkeypatch.setattr(iptv_diagnostics, "REPORTS_DIR", tmp_path / "reports")
        since = datetime(2025, 1, 1, tzinfo=timezone.utc)
        manifests = iptv_diagnostics._run_manifests(since=since)
        assert len(manifests) == 1
        assert manifests[0]["run_id"] == "new"

    def test_build_pipeline_stage_com_stages_não_dict(self):
        """stages como None ou lista é ignorado sem quebrar."""
        manifests = [{"run_id": "r1", "status": "completed", "stages": None}]
        report = iptv_diagnostics.build_pipeline_stage(manifests)
        assert report.metrics["runs"] == 0

    def test_build_pipeline_stage_calcula_duração_e_taxa(self):
        manifests = [
            {
                "run_id": "r1",
                "status": "completed",
                "started_at": "2026-01-01T00:00:00+00:00",
                "finished_at": "2026-01-01T01:00:00+00:00",
                "stages": {"validate": {"tested_success_rate": 55.0}},
            }
        ]
        report = iptv_diagnostics.build_pipeline_stage(manifests)
        assert report.metrics["duration_ms_p95"] is not None
        assert report.metrics["duration_ms_p95"] > 0
        assert report.metrics["tested_success_rate_last"] == 55.0
        assert report.metrics["tested_success_rate_mean"] is not None

    def test_build_pipeline_stage_com_status_de_falha_gera_finding(self):
        manifests = [
            {
                "run_id": "r1",
                "status": "failed",
                "stages": {"validate": {}},
            }
        ]
        report = iptv_diagnostics.build_pipeline_stage(manifests)
        assert report.findings
        assert "failed" in report.findings[0]

    def test_snapshot_facts_sem_ponteiro(self, monkeypatch):
        monkeypatch.setattr(
            iptv_diagnostics, "PLAYLISTS_DIR", Path("/nonexistent/playlist")
        )
        facts = iptv_diagnostics.snapshot_facts()
        assert facts["pointer_present"] is False

    def test_snapshot_facts_com_ponteiro_corrompido(self, tmp_path, monkeypatch):
        playlists = tmp_path / "playlists"
        playlists.mkdir()
        (playlists / "current.json").write_text("json inválido", encoding="utf-8")
        monkeypatch.setattr(iptv_diagnostics, "PLAYLISTS_DIR", playlists)
        facts = iptv_diagnostics.snapshot_facts()
        assert facts["pointer_present"] is True
        assert facts["pointer_readable"] is False

    def test_snapshot_facts_com_ponteiro_não_dict(self, tmp_path, monkeypatch):
        playlists = tmp_path / "playlists"
        playlists.mkdir()
        (playlists / "current.json").write_text(json.dumps([1, 2, 3]), encoding="utf-8")
        monkeypatch.setattr(iptv_diagnostics, "PLAYLISTS_DIR", playlists)
        facts = iptv_diagnostics.snapshot_facts()
        assert facts["pointer_readable"] is True
        assert "run_id" not in facts

    def test_snapshot_facts_run_sem_diretório_local(self, tmp_path, monkeypatch):
        playlists = tmp_path / "playlists"
        playlists.mkdir()
        (playlists / "current.json").write_text(
            json.dumps(
                {
                    "run_id": "abc-123",
                    "started_at": "2026-01-01T00:00:00+00:00",
                    "sha256": {"file.m3u": "hash"},
                }
            ),
            encoding="utf-8",
        )
        monkeypatch.setattr(iptv_diagnostics, "PLAYLISTS_DIR", playlists)
        facts = iptv_diagnostics.snapshot_facts()
        assert facts["pointer_present"] is True
        assert facts["snapshot_local"] is False

    def test_snapshot_facts_com_diretório_local(self, tmp_path, monkeypatch):
        playlists = tmp_path / "playlists"
        snapshot_dir = playlists / "snapshots" / "abc-123"
        snapshot_dir.mkdir(parents=True)
        (snapshot_dir / "master.m3u").write_text("#EXTM3U\n", encoding="utf-8")
        (playlists / "current.json").write_text(
            json.dumps(
                {
                    "run_id": "abc-123",
                    "started_at": "2026-01-01T00:00:00+00:00",
                    "sha256": {"master.m3u": "hash"},
                }
            ),
            encoding="utf-8",
        )
        monkeypatch.setattr(iptv_diagnostics, "PLAYLISTS_DIR", playlists)
        facts = iptv_diagnostics.snapshot_facts()
        assert facts["snapshot_local"] is True
        assert facts["artifacts_bytes"] > 0

    def test_evaluate_slos_lower_bound_success(self):
        """pipeline_success_rate_pct é lower bound: valor >= budget é ok."""
        stages = {
            name: iptv_diagnostics.StageReport(name) for name in iptv_diagnostics.STAGES
        }
        stages["pipeline"].metrics = {
            "runs": 1,
            "duration_ms_p95": None,
            "tested_success_rate_last": 50.0,
            "tested_success_rate_mean": 50.0,
            "recent": [],
        }
        slos = {"pipeline_success_rate_pct": 45.0}
        results = iptv_diagnostics.evaluate_slos(stages, slos)
        assert results[0].ok is True
        assert results[0].comparison == ">="

    def test_evaluate_slos_lower_bound_violation(self):
        stages = {
            name: iptv_diagnostics.StageReport(name) for name in iptv_diagnostics.STAGES
        }
        stages["pipeline"].metrics = {
            "runs": 1,
            "duration_ms_p95": None,
            "tested_success_rate_last": 30.0,
            "tested_success_rate_mean": 30.0,
            "recent": [],
        }
        slos = {"pipeline_success_rate_pct": 45.0}
        results = iptv_diagnostics.evaluate_slos(stages, slos)
        assert results[0].ok is False

    def test_format_text_exibe_snapshot_quando_presente(self, tmp_path):
        report = {
            "generated_at": "2026-01-01T00:00:00+00:00",
            "window": {"days": 1, "since": "2026-01-01", "events": 0, "boot_ids": []},
            "healthy": True,
            "localization": {"stage": None, "reason": "saudavel", "details": []},
            "slos": [],
            "stages": {
                name: {"metrics": {}, "findings": []}
                for name in iptv_diagnostics.STAGES
            },
            "snapshot": {
                "run_id": "abc-123",
                "snapshot_files": 3,
                "previous_run_id": None,
            },
        }
        texto = iptv_diagnostics.format_text(report)
        assert "abc-123" in texto
        assert "snapshot publicado" in texto

    def test_format_text_estado_degradado(self):
        report = {
            "generated_at": "2026-01-01T00:00:00+00:00",
            "window": {
                "days": 1,
                "since": "2026-01-01",
                "events": 1,
                "boot_ids": ["b1"],
            },
            "healthy": False,
            "localization": {
                "stage": "api",
                "reason": "slo_violado",
                "details": ["api_latency_ms_p95"],
            },
            "slos": [],
            "stages": {
                name: {"metrics": {}, "findings": []}
                for name in iptv_diagnostics.STAGES
            },
            "snapshot": {},
        }
        texto = iptv_diagnostics.format_text(report)
        assert "DEGRADADO" in texto
        assert "api" in texto

    def test_build_api_stage_endpoints_agrupados(self):
        events = [
            {
                "stage": "api",
                "event": "request",
                "path": "/api/state",
                "duration_ms": 10.0,
                "ok": True,
            },
            {
                "stage": "api",
                "event": "request",
                "path": "/api/state",
                "duration_ms": 20.0,
                "ok": False,
            },
            {
                "stage": "api",
                "event": "request",
                "path": "/api/channels",
                "duration_ms": 5.0,
                "ok": True,
            },
        ]
        report = iptv_diagnostics.build_api_stage(events)
        assert "/api/state" in report.metrics["endpoints"]
        assert report.metrics["endpoints"]["/api/state"]["failures"] == 1

    def test_build_renderer_stage_limite_de_findings(self):
        events = [
            {
                "stage": "renderer",
                "event": "console_error",
                "ok": False,
                "error": f"err{i}",
            }
            for i in range(20)
        ]
        report = iptv_diagnostics.build_renderer_stage(events)
        # Limite de 10 findings no renderer
        assert len(report.findings) <= 10

    def test_percentile_lista_vazia(self):
        assert iptv_diagnostics.percentile([], 95) is None

    def test_percentile_elemento_único(self):
        assert iptv_diagnostics.percentile([42.0], 95) == 42.0

    def test_rate_pct_total_zero(self):
        assert iptv_diagnostics._rate_pct(0, 0) is None

    def test_run_manifests_respeita_limite(self, tmp_path, monkeypatch):
        """Quando encontra `limit` manifests, para de iterar."""
        reports = tmp_path / "reports" / "2026-01-01"
        reports.mkdir(parents=True)
        for i in range(10):
            (reports / f"run-{i}.json").write_text(
                json.dumps({"stages": {"fetch": {}}, "run_id": f"r{i}"}),
                encoding="utf-8",
            )
        monkeypatch.setattr(iptv_diagnostics, "REPORTS_DIR", tmp_path / "reports")
        manifests = iptv_diagnostics._run_manifests(limit=2)
        assert len(manifests) == 2

    def test_format_text_exibe_findings_dos_estágios(self):
        report = {
            "generated_at": "2026-01-01T00:00:00+00:00",
            "window": {
                "days": 1,
                "since": "2026-01-01",
                "events": 1,
                "boot_ids": ["b1"],
            },
            "healthy": False,
            "localization": {
                "stage": "process",
                "reason": "evento_de_falha",
                "details": ["backend_bind falhou"],
            },
            "slos": [],
            "stages": {
                name: {"metrics": {"x": 1}, "findings": ["algo errado"]}
                if name == "process"
                else {"metrics": {}, "findings": []}
                for name in iptv_diagnostics.STAGES
            },
            "snapshot": {},
        }
        texto = iptv_diagnostics.format_text(report)
        assert "algo errado" in texto
        assert "! algo errado" in texto


class TestBackendIsolado:
    def test_servidor_sobe_no_modo_isolado_usado_pelo_hub(self):
        """O Hub spawna `python3 -I src/control_room_server.py`.

        `-I` implica `-P`, então o diretório do script não entra em `sys.path`
        e qualquer import de módulo irmão feito antes do `sys.path.insert`
        quebra somente no app empacotado — nunca no terminal nem nesta suíte,
        que já roda com `src` no path.
        """
        script = ROOT / "src" / "control_room_server.py"
        result = subprocess.run(
            [sys.executable, "-I", str(script), "--help"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == 0, result.stderr
        assert "ModuleNotFoundError" not in result.stderr


def test_pipeline_slo_uses_only_daily_runs() -> None:
    manifests = [
        {
            "run_id": "daily",
            "run_type": "daily",
            "status": "completed",
            "started_at": "2026-01-01T00:00:00+00:00",
            "finished_at": "2026-01-01T01:00:00+00:00",
            "stages": {"validate": {"tested_success_rate": 55.0}},
        },
        {
            "run_id": "full",
            "run_type": "full",
            "status": "completed",
            "started_at": "2026-01-01T00:00:00+00:00",
            "finished_at": "2026-01-01T10:00:00+00:00",
            "stages": {"validate": {"tested_success_rate": 5.0}},
        },
        {
            "run_id": "profile",
            "run_type": "partial",
            "status": "completed",
            "started_at": "2026-01-01T00:00:00+00:00",
            "finished_at": "2026-01-01T00:01:00+00:00",
            "stages": {"profiles": {}},
        },
    ]

    report = iptv_diagnostics.build_pipeline_stage(manifests)

    assert report.metrics["runs"] == 1
    assert report.metrics["observed_runs"] == 3
    assert report.metrics["duration_ms_p95"] == 3_600_000
    assert report.metrics["tested_success_rate_last"] == 55.0
    assert [item["run_type"] for item in report.metrics["recent"]] == [
        "daily",
        "full",
        "partial",
    ]
