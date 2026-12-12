"""AUD-48: texto completo das mensagens do Telegram em logs/telegram-messages.jsonl.

O telegram-sent.log guarda só 240 caracteres por entrega; a revisão de
2026-12-11 não conseguiu ler o watchdog de 11 pontos. Mensagens sintéticas.
"""

from __future__ import annotations

import importlib.util
import json
import stat
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(
        name, ROOT / "tools" / "ci" / f"{name}.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


telegram_outbox = _load("telegram_outbox")


@pytest.fixture
def accepted(monkeypatch):
    calls: list[dict] = []

    def deliver(item, *_args, **_kwargs):
        calls.append(item)
        return {"ok": True}

    monkeypatch.setattr(telegram_outbox, "_deliver", deliver)
    return calls


def _entries(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


def _ledger(root: Path) -> dict:
    path = root / "data" / "telegram-outbox" / ".delivered.json"
    return json.loads(path.read_text("utf-8"))


def test_long_message_is_recorded_whole_with_mode_0600(
    tmp_path: Path, accepted
) -> None:
    text = "⚠️ <b>Watchdog</b>\n\n" + "\n".join(
        f"• ponto {i:02d}: fonte-sintética-{i} falhou" for i in range(60)
    )
    text = (text + " fim")[:2000].ljust(2000, ".")
    assert len(text) == 2000
    telegram_outbox.enqueue(tmp_path, text=text, event_key="run-aud48:watchdog")

    assert telegram_outbox.drain(tmp_path, "token", "chat") == 1

    log = tmp_path / "logs" / "telegram-messages.jsonl"
    assert stat.S_IMODE(log.stat().st_mode) == 0o600
    [entry] = _entries(log)
    assert entry["text"] == text
    assert entry["kind"] == "texto"
    assert entry["event_key"] == "run-aud48:watchdog"
    assert entry["id"] == accepted[0]["id"]
    assert entry["at"].endswith("+00:00")
    # A linha-resumo segue com 240 caracteres: há leitores dela.
    summary = (tmp_path / "logs" / "telegram-sent.log").read_text("utf-8")
    assert "event_key=run-aud48:watchdog" in summary
    assert len(summary) < 400


def test_attachment_is_recorded_by_file_name(tmp_path: Path, accepted) -> None:
    report = tmp_path / "relatorio.csv"
    report.write_text("a,b\n", encoding="utf-8")
    telegram_outbox.enqueue(tmp_path, file=report, event_key="run-aud48:file")

    assert telegram_outbox.drain(tmp_path, "token", "chat") == 1

    [entry] = _entries(tmp_path / "logs" / "telegram-messages.jsonl")
    assert entry["kind"] == "arquivo"
    assert entry["filename"] == "relatorio.csv"
    assert "text" not in entry


def test_rotation_keeps_one_old_file_and_every_delivery(
    tmp_path: Path, accepted, monkeypatch
) -> None:
    monkeypatch.setenv("STREAMWORKS_TELEGRAM_MESSAGES_MAX_BYTES", "700")
    for n in range(3):
        telegram_outbox.enqueue(tmp_path, text=f"m{n} " + "x" * 400, event_key=f"k{n}")
        assert telegram_outbox.drain(tmp_path, "token", "chat") == 1

    log = tmp_path / "logs" / "telegram-messages.jsonl"
    old = tmp_path / "logs" / "telegram-messages.jsonl.1"
    assert [e["event_key"] for e in _entries(log)] == ["k2"]
    assert [e["event_key"] for e in _entries(old)] == ["k1"]
    assert stat.S_IMODE(old.stat().st_mode) == 0o600
    assert set(_ledger(tmp_path)) == {"k0", "k1", "k2"}
    assert len(accepted) == 3


def test_write_failure_never_blocks_delivery_or_ledger(
    tmp_path: Path, accepted, capsys
) -> None:
    # logs/ como arquivo comum: toda escrita de registro falha com OSError.
    (tmp_path / "logs").write_text("", encoding="utf-8")
    telegram_outbox.enqueue(tmp_path, text="aviso sintético", event_key="run-x:warn")

    assert telegram_outbox.drain(tmp_path, "token", "chat") == 1

    assert "run-x:warn" in _ledger(tmp_path)
    pending = [
        path
        for path in (tmp_path / "data" / "telegram-outbox").glob("*.json")
        if not path.name.startswith(".")
    ]
    assert pending == []
    assert "registro completo do Telegram indisponível" in capsys.readouterr().err


def test_existing_file_is_narrowed_to_0600(tmp_path: Path) -> None:
    log = tmp_path / "telegram-messages.jsonl"
    log.write_text("", encoding="utf-8")
    log.chmod(0o644)

    assert telegram_outbox.record_message(log, message_id=7, text="oi") is True

    assert stat.S_IMODE(log.stat().st_mode) == 0o600
    assert _entries(log)[0]["id"] == 7


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("", 5 * 1024 * 1024), ("abc", 5 * 1024 * 1024), ("0", 5 * 1024 * 1024), ("9", 9)],
)
def test_max_bytes_from_environment(monkeypatch, raw: str, expected: int) -> None:
    monkeypatch.setenv("STREAMWORKS_TELEGRAM_MESSAGES_MAX_BYTES", raw)
    assert telegram_outbox._messages_max_bytes() == expected


def _all_ids(log: Path) -> list[object]:
    old = log.with_name(f"{log.name}.1")
    rows = _entries(old) if old.exists() else []
    return [entry["id"] for entry in rows + _entries(log)]


def test_concurrent_writes_near_the_limit_keep_every_line(
    tmp_path: Path, monkeypatch
) -> None:
    """Bot e outbox escrevendo juntos: a rotação dupla apagava o ``.1``.

    Os dois escritores chegam juntos ao teste de tamanho (barreira), com o
    arquivo já no limite. Sem lock, os dois rotacionam e o segundo
    ``os.replace`` sobrescreve o ``.1`` com as linhas antigas.
    """
    import threading

    log = tmp_path / "logs" / "telegram-messages.jsonl"
    for n in range(3):
        assert telegram_outbox.record_message(log, message_id=f"old-{n}", text="x")
    limit = log.stat().st_size
    barrier = threading.Barrier(2, timeout=0.5)

    def max_bytes() -> int:
        try:
            barrier.wait()
        except threading.BrokenBarrierError:
            pass
        return limit

    monkeypatch.setattr(telegram_outbox, "_messages_max_bytes", max_bytes)
    results: list[bool] = []
    writers = [
        threading.Thread(
            target=lambda n=n: results.append(
                telegram_outbox.record_message(log, message_id=f"new-{n}", text="y")
            )
        )
        for n in range(2)
    ]
    for writer in writers:
        writer.start()
    for writer in writers:
        writer.join(timeout=10)

    assert results == [True, True]
    assert sorted(_all_ids(log)) == ["new-0", "new-1", "old-0", "old-1", "old-2"]
    assert (
        stat.S_IMODE((log.parent / "telegram-messages.jsonl.lock").stat().st_mode)
        == 0o600
    )


def test_lock_failure_still_records_the_message(tmp_path: Path, capsys) -> None:
    """Lock que não abre (aqui, um diretório no lugar) não bloqueia a escrita."""
    log = tmp_path / "telegram-messages.jsonl"
    (tmp_path / "telegram-messages.jsonl.lock").mkdir()

    assert telegram_outbox.record_message(log, message_id=9, text="oi") is True

    assert _entries(log)[0]["id"] == 9
    assert "lock do registro do Telegram indisponível" in capsys.readouterr().err


def test_busy_lock_times_out_and_still_records(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    import fcntl
    import os

    log = tmp_path / "telegram-messages.jsonl"
    holder = os.open(tmp_path / "telegram-messages.jsonl.lock", os.O_RDWR | os.O_CREAT)
    fcntl.flock(holder, fcntl.LOCK_EX)
    monkeypatch.setattr(telegram_outbox, "MESSAGES_LOCK_TIMEOUT_SECONDS", 0.05)
    try:
        assert telegram_outbox.record_message(log, message_id=3, text="oi") is True
    finally:
        os.close(holder)

    assert _entries(log)[0]["id"] == 3
    assert "ocupado" in capsys.readouterr().err


def test_cli_message_keeps_quotes_readable(tmp_path: Path, monkeypatch) -> None:
    """AUD-50: a mensagem enfileirada pelo CLI não escapa apóstrofo nem aspas."""
    queued: dict[str, str] = {}

    def enqueue(_root: Path, *, text: str = "", **_kwargs: object) -> str:
        queued["text"] = text
        return "chave"

    monkeypatch.setattr(telegram_outbox, "enqueue", enqueue)
    monkeypatch.setenv("STREAMWORKS_TELEGRAM_DEFER", "1")
    monkeypatch.setenv("STREAMWORKS_ROOT", str(tmp_path))
    monkeypatch.setattr(
        "sys.argv", ["telegram_outbox.py", "warn", "Fonte 'alfa'", "a < b & 'c'"]
    )
    telegram_outbox.main()
    assert queued["text"] == "⚠️ <b>Fonte 'alfa'</b>\n\na &lt; b &amp; 'c'"
