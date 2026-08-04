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
