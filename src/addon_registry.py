"""Registro dos addons instalados no servidor (``data/addons.db``).

Guarda a URL de cada addon, o manifesto validado, a ordem do usuário, o estado
e a saúde. A URL de um addon configurado costuma carregar token: fica só no
banco (arquivo 0600) e nunca sai por :meth:`AddonRegistry.list`, por log ou por
mensagem de erro.

Saúde: cinco falhas seguidas tiram o addon das agregações por 15 minutos
(circuito). Uma resposta boa zera a contagem. Falhas no mesmo meio minuto
contam como uma: uma tela pede várias fileiras de uma vez, e um DNS lento
derrubava todas juntas, pausando um addon saudável (homelab, 2026-12-08).

Linha de comando sem dependências, para o contêiner do servidor, que não tem
o pipeline instalado: ``python src/addon_registry.py list|add|remove|...``.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import addon_contract
import addon_fetch
from addon_contract import AddonContractError

DB_NAME = "addons.db"
CACHE_DIR = "addons"
FAILURES_TO_OPEN = 5
FAILURE_WINDOW_SECONDS = 30
CIRCUIT_SECONDS = 15 * 60
MANIFEST_TTL_SECONDS = 24 * 3600
MANIFEST_TIMEOUT_SECONDS = 10.0

Fetcher = Callable[..., tuple[bytes, int | None]]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS addons (
    key TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    manifest TEXT NOT NULL,
    position INTEGER NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    adult_allowed INTEGER NOT NULL DEFAULT 0,
    installed_at INTEGER NOT NULL,
    checked_at INTEGER NOT NULL,
    failures INTEGER NOT NULL DEFAULT 0,
    circuit_until INTEGER NOT NULL DEFAULT 0,
    last_error TEXT NOT NULL DEFAULT '',
    failed_at INTEGER NOT NULL DEFAULT 0
)
"""


#: Troca a URL e o manifesto de um addon instalado e zera a pausa por falhas.
_REPLACE = (
    "UPDATE addons SET url = ?, manifest = ?, checked_at = ?, "
    "failures = 0, circuit_until = 0, last_error = '' WHERE key = ?"
)


class AddonNotFound(LookupError):
    """Id de addon que não está instalado."""


class AddonNeedsConfiguration(AddonContractError):
    """Manifesto com ``configurationRequired``: a URL é a do addon ainda sem
    configuração, que não entrega nada. Quem instala precisa abrir a página
    de configuração e voltar com a URL que ela gerar.
    """

    def __init__(self, configure_url: str) -> None:
        super().__init__(
            "este addon precisa ser configurado: abra a página de configuração "
            "e cole aqui a URL que ela gerar"
        )
        self.configure_url = configure_url


@dataclass(frozen=True)
class Addon:
    key: str
    url: str
    manifest: dict[str, Any]
    position: int
    enabled: bool
    adult_allowed: bool
    installed_at: int
    checked_at: int
    failures: int
    circuit_until: int
    last_error: str

    def circuit_open(self, now: float) -> bool:
        return self.circuit_until > now

    def hidden_adult(self) -> bool:
        return bool(self.manifest.get("adult")) and not self.adult_allowed

    def public(self, now: float) -> dict[str, Any]:
        """Visão para API e CLI: sem URL, sem token."""
        manifest = self.manifest
        if self.circuit_open(now):
            health = "paused"
        elif self.failures:
            health = "degraded"
        else:
            health = "ok"
        return {
            "id": self.key,
            "name": manifest.get("name") or self.key,
            "description": manifest.get("description") or "",
            "version": manifest.get("version") or "",
            "logo": manifest.get("logo") or "",
            "types": list(manifest.get("types") or []),
            "resources": [item["name"] for item in manifest.get("resources") or []],
            "catalogs": len(manifest.get("catalogs") or []),
            "adult": bool(manifest.get("adult")),
            "p2p": bool(manifest.get("p2p")),
            "configurable": bool(manifest.get("configurable")),
            "position": self.position,
            "enabled": self.enabled,
            "adult_allowed": self.adult_allowed,
            "health": health,
            "failures": self.failures,
            "last_error": self.last_error,
            "last_error_message": (
                addon_fetch.error_message(self.last_error) if self.last_error else ""
            ),
            "checked_at": self.checked_at,
            "installed_at": self.installed_at,
        }


def _row_addon(row: sqlite3.Row) -> Addon:
    try:
        manifest = json.loads(row["manifest"])
    except ValueError:
        manifest = {}
    return Addon(
        key=row["key"],
        url=row["url"],
        manifest=manifest if isinstance(manifest, dict) else {},
        position=int(row["position"]),
        enabled=bool(row["enabled"]),
        adult_allowed=bool(row["adult_allowed"]),
        installed_at=int(row["installed_at"]),
        checked_at=int(row["checked_at"]),
        failures=int(row["failures"]),
        circuit_until=int(row["circuit_until"]),
        last_error=row["last_error"],
    )


class AddonRegistry:
    def __init__(
        self,
        data_dir: Path,
        *,
        fetch: Fetcher = addon_fetch.fetch,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.data_dir = data_dir
        self.db_path = data_dir / DB_NAME
        self.cache_root = data_dir / "cache" / CACHE_DIR
        self._fetch = fetch
        self._clock = clock
        self._lock = threading.Lock()
        self._ready = False

    # -- armazenamento -----------------------------------------------------

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            if not self._ready:
                self.data_dir.mkdir(parents=True, exist_ok=True)
                # O banco guarda URLs com token: nasce 0600, antes do SQLite.
                descriptor = os.open(self.db_path, os.O_CREAT | os.O_RDWR, 0o600)
                os.close(descriptor)
            connection = sqlite3.connect(self.db_path, timeout=10)
            connection.row_factory = sqlite3.Row
            try:
                if not self._ready:
                    connection.execute(_SCHEMA)
                    columns = {
                        row["name"]
                        for row in connection.execute("PRAGMA table_info(addons)")
                    }
                    if "failed_at" not in columns:  # banco criado pela 1.22.0
                        connection.execute(
                            "ALTER TABLE addons ADD COLUMN failed_at "
                            "INTEGER NOT NULL DEFAULT 0"
                        )
                    self._ready = True
                yield connection
                connection.commit()
            finally:
                connection.close()

    def all(self) -> list[Addon]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM addons ORDER BY position, key"
            ).fetchall()
        return [_row_addon(row) for row in rows]

    def get(self, key: str) -> Addon:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM addons WHERE key = ?", (key,)
            ).fetchone()
        if row is None:
            raise AddonNotFound(key)
        return _row_addon(row)

    def public_list(self) -> list[dict[str, Any]]:
        now = self._clock()
        return [addon.public(now) for addon in self.all()]

    def active(self) -> list[Addon]:
        """Addons que entram nas agregações, na ordem do usuário."""
        return [
            addon for addon in self.all() if addon.enabled and not addon.hidden_adult()
        ]

    def cache_dir(self, key: str) -> Path:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
        return self.cache_root / digest

    # -- instalação e manutenção -------------------------------------------

    def _load_manifest(self, base_url: str) -> dict[str, Any]:
        try:
            body, _max_age = self._fetch(
                addon_contract.manifest_url(base_url),
                limit=addon_contract.MANIFEST_MAX_BYTES,
                timeout=MANIFEST_TIMEOUT_SECONDS,
            )
        except addon_fetch.AddonFetchError as exc:
            raise AddonContractError(addon_fetch.error_message(exc.category)) from exc
        manifest = addon_contract.parse_manifest(body)
        if not addon_contract.encodable(manifest):
            raise AddonContractError("manifesto com caractere inválido")
        return manifest

    def inspect(
        self, url: object, *, internal: bool = False
    ) -> tuple[str, dict[str, Any]]:
        """Confere a URL e o manifesto sem instalar: ``(base, manifesto)``.

        É a validação inteira da instalação (forma da URL, guarda de rede,
        manifesto). O envio por código (ADD-05) usa a mesma.
        """
        base_url = str(url) if internal else addon_contract.normalize_base_url(url)
        manifest = self._load_manifest(base_url)
        if manifest.get("configuration_required") and not internal:
            # A URL digitada é do próprio usuário: devolvê-la não vaza nada.
            raise AddonNeedsConfiguration(addon_contract.configure_url(base_url))
        return base_url, manifest

    def install(
        self, url: object, *, internal: bool = False, enabled: bool = True
    ) -> dict[str, Any]:
        """Instala (ou reinstala com outra configuração) um addon por URL.

        ``internal`` é para provedor embutido (lista do usuário), cuja base
        ``internal://…`` quem atende é o próprio servidor: a URL não vem do
        usuário e não passa pela normalização de URL de addon. ``enabled``
        vale só para addon novo: reinstalar não muda a escolha do usuário.
        """
        base_url, manifest = self.inspect(url, internal=internal)
        now = int(self._clock())
        encoded = json.dumps(manifest, ensure_ascii=False, sort_keys=True)
        with self._connect() as connection:
            existing = connection.execute(
                "SELECT 1 FROM addons WHERE key = ?", (manifest["id"],)
            ).fetchone()
            if existing:
                connection.execute(_REPLACE, (base_url, encoded, now, manifest["id"]))
            else:
                count, last = connection.execute(
                    "SELECT COUNT(*), COALESCE(MAX(position), -1) FROM addons"
                ).fetchone()
                if count >= addon_contract.MAX_ADDONS:
                    raise AddonContractError(
                        f"limite de {addon_contract.MAX_ADDONS} addons instalados"
                    )
                connection.execute(
                    "INSERT INTO addons (key, url, manifest, position, enabled, "
                    "installed_at, checked_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        manifest["id"],
                        base_url,
                        encoded,
                        last + 1,
                        int(enabled),
                        now,
                        now,
                    ),
                )
        self.clear_cache(manifest["id"])
        return self.get(manifest["id"]).public(self._clock())

    def replace(self, key: str, url: str, manifest: dict[str, Any]) -> dict[str, Any]:
        """Troca a URL e o manifesto de um addon interno, sem rede.

        Para o provedor que já conferiu o manifesto antes de trocar a credencial.
        A URL nova dá outra identidade ao cache: uma resposta atrasada da
        anterior é gravada numa chave que ninguém mais lê.
        """
        encoded = json.dumps(manifest, ensure_ascii=False, sort_keys=True)
        with self._connect() as connection:
            changed = connection.execute(
                _REPLACE, (url, encoded, int(self._clock()), key)
            ).rowcount
        if not changed:
            raise AddonNotFound(key)
        self.clear_cache(key)
        return self.get(key).public(self._clock())

    def configure_url(self, key: str) -> str:
        """Página de configuração de um addon instalado.

        A URL leva a configuração atual (às vezes com token), por isso só sai
        para quem pode gerir addons, e a página abre no navegador do sistema.
        """
        addon = self.get(key)
        if addon.url.startswith(
            addon_contract.INTERNAL_SCHEME
        ) or not addon.manifest.get("configurable"):
            raise AddonContractError("este addon não tem página de configuração")
        return addon_contract.configure_url(addon.url)

    def refresh(self, key: str) -> dict[str, Any]:
        """Relê o manifesto. Id diferente vira addon novo, desabilitado."""
        addon = self.get(key)
        manifest = self._load_manifest(addon.url)
        now = int(self._clock())
        encoded = json.dumps(manifest, ensure_ascii=False, sort_keys=True)
        with self._connect() as connection:
            current = connection.execute(
                "SELECT 1 FROM addons WHERE key = ? AND url = ?", (key, addon.url)
            ).fetchone()
            if current is None:
                # Removido ou reconfigurado durante a leitura: este manifesto é
                # da configuração anterior.
                pass
            elif manifest["id"] == key:
                connection.execute(
                    "UPDATE addons SET manifest = ?, checked_at = ? WHERE key = ?",
                    (encoded, now, key),
                )
            else:
                connection.execute("DELETE FROM addons WHERE key = ?", (key,))
                connection.execute(
                    "INSERT OR REPLACE INTO addons (key, url, manifest, position, "
                    "enabled, installed_at, checked_at) VALUES (?, ?, ?, ?, 0, ?, ?)",
                    (manifest["id"], addon.url, encoded, addon.position, now, now),
                )
        self.clear_cache(key)
        found = key if current is None else manifest["id"]
        return self.get(found).public(self._clock())

    def stale(self) -> list[str]:
        """Addons habilitados com manifesto conferido há mais de 24 h."""
        limit = self._clock() - MANIFEST_TTL_SECONDS
        return [
            addon.key
            for addon in self.all()
            if addon.enabled and addon.checked_at < limit
        ]

    def update(
        self,
        key: str,
        *,
        enabled: bool | None = None,
        adult_allowed: bool | None = None,
        position: int | None = None,
    ) -> dict[str, Any]:
        self.get(key)
        with self._connect() as connection:
            if enabled is not None:
                connection.execute(
                    "UPDATE addons SET enabled = ?, failures = 0, circuit_until = 0, "
                    "failed_at = 0 WHERE key = ?",
                    (int(enabled), key),
                )
            if adult_allowed is not None:
                connection.execute(
                    "UPDATE addons SET adult_allowed = ? WHERE key = ?",
                    (int(adult_allowed), key),
                )
            if position is not None:
                keys = [
                    row["key"]
                    for row in connection.execute(
                        "SELECT key FROM addons ORDER BY position, key"
                    )
                ]
                keys.remove(key)
                keys.insert(max(0, min(position, len(keys))), key)
                connection.executemany(
                    "UPDATE addons SET position = ? WHERE key = ?",
                    [(index, item) for index, item in enumerate(keys)],
                )
        return self.get(key).public(self._clock())

    def remove(self, key: str) -> None:
        self.get(key)
        with self._connect() as connection:
            connection.execute("DELETE FROM addons WHERE key = ?", (key,))
        self.clear_cache(key)

    def clear_cache(self, key: str) -> None:
        shutil.rmtree(self.cache_dir(key), ignore_errors=True)

    # -- saúde ---------------------------------------------------------------

    def record_success(self, key: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE addons SET failures = 0, circuit_until = 0, last_error = '', "
                "failed_at = 0 WHERE key = ? AND (failures != 0 OR last_error != '')",
                (key,),
            )

    def record_failure(self, key: str, category: str) -> None:
        now = int(self._clock())
        with self._connect() as connection:
            connection.execute(
                "UPDATE addons SET last_error = ? WHERE key = ?", (category[:40], key)
            )
            # Uma rajada de falhas (várias fileiras pedidas juntas) conta uma vez.
            connection.execute(
                "UPDATE addons SET failures = failures + 1, failed_at = ? "
                "WHERE key = ? AND failed_at <= ?",
                (now, key, now - FAILURE_WINDOW_SECONDS),
            )
            connection.execute(
                "UPDATE addons SET circuit_until = ? WHERE key = ? AND failures >= ? "
                "AND circuit_until <= ?",
                (now + CIRCUIT_SECONDS, key, FAILURES_TO_OPEN, now),
            )


def main(argv: list[str] | None = None) -> int:
    """``python src/addon_registry.py``: gestão do registro sem o pipeline.

    O contêiner de publicação não tem as dependências do pipeline, então
    ``streamworks addons`` não roda lá; este módulo só usa a biblioteca padrão.
    """
    import argparse

    parser = argparse.ArgumentParser(
        prog="addon_registry", description="Addons instalados neste servidor."
    )
    parser.add_argument(
        "action",
        choices=["list", "add", "remove", "enable", "disable", "refresh", "check"],
    )
    parser.add_argument("target", nargs="?", default="", help="URL (add, check) ou id")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "data",
        help="diretório de dados do servidor (padrão: data/ do checkout)",
    )
    args = parser.parse_args(argv)
    if args.action == "check":
        # Só confere: nada é gravado e o addon não é instalado.
        import addon_check

        report = addon_check.check_addon(args.target)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1
    registry = AddonRegistry(args.data_dir)
    try:
        result: Any
        if args.action == "add":
            result = registry.install(args.target)
        elif args.action == "remove":
            registry.remove(args.target)
            result = {"removed": args.target}
        elif args.action in {"enable", "disable"}:
            result = registry.update(args.target, enabled=args.action == "enable")
        elif args.action == "refresh":
            result = registry.refresh(args.target)
        else:
            result = registry.public_list()
    except AddonNotFound:
        print(f"addon não instalado: {args.target}", file=sys.stderr)
        return 1
    except AddonContractError as exc:
        print(f"addon recusado: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
