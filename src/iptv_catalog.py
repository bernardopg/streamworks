"""Contratos P0 para identidade, cache e snapshots do StreamWorks.

Este módulo é intencionalmente stdlib-only e não conhece a UI nem o parser M3U.
Ele concentra regras que precisam ser determinísticas e testáveis sem rede:
canonicalização conservadora de URLs, TTL por risco e publicação de snapshots.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import shutil
import tempfile
import uuid
import sqlite3
import unicodedata
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Callable, Iterable, Iterator, Mapping, NamedTuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import channel_families
from iptv_slug import lookup_slugs as channel_lookup_slugs
from public_url import INVALID, MASK, public_text, public_url


_DEFAULT_PORTS = {"http": 80, "https": 443, "rtmp": 1935, "rtmps": 1935}
_SENSITIVE_QUERY_KEY = re.compile(
    r"(?:^|_)(?:access_?token|auth|authorization|expires|key|password|session|sig|signature|token)(?:$|_)",
    re.IGNORECASE,
)
_TRANSIENT_FAILURES = ("timeout", "dns", "connect", "rate_limit", "429", "5xx")
CATALOG_SCHEMA_VERSION = 5
# Índices antigos que repetem a chave de um PRIMARY KEY/UNIQUE; ver
# CatalogStore._drop_redundant_indexes.
_REDUNDANT_INDEXES = ("idx_validation_run_variant", "idx_stream_variants_stream")
_QUICK_CHECKED_CATALOGS: set[Path] = set()
_URL_IN_METADATA = re.compile(r"(?:https?|rtmps?)://[^\s\"']+", re.IGNORECASE)


class CatalogCorruptionError(RuntimeError):
    """O catálogo não passou na verificação de integridade e não foi alterado."""


@dataclass(frozen=True)
class ChannelIdentity:
    """Resultado auditável de agrupamento de variantes de um canal."""

    key: str
    strategy: str
    confidence: float
    title_normalized: str
    reason: str


@dataclass(frozen=True)
class Category:
    """Taxonomia fechada; valores ausentes são sempre ``unknown``."""

    country: str
    language: str
    content_kind: str
    genre: str
    quality: str
    provider: str
    confidence: float
    reason: str
    title_corrected: str | None = None


@dataclass(frozen=True)
class UrlIdentity:
    """Identidade segura de uma URL de stream.

    ``raw_url`` só é usado para exportação local. Logs e relatórios devem usar
    ``sanitized_url``. ``canonical_url`` preserva query por padrão; portanto
    nunca une tokens temporários por acidente.
    """

    raw_url: str
    canonical_url: str
    cache_key: str
    sanitized_url: str
    authorization_fingerprint: str | None


def _fingerprint(value: str, secret: str | None = None) -> str:
    key = (
        secret or os.environ.get("IPTV_URL_FINGERPRINT_SALT") or "streamworks-local"
    ).encode("utf-8")
    return hmac.new(key, value.encode("utf-8"), hashlib.sha256).hexdigest()[:24]


def sanitize_url(url: str) -> str:
    """Remove senha e valores sensíveis de uma URL antes de logá-la."""
    try:
        parsed = urlsplit(url.strip())
    except ValueError:
        return "<url-invalida>"
    if not parsed.scheme or not parsed.netloc:
        return "<url-invalida>"
    host = parsed.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    try:
        port = parsed.port
    except ValueError:
        return "<url-invalida>"
    netloc = host
    if port is not None:
        netloc = f"{netloc}:{port}"
    if parsed.username is not None:
        netloc = f"***@{netloc}"
    query = urlencode(
        [
            (key, "***" if _SENSITIVE_QUERY_KEY.search(key) else value)
            for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        ],
        doseq=True,
    )
    # Mantém o marcador de redação legível nos logs, sem alterar valores reais.
    query = query.replace("%2A", "*")
    return urlunsplit((parsed.scheme.lower(), netloc, parsed.path, query, ""))


def canonicalize_stream_url(
    url: str, *, fingerprint_secret: str | None = None
) -> UrlIdentity:
    """Cria chaves canônicas sem alterar a URL que será exportada.

    Normaliza somente esquema/host, porta padrão, fragmento e query vazia. A
    query completa permanece na chave; regras específicas por host pertencem a
    uma fase futura e não a este contrato conservador.
    """
    raw_url = url.strip()
    try:
        parsed = urlsplit(raw_url)
        port = parsed.port
    except ValueError:
        # URL malformada não pode ser unida a outra; ainda fornece chave estável.
        fallback = raw_url.split("#", 1)[0]
        return UrlIdentity(raw_url, fallback, fallback, sanitize_url(raw_url), None)
    if not parsed.scheme or not parsed.netloc:
        return UrlIdentity(raw_url, raw_url, raw_url, sanitize_url(raw_url), None)

    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    display_host = f"[{host}]" if ":" in host and not host.startswith("[") else host
    netloc = display_host
    if port is not None and _DEFAULT_PORTS.get(scheme) != port:
        netloc = f"{netloc}:{port}"
    canonical_url = urlunsplit((scheme, netloc, parsed.path, parsed.query, ""))

    auth_fingerprint = None
    if parsed.username is not None:
        credential = parsed.username
        if parsed.password is not None:
            credential += f":{parsed.password}"
        auth_fingerprint = _fingerprint(credential, fingerprint_secret)
    cache_key = canonical_url
    if auth_fingerprint:
        cache_key = f"{canonical_url}|auth={auth_fingerprint}"
    return UrlIdentity(
        raw_url=raw_url,
        canonical_url=canonical_url,
        cache_key=cache_key,
        sanitized_url=sanitize_url(raw_url),
        authorization_fingerprint=auth_fingerprint,
    )


def catalog_url_key(url: str) -> str:
    """Chave opaca para persistência de uma URL no catálogo.

    A URL canônica é útil somente enquanto o processo está montando a playlist.
    O SQLite não precisa guardar tokens nem valores de query para identificar a
    variante; uma HMAC estável separa essas identidades sem revelar o segredo.
    """
    return "url:" + _fingerprint(canonicalize_stream_url(url).canonical_url)


def logo_url_key(url: str) -> str:
    """Chave HMAC opaca para ativos de logo persistidos no catálogo."""
    return "logo:" + _fingerprint(canonicalize_stream_url(url).canonical_url)


def source_url_ref(url: str) -> str:
    """A fonte no catálogo: forma pública e, se algo foi mascarado, a identidade.

    O sufixo vem da URL original. Sem ele, duas fontes de mesmo nome que só
    diferem na consulta virariam a mesma linha. ``url`` é sempre a original: um
    ``#source-ref=`` que venha nela é só um fragmento, e não uma referência.
    """
    url = url.strip()
    shown = public_url(url)
    if shown == INVALID or shown == url:
        return sanitize_url(url)
    return f"{shown}#source-ref={_fingerprint(url)}"


def sanitize_logo_url(url: str) -> str:
    """Preserva endpoint público da logo, mas nunca valores de query."""
    sanitized = sanitize_url(url)
    try:
        parsed = urlsplit(sanitized)
    except ValueError:
        return "<url-invalida>"
    query = urlencode(
        [
            (key, "***")
            for key, _value in parse_qsl(parsed.query, keep_blank_values=True)
        ],
        doseq=True,
    ).replace("%2A", "*")
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, query, ""))


def export_secret_fingerprint(
    url: str, *, authorization_fingerprint: str | None = None
) -> str:
    """Identifica os segredos que um resolvedor local deve reidratar.

    O resultado cobre Basic Auth e valores de query sensíveis, mas não contém
    qualquer um deles. Ele é distinto da identidade do stream: duas URLs podem
    apontar ao mesmo endpoint público e exigir segredos diferentes.
    """
    identity = canonicalize_stream_url(url)
    auth = (
        authorization_fingerprint
        if authorization_fingerprint is not None
        else (identity.authorization_fingerprint or "")
    )
    sensitive = "&".join(
        f"{key.casefold()}={value}"
        for key, value in parse_qsl(
            urlsplit(identity.raw_url).query, keep_blank_values=True
        )
        if _SENSITIVE_QUERY_KEY.search(key)
    )
    return _fingerprint(f"auth={auth}|query={sensitive}") if auth or sensitive else ""


def catalog_variant_fingerprint(
    url: str, *, authorization_fingerprint: str | None = None
) -> str:
    """Chave opaca da variante bruta, inclusive quando não há segredo.

    Variantes legadas podem diferir somente por fragmento ou por uma forma
    estrutural que ``sanitize_url`` remove. Esta HMAC impede que a migração as
    funda e serve de chave exata para o resolvedor efêmero do exportador.
    """
    identity = canonicalize_stream_url(url)
    auth = (
        authorization_fingerprint
        if authorization_fingerprint is not None
        else (identity.authorization_fingerprint or "")
    )
    return _variant_fingerprint(identity, auth)


def _variant_fingerprint(identity: UrlIdentity, auth: str) -> str:
    return _fingerprint(f"variant={identity.raw_url}|auth={auth}")


def catalog_export_url_ref(
    url: str, *, authorization_fingerprint: str | None = None
) -> str:
    """Referência sem segredo e sem colisão para a variante exportável.

    A sanitação pode tornar duas URLs tokenizadas visualmente iguais. O sufixo
    opaco preserva a unicidade da variante no SQLite; ele não é uma URL para
    consumo e será resolvido para uma URL efêmera pelo exportador candidato.
    """
    fingerprint = catalog_variant_fingerprint(
        url, authorization_fingerprint=authorization_fingerprint
    )
    reference = sanitize_url(url)
    return f"{reference}#catalog-ref={fingerprint}"


def _sanitize_catalog_metadata(value: str) -> str:
    """Remove segredos de URLs eventualmente presentes em metadados M3U."""
    return _URL_IN_METADATA.sub(lambda match: sanitize_url(match.group(0)), value)


def _safe_entry_attrs(attrs: Mapping[str, object]) -> dict[str, str]:
    """Conserva atributos M3U, saneando qualquer URL embutida neles."""
    return {
        str(key): _sanitize_catalog_metadata(str(value)) for key, value in attrs.items()
    }


def _safe_entry_extra(extra: Iterable[object]) -> list[str]:
    """Conserva linhas auxiliares de M3U sem gravar URLs secretas em claro."""
    return [_sanitize_catalog_metadata(str(value)) for value in extra]


@dataclass(frozen=True)
class CacheTtlPolicy:
    """TTL por risco, configurável sem depender do pipeline."""

    valid_http: int
    valid_hls: int
    valid_tokenized: int
    invalid_transient: int
    invalid_definitive: int

    @classmethod
    def from_environment(cls) -> "CacheTtlPolicy":
        legacy_valid = int(
            os.environ.get(
                "IPTV_CACHE_TTL_VALID", os.environ.get("IPTV_CACHE_TTL", "604800")
            )
        )
        legacy_invalid = int(
            os.environ.get(
                "IPTV_CACHE_TTL_INVALID",
                str(min(legacy_valid, 86400)),
            )
        )
        # D9: 403 auth e 404 dominam as falhas e eram reexecutados todo dia com
        # TTL de 24 h. Uma falha definitiva não muda de veredito em um dia; três
        # dias tiram esse volume do probe sem esconder uma fonte que voltou.
        # Quem definiu IPTV_CACHE_TTL_INVALID explicitamente continua no comando.
        definitive_default = (
            legacy_invalid
            if "IPTV_CACHE_TTL_INVALID" in os.environ
            else min(legacy_valid, 259200)
        )
        return cls(
            valid_http=int(
                os.environ.get("IPTV_CACHE_TTL_HTTP_VALID", str(legacy_valid))
            ),
            # D8: o TTL precisa cobrir mais que o intervalo entre duas janelas
            # diárias (12 h no droplet), senão todo HLS válido é reprovado duas
            # vezes por dia — e o probe ativo responde por ~87% do custo da
            # validação. 14 h mantém um teste completo por dia sem manter um
            # HLS morto por mais de um ciclo.
            valid_hls=int(
                os.environ.get(
                    "IPTV_CACHE_TTL_HLS_VALID", str(min(legacy_valid, 50400))
                )
            ),
            valid_tokenized=int(
                os.environ.get(
                    "IPTV_CACHE_TTL_TOKENIZED_VALID", str(min(legacy_valid, 3600))
                )
            ),
            invalid_transient=int(
                os.environ.get(
                    "IPTV_CACHE_TTL_TRANSIENT_INVALID", str(min(legacy_invalid, 3600))
                )
            ),
            invalid_definitive=int(
                os.environ.get(
                    "IPTV_CACHE_TTL_DEFINITIVE_INVALID", str(definitive_default)
                )
            ),
        )

    def ttl_for(self, url: str, ok: bool, detail: str = "") -> int:
        lowered = f"{url}\n{detail}".lower()
        if not ok:
            return (
                self.invalid_transient
                if any(token in lowered for token in _TRANSIENT_FAILURES)
                else self.invalid_definitive
            )
        if _SENSITIVE_QUERY_KEY.search(
            "&".join(
                key for key, _ in parse_qsl(urlsplit(url).query, keep_blank_values=True)
            )
        ):
            return self.valid_tokenized
        if ".m3u8" in urlsplit(url).path.lower() or "media=hls" in lowered:
            return self.valid_hls
        return self.valid_http


@dataclass(frozen=True)
class PipelineRun:
    run_id: str
    started_at: str
    config_hash: str

    @classmethod
    def create(cls, config_paths: Iterable[Path] = ()) -> "PipelineRun":
        digest = hashlib.sha256()
        for path in sorted((Path(p) for p in config_paths), key=str):
            digest.update(str(path).encode("utf-8"))
            try:
                digest.update(path.read_bytes())
            except OSError:
                digest.update(b"<missing>")
        return cls(
            run_id=str(uuid.uuid4()),
            started_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            config_hash=digest.hexdigest(),
        )


def file_sha256(path: Path) -> str:
    """SHA-256 em fluxo: o inventário de VOD passa de 600 MB."""
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _fsync_file(path: Path) -> None:
    with path.open("rb") as handle:
        os.fsync(handle.fileno())


def _fsync_directory(path: Path) -> None:
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_write_json(path: Path, payload: Mapping[str, object]) -> None:
    """Escreve JSON e o promove de forma atômica no mesmo filesystem."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        tmp_path.replace(path)
        _fsync_directory(path.parent)
    finally:
        tmp_path.unlink(missing_ok=True)


def publish_snapshot(
    run: PipelineRun,
    *,
    source_dir: Path,
    snapshots_dir: Path,
    pointer_path: Path,
    report_path: Path,
    artifacts: Iterable[str] = (
        "master.m3u",
        "normalized.m3u",
        "vod-normalized.m3u",
        "functional.m3u",
        "qos_best.m3u",
        "at_risk.m3u",
        "live.m3u",
        "profiles",
    ),
    metadata: Mapping[str, object] | None = None,
    swap_pointer: bool = True,
) -> dict[str, object]:
    """Publica uma cópia imutável de artefatos e depois troca um único ponteiro.

    Os consumidores que entendem ``current.json`` nunca observam geração mista.
    Arquivos legados em ``current/`` permanecem fora deste mecanismo durante a
    fase de compatibilidade. Com ``swap_pointer=False`` (publicação segurada
    pela trava de queda, AUD-52) o snapshot fica gravado e verificável, mas o
    ponteiro não muda; ``snapshot-rollback``/``publish-held`` o publicam depois.
    """
    snapshots_dir.mkdir(parents=True, exist_ok=True)
    final_dir = snapshots_dir / run.run_id
    if final_dir.exists():
        raise FileExistsError(f"snapshot ja existe: {final_dir}")
    tmp_dir = Path(tempfile.mkdtemp(prefix=f".{run.run_id}.", dir=snapshots_dir))
    copied: list[str] = []
    try:
        for name in artifacts:
            source = source_dir / name
            target = tmp_dir / name
            if source.is_file():
                shutil.copy2(source, target)
                _fsync_file(target)
                copied.append(name)
            elif source.is_dir():
                shutil.copytree(source, target)
                for child in target.rglob("*"):
                    if child.is_file():
                        _fsync_file(child)
                copied.append(f"{name}/")
        hashes = {
            str(path.relative_to(tmp_dir)): file_sha256(path)
            for path in sorted(tmp_dir.rglob("*"))
            if path.is_file()
        }
        protected = {
            "run_id",
            "started_at",
            "config_hash",
            "artifacts",
            "sha256",
            "snapshot",
        }
        extra = {
            key: value
            for key, value in (metadata or {}).items()
            if key not in protected
        }
        manifest = {
            "run_id": run.run_id,
            "started_at": run.started_at,
            "config_hash": run.config_hash,
            "artifacts": copied,
            "sha256": hashes,
            **extra,
        }
        atomic_write_json(tmp_dir / "manifest.json", manifest)
        _fsync_directory(tmp_dir)
        tmp_dir.replace(final_dir)
        _fsync_directory(snapshots_dir)
        if not swap_pointer:
            atomic_write_json(report_path, {**manifest, "status": "held"})
            return {**manifest, "snapshot": str(final_dir), "pointer": ""}
        atomic_write_json(pointer_path, {**manifest, "snapshot": str(final_dir)})
        atomic_write_json(report_path, {**manifest, "status": "published"})
        return {**manifest, "snapshot": str(final_dir), "pointer": str(pointer_path)}
    except Exception:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise


def run_metadata(
    run: PipelineRun, *, status: str, **extra: object
) -> dict[str, object]:
    """Serializa metadados comuns de execução para relatórios de estágio."""
    return {**asdict(run), "status": status, **extra}


# P1: classificação determinística. Estas regras são deliberadamente pequenas:
# preferimos ``unknown`` a uma inferência opaca que una canais diferentes.
_QUALITY_RE = re.compile(
    r"\b(?:sd|hd|fhd|uhd|4k|8k|h\.?(?:264|265)|hevc|av1|\d{3,4}p|backup)\b", re.I
)
_MOJIBAKE_RE = re.compile(r"(?:Ã.|Â.|â€|ðŸ)")
# Regras por nome, aplicadas só ao título, ao grupo e ao tvg-name. O nome da
# fonte ficou de fora: "br\b" casava com "br-iprtl-pluto" e todo canal russo ou
# indiano de fonte "br-*" aparecia como brasileiro. Marcas internacionais (CNN,
# Fox, ESPN) também saíram: "Fox Sports Argentina" virava Estados Unidos.
_COUNTRY_RULES = (
    ("br", re.compile(r"\b(?:brasil|brazil|globo|sbt|record|band)\b", re.I)),
    ("pt", re.compile(r"\b(?:portugal|portugu[eê]s|rtp\d?|sic|tvi)\b", re.I)),
    ("ar", re.compile(r"\bargentin[ao]?\b", re.I)),
    ("mx", re.compile(r"\bm[eé]xico\b", re.I)),
    ("cl", re.compile(r"\bchile\b", re.I)),
    ("co", re.compile(r"\bcolombia\b", re.I)),
    ("pe", re.compile(r"\bper[uú]\b", re.I)),
    ("uy", re.compile(r"\buruguay\b", re.I)),
    ("ve", re.compile(r"\bvenezuela\b", re.I)),
    ("es", re.compile(r"\b(?:espa[ñn]a|spain)\b", re.I)),
    ("us", re.compile(r"\b(?:usa|eua|united states|estados unidos)\b", re.I)),
    ("gb", re.compile(r"\b(?:united kingdom|reino unido)\b", re.I)),
    ("in", re.compile(r"\b(?:india|hindi|tamil|telugu)\b", re.I)),
    ("ru", re.compile(r"\b(?:russia|rossiya)\b", re.I)),
    ("ua", re.compile(r"\bukrain[ae]\b", re.I)),
    # Marcadores CJK aparecem no grupo das fontes chinesas, que não usam
    # ``tvg-country``. Regiões específicas vêm antes do continente.
    ("tw", re.compile(r"台湾|台灣")),
    ("hk", re.compile(r"香港")),
    ("cn", re.compile(r"中国|中國|大陆|大陸|央视|衛視|卫视")),
)
#: Emissoras brasileiras que o nome do país não denuncia. É o último recurso: só
#: vale quando nenhum outro sinal deu país, porque há homônimas fora do Brasil
#: (a TV do Senado chileno, a TV Cámara paraguaia) e estas chegam com ``tvg-id``,
#: grupo ou fonte do próprio país. Não cabem em ``channel_countries.txt``: ele
#: vence todos os sinais e o slug perde o "TV", o que juntaria "TV Senado" à
#: "Senado TV" argentina (CAT-11).
_BRAZILIAN_BROADCASTER_RE = re.compile(
    r"\b(?:tv (?:senado|c[aâ]mara|justi[cç]a|cultura|aparecida|escola|gazeta)"
    r"|canal gov|rede ?tv|rede ?vida|globonews|band ?news|band ?sports"
    r"|can[cç][aã]o nova|jovem pan)\b",
    re.I,
)
_LANGUAGE_RULES = (
    ("pt", re.compile(r"\b(?:portugu[eê]s|dublado|legendado|brasil)", re.I)),
    ("en", re.compile(r"\b(?:english|eng\b|usa|united states)", re.I)),
    ("es", re.compile(r"\b(?:espa[nñ]ol|latino)", re.I)),
)
# As regras são avaliadas em ordem: a primeira que casar vence. Gêneros
# específicos vêm antes dos genéricos para que "Disney Junior" caia em ``kids``
# e não em ``entertainment``. Tokens CJK/cirílicos/árabes entram sem ``\b``
# porque nesses scripts não existe fronteira de palavra ASCII.
_GENRE_RULES = (
    (
        "sports",
        re.compile(
            r"\b(?:sports?|esporte|deporte|futebol|f[uú]tbol|soccer|nba|nfl|nhl|mlb"
            r"|ufc|tennis|t[eê]nis|f1|formula ?1|premier league|la ?liga|espn"
            r"|sportv|dazn|eurosport|olymp|bandsports|pfc|combate|desimpedidos"
            r"|canal goat|caz[eé] ?tv|(?<!golden )(?<!universal )(?<!viju\+ )"
            r"premiere(?: ?\d{1,2}| clubes| fc)\b"
            r"|mma|boxe|boxing|wrestling|wwe|pfl|nascar|moto ?gp|rugby|cricket"
            r"|golf|basquete|v[oô]lei|brasileir[aã]o|libertadores)"
            r"|体育|竞技|спорт|матч|футбол|رياضة",
            re.I,
        ),
    ),
    (
        "news",
        re.compile(
            r"\b(?:news|not[ií]cia|noticias|jornal|journal|nachrichten|informaci[oó]n"
            r"|cnn|bbc world|euronews|globonews|record news|al ?jazeera|rt news"
            r"|bloomberg|cnbc)|新闻|资讯|новости|أخبار",
            re.I,
        ),
    ),
    (
        "kids",
        re.compile(
            r"\b(?:kids?|infantil|ni[nñ]os|cartoon|desenho|anima[cç][aã]o|anime"
            r"|disney|nickelodeon|nick ?jr|discovery kids|cartoonito|boomerang"
            r"|baby ?tv|gloob|looney)|少儿|动画|卡通|детск",
            re.I,
        ),
    ),
    (
        "movies",
        re.compile(
            r"\b(?:filmes?|movies?|cine(?:ma)?|pel[ií]cula|kino|telecine|hbo"
            r"|megapix|paramount|cinemax|starz)|电影|影院|кино|أفلام",
            re.I,
        ),
    ),
    (
        "series",
        re.compile(
            r"\b(?:s[eé]ries?|epis[oó]dio|novelas?|dorama|sitcom|universal ?tv"
            r"|warner ?channel|sony ?channel|ax[nm])|剧集|连续剧|сериал",
            re.I,
        ),
    ),
    (
        "music",
        re.compile(
            # "MTV Jersey Shore" e "MTV Teen Mom" são canais de um programa só, não
            # de música: ``mtv`` só conta sozinho ou com sufixo de música/edição.
            r"\b(?:music|m[uú]sica|musik|vevo|sertanejo|pagode|rock|jazz"
            r"|mtv(?:[ ._-]*(?:hits|live|music|classic|dance|rocks?|base|brasil|br|uk"
            r"|us|hd|fhd|sd|\d+s?)\b)*(?![\s:-]*[a-z])"
            r"|clip(?:es)?|karaok)|音乐|музык|موسيقى",
            re.I,
        ),
    ),
    (
        "documentary",
        re.compile(
            r"\b(?:document[aá]r|documentar(?:y|ies)|discovery(?! kids| ?turbo)|history"
            r"|hist[oó]ria|nat ?geo|national geographic|animal planet|investiga"
            r"|curiosity)|纪录|документ|وثائقي",
            re.I,
        ),
    ),
    (
        "religious",
        re.compile(
            r"\b(?:religi|igreja|gospel|cristã|crist[aã]o|cat[oó]lic|evang[eé]lic"
            r"|church|islam|quran|cor[aã]o|god ?tv|ewtn|cancao nova|can[cç][aã]o nova"
            r"|rede ?vida|aparecida)|宗教|религиоз|ديني",
            re.I,
        ),
    ),
    (
        "legislative",
        re.compile(
            r"\b(?:legislat|senado|c[aâ]mara|assembleia|parlament|congress|tv ?justi"
            r"|governo|prefeitura|c-span)|议会|парламент",
            re.I,
        ),
    ),
    (
        "education",
        re.compile(
            r"\b(?:educa|ensino|escola|university|universidad|curso|ted ?talk"
            r"|futura|unesp|univesp)|教育|образован|تعليم",
            re.I,
        ),
    ),
    (
        "lifestyle",
        re.compile(
            r"\b(?:lifestyle|estilo de vida|culin[aá]ri|cook|food|gourmet|receita"
            r"|casa|decora|fashion|moda|sa[uú]de|health|fitness|life ?time|hgtv"
            r"|discovery ?home|discovery ?turbo)|生活|美食",
            re.I,
        ),
    ),
    (
        "travel",
        re.compile(
            r"\b(?:travel|viagen?s?|turismo|tourism|voyage|explor)|旅游|путешеств",
            re.I,
        ),
    ),
    (
        "business",
        re.compile(
            r"\b(?:business|neg[oó]cios|economia|econom(?:y|ic)|finance|financ|market"
            r"|bolsa|forex)|财经|бизнес|اقتصاد",
            re.I,
        ),
    ),
    (
        "science",
        re.compile(
            r"\b(?:science|ci[eê]ncia|tech|tecnologia|space|astronom|nasa)|科技|наука",
            re.I,
        ),
    ),
    (
        "comedy",
        re.compile(r"\b(?:comedy|com[eé]dia|humor|stand ?up)|喜剧|юмор", re.I),
    ),
    (
        "shopping",
        re.compile(r"\b(?:shopping|compras|teleshop|home ?shop|polishop)|购物", re.I),
    ),
    (
        "weather",
        re.compile(r"\b(?:weather|clima|meteoro|tempo agora)|天气|погода", re.I),
    ),
    (
        "radio",
        re.compile(r"\b(?:r[aá]dio|radio ?fm|fm \d{2,3}[,.]\d|am \d{3,4})|广播", re.I),
    ),
    (
        "entertainment",
        re.compile(
            r"\b(?:entertainment|entretenimento|variedades|variety|reality|talk ?show"
            r"|geral|general|generalista|abertos?|open ?tv)|综合|娱乐|развлекат",
            re.I,
        ),
    ),
)

#: Grupo da fonte que declara o tipo de conteúdo, testado antes da palavra do
#: título (CAT-04): "Alita Anjo de Combate" no grupo "Filmes - Ação" é filme,
#: não luta. O prefixo "Canais | " das listas brasileiras sai antes do teste.
_GROUP_PREFIX_RE = re.compile(r"^\W*(?:canais|canal|channels?)\s*[^\w\s]+\s*", re.I)
_GROUP_CONTENT_RULES = (
    ("series", re.compile(r"^\W*(?:s[ée]ries?|novelas?|doramas?)\b", re.I)),
    ("movies", re.compile(r"^\W*(?:filmes?|movies?|pel[ií]culas?|vod)\b", re.I)),
)
_MIXED_SERIES_GROUP_RE = re.compile(r"\b(?:s[ée]ries?|novelas?)\b", re.I)
#: Palavra de esporte que também é tema de filme: luta e automobilismo. Em VOD
#: ela sozinha não faz "sports" ("American Thunder: Da NASCAR a Le Mans").
_FILM_PRONE_SPORT_RE = re.compile(
    r"\b(?:combate|mma|boxe|boxing|wrestling|wwe|ufc|pfl|nascar|moto ?gp|f1"
    r"|formula ?1|le mans|rally)\b",
    re.I,
)
#: Arquivo de vídeo inteiro na URL: é VOD mesmo sem grupo nem atributo.
_VOD_EXTENSION_RE = re.compile(
    r"\.(?:mp4|mkv|avi|mov|m4v|wmv|mpe?g|webm)(?:$|[?#])", re.I
)
_SPORTS_RULE = _GENRE_RULES[0][1]


def _rule_genre(text: str, vod: bool) -> str:
    """Primeiro gênero de ``_GENRE_RULES`` que casa ``text`` (já em casefold)."""
    for candidate, pattern in _GENRE_RULES:
        if not pattern.search(text):
            continue
        if (
            candidate == "sports"
            and vod
            and not _SPORTS_RULE.search(_FILM_PRONE_SPORT_RE.sub(" ", text))
        ):
            continue
        return candidate
    return "unknown"


def classify_genre(
    title: str, group: str = "", source: str = "", *, vod: bool = False
) -> str:
    """Gênero do pipeline, da evidência mais forte para a mais fraca (CAT-04).

    1. rádio (mesmo critério do índice: grupo de rádio, AM/FM, "Rádio ...");
    2. grupo da fonte que declara filme ou série;
    3. palavra do título (e do ``tvg-name``);
    4. palavra do grupo da fonte;
    5. nome da fonte.

    Antes, as regras corriam sobre título, grupo e fonte concatenados, e a
    primeira regra da lista vencia em qualquer parte do texto: o grupo
    "BrightWall Technology (FM Radio)" punha 27 mil rádios em "science", e
    "combate" no título de um filme do grupo "Filmes" o punha em "sports".
    """
    if channel_families.is_radio(title, group):
        return "radio"
    group_kind = _GROUP_PREFIX_RE.sub("", group)
    for candidate, pattern in _GROUP_CONTENT_RULES:
        if not pattern.search(group_kind):
            continue
        # "Filmes e Séries" junta os dois: o título decide entre eles.
        if candidate == "movies" and _MIXED_SERIES_GROUP_RE.search(group_kind):
            if _rule_genre(title.casefold(), vod) == "series":
                return "series"
        return candidate
    for text in (title, group, source):
        genre = _rule_genre(text.casefold(), vod)
        if genre != "unknown":
            return genre
    return "unknown"


# Rótulo publicado em ``group-title``. Só existe rótulo para gênero conhecido;
# o resto cai para país ou "Geral" em ``canonical_group_label``.
_GENRE_LABELS = {
    "business": "Negócios",
    "comedy": "Comédia",
    "documentary": "Documentários",
    "education": "Educação",
    "entertainment": "Entretenimento",
    "kids": "Infantil",
    "legislative": "Legislativo",
    "lifestyle": "Estilo de Vida",
    "movies": "Filmes",
    "music": "Música",
    "news": "Notícias",
    "radio": "Rádio",
    "religious": "Religioso",
    "science": "Ciência",
    "series": "Séries",
    "shopping": "Compras",
    "sports": "Esportes",
    "travel": "Viagem",
    "weather": "Clima",
}

_COUNTRY_LABELS = {
    "ar": "Argentina",
    "at": "Áustria",
    "au": "Austrália",
    "be": "Bélgica",
    "bo": "Bolívia",
    "br": "Brasil",
    "ca": "Canadá",
    "ch": "Suíça",
    "cl": "Chile",
    "cn": "China",
    "co": "Colômbia",
    "cz": "Tchéquia",
    "de": "Alemanha",
    "dk": "Dinamarca",
    "ec": "Equador",
    "es": "Espanha",
    "eu": "Europa",
    "fi": "Finlândia",
    "fr": "França",
    "gb": "Reino Unido",
    "gr": "Grécia",
    "ie": "Irlanda",
    "in": "Índia",
    "it": "Itália",
    "jp": "Japão",
    "kr": "Coreia do Sul",
    "mx": "México",
    "nl": "Países Baixos",
    "no": "Noruega",
    "nz": "Nova Zelândia",
    "pe": "Peru",
    "pl": "Polônia",
    "pt": "Portugal",
    "py": "Paraguai",
    "ro": "Romênia",
    "ru": "Rússia",
    "se": "Suécia",
    "tr": "Turquia",
    "us": "Estados Unidos",
    "uy": "Uruguai",
    "ve": "Venezuela",
    "ae": "Emirados Árabes",
    "ao": "Angola",
    "bg": "Bulgária",
    "cr": "Costa Rica",
    "cu": "Cuba",
    "do": "República Dominicana",
    "eg": "Egito",
    "gt": "Guatemala",
    "hr": "Croácia",
    "hu": "Hungria",
    "id": "Indonésia",
    "il": "Israel",
    "is": "Islândia",
    "ma": "Marrocos",
    "mz": "Moçambique",
    "ng": "Nigéria",
    "pa": "Panamá",
    "ph": "Filipinas",
    "pk": "Paquistão",
    "rs": "Sérvia",
    "sa": "Arábia Saudita",
    "sg": "Singapura",
    "sk": "Eslováquia",
    "th": "Tailândia",
    "ua": "Ucrânia",
    "vn": "Vietnã",
    "za": "África do Sul",
    "hk": "Hong Kong",
    "tw": "Taiwan",
    # Sem rótulo o país é descartado: a referência dizia "qa" para a Al Jazeera e
    # o Hub a mostrava sem país ou com o da fonte (CAT-11).
    "qa": "Catar",
}

CANONICAL_GROUP_FALLBACK = "Geral"

#: Rótulos que representam GÊNERO (e não país nem o fallback "Geral"). Quem
#: agrupa variantes usa isto para saber qual rótulo é mais informativo.
CANONICAL_GENRE_LABELS = frozenset(_GENRE_LABELS.values())


# Rótulo pt-BR por ISO-3166 alpha-2; a chave define os países conhecidos.
COUNTRY_LABELS = _COUNTRY_LABELS


def canonical_group_label(genre: str, country: str = "unknown") -> str:
    """Rótulo estável de categoria para publicar em ``group-title``.

    Gênero conhecido vence sempre; sem gênero, o país mantém algum recorte útil
    em vez de jogar tudo em um balde único. Códigos de país fora do mapa viram
    a sigla em maiúsculas — honesto e ainda agrupável.
    """
    label = _GENRE_LABELS.get((genre or "").strip().casefold())
    if label:
        return label
    code = (country or "").strip().casefold()
    if code and code != "unknown":
        if code in _COUNTRY_LABELS:
            return _COUNTRY_LABELS[code]
        if re.fullmatch(r"[a-z]{2}", code):
            return code.upper()
    return CANONICAL_GROUP_FALLBACK


def _readability_score(value: str) -> int:
    """Heurística conservadora usada somente para decidir correção de mojibake."""
    return sum(ch.isalpha() or ch.isdigit() or ch.isspace() for ch in value) - 4 * len(
        _MOJIBAKE_RE.findall(value)
    )


def repair_mojibake(value: str) -> tuple[str, str | None]:
    """Corrige latin-1 interpretado como UTF-8 apenas quando melhora a leitura."""
    value = value.strip()
    if not value or not _MOJIBAKE_RE.search(value):
        return value, None
    try:
        candidate = value.encode("latin1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return value, None
    if _readability_score(candidate) > _readability_score(value):
        return candidate, "latin1_as_utf8_improved_readability"
    return value, None


def normalize_channel_title(title: str) -> str:
    """Remove apenas sufixos técnicos, preservando a identidade editorial."""
    corrected, _reason = repair_mojibake(title)
    value = _QUALITY_RE.sub(" ", corrected.casefold())
    value = unicodedata.normalize("NFKD", value)
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = re.sub(r"[^a-z0-9]+", " ", value).strip()
    return re.sub(r"\s+", " ", value)


def _attr(attrs: Mapping[str, str], *names: str) -> str:
    for name in names:
        value = str(attrs.get(name, "")).strip()
        if value:
            return value
    return ""


# Marcadores estruturais de país usados pelas fontes públicas: grupos no
# formato ``country-br-official``, ``tvg-id`` terminado em ``.br`` e prefixo de
# fonte ``br-...``. São explícitos por construção, ao contrário de adivinhar
# país pelo nome do canal.
_GROUP_COUNTRY_RE = re.compile(r"(?:^|[\s/_·-])country[-_]([a-z]{2})(?:[-_/\s]|$)")
_TVG_ID_COUNTRY_RE = re.compile(r"\.([a-z]{2})$")
_SOURCE_COUNTRY_RE = re.compile(r"^([a-z]{2})[-_]")
#: Último token do ``tvg-id`` como sigla ("br-tenorioabs-fubo-sports-us").
#: Fontes agregadoras montam o id com ``-`` no fim, e não com o ``.xx`` que o
#: iptv-org usa; sem esta forma o país do canal ficava invisível e a
#: classificação caía no prefixo da fonte (``br-``), carimbando Brasil em
#: canal americano.
_TRAILING_COUNTRY_RE = re.compile(r"(?:^|[-_. ])([a-z]{2})$")
#: Siglas aceitas nos sinais FRACOS de país: grupo que é exatamente a sigla
#: ("iptv-group=\"US\"") e último token do ``tvg-id``. É um conjunto curado, e
#: não a tabela ISO inteira: nela "TV" é Tuvalu, "NO" é Noruega, "IN" é Índia e
#: "IS" é Islândia — e "TV" é rótulo de grupo real em fontes LatAm. O resto
#: continua vindo de ``tvg-country``, do título, do ``_COUNTRY_RULES`` no
#: grupo ou, por último, do prefixo da fonte.
_CURATED_COUNTRY_CODES = frozenset(
    {"br", "us", "ar", "cl", "co", "mx", "pt", "es", "gb", "uk"}
)
_COUNTRY_ALIASES = {"uk": "gb"}

#: Curadoria humana de país por canal (``config/channel_countries.txt``).
#: Distinta da curadoria de logo: ela corrige a BANDEIRA do card, não a arte.
COUNTRY_CURATION_PATH = (
    Path(__file__).resolve().parents[1] / "config" / "channel_countries.txt"
)


def load_channel_countries(path: Path) -> dict[str, str]:
    """Carrega ``país|slug`` da curadoria manual de país.

    Mesmo formato do ``config/logo_aliases.txt`` (``país|slug``) e mesma
    filosofia: arquivo ausente ou ilegível devolve mapa vazio (curadoria é
    opcional), linha malformada é ignorada em silêncio e país que não está no
    catálogo de rótulos também — não dá para aceitar "xx", senão uma typo
    viraria um código inventado.

    O valor sai em minúsculas ("uk" vira "gb" pelo alias) para casar com o que
    ``classify_category`` escreve no catálogo.
    """
    return {slug: country for country, slug, _note in _curation_rows(path)}


def _curation_rows(path: Path) -> list[tuple[str, str, str]]:
    """Linhas válidas da curadoria: ``(país, slug, nota)``."""
    rows: list[tuple[str, str, str]] = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return rows
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [part.strip() for part in line.split("|")]
        if len(parts) not in (2, 3):
            continue
        raw_country, slug = parts[0].casefold(), parts[1].casefold()
        if not slug or not raw_country:
            continue
        country = _COUNTRY_ALIASES.get(raw_country, raw_country)
        if country not in _COUNTRY_LABELS:
            continue
        rows.append((country, slug, parts[2].casefold() if len(parts) == 3 else ""))
    return rows


@lru_cache(maxsize=4)
def _channel_countries_cached(path: str, mtime_ns: int, size: int) -> dict[str, str]:
    """Cache por ``(path, mtime, size)``: editar o arquivo basta, sem reiniciar."""
    del mtime_ns, size  # a assinatura só existe para invalidar a entrada
    return load_channel_countries(Path(path))


def channel_countries(path: Path | None = None) -> Mapping[str, str]:
    """Curadoria de país vigente; sem arquivo, mapa vazio."""
    target = path or COUNTRY_CURATION_PATH
    try:
        stat = target.stat()
    except OSError:
        return {}
    return _channel_countries_cached(str(target), stat.st_mtime_ns, stat.st_size)


#: Avisos que as listas do iptv-org penduram no título e não são nome do canal.
_LIST_TAG_RE = re.compile(r"\s*\[(?:not 24/7|geo-blocked)\]", re.I)


def channel_country(
    title: str,
    tvg_id: str = "",
    source: str = "",
    curation: Mapping[str, str] | None = None,
) -> str:
    """País curado à mão para o canal, ou ``""``.

    Usa o MESMO vocabulário de slugs da curadoria de logo
    (``iptv_slug.lookup_slugs``): "Slopes", "Slopes | Galxy TV 3" e
    "Slopes (USA)" caem na mesma linha curada. Nenhum sinal automático aqui —
    este é o veredito do humano que corrigiu o caso por ter olhado o canal.
    """
    curated = channel_countries() if curation is None else curation
    if not curated:
        return ""
    for slug in channel_lookup_slugs(
        _LIST_TAG_RE.sub("", title), tvg_id=tvg_id, country_code="", source=source
    ):
        if code := curated.get(slug):
            return code
    return ""


#: Nota da curadoria que marca a emissora internacional de notícias e valor de
#: ``IPTV_COUNTRY_SCOPE`` que a aceita.
WORLD_NEWS = "world-news"


@lru_cache(maxsize=4)
def _world_news_cached(path: str, mtime_ns: int, size: int) -> dict[str, str]:
    del mtime_ns, size  # a assinatura só existe para invalidar a entrada
    return {
        slug: country
        for country, slug, note in _curation_rows(Path(path))
        if note == WORLD_NEWS
    }


def world_news_country(title: str, source: str = "") -> str:
    """País da emissora internacional de notícias, ou ``""`` se não for uma.

    Só o título decide: listas copiam ``tvg-id`` de outro canal, e aqui ele
    abriria o recorte de país para um canal qualquer.
    """
    try:
        stat = COUNTRY_CURATION_PATH.stat()
    except OSError:
        return ""
    marked = _world_news_cached(
        str(COUNTRY_CURATION_PATH), stat.st_mtime_ns, stat.st_size
    )
    return channel_country(title, "", source, marked)


_FLAG_RE = re.compile("([\U0001f1e6-\U0001f1ff])([\U0001f1e6-\U0001f1ff])")
# Sigla de país escrita no título: "AR: TyC", "AR | TyC", "Desimpedidos (BR)",
# "[PT] Sport TV", "Dazn 01 Br HD". A forma solta só aceita siglas que não são
# palavras comuns em títulos ("de", "it", "in", "es" ficam de fora).
_TITLE_CODE_BOUNDED_RE = re.compile(
    r"(?:^\s*(?P<prefix>[a-z]{2})\s*[:|]|[(\[](?P<wrapped>[a-z]{2})[)\]])", re.I
)
_TITLE_CODE_LOOSE_RE = re.compile(
    r"(?<!\S)(?P<code>br|pt|ar|mx|cl|co|pe|uy|py|ve|ec|bo|us|uk)(?=\s|$)", re.I
)
_UKRAINIAN_RE = re.compile(r"[ієїґІЄЇҐ]")
_SCRIPT_RULES = (
    ("ru", re.compile(r"[\u0400-\u04FF]")),
    ("in", re.compile(r"[\u0900-\u0D7F]")),
    ("gr", re.compile(r"[\u0370-\u03FF]")),
    ("il", re.compile(r"[\u0590-\u05FF]")),
)


def _known_country(code: str) -> str:
    code = _COUNTRY_ALIASES.get(code.casefold(), code.casefold())
    return code if code in _COUNTRY_LABELS else ""


def flag_country(text: str) -> str:
    """País da primeira bandeira emoji (🇷🇺 → ru) com rótulo conhecido."""
    for first, second in _FLAG_RE.findall(text):
        code = _known_country(
            chr(ord(first) - 0x1F1E6 + 97) + chr(ord(second) - 0x1F1E6 + 97)
        )
        if code:
            return code
    return ""


def title_country(title: str) -> str:
    """País declarado no próprio título: bandeira, sigla, escrita do alfabeto.

    São marcas que o autor da lista escreveu no canal, por isso vencem o país
    da fonte: "Матч!Футбол 1 🇷🇺" numa lista brasileira continua russo.
    """
    code = flag_country(title)
    if code:
        return code
    for match in _TITLE_CODE_BOUNDED_RE.finditer(title):
        code = _known_country(match.group("prefix") or match.group("wrapped") or "")
        if code:
            return code
    loose = _TITLE_CODE_LOOSE_RE.search(title)
    if loose:
        return _known_country(loose.group("code"))
    if _UKRAINIAN_RE.search(title):
        return "ua"
    for code, pattern in _SCRIPT_RULES:
        if pattern.search(title):
            return code
    return ""


def _structured_country(group: str, tvg_id: str, source: str) -> str:
    """País declarado por convenção de nome, não inferido do texto do canal."""
    folded_group = group.casefold().strip()
    folded_id = tvg_id.casefold()
    # Grupo que é EXATAMENTE a sigla do país ("iptv-group=\"US\"" nas listas que
    # repassam o mercado do canal) e último token do ``tvg-id`` no mesmo
    # formato. Vêm antes do prefixo da fonte porque descrevem o canal, enquanto
    # o prefixo descreve quem publicou a lista: ``br-tenorioabs`` republica
    # canal americano, e o ``br-`` não é país do canal.
    if folded_group in _CURATED_COUNTRY_CODES:
        return _COUNTRY_ALIASES.get(folded_group, folded_group)
    if match := _TRAILING_COUNTRY_RE.search(folded_id):
        token = match.group(1)
        if token in _CURATED_COUNTRY_CODES:
            return _COUNTRY_ALIASES.get(token, token)
    for pattern, value, curated_only in (
        (_GROUP_COUNTRY_RE, folded_group, False),
        (_TVG_ID_COUNTRY_RE, folded_id, False),
        # O prefixo da fonte é o sinal mais fraco: "uk-samsung" é país, mas
        # "ar-m3u-cl" também casaria. Só aceita código com rótulo conhecido.
        (_SOURCE_COUNTRY_RE, source.casefold(), True),
    ):
        match = pattern.search(value)
        if not match:
            continue
        code = _COUNTRY_ALIASES.get(match.group(1), match.group(1))
        if not curated_only or code in _COUNTRY_LABELS:
            return code
    return ""


def classify_category(
    title: str,
    attrs: Mapping[str, str],
    source_group_raw: str = "",
    source: str = "",
    url: str = "",
) -> Category:
    """Classifica sem apagar metadados crus; toda dimensão recebe um valor."""
    corrected, correction_reason = repair_mojibake(title)
    group, group_reason = repair_mojibake(source_group_raw)
    text = " ".join((corrected, group, source, _attr(attrs, "tvg-name", "tvg-id")))
    lowered = text.casefold()
    country = _attr(attrs, "tvg-country", "country").casefold() or "unknown"
    language = _attr(attrs, "tvg-language", "language").casefold() or "unknown"
    # Ordem de confiança: curadoria humana (config/channel_countries.txt),
    # atributo explícito, marca no título, sufixo do tvg-id, nome do
    # país/emissora no título ou grupo, a convenção de nome do grupo e da fonte
    # e, se nada disso existir, a emissora brasileira conhecida. A curadoria vem primeiro porque existe justamente para
    # os casos em que todos os sinais concordam em ERRAR (lista brasileira
    # republicando canal de fora sob o prefixo ``br-`` da fonte).
    curated = channel_country(corrected, _attr(attrs, "tvg-id"), source)
    if curated:
        country = curated
    elif country == "unknown":
        country = title_country(corrected) or "unknown"
    if country == "unknown":
        country = _structured_country("", _attr(attrs, "tvg-id"), "") or "unknown"
    if country == "unknown":
        named = " ".join((corrected, group, _attr(attrs, "tvg-name")))
        for candidate, pattern in _COUNTRY_RULES:
            if pattern.search(named):
                country = candidate
                break
    if country == "unknown":
        country = _structured_country(group, "", source) or "unknown"
    if country == "unknown" and _BRAZILIAN_BROADCASTER_RE.search(
        " ".join((corrected, _attr(attrs, "tvg-name")))
    ):
        country = "br"
    for candidate, pattern in _LANGUAGE_RULES:
        if language == "unknown" and pattern.search(lowered):
            language = candidate
    declared_kind = _attr(attrs, "iptv-content-kind", "content-kind").casefold()
    if declared_kind in {"linear", "vod"}:
        kind = declared_kind
    elif _attr(attrs, "iptv-vod-kind"):
        kind = "vod"
    else:
        kind = (
            "vod"
            if re.search(r"\b(?:vod|filme|movie|s[eé]rie|epis[oó]dio)\b", lowered)
            else "linear"
        )
    genre = classify_genre(
        " ".join((corrected, _attr(attrs, "tvg-name", "tvg-id"))),
        group,
        source,
        vod=kind == "vod" or bool(_VOD_EXTENSION_RE.search(url)),
    )
    quality_match = _QUALITY_RE.search(text)
    quality = (
        quality_match.group(0).lower().replace(".", "") if quality_match else "unknown"
    )
    provider = _attr(attrs, "iptv-provider", "provider") or (
        source.strip() or "unknown"
    )
    known = sum(
        value != "unknown" for value in (country, language, genre, quality, provider)
    )
    reason_parts = [
        "attrs"
        if _attr(attrs, "tvg-country", "country", "tvg-language", "language")
        else "rules"
    ]
    if correction_reason or group_reason:
        reason_parts.append(correction_reason or group_reason or "")
    return Category(
        country,
        language,
        kind,
        genre,
        quality,
        provider,
        round(min(0.95, 0.25 + known * 0.14), 2),
        "+".join(reason_parts),
        corrected if correction_reason else None,
    )


class OriginFacts(NamedTuple):
    """Resultado puro da leitura de uma entrada: sem ID do banco nem URL.

    Depende só da entrada, do código, da curadoria de país e do sal das URLs;
    por isso pode ser guardado entre runs.
    """

    secret: str
    payload_sha256: str
    #: Colunas de ``channel_resolutions`` a partir de ``channel_key``.
    resolution: tuple[str | float, ...]


def entry_tvg_id(entry: object) -> str:
    """``tvg-id`` como ``record_entry`` o compara com os IDs ambíguos."""
    attrs = getattr(entry, "attrs", {}) or {}
    return _sanitize_catalog_metadata(str(attrs.get("tvg-id", ""))).strip().casefold()


class TvgTitles:
    """Acumula somente títulos compactos até detectar ambiguidade global."""

    def __init__(self) -> None:
        self.titles: dict[str, str | set[str]] = {}
        self.ambiguous: set[str] = set()

    def add(self, entry: object) -> None:
        attrs = getattr(entry, "attrs", {}) or {}
        tvg_id = str(attrs.get("tvg-id", "")).strip().casefold()
        if not tvg_id or tvg_id in self.ambiguous:
            return
        title = normalize_channel_title(str(getattr(entry, "title", ""))).replace(
            " ", ""
        )
        if not title:
            return
        previous = self.titles.get(tvg_id)
        if previous is None:
            self.titles[tvg_id] = title
            return
        if previous == title:
            return
        compact = {previous} if isinstance(previous, str) else previous
        # Títulos que só acrescentam descrição editorial ("Ao vivo Futebol")
        # não são materialmente distintos do nome-base. Regiões/nome próprio
        # diferentes não satisfazem esta relação e permanecem ambíguos.
        if any(title not in other and other not in title for other in compact):
            self.ambiguous.add(tvg_id)
            del self.titles[tvg_id]
        else:
            compact.add(title)
            self.titles[tvg_id] = compact


def ambiguous_tvg_ids(entries: Iterable[object]) -> set[str]:
    """IDs que apontam para títulos distintos; nunca são chave global isolada."""
    titles = TvgTitles()
    for entry in entries:
        titles.add(entry)
    return titles.ambiguous


def resolve_channel_identity(
    title: str,
    attrs: Mapping[str, str],
    *,
    source_group_raw: str = "",
    source: str = "",
    ambiguous_ids: set[str] | None = None,
    category: Category | None = None,
) -> ChannelIdentity:
    """Resolve uma chave de canal com evidências, confiança e motivo explícitos."""
    normalized = normalize_channel_title(title)
    tvg_id = _attr(attrs, "tvg-id").casefold()
    ambiguous_ids = ambiguous_ids or set()
    if tvg_id and tvg_id not in ambiguous_ids and normalized:
        return ChannelIdentity(
            f"id:{tvg_id}",
            "tvg_id_confirmed_by_title",
            0.9,
            normalized,
            "tvg-id unique in batch + normalized title",
        )
    # A URL afeta apenas o gênero, que não participa da chave composta.
    category = category or classify_category(title, attrs, source_group_raw, source)
    evidence = (
        f"{normalized}|{category.country}|{category.language}|{category.content_kind}"
    )
    if normalized:
        reason = (
            "ambiguous tvg-id; composite fallback"
            if tvg_id
            else "normalized title + category evidence"
        )
        return ChannelIdentity(
            f"name:{evidence}", "composite", 0.62 if tvg_id else 0.7, normalized, reason
        )
    return ChannelIdentity(
        "raw:" + (title.strip().casefold() or "unknown"),
        "raw",
        0.2,
        "unknown",
        "missing title",
    )


def _private_directory(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    try:
        path.chmod(0o700)
    except OSError:
        pass


def _origin_payload_hash(
    raw_title: str,
    raw_attrs_json: str,
    raw_extra_json: str,
    raw_source_notes: str,
    source_group_raw: str,
) -> str:
    payload = json.dumps(
        [
            raw_title,
            raw_attrs_json,
            raw_extra_json,
            raw_source_notes,
            source_group_raw,
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


class CatalogStore:
    """Repositório SQLite local do catálogo, seguro para reabrir em cada estágio."""

    def __init__(
        self,
        path: Path,
        *,
        check_integrity: bool = True,
        migrate_schema: bool = True,
    ):
        self.path = Path(path)
        _private_directory(self.path.parent)
        self.connection = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        try:
            self.connection.row_factory = sqlite3.Row
            self.connection.execute("PRAGMA foreign_keys=ON")
            self.connection.execute("PRAGMA busy_timeout=10000")
            self.connection.execute("PRAGMA journal_mode=WAL")
            self.connection.execute("PRAGMA synchronous=NORMAL")
            # Os estágios registram múltiplos fatos da mesma variante/logo. Evitar
            # repetir UPSERT+SELECT dentro da mesma conexão reduz I/O aleatório sem
            # guardar URLs ou credenciais (as chaves são HMACs já usadas no banco).
            self._variant_ids: dict[str, int] = {}
            self._logo_asset_keys: dict[str, int] = {}
            self._source_ids: dict[tuple[str, str], int] = {}
            self._origin_payload_ids: dict[str, int] = {}
            if check_integrity:
                self._check_integrity()
            if migrate_schema:
                self.migrate()
                self._drop_redundant_indexes()
            # O snapshot consulta HMACs em lotes; sem índice cada lote varria
            # todas as variantes e prendia o catálogo por vários minutos.
            if any(
                row[1] == "secret_fingerprint"
                for row in self.connection.execute("PRAGMA table_info(stream_variants)")
            ):
                self.connection.execute(
                    "CREATE INDEX IF NOT EXISTS idx_stream_variants_secret_fingerprint "
                    "ON stream_variants(secret_fingerprint)"
                )
            self._secure_database_files()
        except BaseException:
            self.connection.close()
            raise

    def _drop_redundant_indexes(self) -> None:
        """Remove índices que duplicam a chave de um índice implícito.

        ``idx_validation_run_variant`` repete o PRIMARY KEY(run_id, variant_id)
        de ``validation_results`` e ``idx_stream_variants_stream`` é prefixo do
        UNIQUE(stream_id, ...) de ``stream_variants``: o planner já usa os
        autoindexes. Em 2026-11-15 os dois somavam ~790 MiB do catalog.db e
        cada linha de validação gravada pagava a escrita de um índice a mais.
        A consulta prévia evita pedir lock de escrita quando não há nada a
        remover (o caso de toda abertura depois da primeira).
        """
        placeholders = ",".join("?" for _ in _REDUNDANT_INDEXES)
        present = [
            str(row[0])
            for row in self.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='index' "
                f"AND name IN ({placeholders})",
                _REDUNDANT_INDEXES,
            )
        ]
        for name in present:
            self.connection.execute(f"DROP INDEX IF EXISTS {name}")

    def close(self) -> None:
        self._secure_database_files()
        self.connection.close()

    def _secure_database_files(self) -> None:
        for path in (
            self.path,
            self.path.with_name(self.path.name + "-wal"),
            self.path.with_name(self.path.name + "-shm"),
        ):
            try:
                if path.exists():
                    path.chmod(0o600)
            except OSError:
                pass

    def __enter__(self) -> "CatalogStore":
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def _check_integrity(self) -> None:
        # A verificação completa percorre todos os índices e até quick_check
        # lê o banco inteiro em catálogos grandes. No caminho diário, erros de
        # SQLite já são isolados por ``catalog_shadow``; a auditoria completa é
        # explícita em ``catalog-verify``. Operadores podem solicitar o check
        # de abertura para diagnósticos sem degradar cada estágio do pipeline.
        if os.environ.get("IPTV_CATALOG_STARTUP_CHECK", "").strip().lower() not in {
            "1",
            "true",
            "yes",
        }:
            return
        resolved = self.path.resolve()
        if resolved in _QUICK_CHECKED_CATALOGS:
            return
        result = self.connection.execute("PRAGMA quick_check(1)").fetchone()[0]
        if result != "ok":
            raise CatalogCorruptionError(f"catalog quick_check failed: {result}")
        _QUICK_CHECKED_CATALOGS.add(resolved)

    def verify_quick_integrity(self) -> None:
        """Executa o check rápido usado no cutover e na rotina diária."""
        result = self.connection.execute("PRAGMA quick_check(1)").fetchone()[0]
        if result != "ok":
            raise CatalogCorruptionError(f"catalog quick_check failed: {result}")
        _QUICK_CHECKED_CATALOGS.add(self.path.resolve())

    def verify_integrity(self, *, progress: Callable[[], int] | None = None) -> None:
        """Executa a auditoria SQLite completa sob demanda operacional."""
        if progress is not None:
            self.connection.set_progress_handler(progress, 100_000)
        try:
            result = self.connection.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            if progress is not None:
                self.connection.set_progress_handler(None, 0)
        if result != "ok":
            raise CatalogCorruptionError(f"catalog integrity_check failed: {result}")
        _QUICK_CHECKED_CATALOGS.add(self.path.resolve())

    def migrate(self) -> None:
        version = int(self.connection.execute("PRAGMA user_version").fetchone()[0])
        if version > CATALOG_SCHEMA_VERSION:
            raise RuntimeError(
                f"catalog schema {version} is newer than supported {CATALOG_SCHEMA_VERSION}"
            )
        if version == CATALOG_SCHEMA_VERSION:
            return
        if version and self.path.exists():
            backups = self.path.parent / "backups"
            _private_directory(backups)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            shutil.copy2(self.path, backups / f"catalog-{stamp}.db")
        if version == 1:
            self._migrate_v1_to_v2()
            version = 2
        if version == 2:
            self._migrate_v2_to_v3()
            version = 3
        if version == 3:
            self._migrate_v3_to_v4()
            version = 4
        if version == 4:
            self._migrate_v4_to_v5()
            return
        self.connection.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS pipeline_runs (
                  run_id TEXT PRIMARY KEY, started_at TEXT NOT NULL, finished_at TEXT,
                  config_hash TEXT NOT NULL, input_hash TEXT, status TEXT NOT NULL, schema_version INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sources (
                  source_id INTEGER PRIMARY KEY, name TEXT NOT NULL, url_ref TEXT NOT NULL,
                  source_group TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1, metadata_json TEXT NOT NULL DEFAULT '{}',
                  UNIQUE(name, url_ref)
                );
                CREATE TABLE IF NOT EXISTS source_fetches (
                  run_id TEXT NOT NULL REFERENCES pipeline_runs(run_id), source_id INTEGER NOT NULL REFERENCES sources(source_id),
                  status TEXT NOT NULL, http_status INTEGER, bytes INTEGER, detail_sanitized TEXT, fetched_at TEXT NOT NULL, raw_path TEXT,
                  PRIMARY KEY(run_id, source_id)
                );
                CREATE TABLE IF NOT EXISTS streams (
                  stream_id INTEGER PRIMARY KEY, canonical_url TEXT NOT NULL UNIQUE, cache_key TEXT NOT NULL UNIQUE,
                  host TEXT, scheme TEXT, first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS stream_variants (
                  variant_id INTEGER PRIMARY KEY, stream_id INTEGER NOT NULL REFERENCES streams(stream_id), export_url_ref TEXT NOT NULL,
                  authorization_fingerprint TEXT NOT NULL DEFAULT '', first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL,
                  secret_fingerprint TEXT NOT NULL DEFAULT '',
                  UNIQUE(stream_id, export_url_ref, authorization_fingerprint)
                );
            CREATE TABLE IF NOT EXISTS origin_payloads (
              payload_id INTEGER PRIMARY KEY, payload_sha256 TEXT NOT NULL UNIQUE,
              raw_title TEXT NOT NULL, raw_attrs_json TEXT NOT NULL,
              raw_extra_json TEXT NOT NULL, raw_source_notes TEXT NOT NULL,
              source_group_raw TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS stream_origins (
              origin_id INTEGER PRIMARY KEY, run_id TEXT NOT NULL REFERENCES pipeline_runs(run_id), variant_id INTEGER NOT NULL REFERENCES stream_variants(variant_id),
              source_id INTEGER NOT NULL REFERENCES sources(source_id), payload_id INTEGER NOT NULL REFERENCES origin_payloads(payload_id),
              ordinal INTEGER NOT NULL, UNIQUE(run_id, source_id, ordinal)
            );
            CREATE VIEW IF NOT EXISTS stream_origins_full AS
              SELECT o.origin_id,o.run_id,o.variant_id,o.source_id,o.payload_id,o.ordinal,
                     p.raw_title,p.raw_attrs_json,p.raw_extra_json,p.raw_source_notes,p.source_group_raw
                FROM stream_origins o
                JOIN origin_payloads p ON p.payload_id=o.payload_id;
                CREATE TABLE IF NOT EXISTS channel_resolutions (
                  run_id TEXT NOT NULL REFERENCES pipeline_runs(run_id), variant_id INTEGER NOT NULL REFERENCES stream_variants(variant_id),
                  channel_key TEXT NOT NULL, strategy TEXT NOT NULL, confidence REAL NOT NULL, title_normalized TEXT NOT NULL,
                  country TEXT NOT NULL, language TEXT NOT NULL, kind TEXT NOT NULL, genre TEXT NOT NULL, quality TEXT NOT NULL, reason TEXT NOT NULL,
                  PRIMARY KEY(run_id, variant_id)
                );
                CREATE TABLE IF NOT EXISTS validation_results (
                  run_id TEXT NOT NULL REFERENCES pipeline_runs(run_id), variant_id INTEGER NOT NULL REFERENCES stream_variants(variant_id),
                  status TEXT NOT NULL, stage TEXT NOT NULL, detail_sanitized TEXT NOT NULL, latency_ms REAL, checked_at TEXT NOT NULL, cache_hit INTEGER NOT NULL,
                  PRIMARY KEY(run_id, variant_id)
                );
                CREATE TABLE IF NOT EXISTS logo_assets (
                  logo_key INTEGER PRIMARY KEY, canonical_url TEXT NOT NULL UNIQUE, original_url_ref TEXT NOT NULL,
                  declared_ext TEXT NOT NULL, first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS logo_observations (
                  run_id TEXT NOT NULL REFERENCES pipeline_runs(run_id), variant_id INTEGER NOT NULL REFERENCES stream_variants(variant_id), logo_key INTEGER NOT NULL REFERENCES logo_assets(logo_key),
                  origin TEXT NOT NULL, priority INTEGER NOT NULL, content_type TEXT, bytes INTEGER, sha256 TEXT, status TEXT NOT NULL,
                  http_status INTEGER, checked_at TEXT NOT NULL, expires_at TEXT, error_sanitized TEXT,
                  etag TEXT, last_modified TEXT, final_url_ref TEXT, duration_ms REAL,
                  PRIMARY KEY(run_id, variant_id, logo_key)
                );
            CREATE INDEX IF NOT EXISTS idx_origins_run_variant ON stream_origins(run_id, variant_id);
            CREATE INDEX IF NOT EXISTS idx_origins_payload ON stream_origins(payload_id);
                CREATE INDEX IF NOT EXISTS idx_validation_variant_checked ON validation_results(variant_id, checked_at DESC);
                CREATE INDEX IF NOT EXISTS idx_logo_observations_expires ON logo_observations(expires_at);
            PRAGMA user_version=5;
                COMMIT;
            """)

    def _migrate_v1_to_v2(self) -> None:
        """Remove URLs secretas do esquema v1 sem alterar proveniência.

        A cópia de segurança já é criada pelo chamador. A migração é local e
        transacional: se qualquer atualização falhar, o banco v1 permanece.
        """
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            self.connection.execute(
                "ALTER TABLE stream_variants ADD COLUMN secret_fingerprint TEXT NOT NULL DEFAULT ''"
            )
            streams = self.connection.execute(
                "SELECT stream_id, canonical_url FROM streams"
            ).fetchall()
            for row in streams:
                key = catalog_url_key(str(row["canonical_url"]))
                self.connection.execute(
                    "UPDATE streams SET canonical_url=?, cache_key=? WHERE stream_id=?",
                    (key, key, int(row["stream_id"])),
                )
            variants = self.connection.execute(
                "SELECT variant_id, export_url_ref, authorization_fingerprint FROM stream_variants"
            ).fetchall()
            for row in variants:
                url_ref = str(row["export_url_ref"])
                auth = str(row["authorization_fingerprint"] or "")
                self.connection.execute(
                    "UPDATE stream_variants SET export_url_ref=?, secret_fingerprint=? WHERE variant_id=?",
                    (
                        catalog_export_url_ref(url_ref, authorization_fingerprint=auth),
                        catalog_variant_fingerprint(
                            url_ref, authorization_fingerprint=auth
                        ),
                        int(row["variant_id"]),
                    ),
                )
            self.connection.execute("PRAGMA user_version=2")
        except Exception:
            self.connection.execute("ROLLBACK")
            raise
        else:
            self.connection.execute("COMMIT")
            # UPDATE não garante remover os bytes antigos das páginas livres;
            # reescrever e truncar o WAL evita que um token v1 permaneça no
            # banco operacional após a migração de privacidade.
        self.connection.execute("VACUUM")
        self.connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def _migrate_v4_to_v5(self) -> None:
        """Deduplica o payload textual repetido por origem e por run."""
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            origins_exist = self.connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='stream_origins'"
            ).fetchone()
            if origins_exist is None:
                self.connection.execute("PRAGMA user_version=5")
                self.connection.execute("COMMIT")
                return
            origin_columns = {
                str(row[1])
                for row in self.connection.execute(
                    "PRAGMA table_info(stream_origins)"
                ).fetchall()
            }
            if "payload_id" in origin_columns:
                self.connection.execute("PRAGMA user_version=5")
                self.connection.execute("COMMIT")
                return
            self.connection.execute(
                """CREATE TABLE origin_payloads (
                  payload_id INTEGER PRIMARY KEY,
                  payload_sha256 TEXT NOT NULL UNIQUE,
                  raw_title TEXT NOT NULL,
                  raw_attrs_json TEXT NOT NULL,
                  raw_extra_json TEXT NOT NULL,
                  raw_source_notes TEXT NOT NULL,
                  source_group_raw TEXT NOT NULL
                )"""
            )
            self.connection.execute(
                """CREATE TABLE stream_origins_v5 (
                  origin_id INTEGER PRIMARY KEY,
                  run_id TEXT NOT NULL REFERENCES pipeline_runs(run_id),
                  variant_id INTEGER NOT NULL REFERENCES stream_variants(variant_id),
                  source_id INTEGER NOT NULL REFERENCES sources(source_id),
                  payload_id INTEGER NOT NULL REFERENCES origin_payloads(payload_id),
                  ordinal INTEGER NOT NULL,
                  UNIQUE(run_id, source_id, ordinal)
                )"""
            )
            cursor = self.connection.execute(
                """SELECT origin_id,run_id,variant_id,source_id,ordinal,
                          raw_title,raw_attrs_json,raw_extra_json,
                          raw_source_notes,source_group_raw
                     FROM stream_origins ORDER BY origin_id"""
            )
            payload_ids: dict[str, int] = {}
            copied = 0
            while rows := cursor.fetchmany(5000):
                payloads: dict[str, tuple[str, str, str, str, str]] = {}
                hashed_rows: list[tuple[sqlite3.Row, str]] = []
                for row in rows:
                    values = (
                        str(row["raw_title"]),
                        str(row["raw_attrs_json"]),
                        str(row["raw_extra_json"]),
                        str(row["raw_source_notes"]),
                        str(row["source_group_raw"]),
                    )
                    digest = _origin_payload_hash(*values)
                    payloads.setdefault(digest, values)
                    hashed_rows.append((row, digest))
                missing = {
                    digest: values
                    for digest, values in payloads.items()
                    if digest not in payload_ids
                }
                if missing:
                    self.connection.executemany(
                        """INSERT INTO origin_payloads(
                               payload_sha256,raw_title,raw_attrs_json,
                               raw_extra_json,raw_source_notes,source_group_raw
                           ) VALUES(?,?,?,?,?,?)
                           ON CONFLICT(payload_sha256) DO NOTHING""",
                        ((digest, *values) for digest, values in missing.items()),
                    )
                    digests = list(missing)
                    for offset in range(0, len(digests), 500):
                        chunk = digests[offset : offset + 500]
                        placeholders = ",".join("?" for _digest in chunk)
                        payload_ids.update(
                            (str(row[0]), int(row[1]))
                            for row in self.connection.execute(
                                f"SELECT payload_sha256,payload_id FROM origin_payloads WHERE payload_sha256 IN ({placeholders})",
                                chunk,
                            )
                        )
                self.connection.executemany(
                    """INSERT INTO stream_origins_v5(
                           origin_id,run_id,variant_id,source_id,payload_id,ordinal
                       ) VALUES(?,?,?,?,?,?)""",
                    (
                        (
                            int(row["origin_id"]),
                            str(row["run_id"]),
                            int(row["variant_id"]),
                            int(row["source_id"]),
                            payload_ids[digest],
                            int(row["ordinal"]),
                        )
                        for row, digest in hashed_rows
                    ),
                )
                copied += len(rows)
            original = int(
                self.connection.execute(
                    "SELECT COUNT(*) FROM stream_origins"
                ).fetchone()[0]
            )
            if copied != original:
                raise RuntimeError(
                    f"catalog origin migration copied {copied}/{original} rows"
                )
            self.connection.execute("DROP INDEX IF EXISTS idx_origins_run_variant")
            self.connection.execute("DROP TABLE stream_origins")
            self.connection.execute(
                "ALTER TABLE stream_origins_v5 RENAME TO stream_origins"
            )
            self.connection.execute(
                "CREATE INDEX idx_origins_run_variant ON stream_origins(run_id,variant_id)"
            )
            self.connection.execute(
                "CREATE INDEX idx_origins_payload ON stream_origins(payload_id)"
            )
            self.connection.execute(
                """CREATE VIEW stream_origins_full AS
                   SELECT o.origin_id,o.run_id,o.variant_id,o.source_id,
                          o.payload_id,o.ordinal,p.raw_title,p.raw_attrs_json,
                          p.raw_extra_json,p.raw_source_notes,p.source_group_raw
                     FROM stream_origins o
                     JOIN origin_payloads p ON p.payload_id=o.payload_id"""
            )
            self.connection.execute("PRAGMA user_version=5")
        except Exception:
            self.connection.execute("ROLLBACK")
            raise
        else:
            self.connection.execute("COMMIT")
        self.connection.execute("VACUUM")
        self.connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def _migrate_v2_to_v3(self) -> None:
        """Acrescenta detalhes estruturais M3U sem introduzir dados sensíveis.

        Bancos v2 não tinham como distinguir extras de uma entrada nem as
        notas da origem. Entradas históricas começam com valores vazios: tentar
        inferi-los a partir do SQLite poderia reintroduzir URLs secretas.
        """
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            exists = self.connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='stream_origins'"
            ).fetchone()
            if exists is not None:
                self.connection.execute(
                    "ALTER TABLE stream_origins ADD COLUMN raw_extra_json TEXT NOT NULL DEFAULT '[]'"
                )
                self.connection.execute(
                    "ALTER TABLE stream_origins ADD COLUMN raw_source_notes TEXT NOT NULL DEFAULT 'raw download'"
                )
            self.connection.execute("PRAGMA user_version=3")
        except Exception:
            self.connection.execute("ROLLBACK")
            raise
        else:
            self.connection.execute("COMMIT")
            # ALTER TABLE deixa páginas antigas no arquivo/WAL. Reescrevê-las
            # mantém o mesmo contrato de higiene aplicado na migração v1→v2.
            self.connection.execute("VACUUM")
            self.connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def _migrate_v3_to_v4(self) -> None:
        """Opacifica URLs de logos e acrescenta metadados de revalidação.

        O schema v3 podia persistir tokens de query em ``canonical_url``.
        Reescrever o banco e o WAL elimina esses valores históricos e passa a
        guardar somente uma HMAC, além de ETag/Last-Modified e duração.
        """
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            exists = self.connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='logo_assets'"
            ).fetchone()
            if exists is not None:
                observations = self.connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='logo_observations'"
                ).fetchone()
                if observations is not None:
                    columns = {
                        str(row[1])
                        for row in self.connection.execute(
                            "PRAGMA table_info(logo_observations)"
                        ).fetchall()
                    }
                    for name, declaration in (
                        ("etag", "TEXT"),
                        ("last_modified", "TEXT"),
                        ("final_url_ref", "TEXT"),
                        ("duration_ms", "REAL"),
                    ):
                        if name not in columns:
                            self.connection.execute(
                                f"ALTER TABLE logo_observations ADD COLUMN {name} {declaration}"
                            )
                assets = self.connection.execute(
                    "SELECT logo_key,canonical_url FROM logo_assets"
                ).fetchall()
                for row in assets:
                    raw_url = str(row["canonical_url"])
                    self.connection.execute(
                        "UPDATE logo_assets SET canonical_url=?,original_url_ref=? WHERE logo_key=?",
                        (
                            logo_url_key(raw_url),
                            sanitize_logo_url(raw_url),
                            int(row["logo_key"]),
                        ),
                    )
            self.connection.execute("PRAGMA user_version=4")
        except Exception:
            self.connection.execute("ROLLBACK")
            raise
        else:
            self.connection.execute("COMMIT")
            self.connection.execute("VACUUM")
            self.connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    @contextmanager
    def transaction(self) -> Iterator[None]:
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            yield
        except Exception:
            self.connection.execute("ROLLBACK")
            # IDs criados dentro da transação deixam de existir no rollback.
            # Não permitir que um retry reutilize referências órfãs em memória.
            self._variant_ids.clear()
            self._logo_asset_keys.clear()
            self._source_ids.clear()
            self._origin_payload_ids.clear()
            raise
        else:
            self.connection.execute("COMMIT")

    def upsert_run(
        self, run: PipelineRun, status: str = "running", finished_at: str | None = None
    ) -> None:
        self.connection.execute(
            """INSERT INTO pipeline_runs(run_id, started_at, finished_at, config_hash, status, schema_version)
            VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(run_id) DO UPDATE SET status=excluded.status, finished_at=COALESCE(excluded.finished_at, pipeline_runs.finished_at)""",
            (
                run.run_id,
                run.started_at,
                finished_at,
                run.config_hash,
                status,
                CATALOG_SCHEMA_VERSION,
            ),
        )

    def preload_identity_caches(
        self,
        *,
        variants: bool = False,
        logo_assets: bool = False,
        sources: bool = False,
    ) -> dict[str, int]:
        """Carrega índices pequenos uma vez para evitar I/O aleatório por item.

        ``stream_origins`` domina o tamanho do banco; os mapas abaixo são bem
        menores e guardam apenas IDs, referências saneadas e HMACs. Um scan
        sequencial deles é muito mais barato que centenas de milhares de
        UPSERT+SELECT espalhados pelo arquivo de vários GB.
        """
        if variants:
            self._variant_ids.update(
                (str(row[0]), int(row[1]))
                for row in self.connection.execute(
                    "SELECT secret_fingerprint,variant_id FROM stream_variants "
                    "WHERE secret_fingerprint<>''"
                )
            )
        if logo_assets:
            self._logo_asset_keys.update(
                (str(row[0]), int(row[1]))
                for row in self.connection.execute(
                    "SELECT canonical_url,logo_key FROM logo_assets"
                )
            )
        if sources:
            self._source_ids.update(
                ((str(row[0]), str(row[1])), int(row[2]))
                for row in self.connection.execute(
                    "SELECT name,url_ref,source_id FROM sources"
                )
            )
        return {
            "variants": len(self._variant_ids),
            "logo_assets": len(self._logo_asset_keys),
            "sources": len(self._source_ids),
        }

    def _source_id(
        self,
        name: str,
        url_ref: str,
        group: str,
        metadata: Mapping[str, object] | None = None,
    ) -> int:
        sanitized_ref = source_url_ref(url_ref)
        cache_key = (name, sanitized_ref)
        cached = self._source_ids.get(cache_key)
        if cached is not None:
            return cached
        payload = json.dumps(metadata or {}, ensure_ascii=False, sort_keys=True)
        if "#source-ref=" in sanitized_ref:
            # A linha da forma antiga vira esta: mantém o histórico da fonte e
            # tira do banco o valor que ela ainda mostrava.
            self.connection.execute(
                "UPDATE OR IGNORE sources SET url_ref=? WHERE name=? AND url_ref=?",
                (sanitized_ref, name, sanitize_url(url_ref)),
            )
        self.connection.execute(
            """INSERT INTO sources(name,url_ref,source_group,metadata_json) VALUES(?,?,?,?)
            ON CONFLICT(name,url_ref) DO UPDATE SET source_group=excluded.source_group, metadata_json=excluded.metadata_json""",
            (name, sanitized_ref, group, payload),
        )
        source_id = int(
            self.connection.execute(
                "SELECT source_id FROM sources WHERE name=? AND url_ref=?",
                cache_key,
            ).fetchone()[0]
        )
        self._source_ids[cache_key] = source_id
        return source_id

    def hide_retired_sources(self) -> None:
        """Mascara a URL das fontes que já saíram da configuração.

        A forma antiga reescrevia a consulta: ``?segredo`` virou ``segredo=``.
        Não dá mais para separar nome de valor, então a consulta inteira some.
        Ela também tirava o fragmento, e só a forma nova tem ``#``.
        """
        rows = self.connection.execute(
            "SELECT source_id,url_ref FROM sources "
            "WHERE url_ref LIKE '%?%' AND url_ref NOT LIKE '%#%'"
        ).fetchall()
        for source_id, url_ref in rows:
            self.connection.execute(
                "UPDATE OR IGNORE sources SET url_ref=? WHERE source_id=?",
                (
                    f"{public_url(url_ref.partition('?')[0])}?{MASK}"
                    f"#source-ref={_fingerprint(url_ref)}",
                    source_id,
                ),
            )

    def _variant_id(self, url: str) -> int:
        return self._variant(url)[0]

    def _variant(self, url: str) -> tuple[int, str]:
        """ID da variante e o HMAC que a identifica entre runs."""
        identity = canonicalize_stream_url(url)
        # A referência exportável é sempre saneada. O segredo necessário para
        # reidratá-la é apenas uma HMAC local, nunca a URL ou a credencial.
        auth = identity.authorization_fingerprint or ""
        secret = _variant_fingerprint(identity, auth)
        cached = self._variant_ids.get(secret)
        if cached is not None:
            return cached, secret
        export_url_ref = f"{identity.sanitized_url}#catalog-ref={secret}"
        parsed = urlsplit(identity.canonical_url)
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        stream_key = catalog_url_key(identity.canonical_url)
        self.connection.execute(
            """INSERT INTO streams(canonical_url,cache_key,host,scheme,first_seen_at,last_seen_at) VALUES(?,?,?,?,?,?)
            ON CONFLICT(canonical_url) DO UPDATE SET last_seen_at=excluded.last_seen_at""",
            (stream_key, stream_key, parsed.hostname or "", parsed.scheme, now, now),
        )
        stream_id = int(
            self.connection.execute(
                "SELECT stream_id FROM streams WHERE canonical_url=?", (stream_key,)
            ).fetchone()[0]
        )
        self.connection.execute(
            """INSERT INTO stream_variants(stream_id,export_url_ref,authorization_fingerprint,first_seen_at,last_seen_at,secret_fingerprint) VALUES(?,?,?,?,?,?)
            ON CONFLICT(stream_id,export_url_ref,authorization_fingerprint) DO UPDATE SET last_seen_at=excluded.last_seen_at, secret_fingerprint=excluded.secret_fingerprint""",
            (stream_id, export_url_ref, auth, now, now, secret),
        )
        variant_id = int(
            self.connection.execute(
                "SELECT variant_id FROM stream_variants WHERE stream_id=? AND export_url_ref=? AND authorization_fingerprint=?",
                (stream_id, export_url_ref, auth),
            ).fetchone()[0]
        )
        self._variant_ids[secret] = variant_id
        return variant_id, secret

    def _origin_payload_id(self, *values: str) -> int:
        return self._origin_payload(*values)[0]

    def _origin_payload(
        self,
        raw_title: str,
        raw_attrs_json: str,
        raw_extra_json: str,
        raw_source_notes: str,
        source_group_raw: str,
    ) -> tuple[int, str]:
        """ID do payload e o hash que o identifica entre runs."""
        values = (
            raw_title,
            raw_attrs_json,
            raw_extra_json,
            raw_source_notes,
            source_group_raw,
        )
        digest = _origin_payload_hash(*values)
        if cached := self._origin_payload_ids.get(digest):
            return cached, digest
        self.connection.execute(
            """INSERT INTO origin_payloads(
                   payload_sha256,raw_title,raw_attrs_json,raw_extra_json,
                   raw_source_notes,source_group_raw
               ) VALUES(?,?,?,?,?,?)
               ON CONFLICT(payload_sha256) DO NOTHING""",
            (digest, *values),
        )
        row = self.connection.execute(
            """SELECT payload_id,raw_title,raw_attrs_json,raw_extra_json,
                      raw_source_notes,source_group_raw
                 FROM origin_payloads WHERE payload_sha256=?""",
            (digest,),
        ).fetchone()
        if row is None or tuple(str(value) for value in row[1:]) != values:
            raise RuntimeError("catalog origin payload hash collision")
        payload_id = int(row[0])
        self._origin_payload_ids[digest] = payload_id
        return payload_id, digest

    def record_entry(
        self,
        run: PipelineRun,
        entry: object,
        ordinal: int,
        *,
        ambiguous_ids: set[str] | None = None,
    ) -> int:
        variant_id, _ = self.record_entry_facts(
            run, entry, ordinal, ambiguous_ids=ambiguous_ids
        )
        return variant_id

    def record_entry_facts(
        self,
        run: PipelineRun,
        entry: object,
        ordinal: int,
        *,
        ambiguous_ids: set[str] | None = None,
    ) -> tuple[int, OriginFacts]:
        """Grava a entrada e devolve o que ``replay_entry`` precisa para repeti-la."""
        attrs = _safe_entry_attrs(dict(getattr(entry, "attrs", {}) or {}))
        source = str(getattr(entry, "source", "unknown"))
        source_url = str(getattr(entry, "source_url", ""))
        # A origem materializada após ``write_playlist`` é a única que já
        # representa exatamente o contrato público M3U. Preserve sua linha
        # EXTINF (ainda saneada) para que o exportador direto não tente
        # reinterpretar atributos malformados ou escapes históricos. URLs
        # continuam sendo reidratadas apenas do snapshot efêmero pelo
        # exportador; esta referência nunca persiste segredo literal.
        if source_url.startswith("catalog-normalized-rendered://"):
            attrs["_catalog_title_rendered"] = "1"
            raw_extinf = _sanitize_catalog_metadata(
                str(getattr(entry, "raw_extinf", ""))
            )
            if raw_extinf.startswith("#EXTINF:"):
                attrs["_catalog_extinf"] = raw_extinf
        group = str(getattr(entry, "source_group", ""))
        notes = _sanitize_catalog_metadata(str(getattr(entry, "source_notes", "")))
        extra = _safe_entry_extra(getattr(entry, "extra", []) or [])
        variant_id, secret = self._variant(str(getattr(entry, "url", "")))
        source_id = self._source_id(source, source_url, group)
        payload_id, payload_sha256 = self._origin_payload(
            str(getattr(entry, "title", "")),
            json.dumps(attrs, ensure_ascii=False, sort_keys=True),
            json.dumps(extra, ensure_ascii=False),
            notes,
            group,
        )
        category = classify_category(
            str(getattr(entry, "title", "")),
            attrs,
            group,
            source,
            url=str(getattr(entry, "url", "")),
        )
        channel = resolve_channel_identity(
            str(getattr(entry, "title", "")),
            attrs,
            source_group_raw=group,
            source=source,
            ambiguous_ids=ambiguous_ids,
            category=category,
        )
        resolution: tuple[str | float, ...] = (
            channel.key,
            channel.strategy,
            channel.confidence,
            channel.title_normalized,
            category.country,
            category.language,
            category.content_kind,
            category.genre,
            category.quality,
            f"{channel.reason}; category={category.reason}",
        )
        self._write_origin(run, variant_id, source_id, payload_id, ordinal, resolution)
        return variant_id, OriginFacts(secret, payload_sha256, resolution)

    def replay_entry(
        self,
        run: PipelineRun,
        entry: object,
        ordinal: int,
        facts: OriginFacts,
    ) -> bool:
        """Repete uma gravação já calculada; ``False`` se o banco não a conhece.

        Os IDs saem sempre do banco atual: a poda pode ter apagado a variante ou
        o payload, e o SQLite reaproveita IDs livres.
        """
        variant_id = self._variant_ids.get(facts.secret)
        if variant_id is None:
            return False
        payload_id = self._origin_payload_ids.get(facts.payload_sha256)
        if payload_id is None:
            row = self.connection.execute(
                "SELECT payload_id FROM origin_payloads WHERE payload_sha256=?",
                (facts.payload_sha256,),
            ).fetchone()
            if row is None:
                return False
            payload_id = int(row[0])
            self._origin_payload_ids[facts.payload_sha256] = payload_id
        source_id = self._source_id(
            str(getattr(entry, "source", "unknown")),
            str(getattr(entry, "source_url", "")),
            str(getattr(entry, "source_group", "")),
        )
        self._write_origin(
            run, variant_id, source_id, payload_id, ordinal, facts.resolution
        )
        return True

    def _write_origin(
        self,
        run: PipelineRun,
        variant_id: int,
        source_id: int,
        payload_id: int,
        ordinal: int,
        resolution: tuple[str | float, ...],
    ) -> None:
        self.connection.execute(
            """INSERT INTO stream_origins(
                   run_id,variant_id,source_id,payload_id,ordinal
               ) VALUES(?,?,?,?,?)
               ON CONFLICT(run_id,source_id,ordinal) DO UPDATE SET
                 variant_id=excluded.variant_id,payload_id=excluded.payload_id""",
            (
                run.run_id,
                variant_id,
                source_id,
                payload_id,
                ordinal,
            ),
        )
        self.connection.execute(
            """INSERT INTO channel_resolutions(run_id,variant_id,channel_key,strategy,confidence,title_normalized,country,language,kind,genre,quality,reason)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(run_id,variant_id) DO UPDATE SET channel_key=excluded.channel_key,strategy=excluded.strategy,confidence=excluded.confidence,title_normalized=excluded.title_normalized,country=excluded.country,language=excluded.language,kind=excluded.kind,genre=excluded.genre,quality=excluded.quality,reason=excluded.reason""",
            (
                run.run_id,
                variant_id,
                *resolution,
            ),
        )

    def copy_entry_origins(
        self,
        run: PipelineRun,
        previous_run_id: str,
        previous_ref: str,
        target_ref: str,
        *,
        expected_count: int,
        source_names: Iterable[str] | None = None,
    ) -> bool:
        """Reutiliza ingestão equivalente; nenhum resultado de playback é copiado.

        ``previous_ref`` e ``target_ref`` já são referências (``source_url_ref``).

        O chamador verifica conteúdo/semântica e mantém a transação. A origem
        precisa estar completa em um run terminal da mesma configuração.
        """
        previous = self.connection.execute(
            "SELECT status,config_hash FROM pipeline_runs WHERE run_id=?",
            (previous_run_id,),
        ).fetchone()
        if (
            previous_run_id == run.run_id
            or expected_count <= 0
            or previous is None
            or tuple(previous) != ("completed", run.config_hash)
        ):
            return False
        names = tuple(source_names or ())
        scope = "o.run_id=? AND s.url_ref=?"
        args: tuple[object, ...] = (previous_run_id, previous_ref)
        if names:
            scope += f" AND s.name IN ({','.join('?' for _ in names)})"
            args += names
        count, resolved = self.connection.execute(
            "SELECT COUNT(*),COUNT(c.variant_id) FROM stream_origins o "
            "JOIN sources s USING(source_id) LEFT JOIN channel_resolutions c "
            "ON c.run_id=o.run_id AND c.variant_id=o.variant_id WHERE " + scope,
            args,
        ).fetchone()
        if count != expected_count or resolved != expected_count:
            return False
        self.connection.execute(
            "INSERT INTO sources(name,url_ref,source_group,metadata_json) "
            "SELECT DISTINCT s.name,?,s.source_group,s.metadata_json "
            "FROM stream_origins o JOIN sources s USING(source_id) WHERE "
            + scope
            + " ON CONFLICT(name,url_ref) DO UPDATE SET "
            "source_group=excluded.source_group,metadata_json=excluded.metadata_json",
            (target_ref, *args),
        )
        self.connection.execute(
            "INSERT INTO stream_origins(run_id,variant_id,source_id,payload_id,ordinal) "
            "SELECT ?,o.variant_id,t.source_id,o.payload_id,o.ordinal "
            "FROM stream_origins o JOIN sources s USING(source_id) "
            "JOIN sources t ON t.name=s.name AND t.url_ref=? WHERE "
            + scope
            + " ON CONFLICT(run_id,source_id,ordinal) DO UPDATE SET "
            "variant_id=excluded.variant_id,payload_id=excluded.payload_id",
            (run.run_id, target_ref, *args),
        )
        columns = (
            "variant_id,channel_key,strategy,confidence,title_normalized,country,"
            "language,kind,genre,quality,reason"
        )
        self.connection.execute(
            f"INSERT INTO channel_resolutions(run_id,{columns}) SELECT ?,"
            + ",".join(f"c.{column}" for column in columns.split(","))
            + " FROM channel_resolutions c WHERE c.run_id=? AND c.variant_id IN "
            "(SELECT o.variant_id FROM stream_origins o JOIN sources s USING(source_id) WHERE "
            + scope
            + ") ON CONFLICT(run_id,variant_id) DO UPDATE SET "
            + ",".join(
                f"{column}=excluded.{column}" for column in columns.split(",")[1:]
            ),
            (run.run_id, previous_run_id, *args),
        )
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.connection.execute(
            "UPDATE stream_variants SET last_seen_at=? WHERE variant_id IN "
            "(SELECT o.variant_id FROM stream_origins o JOIN sources s USING(source_id) WHERE "
            + scope
            + ")",
            (now, *args),
        )
        self.connection.execute(
            "UPDATE streams SET last_seen_at=? WHERE stream_id IN "
            "(SELECT v.stream_id FROM stream_origins o JOIN sources s USING(source_id) "
            "JOIN stream_variants v USING(variant_id) WHERE " + scope + ")",
            (now, *args),
        )
        self._source_ids.clear()
        return True

    def backfill_origin_structure(
        self, run: PipelineRun, entry: object, ordinal: int
    ) -> bool:
        """Completa campos v3 a partir do arquivo raw local da mesma execução.

        Esta operação não cria proveniência nova e não lê snapshots. Ela só
        atualiza uma origem existente quando fonte, ordinal e fingerprint da
        variante ainda coincidem, preservando a fronteira de segredos de
        ``record_entry``.
        """
        attrs = _safe_entry_attrs(dict(getattr(entry, "attrs", {}) or {}))
        source = str(getattr(entry, "source", "unknown"))
        source_url = str(getattr(entry, "source_url", ""))
        group = str(getattr(entry, "source_group", ""))
        notes = _sanitize_catalog_metadata(str(getattr(entry, "source_notes", "")))
        extra = _safe_entry_extra(getattr(entry, "extra", []) or [])
        source_id = self._source_id(source, source_url, group)
        variant_id = self._variant_id(str(getattr(entry, "url", "")))
        payload_id = self._origin_payload_id(
            str(getattr(entry, "title", "")),
            json.dumps(attrs, ensure_ascii=False, sort_keys=True),
            json.dumps(extra, ensure_ascii=False),
            notes,
            group,
        )
        result = self.connection.execute(
            """UPDATE stream_origins
               SET payload_id=?
               WHERE run_id=? AND source_id=? AND ordinal=? AND variant_id=?""",
            (
                payload_id,
                run.run_id,
                source_id,
                ordinal,
                variant_id,
            ),
        )
        return result.rowcount == 1

    def backfill_variant_structure(self, run: PipelineRun, entry: object) -> int:
        """Recupera estrutura v3 de um snapshot legado, sem persistir a URL.

        A URL é usada só para localizar a variante por HMAC durante a chamada.
        Todas as origens da variante recebem a mesma estrutura normalizada;
        assim, a seleção determinística do exportador não volta a depender do
        snapshot depois desta recuperação única.
        """
        attrs = _safe_entry_attrs(dict(getattr(entry, "attrs", {}) or {}))
        attrs["_catalog_title_rendered"] = "1"
        raw_extinf = _sanitize_catalog_metadata(str(getattr(entry, "raw_extinf", "")))
        if raw_extinf.startswith("#EXTINF:"):
            attrs["_catalog_extinf"] = raw_extinf
        extra = [
            value
            for value in _safe_entry_extra(getattr(entry, "extra", []) or [])
            if value.startswith(("#EXTVLCOPT", "#KODIPROP", "#EXTGRP"))
        ]
        variant_id = self._variant_id(str(getattr(entry, "url", "")))
        payload_id = self._origin_payload_id(
            str(getattr(entry, "title", "")),
            json.dumps(attrs, ensure_ascii=False, sort_keys=True),
            json.dumps(extra, ensure_ascii=False),
            _sanitize_catalog_metadata(str(getattr(entry, "source_notes", ""))),
            str(getattr(entry, "source_group", "")),
        )
        result = self.connection.execute(
            """UPDATE stream_origins
               SET payload_id=?
               WHERE run_id=? AND variant_id=?""",
            (
                payload_id,
                run.run_id,
                variant_id,
            ),
        )
        return result.rowcount

    def record_validation(
        self,
        run: PipelineRun,
        entry: object,
        ok: bool,
        detail: str,
        latency_ms: float | None,
        cache_hit: bool,
        *,
        tested: bool = True,
    ) -> None:
        variant_id = self._variant_id(str(getattr(entry, "url", "")))
        validation_status = "ok" if ok else "failed"
        validation_stage = "cache" if cache_hit else "active"
        if not tested:
            validation_status = "skipped"
            validation_stage = "skipped"
        self.connection.execute(
            """INSERT INTO validation_results(run_id,variant_id,status,stage,detail_sanitized,latency_ms,checked_at,cache_hit)
            VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(run_id,variant_id) DO UPDATE SET status=excluded.status,stage=excluded.stage,detail_sanitized=excluded.detail_sanitized,latency_ms=excluded.latency_ms,checked_at=excluded.checked_at,cache_hit=excluded.cache_hit""",
            (
                run.run_id,
                variant_id,
                validation_status,
                validation_stage,
                public_text(detail)[:500],
                latency_ms,
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
                int(cache_hit),
            ),
        )

    def record_fetch(
        self,
        run: PipelineRun,
        *,
        name: str,
        url_ref: str,
        group: str,
        status: str,
        http_status: int | None = None,
        bytes_count: int | None = None,
        detail: str = "",
        raw_path: str = "",
    ) -> None:
        source_id = self._source_id(name, url_ref, group)
        self.connection.execute(
            """INSERT INTO source_fetches(run_id,source_id,status,http_status,bytes,detail_sanitized,fetched_at,raw_path) VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(run_id,source_id) DO UPDATE SET status=excluded.status,http_status=excluded.http_status,bytes=excluded.bytes,detail_sanitized=excluded.detail_sanitized,fetched_at=excluded.fetched_at,raw_path=excluded.raw_path""",
            (
                run.run_id,
                source_id,
                status,
                http_status,
                bytes_count,
                public_text(detail)[:500],
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
                raw_path,
            ),
        )

    def record_logo_observation(
        self,
        run: PipelineRun,
        entry: object,
        *,
        logo_url: str,
        origin: str,
        priority: int,
        status: str,
        content_type: str = "",
        bytes_count: int = 0,
        sha256: str = "",
        http_status: int | None = None,
        expires_at: str | None = None,
        error: str = "",
        etag: str = "",
        last_modified: str = "",
        final_url: str = "",
        duration_ms: float | None = None,
    ) -> None:
        """Persiste observação de logo sem alterar a elegibilidade do stream."""
        # aiohttp decodifica cabeçalhos com surrogateescape: um ETag/MIME em
        # Latin-1 chegava aqui com surrogates e o INSERT abortava a transação
        # inteira do estágio, perdendo todas as observações do run.
        content_type, error, etag, last_modified, final_url = (
            value.encode("utf-8", "replace").decode("utf-8")
            for value in (content_type, error, etag, last_modified, final_url)
        )
        canonical = logo_url_key(logo_url)
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        suffix = Path(urlsplit(canonical).path).suffix.lower().lstrip(".") or "unknown"
        logo_key = self._logo_asset_keys.get(canonical)
        if logo_key is None:
            self.connection.execute(
                """INSERT INTO logo_assets(canonical_url,original_url_ref,declared_ext,first_seen_at,last_seen_at)
                VALUES(?,?,?,?,?) ON CONFLICT(canonical_url) DO UPDATE SET last_seen_at=excluded.last_seen_at""",
                (canonical, sanitize_logo_url(logo_url), suffix, now, now),
            )
            logo_key = int(
                self.connection.execute(
                    "SELECT logo_key FROM logo_assets WHERE canonical_url=?",
                    (canonical,),
                ).fetchone()[0]
            )
            self._logo_asset_keys[canonical] = logo_key
        variant_id = self._variant_id(str(getattr(entry, "url", "")))
        self.connection.execute(
            """INSERT INTO logo_observations(run_id,variant_id,logo_key,origin,priority,content_type,bytes,sha256,status,http_status,checked_at,expires_at,error_sanitized,etag,last_modified,final_url_ref,duration_ms)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(run_id,variant_id,logo_key) DO UPDATE SET origin=excluded.origin,priority=excluded.priority,content_type=excluded.content_type,bytes=excluded.bytes,sha256=excluded.sha256,status=excluded.status,http_status=excluded.http_status,checked_at=excluded.checked_at,expires_at=excluded.expires_at,error_sanitized=excluded.error_sanitized,etag=excluded.etag,last_modified=excluded.last_modified,final_url_ref=excluded.final_url_ref,duration_ms=excluded.duration_ms""",
            (
                run.run_id,
                variant_id,
                logo_key,
                origin,
                priority,
                content_type[:120],
                bytes_count,
                sha256,
                status,
                http_status,
                now,
                expires_at,
                sanitize_url(error) if "://" in error else error[:500],
                etag[:500],
                last_modified[:200],
                sanitize_logo_url(final_url) if final_url else "",
                duration_ms,
            ),
        )

    def consumer_metadata(
        self, run_id: str, variant_fingerprints: Iterable[str]
    ) -> dict[str, dict[str, object]]:
        """Retorna metadados seguros para consumidores de um snapshot publicado.

        A chave é uma HMAC de variante calculada localmente; URLs não são
        persistidas nem retornadas por esta API.
        """
        fingerprints = [item for item in variant_fingerprints if item]
        result: dict[str, dict[str, object]] = {}
        for offset in range(0, len(fingerprints), 500):
            values = fingerprints[offset : offset + 500]
            marks = ",".join("?" for _ in values)
            rows = self.connection.execute(
                f"""SELECT v.secret_fingerprint,c.channel_key,c.strategy,c.confidence,
                           c.country,c.language,c.kind,c.genre,c.quality,
                           vr.status AS validation_status,
                           (SELECT o.status FROM logo_observations o
                              WHERE o.run_id=c.run_id AND o.variant_id=c.variant_id
                              ORDER BY o.checked_at DESC LIMIT 1) AS logo_status
                    FROM stream_variants v
                    JOIN channel_resolutions c ON c.variant_id=v.variant_id AND c.run_id=?
                    LEFT JOIN validation_results vr ON vr.variant_id=v.variant_id AND vr.run_id=c.run_id
                    WHERE v.secret_fingerprint IN ({marks})""",
                [run_id, *values],
            ).fetchall()
            for row in rows:
                result[str(row["secret_fingerprint"])] = {
                    key: row[key]
                    for key in (
                        "channel_key",
                        "strategy",
                        "confidence",
                        "country",
                        "language",
                        "kind",
                        "genre",
                        "quality",
                        "validation_status",
                        "logo_status",
                    )
                    if row[key] is not None
                }
        return result

    def latest_logo_observations(
        self, urls: Iterable[str], *, now: str | None = None
    ) -> dict[str, dict[str, object]]:
        """Retorna em lote a observação mais recente e seu estado de frescor.

        ``deferred`` só vence quando é a única observação: é o orçamento do
        próprio scan (i.imgur.com), não um veredito sobre a logo, e não pode
        esconder o último ``accessible`` conhecido.
        """
        now = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
        requested = list(dict.fromkeys(urls))
        by_key: dict[str, list[str]] = {}
        for url in requested:
            by_key.setdefault(logo_url_key(url), []).append(url)
        result: dict[str, dict[str, object]] = {}
        keys = list(by_key)
        for offset in range(0, len(keys), 400):
            chunk = keys[offset : offset + 400]
            marks = ",".join("?" for _ in chunk)
            rows = self.connection.execute(
                f"""SELECT a.canonical_url,o.status,o.content_type,o.bytes,o.sha256,
                           o.http_status,o.error_sanitized,o.expires_at,o.etag,
                           o.last_modified,o.final_url_ref,o.duration_ms,o.checked_at
                      FROM logo_assets a
                      JOIN logo_observations o ON o.logo_key=a.logo_key
                     WHERE a.canonical_url IN ({marks})
                     ORDER BY o.status='deferred', o.checked_at DESC""",
                chunk,
            ).fetchall()
            seen: set[str] = set()
            for row in rows:
                key = str(row["canonical_url"])
                if key in seen:
                    continue
                seen.add(key)
                value = dict(row)
                value["fresh"] = bool(
                    value.get("expires_at") and str(value["expires_at"]) > now
                )
                for url in by_key.get(key, []):
                    result[url] = value
        return result
