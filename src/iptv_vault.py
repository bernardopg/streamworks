"""Cofre de streams: estado por stream e reteste espaçado.

Cada run testava de novo as mesmas dezenas de milhares de URLs mortas. O
catálogo já sabia disso (19.627 variantes mortas em 6 runs seguidos em
2026-09-23), mas a validação nunca o consultava. Aqui cada stream tem um
estado: ``ouro`` (última observação fresca ok), ``suspeito`` (falhou, ainda sem
evidência para descartar) e ``rejeito`` (falhou vezes suficientes seguidas).

Nada é apagado. Um ``rejeito`` só sai da bateia até ``next_check_at``; depois
volta a ser testado e, se falhar de novo, o intervalo dobra até o teto. Um único
ok devolve o stream a ``ouro`` e zera o histórico de falhas.

Stream que funcionou nos últimos ``ok_memory_days`` nunca descansa. No replay
dos 14 runs até 2026-09-23, "404" e falhas genéricas voltavam com frequência
(segmento HLS rotacionado, CDN oscilando). A regra só para quem nunca provou
ouro reduziu os streams atrasados de 945 para 438, poupando quase o mesmo
volume de bateia (24,9% contra 25,4% das observações).

A chave é a HMAC de ``catalog_url_key``: o banco não guarda URL nem token.
"""

from __future__ import annotations

import os
import sqlite3
import time
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

GOLD = "ouro"
SUSPECT = "suspeito"
REJECTED = "rejeito"

# 403/401/geo e timeouts dependem de token, egress e hora do dia (jmp2.uk voltou
# a emitir tokens Pluto válidos horas depois de uma rodada inteira de 403).
# Precisam de mais evidência e voltam à bateia mais cedo que um 404 ou TLS.
SOFT_FAILURE_CLASSES = frozenset(
    {
        "transient",
        "headers_or_geo_blocked",
        "auth_required",
        "geo_blocked",
        # AUD-05: manifesto vivo, segmento em 4xx. Pode ser token ou URL de
        # segmento montada errada; não merece o descanso de um 404 de verdade.
        "segment_4xx",
        # Placa de "OFFLINE": o painel responde, e o canal pode voltar em minutos.
        "notice_slate",
    }
)

_DAY = 86_400.0


def _env_number(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "") or default)
    except ValueError:
        return default


@dataclass(frozen=True)
class VaultPolicy:
    """Quantas falhas seguidas viram ``rejeito`` e quanto tempo ele descansa."""

    definitive_streak: int = 3
    soft_streak: int = 6
    definitive_base_days: float = 7.0
    soft_base_days: float = 3.0
    max_days: float = 56.0
    ok_memory_days: float = 30.0
    # AUD-02: classe soft (transitório, 403, geo) nunca descansa além disto. Até
    # 2026-12-11 dobrava até 56 dias como um 404, e o daily 48dc5477 deixou
    # 80.384 URLs (34,8%) sem teste, 30% delas vivas numa amostra.
    soft_max_days: float = 3.0
    # Taxa de recuperação medida na full em que o descanso volta à base. Com
    # 0% a classe usa o teto (``max_days``); entre um e outro, linear.
    recovery_full_pct: float = 50.0

    @classmethod
    def from_env(cls) -> VaultPolicy:
        return cls(
            definitive_streak=max(
                1, int(_env_number("IPTV_STREAM_VAULT_DEFINITIVE_STREAK", 3))
            ),
            soft_streak=max(1, int(_env_number("IPTV_STREAM_VAULT_SOFT_STREAK", 6))),
            definitive_base_days=max(
                0.0, _env_number("IPTV_STREAM_VAULT_DEFINITIVE_DAYS", 7.0)
            ),
            soft_base_days=max(0.0, _env_number("IPTV_STREAM_VAULT_SOFT_DAYS", 3.0)),
            max_days=max(0.0, _env_number("IPTV_STREAM_VAULT_MAX_DAYS", 56.0)),
            ok_memory_days=max(
                0.0, _env_number("IPTV_STREAM_VAULT_OK_MEMORY_DAYS", 30.0)
            ),
            soft_max_days=max(0.0, _env_number("IPTV_STREAM_VAULT_SOFT_MAX_DAYS", 3.0)),
            recovery_full_pct=max(
                0.1, _env_number("IPTV_STREAM_VAULT_RECOVERY_FULL_PCT", 50.0)
            ),
        )

    def class_max_days(
        self, failure_class: str, recovery_rate: float | None = None
    ) -> float:
        """Teto de descanso da classe, derivado da recuperação medida na full.

        Sem medição vale ``max_days``. Uma classe que volta muito na full
        (``recovery_rate`` em fração) descansa menos: com
        ``recovery_full_pct`` ou mais, o teto cai para a base da classe.
        Classe soft nunca passa de ``soft_max_days``.
        """
        soft = failure_class in SOFT_FAILURE_CLASSES
        base = self.soft_base_days if soft else self.definitive_base_days
        ceiling = self.max_days
        if recovery_rate is not None:
            share = min(1.0, max(0.0, recovery_rate * 100 / self.recovery_full_pct))
            ceiling = base + (self.max_days - base) * (1.0 - share)
        if soft:
            ceiling = min(ceiling, self.soft_max_days)
        return max(0.0, min(self.max_days, ceiling))

    def rest_seconds(
        self,
        failure_class: str,
        rejections: int,
        recovery_rate: float | None = None,
    ) -> float:
        """Intervalo até o próximo teste: base, 2x, 4x... até o teto da classe."""
        base = (
            self.soft_base_days
            if failure_class in SOFT_FAILURE_CLASSES
            else self.definitive_base_days
        )
        ceiling = self.class_max_days(failure_class, recovery_rate)
        days = min(ceiling, base * (2 ** max(0, rejections - 1)))
        return days * _DAY


class StreamVault:
    """Estado persistente por stream em SQLite, separado do cache de validação.

    O cache de validação guarda um veredito com TTL curto e é descartado pela
    full-validation. O cofre guarda a trajetória do stream e é compartilhado por
    daily, full e disparos manuais, que já são serializados pelo flock.
    """

    def __init__(self, path: Path, policy: VaultPolicy | None = None) -> None:
        self.path = path
        self.policy = policy or VaultPolicy()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(str(path))
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute(
            """CREATE TABLE IF NOT EXISTS stream_state (
                key TEXT PRIMARY KEY,
                state TEXT NOT NULL,
                fail_streak INTEGER NOT NULL DEFAULT 0,
                rejections INTEGER NOT NULL DEFAULT 0,
                last_class TEXT NOT NULL DEFAULT '',
                first_seen_at REAL NOT NULL,
                last_checked_at REAL NOT NULL,
                last_ok_at REAL,
                next_check_at REAL NOT NULL DEFAULT 0
            )"""
        )
        self.connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_stream_state_next "
            "ON stream_state(state, next_check_at)"
        )
        # AUD-02: recuperação por classe medida na última full, que testa o
        # cofre inteiro. Alimenta o teto de descanso de cada classe.
        self.connection.execute(
            """CREATE TABLE IF NOT EXISTS vault_recovery (
                failure_class TEXT PRIMARY KEY,
                tested INTEGER NOT NULL,
                recovered INTEGER NOT NULL,
                measured_at REAL NOT NULL
            )"""
        )
        self.connection.commit()
        # Entradas e saídas do último ``record`` por classe: (transição, classe).
        self.last_by_class: Counter[tuple[str, str]] = Counter()

    def __enter__(self) -> StreamVault:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def close(self) -> None:
        self.connection.close()

    def resting(
        self, keys: Iterable[str], now: float | None = None
    ) -> dict[str, tuple[float, int]]:
        """Chaves em ``rejeito`` que ainda não venceram: ``{key: (next, streak)}``."""
        moment = time.time() if now is None else now
        wanted = list(dict.fromkeys(keys))
        found: dict[str, tuple[float, int]] = {}
        for offset in range(0, len(wanted), 500):
            chunk = wanted[offset : offset + 500]
            marks = ",".join("?" for _ in chunk)
            for key, next_check, streak in self.connection.execute(
                f"SELECT key, next_check_at, fail_streak FROM stream_state "
                f"WHERE state=? AND next_check_at>? AND key IN ({marks})",
                (REJECTED, moment, *chunk),
            ):
                found[str(key)] = (float(next_check), int(streak))
        return found

    def resting_classes(
        self, keys: Iterable[str], now: float | None = None
    ) -> dict[str, str]:
        """Classe da última falha de cada chave em descanso: ``{key: classe}``."""
        moment = time.time() if now is None else now
        wanted = list(dict.fromkeys(keys))
        found: dict[str, str] = {}
        for offset in range(0, len(wanted), 500):
            chunk = wanted[offset : offset + 500]
            marks = ",".join("?" for _ in chunk)
            for key, failure_class in self.connection.execute(
                f"SELECT key, last_class FROM stream_state "
                f"WHERE state=? AND next_check_at>? AND key IN ({marks})",
                (REJECTED, moment, *chunk),
            ):
                found[str(key)] = str(failure_class)
        return found

    def record_recovery(
        self,
        tested: Mapping[str, int],
        recovered: Mapping[str, int],
        now: float | None = None,
    ) -> None:
        """Grava a recuperação por classe medida numa full (substitui a anterior)."""
        moment = time.time() if now is None else now
        rows = [
            (
                str(failure_class),
                int(total),
                int(recovered.get(failure_class, 0)),
                moment,
            )
            for failure_class, total in tested.items()
            if total > 0
        ]
        with self.connection:
            self.connection.executemany(
                """INSERT INTO vault_recovery(failure_class,tested,recovered,measured_at)
                   VALUES(?,?,?,?)
                   ON CONFLICT(failure_class) DO UPDATE SET tested=excluded.tested,
                       recovered=excluded.recovered,
                       measured_at=excluded.measured_at""",
                rows,
            )

    def recovery_rates(self) -> dict[str, float]:
        """Fração recuperada por classe na última full medida."""
        return {
            str(failure_class): int(recovered) / int(tested)
            for failure_class, tested, recovered in self.connection.execute(
                "SELECT failure_class, tested, recovered FROM vault_recovery"
            )
            if int(tested) > 0
        }

    def record(
        self,
        observations: Iterable[tuple[str, bool, str]],
        now: float | None = None,
    ) -> Counter[str]:
        """Aplica observações frescas ``(key, ok, failure_class)``.

        Retorna as transições do run (``novo_rejeito``, ``recuperado``...). Só
        resultados testados neste run devem entrar: cache e itens pulados não
        são evidência nova.
        """
        moment = time.time() if now is None else now
        rows = {key: (ok, failure_class) for key, ok, failure_class in observations}
        rates = self.recovery_rates()
        by_class: Counter[tuple[str, str]] = Counter()
        previous: dict[str, tuple[str, int, int, float, float | None, str]] = {}
        keys = list(rows)
        for offset in range(0, len(keys), 500):
            chunk = keys[offset : offset + 500]
            marks = ",".join("?" for _ in chunk)
            for (
                key,
                state,
                streak,
                rejections,
                first_seen,
                last_ok,
                last_class,
            ) in self.connection.execute(
                f"SELECT key, state, fail_streak, rejections, first_seen_at, "
                f"last_ok_at, last_class FROM stream_state WHERE key IN ({marks})",
                chunk,
            ):
                previous[str(key)] = (
                    str(state),
                    int(streak),
                    int(rejections),
                    float(first_seen),
                    None if last_ok is None else float(last_ok),
                    str(last_class),
                )
        transitions: Counter[str] = Counter()
        updates: list[
            tuple[str, str, int, int, str, float, float, float | None, float]
        ] = []
        for key, (ok, failure_class) in rows.items():
            state, streak, rejections, first_seen, last_ok, last_class = previous.get(
                key, ("", 0, 0, moment, None, "")
            )
            if ok:
                if state == REJECTED:
                    transitions["recuperado"] += 1
                    by_class[("recuperado", last_class)] += 1
                updates.append((key, GOLD, 0, 0, "", first_seen, moment, moment, 0.0))
                continue
            streak += 1
            threshold = (
                self.policy.soft_streak
                if failure_class in SOFT_FAILURE_CLASSES
                else self.policy.definitive_streak
            )
            protected = (
                last_ok is not None
                and moment - last_ok < self.policy.ok_memory_days * _DAY
            )
            if state == REJECTED:
                rejections += 1
                transitions["rejeito_mantido"] += 1
            elif streak >= threshold and not protected:
                rejections = 1
                transitions["novo_rejeito"] += 1
                by_class[("novo_rejeito", failure_class)] += 1
            else:
                updates.append(
                    (
                        key,
                        SUSPECT,
                        streak,
                        0,
                        failure_class,
                        first_seen,
                        moment,
                        last_ok,
                        0.0,
                    )
                )
                continue
            updates.append(
                (
                    key,
                    REJECTED,
                    streak,
                    rejections,
                    failure_class,
                    first_seen,
                    moment,
                    last_ok,
                    moment
                    + self.policy.rest_seconds(
                        failure_class, rejections, rates.get(failure_class)
                    ),
                )
            )
        with self.connection:
            self.connection.executemany(
                """INSERT INTO stream_state(key,state,fail_streak,rejections,last_class,
                       first_seen_at,last_checked_at,last_ok_at,next_check_at)
                   VALUES(?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(key) DO UPDATE SET state=excluded.state,
                       fail_streak=excluded.fail_streak,
                       rejections=excluded.rejections,
                       last_class=excluded.last_class,
                       last_checked_at=excluded.last_checked_at,
                       last_ok_at=excluded.last_ok_at,
                       next_check_at=excluded.next_check_at""",
                updates,
            )
        self.last_by_class = by_class
        return transitions

    def wake(self, keys: Iterable[str] | None = None) -> int:
        """Antecipa o reteste de rejeitos: todos, ou só as *keys* informadas.

        O estado fica ``rejeito``; se o stream falhar de novo, o descanso
        seguinte dobra como em qualquer reteste. Retorna quantos acordaram.
        """
        with self.connection:
            if keys is None:
                return self.connection.execute(
                    "UPDATE stream_state SET next_check_at=0 "
                    "WHERE state=? AND next_check_at>0",
                    (REJECTED,),
                ).rowcount
            woken = 0
            wanted = list(dict.fromkeys(keys))
            for offset in range(0, len(wanted), 500):
                chunk = wanted[offset : offset + 500]
                marks = ",".join("?" for _ in chunk)
                woken += self.connection.execute(
                    f"UPDATE stream_state SET next_check_at=0 WHERE state=? "
                    f"AND next_check_at>0 AND key IN ({marks})",
                    (REJECTED, *chunk),
                ).rowcount
            return woken

    def stats(self, now: float | None = None) -> Mapping[str, int]:
        moment = time.time() if now is None else now
        counts = {
            str(state): int(total)
            for state, total in self.connection.execute(
                "SELECT state, COUNT(*) FROM stream_state GROUP BY state"
            )
        }
        counts["rejeito_em_descanso"] = int(
            self.connection.execute(
                "SELECT COUNT(*) FROM stream_state WHERE state=? AND next_check_at>?",
                (REJECTED, moment),
            ).fetchone()[0]
        )
        return counts
