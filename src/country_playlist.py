"""Playlist completa e organizada de um país, montada a partir do snapshot.

Pedido de 2026-12-09: uma playlist com tudo o que as fontes de um país
entregam (começando pelo Brasil), organizada para um player qualquer
(TiviMate, VLC, Kodi), sem o Hub.

O que entra (``XX`` é o país pedido):

- todo canal cujo país é XX, com o mesmo país do Hub: curadoria, bandeira no
  título, catálogo de referência do iptv-org (``channel_reference``),
  ``tvg-id``, grupo e fonte;
- todo canal de família do registro que só existe em XX (Premiere, SporTV...),
  mesmo vindo de lista sem país;
- canal sem país vindo de fonte do país: prefixo ``xx-`` ou lista em que ao
  menos 60% dos canais com país são de XX (``COUNTRY_SOURCE_SHARE``). A lista
  do jairppereira declara país em só 627 de 1.653 canais; o resto (ESPN,
  Premiere, SporTV sem sigla) é brasileiro e ficava de fora;
- canal estrangeiro de fonte do país vai para a seção "Internacional", com a
  edição no nome: as listas brasileiras republicam ESPN argentino e afins.

Conteúdo adulto (base de referência ou marcadores do registro) não entra.

A fonte de um canal do cofre (``streamworks-vault``) é a lista de origem
(``iptv-vault-origin``), não o cofre.

Como sai organizada:

- uma seção (``group-title``) por tema, na ordem de ``SECTIONS``; rádio nunca
  se mistura com TV;
- um card do Hub vira um bloco contíguo: mesmo nome, logo e ``tvg-id`` em
  todas as variantes, que vêm da melhor qualidade para a pior;
- dentro da seção, as famílias do registro primeiro (na ordem do registro) e
  depois os demais canais em ordem alfabética natural ("ESPN 2" antes de
  "ESPN 10").

Junto sai o funil do país (``country_funnel``): canais da base de referência,
quantos aparecem nas listas, quantos passam na validação e quantos entram na
playlist, com o motivo de cada perda. Ele mede o que a playlist ainda perde.

Uso::

    streamworks playlist-pais --pais BR    # ou: streamworks playlist-brasil
    python src/country_playlist.py --pais AR --playlist functional.m3u
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sqlite3
import sys
import tempfile
import unicodedata
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import channel_families
import channel_reference
import control_room_server as crs
from iptv_catalog import COUNTRY_LABELS, catalog_variant_fingerprint
from iptv_pipeline import (
    _write_playlist_header,
    parse_playlist_file,
    profile_category,
    report_date_str,
)

#: Seções na ordem em que aparecem no player.
SECTIONS = (
    "Abertos",
    "Esportes",
    "Eventos ao Vivo",
    "Notícias",
    "Filmes e Séries",
    "24 Horas",
    "Infantil",
    "Documentários",
    "Variedades",
    "Música",
    "Religiosos",
    "Rádios",
    "Internacional",
)
#: Prateleira temática do Hub → seção.
_SHELF_SECTIONS = {
    "esportes": "Esportes",
    "noticias": "Notícias",
    "filmes-series": "Filmes e Séries",
    "infantil": "Infantil",
    "musica": "Música",
    "religiosos": "Religiosos",
}
#: Rótulo de gênero do pipeline (``group-title``) → seção, quando nenhuma
#: palavra-chave temática decidiu. "Ciência" e "Viagem" são documentário.
_LABEL_SECTIONS = {
    "Esportes": "Esportes",
    "Notícias": "Notícias",
    "Legislativo": "Notícias",
    "Filmes": "Filmes e Séries",
    "Séries": "Filmes e Séries",
    "Comédia": "Filmes e Séries",
    "Infantil": "Infantil",
    "Música": "Música",
    "Religioso": "Religiosos",
    "Documentários": "Documentários",
    "Ciência": "Documentários",
    "Viagem": "Documentários",
    "Educação": "Documentários",
    "Rádio": "Rádios",
}
#: Redes abertas e afiliadas brasileiras, pela chave do card (sem espaço nem
#: acento). Só vale para a playlist do Brasil.
_OPEN_TV_RE = re.compile(
    r"(?:GLOBO(?!NEWS|PLAY|FILME|SAT)|SBT(?!NEWS)|RECORD(?!NEWS)"
    r"|BAND(?:EIRANTES)?(?![A-Z]{3})|REDETV|REDEMASSA|EPTV|RBSTV|NSCTV|RICTV"
    r"|TV(?:GLOBO|RECORD|BAND|CULTURA|BRASIL|GAZETA|TEM|ANHANGUERA|BAHIA"
    r"|VERDESMARES|MIRANTE|GRANDERIO|LIBERAL|RIOSUL|TRIBUNA|DIARIO|INTEGRACAO"
    r"|MORENA|CENTROAMERICA|SERGIPE|CABOBRANCO|PARAIBA|CLUBE|ASABRANCA"
    r"|AMAZONAS|RONDONIA))[A-Z0-9]*"
)
#: Feed de jogo avulso: "15:45 - Croácia x Gibraltar". Sem horário, o
#: confronto ("Flamengo vs Vasco") só conta com sinal de esporte: "Bleach
#: Arrankar VS Shinigami" é desenho.
_EVENT_TIME_RE = re.compile(r"^\s*\d{1,2}[:hH]\d{2}\s*[-–|]")
_VERSUS_RE = re.compile(r"\s(?:vs\.?|x)\s", re.I)
#: Canal 24h de uma série ou desenho ("24H-Friends S 02", "Chaves 24 HS").
_ALL_DAY_RE = re.compile(r"^\s*24\s*h(?:s|oras)?\b|\b24\s*h(?:s|oras)?\s*$|24/7", re.I)
#: Parcela mínima de canais do país (entre os que têm país) para uma lista sem
#: o prefixo do país contar como do país, e o mínimo absoluto de canais.
COUNTRY_SOURCE_SHARE = 0.6
COUNTRY_SOURCE_MIN = 10
DEFAULT_COUNTRY = "BR"


def default_output_name(country: str) -> str:
    """``brasil-completa.m3u`` para o Brasil (nome já publicado), senão ``pais-xx``."""
    return "brasil-completa.m3u" if country == "BR" else f"pais-{country.lower()}.m3u"


def _country(channel: dict) -> str:
    return crs._catalog_country((channel.get("catalog") or {}).get("country"))


def _family(channel: dict) -> channel_families.Family | None:
    return crs._channel_family(channel)


def entry_source(entry: Any) -> str:
    """Lista de origem da entrada (a do cofre aponta para a original)."""
    attrs = getattr(entry, "attrs", None) or {}
    return str(attrs.get("iptv-vault-origin") or getattr(entry, "source", "") or "")


def country_sources(items: Iterable[tuple[str, str]], country: str) -> set[str]:
    """Fontes do país a partir de pares ``(fonte, país do canal)``."""
    local: collections.Counter[str] = collections.Counter()
    known: collections.Counter[str] = collections.Counter()
    names: set[str] = set()
    prefix = f"{country.lower()}-"
    for source, channel_country in items:
        names.add(source)
        if channel_country:
            known[source] += 1
            if channel_country == country:
                local[source] += 1
    return {
        source
        for source in names
        if source.lower().startswith(prefix)
        or (
            local[source] >= COUNTRY_SOURCE_MIN
            and local[source] >= COUNTRY_SOURCE_SHARE * known[source]
        )
    }


def selection(channel: dict, from_country_source: bool, country: str) -> str:
    """``"local"``, ``"intl"`` (estrangeiro de lista do país) ou ``""``."""
    if channel.get("nsfw"):
        return ""
    channel_country = _country(channel)
    family = _family(channel)
    if channel_country == country or (family is not None and family.country == country):
        return "local"
    if from_country_source:
        # País vindo só do nome na base de referência não tira o canal da
        # lista do país: NBA League Pass e Conmebol TV de listas brasileiras
        # iam para "Internacional" em vez de Esportes.
        weak = bool(channel.get("country_by_name"))
        return "local" if not channel_country or weak else "intl"
    return ""


def channel_section(
    channel: dict, keyword_profiles: list[tuple[str, dict]], country: str = "BR"
) -> str:
    """Seção temática de um canal do país."""
    if crs._channel_is_radio(channel):
        return "Rádios"
    family = _family(channel)
    if family is not None and family.shelf:
        return _SHELF_SECTIONS.get(family.shelf, "Variedades")
    if country == "BR" and _OPEN_TV_RE.fullmatch(
        crs._channel_group_key(channel["title"])
    ):
        return "Abertos"
    title = channel["title"]
    if _EVENT_TIME_RE.search(title) or (
        _VERSUS_RE.search(title)
        and (
            channel.get("group") == "Esportes"
            or crs._sport_tags(title, str(channel.get("group_raw", "")))
        )
    ):
        return "Eventos ao Vivo"
    if _ALL_DAY_RE.search(title):
        return "24 Horas"
    # A categoria da base de referência vale mesmo sem perfil temático.
    shelf = crs._fallback_category(channel, keyword_profiles) or str(
        channel.get("ref_shelf", "")
    )
    if shelf in _SHELF_SECTIONS:
        return _SHELF_SECTIONS[shelf]
    return _LABEL_SECTIONS.get(str(channel.get("group", "")), "Variedades")


def _natural_key(text: str) -> tuple[Any, ...]:
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return tuple(
        (0, int(part)) if part.isdigit() else (1, part)
        for part in re.split(r"(\d+)", folded.casefold())
        if part
    )


def _card_order(group: dict) -> tuple[Any, ...]:
    family = channel_families.family_for_key(group["key"])
    rank = (
        family.order
        if family is not None
        else len(channel_families.registry().families)
    )
    return (rank, _natural_key(group["display_name"]))


def _pick_tvg_id(variants: Iterable[dict]) -> str:
    votes = collections.Counter(v["tvg_id"] for v in variants if v.get("tvg_id"))
    return votes.most_common(1)[0][0] if votes else ""


def _attr(value: str) -> str:
    return value.replace('"', "'").replace("\n", " ").strip()


def _write_card(
    fh: Any,
    group: dict,
    section: str,
    extras: dict[str, list[str]],
    with_edition: bool,
    country: str,
) -> int:
    name = group["display_name"]
    tvg_id = _pick_tvg_id(group["variants"])
    seen: collections.Counter[str] = collections.Counter()
    written = 0
    for variant in group["variants"]:
        edition = variant.get("country") or ""
        label = f"{name} ({edition})" if with_edition and edition else name
        quality = variant.get("quality") or "SD"
        seen[f"{label}|{quality}"] += 1
        ordinal = seen[f"{label}|{quality}"]
        title = f"{label} [{quality}]" + (f" #{ordinal}" if ordinal > 1 else "")
        attrs = [
            f'tvg-id="{_attr(tvg_id)}"',
            f'tvg-name="{_attr(label)}"',
            f'tvg-logo="{_attr(group.get("logo", ""))}"',
            f'tvg-country="{_attr(edition or country)}"',
            f'group-title="{section}"',
        ]
        fh.write(f"#EXTINF:-1 {' '.join(attrs)},{title}\n")
        for meta in extras.get(variant["url"], ()):
            fh.write(f"{meta}\n")
        fh.write(f"{variant['url']}\n")
        written += 1
    return written


def _load_profiles(path: Path) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) else []


def build(
    playlist: Path,
    output: Path,
    profiles_path: Path,
    country: str = DEFAULT_COUNTRY,
    normalized: Path | None = None,
) -> dict[str, Any]:
    """Grava a playlist do país e devolve as contagens por seção e o funil."""
    country = country.upper()
    keyword_profiles = crs._thematic_keyword_profiles(_load_profiles(profiles_path))
    extras: dict[str, list[str]] = {}
    channels: dict[str, list[dict]] = {"local": [], "intl": []}
    sources: set[str] = set()
    entries = list(parse_playlist_file(playlist))
    # País do catálogo SQLite, como no Hub; sem ele, 86% das entradas ficavam
    # sem país e o recorte brasileiro perdia quase tudo.
    run_id = crs.ChannelStore._published_run_id()
    metadata = crs.ChannelStore._catalog_metadata(
        run_id, [entry.url for entry in entries]
    )
    parsed: list[tuple[Any, dict, str]] = []
    for entry in entries:
        channel = crs._channel_from_entry(entry, metadata)
        if channel is None:
            continue
        if not _country(channel) and not metadata:
            # Sem catálogo (snapshot avulso, outra máquina): a mesma
            # classificação que recorta os perfis do pipeline.
            guessed = profile_category(entry).country
            if guessed and guessed != "unknown":
                channel["catalog"]["country"] = guessed
        parsed.append((entry, channel, entry_source(entry)))
    # País vindo só do nome na referência não conta para a proporção da
    # fonte: diluía listas brasileiras abaixo de 60% e tirava a lista inteira.
    local_sources = country_sources(
        (
            (src, "" if ch.get("country_by_name") else _country(ch))
            for _, ch, src in parsed
        ),
        country,
    )
    for entry, channel, source in parsed:
        kind = selection(channel, source in local_sources, country)
        if not kind:
            continue
        channels[kind].append(channel)
        sources.add(source)
        extras[channel["url"]] = [
            meta
            for meta in getattr(entry, "extra", ())
            if meta.startswith(("#EXTVLCOPT", "#KODIPROP"))
        ]

    by_section: dict[str, list[dict]] = collections.defaultdict(list)
    by_id = {ch["id"]: ch for kind in channels.values() for ch in kind}
    aliases = crs._first_channel_aliases(channels["local"] + channels["intl"])
    for group in crs._build_channel_groups(channels["local"], aliases):
        votes = collections.Counter(
            channel_section(by_id[v["id"]], keyword_profiles, country)
            for v in group["variants"]
        )
        section = min(votes, key=lambda s: (-votes[s], SECTIONS.index(s)))
        by_section[section].append(group)
    by_section["Internacional"] = crs._build_channel_groups(channels["intl"], aliases)

    label = COUNTRY_LABELS.get(country.lower(), country)
    stats: dict[str, Any] = {
        "country": country,
        "sections": {},
        "sources": len(sources),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=output.parent, prefix=f".{output.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            _write_playlist_header(
                fh,
                f"StreamWorks {label}",
                f"Todos os canais de {label} das fontes do StreamWorks, por seção",
                [f"INPUT: {playlist.name}", f"SOURCES: {len(sources)}"],
                [f"country/{country.lower()}"],
            )
            total = 0
            for section in SECTIONS:
                groups = sorted(by_section.get(section, []), key=_card_order)
                if not groups:
                    continue
                fh.write(f"# === {section} ===\n")
                written = sum(
                    _write_card(
                        fh,
                        group,
                        section,
                        extras,
                        section == "Internacional",
                        country,
                    )
                    for group in groups
                )
                stats["sections"][section] = {"cards": len(groups), "entries": written}
                total += written
        os.replace(tmp_name, output)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    stats["entries"] = total
    stats["cards"] = sum(item["cards"] for item in stats["sections"].values())
    stats["output"] = str(output)
    stats["funnel"] = country_funnel(
        country,
        normalized,
        [entry for entry, _, _ in parsed],
        {ch["url"] for ch in channels["local"]},
        run_id,
    )
    return stats


#: Motivo de reprovação no ``validation_results`` do catálogo → rótulo do funil.
_LOSS_REASONS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("cofre", re.compile(r"^\[vault\]")),
    ("url_invalida", re.compile(r"url-invalida")),
    ("host_fora_do_ar", re.compile(r"circuit-breaker")),
    ("autenticacao", re.compile(r"failure=auth")),
    ("http", re.compile(r"\[http\]|preflight_http")),
    ("timeout", re.compile(r"timeout")),
    ("drm", re.compile(r"unsupported-drm")),
)


def _loss_reason(detail: str) -> str:
    for label, pattern in _LOSS_REASONS:
        if pattern.search(detail):
            return label
    return "outro"


def _validation_details(run_id: str | None, urls: Iterable[str]) -> dict[str, str]:
    """Detalhe da validação do run por URL, lido do catálogo (sem gravar nada)."""
    path = crs.DATA_DIR / "catalog.db"
    if not run_id or not path.is_file():
        return {}
    by_fingerprint = {catalog_variant_fingerprint(url): url for url in urls}
    found: dict[str, str] = {}
    try:
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    except sqlite3.Error:
        return {}
    try:
        keys = list(by_fingerprint)
        for offset in range(0, len(keys), 500):
            chunk = keys[offset : offset + 500]
            marks = ",".join("?" for _ in chunk)
            for fingerprint, detail in connection.execute(
                "SELECT v.secret_fingerprint, vr.detail_sanitized "
                "FROM stream_variants v JOIN validation_results vr "
                "ON vr.variant_id=v.variant_id AND vr.run_id=? "
                f"WHERE v.secret_fingerprint IN ({marks})",
                (run_id, *chunk),
            ):
                found[by_fingerprint[str(fingerprint)]] = str(detail)
    except sqlite3.Error:
        return found
    finally:
        connection.close()
    return found


def country_funnel(
    country: str,
    normalized: Path | None,
    functional_entries: list[Any],
    selected_urls: set[str],
    run_id: str | None,
) -> dict[str, Any]:
    """Funil dos canais da base de referência do país, etapa por etapa.

    ``referencia`` → ``nas_listas`` (``normalized``) → ``validados``
    (``functional``) → ``na_playlist``. Cada canal perdido entre as listas e a
    validação leva o motivo (cofre, HTTP, URL inválida...), contado por URL.
    """
    index, _ = crs._reference()
    reference = {
        item.id: item
        for item in index.by_id.values()
        if item.country == country and not item.nsfw
    }
    if not reference:
        return {"referencia": 0, "erro": index.error or "sem_referencia"}

    def resolve(entry: Any) -> str:
        found = index.resolve(
            str((entry.attrs or {}).get("tvg-id", "")),
            crs._channel_group_key(crs._clean_title(entry.title or "")),
            (country,),
        )
        item = found.channel
        return item.id if item is not None and item.id in reference else ""

    validated: dict[str, set[str]] = collections.defaultdict(set)
    in_playlist: set[str] = set()
    for entry in functional_entries:
        ref_id = resolve(entry)
        if ref_id:
            validated[ref_id].add(entry.url)
            if entry.url in selected_urls:
                in_playlist.add(ref_id)
    listed: dict[str, set[str]] = collections.defaultdict(set)
    if normalized is not None and normalized.is_file():
        for entry in parse_playlist_file(normalized):
            ref_id = resolve(entry)
            if ref_id:
                listed[ref_id].add(entry.url)
    else:
        listed = validated
    lost = sorted(set(listed) - set(validated))
    details = _validation_details(
        run_id, (url for ref_id in lost for url in listed[ref_id])
    )
    reasons: collections.Counter[str] = collections.Counter()
    lost_channels = []
    for ref_id in lost:
        why = collections.Counter(
            _loss_reason(details[url]) if url in details else "sem_registro"
            for url in listed[ref_id]
        )
        reasons.update(why)
        lost_channels.append(
            {"id": ref_id, "nome": reference[ref_id].name, "motivos": dict(why)}
        )
    return {
        "referencia": len(reference),
        "nas_listas": len(listed),
        "validados": len(validated),
        "na_playlist": len(in_playlist),
        "perdidos_na_validacao": len(lost),
        "motivos_por_url": dict(reasons.most_common()),
        "fora_da_playlist": sorted(
            reference[ref_id].name for ref_id in set(validated) - in_playlist
        ),
        "perdidos": lost_channels,
    }


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Argumentos compartilhados por este módulo e por ``streamworks``."""
    parser.add_argument(
        "--pais", default=DEFAULT_COUNTRY, help="código ISO do país (padrão: BR)"
    )
    parser.add_argument(
        "--playlist", type=Path, default=None, help="padrão: snapshot ativo"
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="padrão: playlists/current/brasil-completa.m3u (BR) ou pais-xx.m3u",
    )
    parser.add_argument(
        "--profiles", type=Path, default=None, help="padrão: config/profiles.json"
    )
    parser.add_argument(
        "--normalized",
        type=Path,
        default=None,
        help="playlist antes da validação, para o funil (padrão: current/)",
    )
    parser.add_argument(
        "--refresh-reference",
        action="store_true",
        help="renova antes o cache do catálogo de referência (faz rede)",
    )


def run(args: argparse.Namespace) -> dict[str, Any]:
    """Executa com os argumentos de ``add_arguments``; devolve as contagens."""
    country = str(getattr(args, "pais", DEFAULT_COUNTRY) or DEFAULT_COUNTRY).upper()
    playlist = args.playlist or crs._active_playlist_path()
    output = args.output or crs.CURRENT_DIR / default_output_name(country)
    if not playlist.is_file():
        raise FileNotFoundError(f"playlist não encontrada: {playlist}")
    reference_status = ""
    if getattr(args, "refresh_reference", False):
        reference_status = channel_reference.refresh_cache(
            crs.DATA_DIR / "cache" / channel_reference.CACHE_NAME
        )
    normalized = getattr(args, "normalized", None) or (
        crs.CURRENT_DIR / "normalized.m3u"
    )
    stats = build(
        playlist,
        output,
        args.profiles or crs.PROFILES_PATH,
        country,
        normalized,
    )
    if reference_status:
        stats["referencia"] = reference_status
    report_dir = crs.REPORTS_DIR / report_date_str()
    report_dir.mkdir(parents=True, exist_ok=True)
    report = report_dir / f"country-funnel-{country.lower()}.json"
    report.write_text(
        json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    stats["relatorio"] = str(report)
    return stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="country_playlist",
        description="gera a playlist completa de um país, organizada por seção",
    )
    add_arguments(parser)
    try:
        stats = run(parser.parse_args(argv))
    except FileNotFoundError as exc:
        print(f"[erro] {exc}", file=sys.stderr)
        return 1
    summary = {key: value for key, value in stats.items() if key != "funnel"}
    funnel = stats.get("funnel") or {}
    summary["funnel"] = {k: v for k, v in funnel.items() if not isinstance(v, list)}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
