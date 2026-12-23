"""Monta o índice único de canais (``channel_index``) de um run.

Entrada: o ``normalized.m3u`` do run (todas as URLs, antes da validação), o
``functional.m3u`` e o ``at_risk.m3u`` (quem passou), o catálogo SQLite (país,
gênero e qualidade do pipeline, e o resultado da validação de cada URL) e o
catálogo de referência do iptv-org. Saída: ``data/channel_index.db``.

Cada URL recebe uma vez só, aqui, tudo o que as telas filtram:

- **categoria** (``genre``), na ordem de força: rádio; família do registro;
  rede aberta brasileira; jogo avulso com horário; base de referência;
  palavra-chave dos perfis; modalidade no nome; gênero do pipeline (o mais
  ruidoso: 80 mil "movies" e 27 mil "science" no run ``2057cb55``);
- **qualidade**: a do título (4K/FHD/HD/SD), ou a resolução do catálogo;
- **formato**: HLS, TS, DASH, MP4, RTMP ou RTSP, pela URL;
- **saúde**: funcionando (``functional``), instável (``at_risk``), não
  testado, descansando no cofre ou falhou, com o motivo;
- **classificação**: +18 pela base de referência e pelos marcadores locais;
- país (edição), fonte (a de origem, no cofre) e os cabeçalhos de reprodução.

O card (canal) é o mesmo agrupamento do Hub: nome, logo e variantes.

Uso::

    streamworks channel-index                # run publicado
    python src/channel_index_build.py --normalized n.m3u --functional f.m3u
"""

from __future__ import annotations

import argparse
import collections
import json
import re
import sqlite3
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import channel_index
import channel_reference
import control_room_server as crs
import validation_outcome
from country_playlist import (
    _ALL_DAY_RE,
    _EVENT_TIME_RE,
    _OPEN_TV_RE,
    _loss_reason,
    entry_source,
)
from iptv_catalog import catalog_variant_fingerprint
from iptv_pipeline import parse_playlist_file, us_sports_network

#: Categoria da base de referência e gênero do pipeline → categoria do índice.
_CATEGORY_GENRES: dict[str, str] = {
    "sports": "esportes",
    # Pesca, caça, agro e cães (AgroBrasil, AKC TV): estilo de vida, não esporte.
    "outdoor": "entretenimento",
    "news": "noticias",
    "legislative": "noticias",
    "weather": "noticias",
    "business": "noticias",
    "movies": "filmes",
    "classic": "filmes",
    "series": "series",
    "kids": "infantil",
    "animation": "infantil",
    "music": "musica",
    "documentary": "documentarios",
    "culture": "documentarios",
    "travel": "documentarios",
    "science": "ciencia",
    "education": "educacao",
    "religious": "religiosos",
    "entertainment": "entretenimento",
    "general": "entretenimento",
    "lifestyle": "entretenimento",
    "comedy": "entretenimento",
    "cooking": "entretenimento",
    "family": "entretenimento",
    "relax": "entretenimento",
    "auto": "entretenimento",
    "shop": "compras",
    "shopping": "compras",
    "radio": "radio",
}
#: Gêneros do pipeline específicos o bastante para vencer palavra-chave de
#: perfil. Ficam de fora os ruidosos: "movies" (80 mil no run 2057cb55),
#: "science" (27 mil), "sports" (filmes com "combate") e os genéricos.
_TRUSTED_PIPELINE_GENRES = frozenset(
    {
        "documentary",
        "kids",
        "animation",
        "music",
        "religious",
        "news",
        "series",
        "education",
        "shop",
        "shopping",
    }
)
#: Categoria do índice → prateleira temática do Hub, para medir o gênero do
#: pipeline (CAT-04). Filmes e séries dividem a prateleira "Filmes e Séries".
THEMATIC_SHELVES = {
    "esportes": "esportes",
    "noticias": "noticias",
    "filmes": "filmes-series",
    "series": "filmes-series",
    "infantil": "infantil",
    "musica": "musica",
    "religiosos": "religiosos",
}


def genre_agreement(matrix: Mapping[str, Mapping[str, int]]) -> dict[str, Any]:
    """Quanto o gênero do pipeline concorda com a categoria do índice (CAT-04).

    ``matrix[categoria do pipeline][categoria do índice]`` conta URLs. O gênero
    do pipeline vai para o ``group-title`` da playlist e para o Android
    offline; o índice decide com mais evidência (rádio, família, referência,
    grupo da fonte). Por categoria do pipeline: URLs, concordantes e as três
    categorias do índice que mais discordam; por prateleira temática do Hub, a
    mesma conta com filmes e séries juntos.
    """
    categories: dict[str, dict[str, Any]] = {}
    shelf_totals: collections.Counter[str] = collections.Counter()
    shelf_agree: collections.Counter[str] = collections.Counter()
    for pipeline, row in sorted(matrix.items()):
        total = sum(int(n) for n in row.values())
        agree = int(row.get(pipeline, 0))
        mismatches = sorted(
            ((g, int(n)) for g, n in row.items() if g != pipeline), key=lambda i: -i[1]
        )
        categories[pipeline] = {
            "urls": total,
            "agree": agree,
            "ratio": round(agree / total, 4) if total else 0.0,
            "mismatches": dict(mismatches[:3]),
        }
        shelf = THEMATIC_SHELVES.get(pipeline)
        if shelf is None:
            continue
        shelf_totals[shelf] += total
        shelf_agree[shelf] += sum(
            int(n) for g, n in row.items() if THEMATIC_SHELVES.get(g) == shelf
        )
    thematic = {
        shelf: {
            "urls": total,
            "agree": shelf_agree[shelf],
            "ratio": round(shelf_agree[shelf] / total, 4),
        }
        for shelf, total in sorted(shelf_totals.items())
    }
    total = sum(shelf_totals.values())
    return {
        "categories": categories,
        "thematic": thematic,
        "thematic_ratio": round(sum(shelf_agree.values()) / total, 4)
        if total
        else None,
    }


#: Prateleira temática do Hub (palavra-chave dos perfis) → categoria.
_SHELF_GENRES = {
    "esportes": "esportes",
    "noticias": "noticias",
    "filmes-series": "filmes",
    "infantil": "infantil",
    "musica": "musica",
    "religiosos": "religiosos",
}
#: Grupo de origem que declara o tipo de conteúdo. Vale mais que palavra do
#: título: "Alita Anjo de Combate" no grupo "Filmes - Ação" é filme, não luta.
#: Testado depois de tirar o prefixo "Canais | " das listas brasileiras.
_GROUP_GENRES: tuple[tuple[re.Pattern[str], str], ...] = (
    # VOD primeiro: "Filmes - Animação" é filme (vai para o Cinema).
    (re.compile(r"^\W*(?:s[ée]ries?|novelas?|doramas?)\b", re.I), "series"),
    (re.compile(r"^\W*(?:filmes?|movies?|pel[ií]culas?|vod)\b", re.I), "filmes"),
    (
        re.compile(
            r"\b(?:infantil|infantis|kids|desenhos?|cartoons?|animes?|tokusatsu|"
            r"anima[çc](?:[õo]es|[ãa]o)|animation)\b",
            re.I,
        ),
        "infantil",
    ),
    (re.compile(r"\b(?:not[ií]cias|news|jornalismo)\b", re.I), "noticias"),
    (re.compile(r"^\W*document[aá]rios?\b", re.I), "documentarios"),
)
_GROUP_PREFIX_RE = re.compile(r"^\W*(?:canais|canal|channels?)\s*[^\w\s]+\s*", re.I)
_RESOLUTION_RE = re.compile(r"(\d{3,4})p")
_FORMATS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^rtmpe?s?://", re.I), "RTMP"),
    (re.compile(r"^rtsp://", re.I), "RTSP"),
    (re.compile(r"\.m3u8?(?:$|[?#])", re.I), "HLS"),
    (re.compile(r"\.mpd(?:$|[?#])", re.I), "DASH"),
    (re.compile(r"\.(?:mp4|mkv|avi|mov|webm)(?:$|[?#])", re.I), "MP4"),
    (re.compile(r"\.ts(?:$|[?#])|/mpegts|output=ts", re.I), "TS"),
)


def stream_format(url: str) -> str:
    """Formato pela URL; painel Xtream sem extensão costuma ser TS."""
    for pattern, label in _FORMATS:
        if pattern.search(url):
            return label
    if re.search(r"/live/[^/]+/[^/]+/\d+$", url):
        return "TS"
    return "Outro"


#: Parâmetro de anúncio ou de sessão do player: muda a cada sessão, não o stream.
_AD_PARAM_RE = re.compile(
    r"^(?:ads?[._].*|.*(?:device_?id|did|sid|session_?id|ifa|uuid|cachebuster|"
    r"correlator|rnd|random)|cb)$",
    re.I,
)


def stream_identity(url: str) -> str:
    """A URL sem parâmetros de anúncio e sessão; iguais = o mesmo stream.

    Canais FAST (sofast.tv, mediatailor) chegam com ``ads.did``/``ads.sid``
    novos a cada captura: o Goal TV tinha 494 URLs do mesmo stream no seletor.
    Token de acesso fica: outro token pode ser outra conta.
    """
    parts = urlsplit(url)
    if not parts.query:
        return url
    kept = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not _AD_PARAM_RE.match(key)
    ]
    return urlunsplit(parts._replace(query=urlencode(kept), fragment=""))


def collapse_copies(variants: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Uma variante por stream, a primeira (a melhor, já ordenada), com ``copies``."""
    kept: dict[str, dict[str, Any]] = {}
    for variant in variants:
        identity = stream_identity(str(variant["url"]))
        first = kept.get(identity)
        if first is None:
            kept[identity] = variant
        else:
            first["copies"] = int(first.get("copies", 1)) + 1
    return list(kept.values())


def stream_quality(raw_title: str, catalog_quality: str) -> str:
    """Qualidade declarada no título; sem ela, a resolução do catálogo."""
    if re.search(r"4k|uhd|2160|fhd|1080|\bhd\b|720|\bsd\b|480", raw_title, re.I):
        return crs._detect_quality(raw_title)
    match = _RESOLUTION_RE.fullmatch(catalog_quality or "")
    if match:
        height = int(match.group(1))
        return (
            "4K"
            if height >= 2000
            else "FHD"
            if height >= 1000
            else ("HD" if height >= 700 else "SD")
        )
    return crs._detect_quality(raw_title)


def stream_health(
    url: str,
    functional: set[str],
    at_risk: set[str],
    validation: tuple[str, str] | None,
) -> tuple[str, str]:
    """``(saúde, motivo)`` da URL neste run."""
    if url in at_risk:
        return "instavel", ""
    if url in functional:
        return "ok", ""
    if validation is None:
        return "nao_testado", ""
    status, detail = validation
    reason = _loss_reason(detail)
    if reason == validation_outcome.VAULT_REASON:
        return "descansando", reason
    if status == "failed":
        return "falhou", reason
    if status == "ok":
        # Validou mas ficou fora do functional (histerese, limite do perfil).
        return "instavel", ""
    return "nao_testado", reason


def channel_genre(
    channel: dict,
    reference: channel_reference.Resolution,
    keyword_profiles: list[tuple[str, dict]],
    pipeline_genre: str,
) -> str:
    """Categoria de uma URL, da evidência mais forte para a mais fraca."""
    if crs._channel_is_radio(channel):
        return "radio"
    # A seleção de esportes dos EUA exige tanto a edição quanto o gênero.
    if channel.get("declared_edition") == "US" and us_sports_network(
        channel["raw_title"]
    ):
        return "esportes"
    family = crs._channel_family(channel)
    if family is not None and family.shelf:
        return _SHELF_GENRES.get(family.shelf, "outros")
    title = channel["title"]
    key = crs._channel_group_key(title)
    if _OPEN_TV_RE.fullmatch(key) and crs._catalog_country(
        (channel.get("catalog") or {}).get("country")
    ) in ("BR", ""):
        return "abertos"
    if _EVENT_TIME_RE.search(title):
        return "esportes"
    for category in reference.categories:
        if category in _CATEGORY_GENRES:
            return _CATEGORY_GENRES[category]
    group_raw = str(channel.get("group_raw") or "")
    group_kind = _GROUP_PREFIX_RE.sub("", group_raw)
    for pattern, genre in _GROUP_GENRES:
        if pattern.search(group_kind):
            return genre
    # O ``group-title`` publicado já é o gênero do pipeline ("Esportes"); a
    # palavra-chave olha o grupo da fonte, senão o rótulo ruidoso se confirma.
    shelf = crs._fallback_category({**channel, "group": group_raw}, keyword_profiles)
    trusted = (
        _CATEGORY_GENRES.get(pipeline_genre)
        if pipeline_genre in _TRUSTED_PIPELINE_GENRES
        else None
    )
    if shelf and trusted and _SHELF_GENRES.get(shelf) != trusted:
        # Palavra-chave genérica de perfil ("cultura" em news-and-docs, "bbc",
        # "vida" casando com o grupo VIDAA) contra um gênero específico do
        # pipeline: vale o gênero. Animal Planet e BBC History iam para Notícias.
        return trusted
    if shelf:
        if shelf == "filmes-series" and pipeline_genre == "series":
            return "series"
        if shelf == "filmes-series" and _ALL_DAY_RE.search(title):
            return "series"
        return _SHELF_GENRES.get(shelf, "outros")
    if crs._sport_tags(title, str(channel.get("group_raw", "")), key):
        return "esportes"
    return _CATEGORY_GENRES.get(pipeline_genre, "outros")


def _validation_rows(run_id: str | None, urls: list[str]) -> dict[str, tuple[str, str]]:
    """``url → (status, detalhe)`` da validação do run, lido do catálogo."""
    path = crs.DATA_DIR / "catalog.db"
    if not run_id or not path.is_file():
        return {}
    by_fingerprint = {catalog_variant_fingerprint(url): url for url in urls}
    found: dict[str, tuple[str, str]] = {}
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        keys = list(by_fingerprint)
        for offset in range(0, len(keys), 500):
            chunk = keys[offset : offset + 500]
            marks = ",".join("?" for _ in chunk)
            for fingerprint, status, detail in connection.execute(
                "SELECT v.secret_fingerprint, vr.status, vr.detail_sanitized "
                "FROM stream_variants v JOIN validation_results vr "
                "ON vr.variant_id=v.variant_id AND vr.run_id=? "
                f"WHERE v.secret_fingerprint IN ({marks})",
                (run_id, *chunk),
            ):
                found[by_fingerprint[str(fingerprint)]] = (str(status), str(detail))
    except sqlite3.Error:
        return found
    finally:
        connection.close()
    return found


def _urls(path: Path | None) -> set[str]:
    if path is None or not path.is_file():
        return set()
    return {entry.url.strip() for entry in parse_playlist_file(path)}


def _load_profiles(path: Path) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) else []


_VARIANT_FIELDS = ("id", "title", "url", "headers", "logo", "source", "tvg_id", "label")


def build(
    normalized: Path,
    functional: Path,
    at_risk: Path | None,
    profiles_path: Path,
    output: Path,
    run_id: str | None,
) -> dict[str, Any]:
    """Grava o índice e devolve as contagens."""
    started = time.monotonic()
    keyword_profiles = crs._thematic_keyword_profiles(_load_profiles(profiles_path))
    source_path = normalized if normalized.is_file() else functional
    entries = list(parse_playlist_file(source_path))
    urls = [entry.url.strip() for entry in entries]
    functional_urls = _urls(functional)
    at_risk_urls = _urls(at_risk) & functional_urls
    metadata = crs.ChannelStore._catalog_metadata(run_id, urls)
    validation = _validation_rows(run_id, urls)
    reference_index, _ = crs._reference()

    channels: list[dict] = []
    facets: dict[str, dict[str, Any]] = {}
    agreement: collections.defaultdict[str, collections.Counter[str]] = (
        collections.defaultdict(collections.Counter)
    )
    for entry in entries:
        channel = crs._channel_from_entry(entry, metadata)
        if channel is None or channel["id"] in facets:
            continue
        url = channel["url"]
        meta = metadata.get(url, {})
        reference = reference_index.resolve(
            str((entry.attrs or {}).get("tvg-id", "")),
            crs._channel_group_key(channel["title"]),
            (crs._catalog_country(channel["catalog"].get("country")),),
        )
        health, reason = stream_health(
            url, functional_urls, at_risk_urls, validation.get(url)
        )
        pipeline_genre = str(meta.get("genre") or "")
        genre = channel_genre(channel, reference, keyword_profiles, pipeline_genre)
        agreement[_CATEGORY_GENRES.get(pipeline_genre, "outros")][genre] += 1
        facets[channel["id"]] = {
            "genre": genre,
            "quality": stream_quality(
                channel["raw_title"], str(meta.get("quality") or "")
            ),
            "format": stream_format(url),
            "health": health,
            "reason": reason,
            "adult": bool(channel.get("nsfw")),
            "origin": entry_source(entry),
            "referenced": reference.channel is not None,
        }
        channel["quality"] = facets[channel["id"]]["quality"]
        channels.append(channel)

    aliases = crs._first_channel_aliases(channels)
    groups = crs._build_channel_groups(channels, aliases, by_country=True)
    cards: list[dict[str, Any]] = []
    totals: collections.Counter[str] = collections.Counter()
    # Marcas com algum canal na base de referência: o filtro "Emissoras" as
    # aceita mesmo sem logo nem segunda edição (CAT-05).
    reference_brands: set[str] = set()
    for group in groups:
        variants = []
        genres: collections.Counter[str] = collections.Counter()
        adult = False
        for variant in group["variants"]:
            extra = facets[variant["id"]]
            if extra["referenced"] and group["brand"]:
                reference_brands.add(group["brand"])
            genres[extra["genre"]] += 1
            adult = adult or extra["adult"]
            row = {name: variant.get(name, "") for name in _VARIANT_FIELDS}
            if extra["origin"] and variant.get("source"):
                # O rótulo do seletor diz a lista de origem, não "streamworks-vault".
                row["label"] = str(row["label"]).replace(
                    str(variant["source"]), extra["origin"]
                )
            row.update(
                {
                    "source": extra["origin"] or variant.get("source", ""),
                    "country": variant.get("country", ""),
                    "quality": extra["quality"],
                    "format": extra["format"],
                    "health": extra["health"],
                    "reason": extra["reason"],
                }
            )
            variants.append(row)
            totals[extra["health"]] += 1
        # Funcionando primeiro, depois a edição (Brasil, sem país, América
        # Latina, o resto) e só então a qualidade: o player abre na primeira e
        # o card entra na seção do país dela. Com a qualidade antes, um ESPN 2
        # 4K sem país empurrava o card inteiro para o fim da lista.
        variants.sort(
            key=lambda v: (
                channel_index.HEALTH_RANK.get(v["health"], 9),
                crs._edition_rank(v["country"]),
                channel_index.QUALITY_ORDER.index(v["quality"])
                if v["quality"] in channel_index.QUALITY_ORDER
                else 9,
            )
        )
        variants = collapse_copies(variants)
        known = [(n, g) for g, n in genres.items() if g != "outros"]
        genre = max(known)[1] if known else "outros"
        cards.append(
            {
                "key": group["key"],
                "name": group["display_name"],
                "brand": group["brand"],
                "genre": genre,
                "sports": group.get("sports", []),
                "adult": adult,
                "logo": group.get("logo", ""),
                "logo_candidates": group.get("logo_candidates", [])[:6],
                "variants": variants,
            }
        )
    meta_rows = {
        "run_id": run_id or "",
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "input": source_path.name,
        "urls": str(sum(totals.values())),
        # AUD-20: saúde por URL, antes de juntar as cópias num card. O funil do
        # run compara os funcionando com o publicado pelo validate.
        "health_urls": json.dumps(dict(totals), sort_keys=True),
        "cards": str(len(cards)),
        "reference_brands": json.dumps(sorted(reference_brands), ensure_ascii=False),
        # Matriz de confusão gênero do pipeline × categoria do índice (CAT-04),
        # lida pela auditoria de classificação de cada run.
        "genre_agreement": json.dumps(
            {pipeline: dict(row) for pipeline, row in agreement.items()},
            sort_keys=True,
        ),
    }
    channel_index.write(output, cards, meta_rows)
    return {
        "output": str(output),
        "run_id": run_id or "",
        "cards": len(cards),
        "urls": sum(totals.values()),
        "health": dict(totals.most_common()),
        "genres": dict(
            collections.Counter(card["genre"] for card in cards).most_common()
        ),
        "reference": reference_index.source,
        "thematic_agreement": genre_agreement(agreement)["thematic_ratio"],
        "seconds": round(time.monotonic() - started, 1),
    }


DEFAULT_OUTPUT_NAME = "channel_index.db"


def verify(output: Path, published_run_id: str | None) -> tuple[bool, str]:
    """O índice gravado responde pelo run publicado?

    O servidor ignora um índice de outro run (``_active_channel_index``) e o
    Hub cai no catálogo funcional; sem esta conferência isso só aparecia na
    tela. O post_publish roda a conferência e avisa no Telegram (OPS-02).
    """
    meta = channel_index.read_meta(output)
    if meta is None:
        return False, f"índice ausente ou ilegível: {output}"
    if meta.get("schema") != str(channel_index.SCHEMA_VERSION):
        return (
            False,
            f"índice com esquema {meta.get('schema') or '?'}; esperado {channel_index.SCHEMA_VERSION}",
        )
    if not published_run_id:
        return False, "nenhum snapshot publicado (current.json sem run_id)"
    run_id = meta.get("run_id", "")
    if run_id != published_run_id:
        return False, (
            f"índice do run {run_id or '?'}, mas o snapshot publicado é "
            f"{published_run_id}"
        )
    return True, f"índice do run publicado {run_id} com {meta.get('cards', '?')} cards"


def default_output() -> Path:
    return crs.DATA_DIR / DEFAULT_OUTPUT_NAME


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="channel_index_build",
        description="monta o índice único de canais do run publicado",
    )
    parser.add_argument("--normalized", type=Path, default=None)
    parser.add_argument("--functional", type=Path, default=None)
    parser.add_argument("--at-risk", type=Path, default=None)
    parser.add_argument("--profiles", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--run-id", default=None)
    parser.add_argument(
        "--refresh-reference",
        action="store_true",
        help="renova antes o cache do catálogo de referência (faz rede)",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="só confere se o índice gravado é do run publicado (exit 2 se não)",
    )
    args = parser.parse_args(argv)
    if args.verify:
        ok, message = verify(
            args.output or default_output(),
            args.run_id or crs.ChannelStore._published_run_id(),
        )
        print(message, file=sys.stdout if ok else sys.stderr)
        return 0 if ok else 2
    if args.refresh_reference:
        channel_reference.refresh_cache(
            crs.DATA_DIR / "cache" / channel_reference.CACHE_NAME
        )
    functional = args.functional or crs._active_playlist_path()
    if not functional.is_file():
        print(f"[erro] playlist não encontrada: {functional}", file=sys.stderr)
        return 1
    stats = build(
        args.normalized or crs.CURRENT_DIR / "normalized.m3u",
        functional,
        args.at_risk or crs.CURRENT_DIR / "at_risk.m3u",
        args.profiles or crs.PROFILES_PATH,
        args.output or default_output(),
        args.run_id or crs.ChannelStore._published_run_id(),
    )
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
