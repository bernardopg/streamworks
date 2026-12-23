"""Trava de queda do catálogo publicado pelo daily (AUD-52).

O daily de 2026-12-15 publicou 8.261 streams contra 54.761 na véspera (−85%)
porque uma fonte grande passou a responder só o cabeçalho ``#EXTM3U``. Nada
segurou a publicação: a trava de qualidade só valia para a full.

Aqui o daily compara o conjunto que vai publicar com o snapshot publicado
(o apontado por ``current.json``). Queda de publicados acima do limite não
troca o ponteiro: o snapshot fica gravado, o run termina ``held`` e o
operador libera com ``streamworks cli publish-held --run-id <run>``.

Por que só os publicados decidem: em 30 pares de dailies seguidos
(2026-11-13 a 2026-12-16) a pior queda normal de publicados foi de 5,4%, e as
três quedas acima de 10% foram duas falhas (−76% e −85%) e uma mudança de
escopo pedida (−60%). O pool normalizado caiu 36–38% em duas mudanças de
configuração intencionais sem perder publicados, então ele só aparece na
mensagem, como pista.
"""

from __future__ import annotations

import collections
import hashlib
import os
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from iptv_catalog import canonicalize_stream_url

#: Queda de publicados (em %) acima da qual o daily não troca o ponteiro.
DEFAULT_MAX_DROP_PCT = 10.0
#: Fontes listadas na mensagem, das que mais perderam entradas.
TOP_SOURCES = 5
#: Arquivo publicado que decide e arquivo do pool que só informa.
PUBLISHED_FILE = "functional.m3u"
POOL_FILE = "normalized.m3u"
SCOPE_EXCLUDED_FILE = "scope_excluded.txt"

_SOURCE_RE = re.compile(r'\biptv-source="([^"]*)"')


def max_drop_pct(env: Mapping[str, str] | None = None) -> float:
    """Limite de ``IPTV_PUBLISH_MAX_DROP_PCT``; 0 desliga a trava."""
    raw = (env if env is not None else os.environ).get("IPTV_PUBLISH_MAX_DROP_PCT")
    if raw is None or not raw.strip():
        return DEFAULT_MAX_DROP_PCT
    try:
        value = float(raw.strip().replace(",", "."))
    except ValueError:
        return DEFAULT_MAX_DROP_PCT
    return max(0.0, min(value, 100.0))


def drop_allowed(env: Mapping[str, str] | None = None) -> bool:
    """``IPTV_PUBLISH_ALLOW_DROP=1`` publica mesmo com queda (rodada liberada)."""
    raw = (env if env is not None else os.environ).get("IPTV_PUBLISH_ALLOW_DROP", "")
    return raw.strip().lower() in {"1", "true", "yes", "sim"}


def _extinf_lines(path: Path) -> Iterable[str]:
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if line.startswith("#EXTINF"):
                yield line


def count_entries(path: Path) -> int | None:
    """Entradas (``#EXTINF``) da playlist; ``None`` se ela não existe."""
    if not path.is_file():
        return None
    return sum(1 for _ in _extinf_lines(path))


def count_by_source(path: Path) -> collections.Counter[str]:
    """Entradas por ``iptv-source``; playlist ausente conta vazio."""
    counts: collections.Counter[str] = collections.Counter()
    if not path.is_file():
        return counts
    for line in _extinf_lines(path):
        match = _SOURCE_RE.search(line)
        counts[match.group(1) if match else "(sem fonte)"] += 1
    return counts


def _drop_pct(before: int | None, after: int | None) -> float | None:
    if not before or after is None:
        return None
    return round((before - after) * 100.0 / before, 1)


def _scope_proof(path: Path | None, candidate_dir: Path) -> dict[str, str]:
    """Cruza revisão privada com o descarte territorial efetivo desta rodada."""
    proof = candidate_dir / SCOPE_EXCLUDED_FILE
    if not path or not path.is_file() or not proof.is_file():
        return {}
    reviewed = {
        line.strip()
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines()
        if re.fullmatch("[a-f0-9]{64}", line.strip())
    }
    evidence: dict[str, str] = {}
    with proof.open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            edition, _, address = line.strip().partition("|")
            if edition in reviewed and re.fullmatch("[a-f0-9]{64}", address):
                evidence[address] = edition
    return evidence


def _same_edition(line: str, url: str, edition: str) -> bool:
    # Importação tardia pois o pipeline carrega a trava ao iniciar.
    from iptv_pipeline import _variant_country_key, parse_extinf

    attrs, title = parse_extinf(line)
    if title and _variant_country_key(url, title) == edition:
        return True
    # Só desfaz o sufixo exato de build_display_name, nunca corta por vírgula
    # ou pelo primeiro marcador (um deles pode ser parte da edição).
    group = attrs.get("group-title")
    if group and title.endswith(" • " + group):
        original = title.removesuffix(" • " + group)
        return bool(original) and _variant_country_key(url, original) == edition
    return False


def _variant_ids(
    path: Path, proof: Mapping[str, str] | None = None
) -> tuple[set[bytes], set[bytes]]:
    """Mesma identidade do merge. Uma cópia não revisada protege o conjunto."""
    protected: set[bytes] = set()
    excluded: set[bytes] = set()
    if path.is_file():
        with path.open(encoding="utf-8", errors="replace") as stream:
            info = ""
            for line in stream:
                url = line.strip()
                if url.startswith("#EXTINF:"):
                    info = url
                elif url and not url.startswith("#"):
                    key = canonicalize_stream_url(url).cache_key
                    identity = hashlib.sha256(key.encode()).digest()
                    edition = proof and proof.get(
                        hashlib.sha256(url.encode()).hexdigest()
                    )
                    if edition and _same_edition(info, url, edition):
                        excluded.add(identity)
                    else:
                        protected.add(identity)
                    info = ""
    return protected | excluded, excluded - protected


def evaluate(
    previous_dir: Path | None,
    candidate_dir: Path,
    *,
    limit_pct: float,
    previous_run_id: str = "",
    exclusions_path: Path | None = None,
) -> dict[str, Any]:
    """Compara o candidato com o snapshot publicado e diz se segura.

    Sem snapshot publicado, sem playlist publicada nele ou com a trava
    desligada (limite 0), não segura: não há base para comparar.
    """
    result: dict[str, Any] = {
        "schema": "streamworks-publish-guard/v1",
        "limit_pct": limit_pct,
        "previous_run_id": previous_run_id,
        "held": False,
    }
    if limit_pct <= 0:
        result["reason"] = "desligada"
        return result
    if previous_dir is None:
        result["reason"] = "sem_snapshot_publicado"
        return result
    before = count_entries(previous_dir / PUBLISHED_FILE)
    if not before:
        result["reason"] = "snapshot_publicado_sem_playlist"
        return result
    after = count_entries(candidate_dir / PUBLISHED_FILE) or 0
    pool_before = count_entries(previous_dir / POOL_FILE)
    pool_after = count_entries(candidate_dir / POOL_FILE)
    drop = _drop_pct(before, after) or 0.0
    result["published"] = {"before": before, "after": after, "drop_pct": drop}
    result["pool"] = {
        "before": pool_before,
        "after": pool_after,
        "drop_pct": _drop_pct(pool_before, pool_after),
    }
    # Novas URLs não compensam o desaparecimento das que funcionavam.
    proof = _scope_proof(exclusions_path, candidate_dir)
    old_ids, reviewed = _variant_ids(previous_dir / PUBLISHED_FILE, proof)
    new_ids, _ = _variant_ids(candidate_dir / PUBLISHED_FILE)
    missing = len(old_ids - new_ids)
    result["variants"] = {
        "before": len(old_ids),
        "retained": len(old_ids) - missing,
        "missing": missing,
        "added": len(new_ids - old_ids),
        "missing_pct": round(missing * 100 / len(old_ids), 2) if old_ids else 0.0,
    }
    # Se a URL chegou à validação, a perda não foi territorial. Uma lista
    # vazia ou sem pool também não pode ser liberada só por uma revisão.
    eligible = len(old_ids)
    if reviewed and pool_after and new_ids:
        pool_ids, _ = _variant_ids(candidate_dir / POOL_FILE)
        excluded = len(reviewed - new_ids - pool_ids)
        if excluded and excluded < eligible:
            missing -= excluded
            eligible -= excluded
            drop = _drop_pct(before - excluded, after) or 0.0
            result["scope"] = {
                "excluded": excluded,
                "eligible": eligible,
                "missing": missing,
                "drop_pct": drop,
            }
    strict = bool(previous_run_id) and previous_run_id == os.environ.get(
        "IPTV_PROTECT_SNAPSHOT"
    )
    if drop <= limit_pct and missing * 100 <= (0 if strict else limit_pct) * eligible:
        result["reason"] = "dentro_do_limite"
        return result
    result["held"] = True
    result["reason"] = (
        "queda_acima_do_limite" if drop > limit_pct else "perda_de_variantes"
    )
    old = count_by_source(previous_dir / POOL_FILE)
    new = count_by_source(candidate_dir / POOL_FILE)
    losses = sorted(
        (
            (source, count, new.get(source, 0))
            for source, count in old.items()
            if count > new.get(source, 0)
        ),
        key=lambda item: (item[2] - item[1], item[0]),
    )
    result["sources"] = [
        {"source": source, "before": before_n, "after": after_n}
        for source, before_n, after_n in losses[:TOP_SOURCES]
    ]
    return result


def _change(drop: float) -> str:
    return ("+" if drop < 0 else "−") + _fmt(abs(drop))


def _fmt(value: object) -> str:
    if isinstance(value, int):
        return f"{value:,}".replace(",", ".")
    if isinstance(value, float):
        return f"{value:.1f}".replace(".", ",")
    return "?"


def message(run_id: str, guard: Mapping[str, Any]) -> str:
    """Texto do aviso: contagens, fontes que mais perderam e como liberar."""
    published = guard.get("published") or {}
    pool = guard.get("pool") or {}
    lines = [
        f"Run: {run_id}",
        f"Publicado no ar: {str(guard.get('previous_run_id', ''))[:8] or '?'}",
        (
            f"Publicados: {_fmt(published.get('before'))} → "
            f"{_fmt(published.get('after'))} ({_change(published.get('drop_pct') or 0.0)}%; "
            f"limite {_fmt(float(guard.get('limit_pct', 0)))}%)"
        ),
    ]
    if variants := guard.get("variants"):
        lines.append(
            f"Variantes ausentes: {_fmt(variants['missing'])} de {_fmt(variants['before'])} • novas: {_fmt(variants['added'])}"
        )
    if scope := guard.get("scope"):
        lines.append(
            f"Exclusões territoriais revisadas: {_fmt(scope['excluded'])} • "
            f"perdas elegíveis: {_fmt(scope['missing'])} de {_fmt(scope['eligible'])}"
        )
    if pool.get("drop_pct") is not None:
        lines.append(
            f"Pool normalizado: {_fmt(pool.get('before'))} → "
            f"{_fmt(pool.get('after'))} ({_change(pool['drop_pct'])}%)"
        )
    sources = guard.get("sources") or []
    if sources:
        lines.append("Fontes que mais perderam entradas:")
        lines.extend(
            f"• {item['source']}: {_fmt(item['before'])} → {_fmt(item['after'])}"
            for item in sources
        )
    lines.append("O snapshot anterior continua no ar. Para publicar este run:")
    lines.append(f"streamworks cli publish-held --run-id {run_id}")
    return "\n".join(lines)
