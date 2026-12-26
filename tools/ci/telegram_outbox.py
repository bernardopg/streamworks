#!/usr/bin/env python3
"""Durable Telegram delivery with semantic de-duplication.

Credentials stay in the environment, never in queue files. A process lock keeps
bot and shell senders from delivering the same queued item simultaneously, and
a delivered-event ledger suppresses repeated calls after confirmed acceptance.
The Bot API has no idempotency key, so a timeout after remote acceptance remains
ambiguous and may still duplicate on retry.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import html
import json
import os
import random
import shutil
import sys
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


def _write(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temp.open("x", encoding="utf-8") as handle:
            os.chmod(temp, 0o600)
            json.dump(value, handle, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


# AUD-48: o telegram-sent.log guarda só uma linha-resumo de 240 caracteres por
# entrega (há leitores dela); o texto completo vai para este JSONL, uma linha
# por mensagem aceita, para dar para auditar o que o dono recebeu.
MESSAGES_LOG_NAME = "telegram-messages.jsonl"
MESSAGES_MAX_BYTES_DEFAULT = 5 * 1024 * 1024


def _messages_max_bytes() -> int:
    raw = os.environ.get("STREAMWORKS_TELEGRAM_MESSAGES_MAX_BYTES", "").strip()
    try:
        value = int(raw)
    except ValueError:
        return MESSAGES_MAX_BYTES_DEFAULT
    return value if value > 0 else MESSAGES_MAX_BYTES_DEFAULT


MESSAGES_LOCK_TIMEOUT_SECONDS = 5.0


@contextmanager
def _messages_lock(path: Path) -> Iterator[None]:
    """Serializa stat, rotação e append do registro entre processos.

    O bot (envio e edição) e a outbox escrevem no mesmo arquivo. Sem lock, dois
    processos perto do limite viam o mesmo tamanho, os dois rotacionavam, e o
    segundo ``os.replace`` sobrescrevia o ``.1`` recém-criado (ou movia o
    arquivo novo com a linha do primeiro): linhas perdidas. O lock é um
    ``<nome>.lock`` ao lado do JSONL, não o próprio arquivo, porque ele é
    renomeado na rotação. Lock indisponível ou ocupado além do timeout não
    bloqueia a entrega: a escrita segue sem ele e avisa no stderr.
    """
    lock_path = path.with_name(f"{path.name}.lock")
    try:
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as exc:
        print(f"lock do registro do Telegram indisponível: {exc}", file=sys.stderr)
        yield
        return
    try:
        deadline = time.monotonic() + MESSAGES_LOCK_TIMEOUT_SECONDS
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    print(
                        "lock do registro do Telegram ocupado; gravando sem ele",
                        file=sys.stderr,
                    )
                    break
                time.sleep(0.02)
            except OSError as exc:
                print(f"lock do registro do Telegram falhou: {exc}", file=sys.stderr)
                break
        yield
    finally:
        os.close(fd)


def record_message(
    path: Path,
    *,
    message_id: object,
    event_key: str | None = None,
    text: str | None = None,
    filename: str | None = None,
    edited: bool = False,
) -> bool:
    """Grava o texto completo de uma entrega aceita em ``path`` (JSONL, 0600).

    Acima de ``STREAMWORKS_TELEGRAM_MESSAGES_MAX_BYTES`` (5 MiB) o arquivo vira
    ``<nome>.1`` antes da escrita, guardando um só antigo. Falha aqui nunca
    impede a entrega nem o ledger: devolve False e avisa no stderr.
    """
    entry: dict[str, object] = {
        "at": datetime.now(timezone.utc).isoformat(),
        "id": message_id,
        "event_key": event_key or None,
        "kind": "arquivo" if filename else "texto",
    }
    if filename:
        entry["filename"] = filename
    else:
        entry["text"] = text or ""
    if edited:
        entry["edited"] = True
    line = json.dumps(entry, ensure_ascii=False) + "\n"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with _messages_lock(path):
            try:
                size = path.stat().st_size
            except FileNotFoundError:
                size = 0
            if size and size + len(line.encode("utf-8")) > _messages_max_bytes():
                os.replace(path, path.with_name(f"{path.name}.1"))
            fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as handle:
                # O umask não alarga o modo, mas um arquivo antigo pode estar
                # 0644.
                os.fchmod(handle.fileno(), 0o600)
                handle.write(line)
    except OSError as exc:
        print(f"registro completo do Telegram indisponível: {exc}", file=sys.stderr)
        return False
    return True


def enqueue(
    root: Path,
    *,
    text: str = "",
    file: Path | None = None,
    event_key: str = "",
) -> str:
    """Enfileira uma vez por chave semântica (normalmente run_id:event_type)."""
    queue = root / "data" / "telegram-outbox"
    queue.mkdir(parents=True, exist_ok=True)
    os.chmod(queue, 0o700)
    with (queue / ".enqueue.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        delivered_path = queue / ".delivered.json"
        try:
            delivered = json.loads(delivered_path.read_text(encoding="utf-8"))
            if not isinstance(delivered, dict):
                delivered = {}
        except (OSError, json.JSONDecodeError):
            delivered = {}
        if event_key and event_key in delivered:
            return str(delivered[event_key].get("id") or delivered[event_key])
        if event_key:
            for pending in queue.glob("*.json"):
                try:
                    existing = json.loads(pending.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                if existing.get("event_key") == event_key:
                    return str(existing.get("id") or pending.stem)
        key = (
            hashlib.sha256(event_key.encode("utf-8")).hexdigest()[:32]
            if event_key
            else uuid.uuid4().hex
        )
        item = {
            "id": key,
            "event_key": event_key or None,
            "text": text,
            "attempts": 0,
            "next_at": 0,
        }
        if file is not None:
            target = queue / f"{key}.attachment"
            # Preserve o anexo até a confirmação da Bot API.
            if not target.exists():
                with target.open("xb") as dst, file.open("rb") as src:
                    os.chmod(target, 0o600)
                    shutil.copyfileobj(src, dst)
            item["file"] = str(target)
            item["filename"] = file.name
        _write(queue / f"{key}.json", item)
        return key


def _deliver(item: dict, token: str, chat_id: str) -> dict:
    base = os.environ.get(
        "STREAMWORKS_TELEGRAM_API_BASE", "https://api.telegram.org"
    ).rstrip("/")
    if item.get("file"):
        boundary = uuid.uuid4().hex
        filename = (
            str(item["filename"]).replace('"', "_").replace("\r", "").replace("\n", "")
        )
        data = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n{chat_id}\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="document"; filename="{filename}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode()
        data += Path(item["file"]).read_bytes() + f"\r\n--{boundary}--\r\n".encode()
        method = "sendDocument"
        content_type = f"multipart/form-data; boundary={boundary}"
    else:
        data = json.dumps(
            {
                "chat_id": chat_id,
                "text": item["text"],
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            }
        ).encode()
        method = "sendMessage"
        content_type = "application/json"
    request = urllib.request.Request(
        f"{base}/bot{token}/{method}", data=data, headers={"Content-Type": content_type}
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        # O erro carrega a conexão aberta: feche-a como a resposta normal.
        with exc:
            try:
                return json.load(exc)
            except (ValueError, OSError):
                return {"ok": False}


def drain(root: Path, token: str, chat_id: str, *, limit: int = 2) -> int:
    queue = root / "data" / "telegram-outbox"
    if not queue.exists():
        return 0
    sent = 0
    with (queue / ".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        attempts = 0
        paths = sorted(
            (path for path in queue.glob("*.json") if not path.name.startswith(".")),
            key=lambda path: path.stat().st_mtime,
        )
        for path in paths:
            if attempts >= limit:
                break
            try:
                item = json.loads(path.read_text(encoding="utf-8"))
                if float(item["next_at"]) > time.time():
                    continue
            except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
                # Não envenena o dispatcher; preserva evidência para reparo.
                path.rename(path.with_suffix(".corrupt"))
                continue
            attempts += 1
            response: dict = {}
            try:
                response = _deliver(item, token, chat_id)
                accepted = response.get("ok") is True
            except (OSError, ValueError):
                accepted = False
            if accepted:
                audit = root / "logs" / "telegram-sent.log"
                summary = " ".join(
                    str(item.get("text") or item.get("filename") or "")
                    .replace("\n", " ")
                    .split()
                )[:240]
                # A mensagem já foi aceita: erro de disco no registro não pode
                # pular o ledger, senão o retry duplica a entrega.
                try:
                    audit.parent.mkdir(parents=True, exist_ok=True)
                    with audit.open("a", encoding="utf-8") as handle:
                        os.chmod(audit, 0o600)
                        handle.write(
                            f"{datetime.now(timezone.utc).isoformat()} "
                            f"id={item.get('id')} "
                            f"event_key={item.get('event_key') or '-'} {summary}\n"
                        )
                except OSError as exc:
                    print(f"auditoria Telegram indisponível: {exc}", file=sys.stderr)
                record_message(
                    root / "logs" / MESSAGES_LOG_NAME,
                    message_id=item.get("id"),
                    event_key=item.get("event_key"),
                    text=str(item.get("text") or ""),
                    filename=str(item["filename"]) if item.get("file") else None,
                )
                event_key = str(item.get("event_key") or "")
                if event_key:
                    ledger_path = queue / ".delivered.json"
                    try:
                        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
                        if not isinstance(ledger, dict):
                            ledger = {}
                    except (OSError, json.JSONDecodeError):
                        ledger = {}
                    ledger[event_key] = {
                        "id": item.get("id"),
                        "delivered_at": datetime.now(timezone.utc).isoformat(),
                    }
                    if len(ledger) > 5000:
                        newest = sorted(
                            ledger.items(),
                            key=lambda pair: str(
                                pair[1].get("delivered_at", "")
                                if isinstance(pair[1], dict)
                                else ""
                            ),
                            reverse=True,
                        )[:5000]
                        ledger = dict(newest)
                    _write(ledger_path, ledger)
                path.unlink(missing_ok=True)
                if item.get("file"):
                    Path(item["file"]).unlink(missing_ok=True)
                sent += 1
                continue

            item["attempts"] = int(item.get("attempts", 0)) + 1
            exponential = min(3600, 5 * (2 ** min(item["attempts"], 10)))
            retry_after = int(
                (response.get("parameters") or {}).get("retry_after", 0) or 0
            )
            item["next_at"] = (
                time.time() + max(exponential, retry_after) + random.uniform(0, 1)
            )
            _write(path, item)
    return sent


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode")
    parser.add_argument("title", nargs="?", default="")
    parser.add_argument("body", nargs="?", default="")
    args = parser.parse_args()
    root = Path(os.environ.get("STREAMWORKS_ROOT", "/opt/streamworks"))
    event_key = os.environ.get("STREAMWORKS_TELEGRAM_EVENT_KEY", "").strip()
    if args.mode == "file":
        key = enqueue(root, file=Path(args.title), event_key=event_key)
    else:
        emoji = {"success": "✅", "error": "❌", "warn": "⚠️", "info": "ℹ️"}.get(
            args.mode, "💬"
        )
        text = (
            f"{emoji} <b>{html.escape(args.title[:200], quote=False)}</b>\n\n"
            f"{html.escape(args.body[:3700], quote=False)}"
        )
        key = enqueue(root, text=text, event_key=event_key)
    if os.environ.get("STREAMWORKS_TELEGRAM_DEFER") != "1":
        drain(root, os.environ["TELEGRAM_BOT_TOKEN"], os.environ["TELEGRAM_CHAT_ID"])
    print(f"Telegram event={key} persisted (accepted or awaiting retry)")


if __name__ == "__main__":
    main()
