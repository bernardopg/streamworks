"""O que o usuário encontra depois da publicação, por run (PIPE-08).

O funil (``run_funnel.py``) diz quantos streams passaram na validação. Passar
no probe não quer dizer bom de assistir: um canal sem logo é difícil de achar,
um canal sem guia não diz o que está no ar, um título sem capa ou com uma
fonte só vira frustração. Este módulo mede isso com os artefatos do run.

Toda medida traz o denominador ao lado, porque é ele que muda o número:

- **canais** são os cards do índice com ao menos uma variante ``ok``, isto é, o
  que o Hub e o app mostram. Card sem variante boa não entra;
- **canais de TV** são os canais sem as rádios, o denominador do guia: rádio
  não tem grade em XMLTV, e um terço dos cards dela esconderia o resto;
- **streams** são as entradas publicadas na lista linear, contadas pelo estágio
  de logos. Um canal com dez fontes pesa dez vezes aqui e uma vez acima;
- **títulos** são as obras do VOD sem conteúdo adulto, nunca misturadas com o
  linear.

O tempo de abertura e o sucesso da reprodução vêm dos clientes e ficam na
seção ``playback`` (``playback_stats.py``). Aqui não há rede nem probe.
"""

from __future__ import annotations

import collections
import contextlib
import json
import sqlite3
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import hub_guide

#: Horas à frente em que a cobertura do guia é conferida. O índice guarda 18 h
#: a partir da montagem, então a última marca ainda cabe num guia de 6 h atrás.
GUIDE_HOURS = (0, 3, 6, 9, 12)
RADIO_GENRE = "radio"
#: Fontes listadas nas perdas de logo; o resto só engrossaria o arquivo.
WORST_SOURCES = 15


def _int(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _share(part: int, total: int) -> dict[str, Any]:
    """``part`` de ``total`` com o percentual; sem denominador não há taxa."""
    return {
        "n": part,
        "de": total,
        "pct": round(100 * part / total, 2) if total else None,
    }


def _guide_id(tvg_id: object) -> str:
    return str(tvg_id or "").strip().lower()


def _is_generated(tvg_id: str, source: object) -> bool:
    """``tvg-id`` que o normalize inventou para uma entrada que não tinha.

    Ele é ``<fonte>-<título>``: serve para agrupar, não é identidade de canal.
    """
    prefix = str(source or "").strip().lower()
    return bool(prefix) and tvg_id.startswith(f"{prefix}-")


class _Guide:
    """Consulta do guia pronto com a mesma regra do Hub (``GuideIndex``)."""

    def __init__(self, snapshot: hub_guide.GuideSnapshot) -> None:
        self._programmes = snapshot.programmes
        self._aliases = snapshot.aliases

    def programmes(self, tvg_id: str) -> list[hub_guide.Programme]:
        if tvg_id not in self._programmes:
            tvg_id = self._aliases.get(hub_guide.guide_key(tvg_id), "")
        return self._programmes.get(tvg_id) or []


def _on_air(programmes: Iterable[hub_guide.Programme], moment: float) -> bool:
    return any(item.start <= moment < item.stop for item in programmes)


def _logos(channels: list[dict[str, Any]], report: Mapping[str, Any]) -> dict[str, Any]:
    section: dict[str, Any] = {
        "canais_com_logo": _share(sum(c["logo"] for c in channels), len(channels))
    }
    total = _int(report.get("streams_total"))
    if not total:
        return section
    section["streams_com_logo_acessivel"] = _share(
        _int(report.get("streams_with_accessible_logo")), total
    )
    missing: list[tuple[int, str, int]] = []
    for name, row in (report.get("by_source") or {}).items():
        streams = _int(row.get("streams"))
        lost = streams - _int(row.get("accessible"))
        if lost > 0:
            missing.append((lost, str(name), streams))
    missing.sort(key=lambda item: (-item[0], item[1]))
    section["fontes_com_mais_streams_sem_logo"] = [
        {"fonte": name, "sem_logo": lost, "de": streams}
        for lost, name, streams in missing[:WORST_SOURCES]
    ]
    return section


def _guide_section(
    channels: list[dict[str, Any]],
    snapshot: hub_guide.GuideSnapshot | None,
    now: float,
) -> dict[str, Any]:
    total = len(channels)
    owners = collections.Counter(
        tvg_id for channel in channels for tvg_id in channel["ids"]
    )
    ambiguous = {tvg_id for tvg_id, cards in owners.items() if cards > 1}
    section: dict[str, Any] = {
        "canais_de_tv": total,
        "canais_com_tvg_id_da_fonte": _share(
            sum(bool(c["ids"]) for c in channels), total
        ),
        # O mesmo id em dois canais: um dos dois mostra a programação do outro.
        "tvg_ids_ambiguos": len(ambiguous),
        "canais_com_tvg_id_ambiguo": _share(
            sum(not ambiguous.isdisjoint(c["ids"]) for c in channels), total
        ),
    }
    if snapshot is None or snapshot.built_at > now:
        return section
    age = now - snapshot.built_at
    section["guia_idade_horas"] = round(age / 3600, 1)
    if age >= hub_guide.SNAPSHOT_MAX_AGE_SECONDS:
        # O control-room descarta um guia assim; medir por ele seria mentira.
        section["guia_vencido"] = True
        return section
    section["canais_com_programacao"] = _share(
        sum(bool(c["programmes"]) for c in channels), total
    )
    section["canais_no_ar_por_hora"] = {
        f"+{hours}h": _share(
            sum(_on_air(c["programmes"], now + hours * 3600) for c in channels), total
        )
        for hours in GUIDE_HOURS
    }
    return section


def linear(
    cards: Iterable[Mapping[str, Any]],
    logo_report: Mapping[str, Any],
    snapshot: hub_guide.GuideSnapshot | None,
    now: float,
) -> dict[str, Any]:
    """Logos, guia e reserva dos canais que têm ao menos uma variante ``ok``."""
    guide = _Guide(snapshot) if snapshot is not None else None
    channels: list[dict[str, Any]] = []
    for card in cards:
        variants = [v for v in card.get("variants") or [] if v.get("health") == "ok"]
        if not variants:
            continue
        ids: dict[str, None] = {}
        lookup: dict[str, None] = {}
        for variant in variants:
            tvg_id = _guide_id(variant.get("tvg_id"))
            if not tvg_id:
                continue
            lookup[tvg_id] = None
            if not _is_generated(tvg_id, variant.get("source")):
                ids[tvg_id] = None
        # A primeira fonte com guia vale pelo card, como em /api/guide/now. O id
        # inventado também consulta: o guia pode conhecê-lo pelo nome do canal.
        found = (guide.programmes(tvg_id) for tvg_id in lookup) if guide else iter(())
        channels.append(
            {
                "logo": bool(card.get("logo")),
                "ids": ids,
                "genre": str(card.get("genre") or "outros"),
                "variants": len(variants),
                "programmes": next((items for items in found if items), []),
            }
        )
    television = [c for c in channels if c["genre"] != RADIO_GENRE]
    by_genre: dict[str, list[dict[str, Any]]] = {}
    for channel in channels:
        by_genre.setdefault(channel["genre"], []).append(channel)
    return {
        "canais": len(channels),
        # Reserva: se a primeira fonte cair, o player tem para onde ir.
        "canais_com_reserva": _share(
            sum(c["variants"] > 1 for c in channels), len(channels)
        ),
        "logos": _logos(channels, logo_report),
        "guia": _guide_section(television, snapshot, now),
        "por_genero": {
            genre: {
                "canais": len(group),
                "com_logo": sum(c["logo"] for c in group),
                "com_programacao": sum(bool(c["programmes"]) for c in group),
            }
            for genre, group in sorted(
                by_genre.items(), key=lambda item: (-len(item[1]), item[0])
            )
        },
    }


def vod(vod_db: Path) -> dict[str, Any] | None:
    """Capa, ficha, gênero, ano e reserva dos títulos; adulto fica fora."""
    if not vod_db.is_file():
        return None
    try:
        with contextlib.closing(
            sqlite3.connect(f"file:{vod_db}?mode=ro", uri=True)
        ) as conn:
            movies = conn.execute(
                "SELECT COUNT(*), COUNT(tmdb_id), COUNT(year), "
                "COALESCE(SUM(genres<>'[]'),0), COALESCE(SUM(source_count>1),0) "
                "FROM titles WHERE adult=0"
            ).fetchone()
            covers = conn.execute(
                "SELECT COUNT(*) FROM titles t WHERE adult=0 AND EXISTS ("
                "SELECT 1 FROM items i WHERE i.title_id=t.id AND i.logo<>'')"
            ).fetchone()[0]
            series = conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(logo<>''),0), COUNT(year), "
                "COALESCE(SUM(genres<>'[]'),0) FROM series WHERE adult=0"
            ).fetchone()
    except sqlite3.Error:
        # Banco de esquema antigo, sem as tabelas de título: nada a medir.
        return None
    return {
        "filmes": {
            "titulos": movies[0],
            "com_capa_na_fonte": _share(covers, movies[0]),
            "com_ficha_tmdb": _share(movies[1], movies[0]),
            "com_ano": _share(movies[2], movies[0]),
            "com_genero": _share(movies[3], movies[0]),
            "com_reserva": _share(movies[4], movies[0]),
        },
        "series": {
            "titulos": series[0],
            "com_capa_na_fonte": _share(series[1], series[0]),
            "com_ano": _share(series[2], series[0]),
            "com_genero": _share(series[3], series[0]),
        },
    }


def load_logo_report(run_report: Path, run_id: str) -> dict[str, Any]:
    """Relatório de logos do mesmo run; o de outro run do dia não serve."""
    try:
        data = json.loads(
            run_report.with_name("logo_report.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or data.get("run_id") != run_id:
        return {}
    return data
