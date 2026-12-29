"""Contrato de addons: o que é um addon válido e como cada resposta é lida.

Addon é um serviço HTTP que o usuário instala por URL, com o protocolo do
Stremio (``manifest.json`` e os recursos ``catalog``, ``meta``, ``stream`` e
``subtitles``). Nada aqui faz rede: o módulo só valida e normaliza, para o
Control Room e o Android aplicarem as mesmas regras sobre os mesmos vetores
(``tests/fixtures/addons/``). Desenho em ``docs/architecture/addons.md``.

Regras gerais:

- campo desconhecido é ignorado; item inválido é descartado sem derrubar a
  resposta inteira;
- texto de addon é dado: sem caractere de controle, com limite de tamanho, e
  nunca interpretado como marcação;
- imagem só em ``https``; URL de stream só ``http``/``https``;
- cabeçalho de reprodução passa pela mesma lista do catálogo.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import quote, urlsplit, urlunsplit

import addon_torrent
import cinema_sections
from iptv_playback_headers import sanitize_playback_headers

MANIFEST_MAX_BYTES = 256 * 1024
RESPONSE_MAX_BYTES = 2 * 1024 * 1024
MAX_ADDONS = 32
MAX_PAGE_ITEMS = 500
MAX_STREAMS = 200
MAX_SUBTITLES = 200
MAX_CATALOGS = 100
MAX_VIDEOS = 5000
MAX_URL_LENGTH = 4096

RESOURCES = ("catalog", "meta", "stream", "subtitles")
#: Tipos que dizem o formato do título: filme, série e canal ao vivo.
BASE_TYPES = ("movie", "series", "channel", "tv")
#: Tipos que são seções do Cinema (ADD-23). ``anime`` é do protocolo: o Kitsu
#: e o Torrentio o usam como tipo de catálogo, com itens ``series`` ou
#: ``movie`` dentro. Os outros são do StreamWorks e das listas do usuário.
SECTION_TYPES = cinema_sections.IDS
TYPES = BASE_TYPES + SECTION_TYPES
CATALOG_EXTRAS = ("search", "genre", "skip")
STREAM_KINDS = ("url", "infoHash", "externalUrl", "ytId", "acestream", "nzb")
#: Tipos que só tocam depois de um resolvedor do servidor (ADD-21).
RESOLVED_KINDS = ("acestream", "nzb")
#: Base dos addons internos (listas do usuário) e a página que eles servem.
#: O protocolo não diz o tamanho da página de um addon de fora; o dos
#: internos é conhecido, então o agregador sabe quando a fileira acabou.
INTERNAL_SCHEME = "internal://"
INTERNAL_PAGE_SIZE = 100

#: O id é opaco para o app (chave do registro, sempre codificado em URL e com
#: o cache em diretório por hash). Além de letras, números, ponto, hífen e _,
#: valem os sinais que addons publicados usam como separador: o MediaFusion
#: hospedado se identifica como ``stremio.addons.mediafusion|elfhosted``.
#: Ficam de fora espaço, controle, barras, aspas, ``%``, ``?`` e ``#``.
_ID_RE = re.compile(r"^[A-Za-z0-9._|:@+~-]{3,128}$")
_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.+-]{1,64})?$")
_INFO_HASH_RE = re.compile(r"^(?:[0-9a-fA-F]{40}|[A-Za-z2-7]{32})$")
_ACESTREAM_RE = re.compile(r"acestream://([0-9a-f]{40})/?", re.IGNORECASE)
_YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_LANG_RE = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})?$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]+")


_QUALITY_RULES = (
    ("4K", re.compile(r"\b(?:2160p?|4k|uhd)\b", re.IGNORECASE)),
    ("FHD", re.compile(r"\b(?:1080p?|fhd|full\s?hd)\b", re.IGNORECASE)),
    ("HD", re.compile(r"\b(?:720p?|hd)\b", re.IGNORECASE)),
    ("SD", re.compile(r"\b(?:480p?|360p?|sd|dvd(?:rip)?|cam)\b", re.IGNORECASE)),
)
QUALITY_RANK = {"4K": 4, "FHD": 3, "HD": 2, "SD": 1, "": 0}
_AUDIO_RULES = (
    ("dual", re.compile(r"\b(?:dual|multi)\b", re.IGNORECASE)),
    ("dub", re.compile(r"\b(?:dub(?:lado)?|pt-?br|portugu[eê]se?s?)\b", re.IGNORECASE)),
    ("leg", re.compile(r"\b(?:leg(?:endado)?|sub(?:bed|s)?)\b", re.IGNORECASE)),
)
#: Extensões que o navegador não toca direto; o Hub tenta a transcodificação.
_NOT_WEB_SUFFIXES = (".mkv", ".avi", ".flv", ".wmv", ".divx", ".ts", ".m2ts")
#: Addon de torrent devolve arquivo falso com nome de filme recente, às vezes
#: pornografia. Fonte com esta cara só aparece em addon adulto liberado.
_ADULT_RE = re.compile(
    r"\bxxx\b|\bporn|\bhentai\b|onlyfans|brazzers|bangbros|naughty ?america"
    r"|reality ?kings|\bblacked\b|\btushy\b|xvideos|xhamster|\berotic|\ber[oó]tic"
    r"|sexo expl[ií]cito|\bnsfw\b|\b18\+",
    re.IGNORECASE,
)
_LANGUAGE_LABELS = {
    "pt": "Português",
    "por": "Português",
    "pob": "Português",
    "pt-br": "Português",
    "en": "Inglês",
    "eng": "Inglês",
    "es": "Espanhol",
    "spa": "Espanhol",
    "fr": "Francês",
    "fre": "Francês",
    "fra": "Francês",
    "it": "Italiano",
    "ita": "Italiano",
    "de": "Alemão",
    "ger": "Alemão",
    "deu": "Alemão",
    "ja": "Japonês",
    "jpn": "Japonês",
    "ko": "Coreano",
    "kor": "Coreano",
}
_LANGUAGE_ORDER = ("Português", "Inglês", "Espanhol")
_SRT_TIME_RE = re.compile(r"(\d{1,2}:\d{2}:\d{2}),(\d{1,3})")
_SUBTITLE_MARKUP_RE = re.compile(r"\{\\[^}]*\}|</?font[^>]*>", re.IGNORECASE)
SUBTITLE_MAX_BYTES = 2 * 1024 * 1024


def stream_quality(text: str) -> str:
    """``4K``, ``FHD``, ``HD``, ``SD`` ou vazio, pelo texto que o addon escreveu."""
    for label, pattern in _QUALITY_RULES:
        if pattern.search(text):
            return label
    return ""


def stream_audio(text: str) -> str:
    """``dual``, ``dub``, ``leg`` ou vazio."""
    for label, pattern in _AUDIO_RULES:
        if pattern.search(text):
            return label
    return ""


def looks_adult(stream: Mapping[str, Any]) -> bool:
    text = " ".join(
        str(stream.get(key) or "")
        for key in ("name", "title", "filename", "url", "external_url")
    )
    return bool(_ADULT_RE.search(text))


def language_label(code: str) -> str:
    return _LANGUAGE_LABELS.get(code.lower(), code.upper())


def language_rank(code: str) -> int:
    label = language_label(code)
    return _LANGUAGE_ORDER.index(label) if label in _LANGUAGE_ORDER else 99


def subtitle_to_vtt(raw: bytes) -> str:
    """Legenda SRT ou WebVTT como WebVTT, que é o que o ``<track>`` aceita."""
    if len(raw) > SUBTITLE_MAX_BYTES:
        raise AddonContractError("legenda maior que o limite")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")
    text = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if "-->" not in text:
        raise AddonContractError("o arquivo não é uma legenda SRT ou WebVTT")
    text = _SUBTITLE_MARKUP_RE.sub("", text)
    if text.startswith("WEBVTT"):
        return text + "\n"
    body = _SRT_TIME_RE.sub(lambda m: f"{m.group(1)}.{m.group(2).ljust(3, '0')}", text)
    return "WEBVTT\n\n" + body + "\n"


class AddonContractError(ValueError):
    """Manifesto ou pedido recusado; a mensagem (pt-BR) vai para o usuário."""


_ENTITY_RE = re.compile(
    r"&(?:#([0-9]{1,7})|#[xX]([0-9a-fA-F]{1,6})|(amp|lt|gt|quot|apos|nbsp));"
)
_ENTITIES = {
    "amp": "&",
    "lt": "<",
    "gt": ">",
    "quot": '"',
    "apos": "'",
    "nbsp": " ",
}


def _decode_entity(match: re.Match[str]) -> str:
    decimal, hexadecimal, name = match.groups()
    if name:
        return _ENTITIES[name]
    code = int(decimal) if decimal else int(hexadecimal, 16)
    if code > 0x10FFFF or 0xD800 <= code <= 0xDFFF:
        return match.group(0)
    return chr(code)


def clean_text(value: object, limit: int) -> str:
    """Texto puro: sem controle, espaços colapsados e cortado em ``limit``.

    Sinopse copiada de página da web traz ``B&amp;B``: as entidades são
    trocadas numa passada só. O resultado é texto, nunca HTML.
    """
    if not isinstance(value, str):
        return ""
    decoded = _ENTITY_RE.sub(_decode_entity, value)
    text = " ".join(_CONTROL_RE.sub(" ", decoded).split())
    return text[:limit]


def _https_url(value: object) -> str:
    """URL de imagem: só ``https`` com host; o resto vira vazio."""
    if not isinstance(value, str) or len(value) > MAX_URL_LENGTH:
        return ""
    candidate = value.strip()
    if _CONTROL_RE.search(candidate):
        return ""
    try:
        parsed = urlsplit(candidate)
    except ValueError:
        return ""
    if parsed.scheme != "https" or not parsed.hostname:
        return ""
    return candidate


#: Vídeo, legenda e imagem de um servidor remoto (ADD-10): o caminho é do próprio
#: Control Room e leva um bilhete assinado. Um addon de fora que escreva um não
#: ganha nada: sem a assinatura a rota responde 403.
REMOTE_ROUTE = "/api/addons/remote/"
_REMOTE_PATH_RE = re.compile(
    re.escape(REMOTE_ROUTE) + r"[A-Za-z0-9._-]{1,3900}/[A-Za-z0-9._-]{1,80}"
)


def server_path(value: object) -> str:
    """Caminho do proxy de servidor remoto, ou vazio."""
    return value if isinstance(value, str) and _REMOTE_PATH_RE.fullmatch(value) else ""


def image_url(value: object) -> str:
    """URL de pôster, fundo ou miniatura: ``https`` ou ``http`` com host.

    Painel de IPTV publica capa em ``http``; numa conta real são 13 mil
    imagens (ADD-17). A tela não carrega ``http`` direto: o Hub pede pelo
    proxy de imagens do servidor, que só atende o que está nas listas do
    usuário. Imagem ``http`` de addon de terceiro fica sem aparecer.
    """
    if server_path(value):
        return server_path(value)
    if not isinstance(value, str) or len(value) > MAX_URL_LENGTH:
        return ""
    candidate = value.strip()
    if _CONTROL_RE.search(candidate) or re.search(r"\s", candidate):
        return ""
    try:
        parsed = urlsplit(candidate)
    except ValueError:
        return ""
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return ""
    return candidate


def _http_url(value: object) -> str:
    if not isinstance(value, str) or len(value) > MAX_URL_LENGTH:
        return ""
    candidate = value.strip()
    if _CONTROL_RE.search(candidate) or " " in candidate:
        return ""
    try:
        parsed = urlsplit(candidate)
    except ValueError:
        return ""
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return ""
    return candidate


def valid_content_id(value: object) -> str:
    """Id de título ou de catálogo: texto curto sem controle nem barra."""
    if not isinstance(value, str):
        return ""
    candidate = value.strip()
    if (
        not candidate
        or len(candidate) > 256
        or _CONTROL_RE.search(candidate)
        or "/" in candidate
        or candidate in {".", ".."}
    ):
        return ""
    return candidate


def encodable(value: object) -> bool:
    """O texto (ou documento) cabe em UTF-8?

    JSON aceita um surrogate isolado (``U+D800``), que o Python lê e o UTF-8
    recusa: sem esta conferência a falha só aparece ao gravar ou responder.
    """
    try:
        json.dumps(value, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def normalize_base_url(url: object) -> str:
    """Devolve a base do addon a partir do que o usuário colou.

    Aceita a URL do manifesto (``…/manifest.json``), a base e o esquema
    ``stremio://`` que os sites de addon oferecem. O que vier depois do
    caminho (consulta, fragmento) é recusado: configuração de addon vai no
    caminho.
    """
    if not isinstance(url, str):
        raise AddonContractError("informe a URL do addon")
    candidate = url.strip()
    if not candidate or len(candidate) > MAX_URL_LENGTH:
        raise AddonContractError("URL do addon vazia ou longa demais")
    if not encodable(candidate):
        raise AddonContractError("URL do addon com caractere inválido")
    if _CONTROL_RE.search(candidate) or " " in candidate:
        raise AddonContractError("URL do addon com caractere inválido")
    if candidate.lower().startswith("stremio://"):
        candidate = "https://" + candidate[len("stremio://") :]
    try:
        parsed = urlsplit(candidate)
        port = parsed.port
    except ValueError as exc:
        raise AddonContractError("URL do addon inválida") from exc
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise AddonContractError("a URL do addon precisa começar com https://")
    if parsed.username or parsed.password:
        raise AddonContractError("URL do addon não pode ter usuário e senha")
    if parsed.query or parsed.fragment:
        raise AddonContractError("URL do addon não pode ter consulta nem fragmento")
    path = parsed.path
    if path.endswith("/manifest.json"):
        path = path[: -len("/manifest.json")]
    path = path.rstrip("/")
    host = parsed.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    default_port = 443 if parsed.scheme == "https" else 80
    netloc = host if port in {None, default_port} else f"{host}:{port}"
    return urlunsplit((parsed.scheme, netloc, path, "", ""))


def manifest_url(base_url: str) -> str:
    return f"{base_url}/manifest.json"


def configure_url(base_url: str) -> str:
    """Página de configuração do addon (``behaviorHints.configurable``).

    Ela abre no navegador do sistema, nunca dentro do app: é HTML de terceiro.
    """
    return f"{base_url}/configure"


def resource_url(
    base_url: str,
    resource: str,
    content_type: str,
    content_id: str,
    extra: Mapping[str, str] | None = None,
) -> str:
    """Monta ``<base>/<recurso>/<tipo>/<id>[/<extra>].json``."""
    if resource not in RESOURCES:
        raise AddonContractError("recurso de addon desconhecido")
    if content_type not in TYPES:
        raise AddonContractError("tipo de conteúdo desconhecido")
    safe_id = valid_content_id(content_id)
    if not safe_id:
        raise AddonContractError("id de conteúdo inválido")
    path = f"{base_url}/{resource}/{content_type}/{quote(safe_id, safe=':')}"
    pairs = [
        f"{quote(name, safe='')}={quote(value, safe='')}"
        for name, value in (extra or {}).items()
        if name in CATALOG_EXTRAS and value
    ]
    if pairs:
        path += "/" + "&".join(pairs)
    return path + ".json"


def _load_object(raw: bytes | str | Mapping[str, Any], limit: int) -> Mapping[str, Any]:
    if isinstance(raw, Mapping):
        return raw
    if len(raw) > limit:
        raise AddonContractError("resposta do addon maior que o limite")
    try:
        text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
        loaded = json.loads(text)
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise AddonContractError("resposta do addon não é JSON válido") from exc
    if not isinstance(loaded, dict):
        raise AddonContractError("resposta do addon não é um objeto JSON")
    return loaded


def _string_list(value: object, *, limit: int, item_limit: int) -> list[str]:
    if not isinstance(value, list):
        return []
    found: list[str] = []
    for item in value:
        text = clean_text(item, item_limit)
        if text and text not in found:
            found.append(text)
        if len(found) >= limit:
            break
    return found


def _known_types(value: object) -> list[str]:
    return [
        item for item in _string_list(value, limit=16, item_limit=32) if item in TYPES
    ]


def _parse_resources(value: object, manifest_types: list[str]) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise AddonContractError("manifesto sem a lista de recursos")
    parsed: dict[str, dict[str, Any]] = {}
    for item in value:
        name: str
        prefixes: list[str] | None
        if isinstance(item, str):
            name, types, prefixes = item, manifest_types, None
        elif isinstance(item, dict):
            name = str(item["name"]) if isinstance(item.get("name"), str) else ""
            types = _known_types(item.get("types")) or manifest_types
            raw_prefixes = item.get("idPrefixes")
            prefixes = (
                _string_list(raw_prefixes, limit=32, item_limit=64)
                if isinstance(raw_prefixes, list)
                else None
            )
        else:
            continue
        if name in RESOURCES and name not in parsed:
            parsed[name] = {"name": name, "types": types, "id_prefixes": prefixes}
    return list(parsed.values())


def _parse_catalogs(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    catalogs: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for item in value:
        if not isinstance(item, dict) or item.get("type") not in TYPES:
            continue
        catalog_id = valid_content_id(item.get("id"))
        if not catalog_id or (item["type"], catalog_id) in seen:
            continue
        supported: list[str] = []
        required: list[str] = []
        genres: list[str] = []
        extras = item.get("extra")
        for extra in extras if isinstance(extras, list) else []:
            if not isinstance(extra, dict) or not isinstance(extra.get("name"), str):
                continue
            name = extra["name"]
            if extra.get("isRequired") is True and name not in required:
                required.append(name)
            if name in CATALOG_EXTRAS and name not in supported:
                supported.append(name)
            if name == "genre":
                genres = _string_list(extra.get("options"), limit=100, item_limit=60)
        # Forma antiga do protocolo: listas soltas de nomes.
        for name in _string_list(item.get("extraSupported"), limit=16, item_limit=32):
            if name in CATALOG_EXTRAS and name not in supported:
                supported.append(name)
        for name in _string_list(item.get("extraRequired"), limit=16, item_limit=32):
            if name not in required:
                required.append(name)
        if any(name not in CATALOG_EXTRAS for name in required):
            # Exige um parâmetro que o app não sabe preencher.
            continue
        seen.add((item["type"], catalog_id))
        catalogs.append(
            {
                "type": item["type"],
                "id": catalog_id,
                "name": clean_text(item.get("name"), 80) or catalog_id,
                "extra": supported,
                "required": required,
                "genres": genres,
            }
        )
        if len(catalogs) >= MAX_CATALOGS:
            break
    return catalogs


def parse_manifest(raw: bytes | str | Mapping[str, Any]) -> dict[str, Any]:
    """Valida o manifesto e devolve só os campos que o app usa."""
    data = _load_object(raw, MANIFEST_MAX_BYTES)
    addon_id = data.get("id")
    if not isinstance(addon_id, str) or not _ID_RE.fullmatch(addon_id):
        raise AddonContractError(
            "manifesto com id inválido (3 a 128 letras, números ou . _ - | : @ + ~)"
        )
    version = data.get("version")
    if not isinstance(version, str) or not _SEMVER_RE.fullmatch(version):
        raise AddonContractError("manifesto com versão inválida (esperado 1.2.3)")
    # Logo fora de https é só descartado: addons oficiais ainda o publicam em
    # http, e recusar a instalação por causa de uma imagem não protege ninguém.
    raw_logo = data.get("logo")
    types = _known_types(data.get("types"))
    resources = _parse_resources(data.get("resources"), types)
    catalogs = _parse_catalogs(data.get("catalogs"))
    if not resources and not catalogs:
        raise AddonContractError("manifesto sem recurso que o StreamWorks use")
    if catalogs and not any(item["name"] == "catalog" for item in resources):
        resources.insert(0, {"name": "catalog", "types": types, "id_prefixes": None})
    raw_prefixes = data.get("idPrefixes")
    id_prefixes = (
        _string_list(raw_prefixes, limit=32, item_limit=64)
        if isinstance(raw_prefixes, list)
        else None
    )
    raw_hints = data.get("behaviorHints")
    hints = raw_hints if isinstance(raw_hints, dict) else {}
    return {
        "id": addon_id,
        "version": version,
        "name": clean_text(data.get("name"), 80) or addon_id,
        "description": clean_text(data.get("description"), 500),
        "logo": _https_url(raw_logo),
        "types": types,
        "resources": resources,
        "catalogs": catalogs,
        "id_prefixes": id_prefixes,
        "adult": hints.get("adult") is True,
        "p2p": hints.get("p2p") is True,
        "configurable": hints.get("configurable") is True,
        "configuration_required": hints.get("configurationRequired") is True,
    }


def supports(
    manifest: Mapping[str, Any], resource: str, content_type: str, content_id: str
) -> bool:
    """O addon declara atender ``resource`` para este tipo e id?"""
    for item in manifest.get("resources") or []:
        if item.get("name") != resource:
            continue
        types = item.get("types") or manifest.get("types") or []
        if content_type not in types:
            return False
        prefixes = item.get("id_prefixes")
        if prefixes is None:
            prefixes = manifest.get("id_prefixes")
        if prefixes is None:
            return True
        return any(content_id.startswith(prefix) for prefix in prefixes)
    return False


def _parse_preview(item: object) -> dict[str, Any] | None:
    if not isinstance(item, dict) or item.get("type") not in TYPES:
        return None
    content_id = valid_content_id(item.get("id"))
    name = clean_text(item.get("name"), 200)
    if not content_id or not name:
        return None
    shape = item.get("posterShape")
    return {
        "id": content_id,
        "type": item["type"],
        "name": name,
        "poster": image_url(item.get("poster")),
        "poster_shape": shape
        if shape in {"poster", "landscape", "square"}
        else "poster",
        "background": image_url(item.get("background")),
        "release_info": clean_text(_scalar_text(item.get("releaseInfo")), 40),
        "genres": _string_list(item.get("genres"), limit=12, item_limit=40),
        "description": clean_text(item.get("description"), 2000),
        "imdb_rating": clean_text(_scalar_text(item.get("imdbRating")), 8),
        "runtime": clean_text(item.get("runtime"), 24),
    }


def _scalar_text(value: object) -> str:
    """Alguns addons mandam ano e nota como número."""
    if isinstance(value, bool):
        return ""
    if isinstance(value, (int, float)):
        return str(value)
    return value if isinstance(value, str) else ""


def parse_catalog(raw: bytes | str | Mapping[str, Any]) -> list[dict[str, Any]]:
    data = _load_object(raw, RESPONSE_MAX_BYTES)
    metas = data.get("metas")
    items: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for item in metas if isinstance(metas, list) else []:
        parsed = _parse_preview(item)
        if parsed is None or (parsed["type"], parsed["id"]) in seen:
            continue
        seen.add((parsed["type"], parsed["id"]))
        items.append(parsed)
        if len(items) >= MAX_PAGE_ITEMS:
            break
    return items


def _small_int(value: object, *, maximum: int = 100_000) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if 0 <= value <= maximum else None


def parse_meta(raw: bytes | str | Mapping[str, Any]) -> dict[str, Any] | None:
    """Ficha de um título; ``None`` quando o addon não tem a ficha."""
    data = _load_object(raw, RESPONSE_MAX_BYTES)
    parsed = _parse_preview(data.get("meta"))
    if parsed is None:
        return None
    videos: list[dict[str, Any]] = []
    seen: set[str] = set()
    raw_videos = data["meta"].get("videos")
    for item in raw_videos if isinstance(raw_videos, list) else []:
        if not isinstance(item, dict):
            continue
        video_id = valid_content_id(item.get("id"))
        if not video_id or video_id in seen:
            continue
        seen.add(video_id)
        videos.append(
            {
                "id": video_id,
                "title": clean_text(item.get("title") or item.get("name"), 200),
                "season": _small_int(item.get("season")),
                "episode": _small_int(item.get("episode")),
                "released": clean_text(item.get("released"), 40),
                "thumbnail": image_url(item.get("thumbnail")),
            }
        )
        if len(videos) >= MAX_VIDEOS:
            break
    parsed["videos"] = videos
    return parsed


def _parse_subtitle(item: object) -> dict[str, str] | None:
    if not isinstance(item, dict):
        return None
    url = _http_url(item.get("url")) or server_path(item.get("url"))
    lang = item.get("lang")
    if not url or not isinstance(lang, str) or not _LANG_RE.fullmatch(lang.strip()):
        return None
    return {
        "id": clean_text(_scalar_text(item.get("id")), 128) or url,
        "url": url,
        "lang": lang.strip().lower(),
        "label": language_label(lang.strip()),
    }


def _subtitle_list(value: object) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in value if isinstance(value, list) else []:
        parsed = _parse_subtitle(item)
        if parsed is None or parsed["url"] in seen:
            continue
        seen.add(parsed["url"])
        found.append(parsed)
        if len(found) >= MAX_SUBTITLES:
            break
    return found


def parse_subtitles(raw: bytes | str | Mapping[str, Any]) -> list[dict[str, str]]:
    return _subtitle_list(_load_object(raw, RESPONSE_MAX_BYTES).get("subtitles"))


_HEX_KEY_RE = re.compile(r"^[0-9a-f]{32}$")
MAX_CLEAR_KEYS = 8


def clear_keys(value: object) -> dict[str, str]:
    """Chaves ClearKey de um stream DASH: ``{KID: chave}``, 32 hexadecimais cada.

    ClearKey é a chave publicada junto do fluxo (``chave:`` do Saimo,
    ``license_key`` do Kodi), não um DRM com servidor de licença. Par
    malformado invalida o conjunto: tocar com meia chave só dá tela preta.
    """
    if not isinstance(value, dict) or not 0 < len(value) <= MAX_CLEAR_KEYS:
        return {}
    keys: dict[str, str] = {}
    for kid, key in value.items():
        if not isinstance(kid, str) or not isinstance(key, str):
            return {}
        kid, key = kid.strip().lower(), key.strip().lower()
        if not _HEX_KEY_RE.fullmatch(kid) or not _HEX_KEY_RE.fullmatch(key):
            return {}
        keys[kid] = key
    return keys


def parse_clear_key(text: object) -> dict[str, str]:
    """``KID:CHAVE`` (uma ou várias, separadas por vírgula) em ``{KID: chave}``."""
    if not isinstance(text, str):
        return {}
    pairs: dict[str, str] = {}
    for part in text.split(","):
        kid, separator, key = part.strip().partition(":")
        if not separator:
            return {}
        pairs[kid] = key
    return clear_keys(pairs)


def acestream_id(item: Mapping[str, Any]) -> str:
    """Id de ``acestream://<40 hexadecimais>``, em minúsculas; senão, vazio.

    O protocolo não tem campo próprio: addons da comunidade usam ``url``, e
    ``externalUrl`` é o lugar do que abre em outro aplicativo.
    """
    for field in ("url", "externalUrl"):
        value = item.get(field)
        match = (
            _ACESTREAM_RE.fullmatch(value.strip()) if isinstance(value, str) else None
        )
        if match:
            return match.group(1).lower()
    return ""


def classify_stream(item: object) -> str:
    """Um de ``STREAM_KINDS``, ou vazio (inválido)."""
    if not isinstance(item, dict):
        return ""
    if _http_url(item.get("url")) or server_path(item.get("url")):
        return "url"
    if acestream_id(item):
        return "acestream"
    info_hash = item.get("infoHash")
    if isinstance(info_hash, str) and _INFO_HASH_RE.fullmatch(info_hash):
        return "infoHash"
    if _http_url(item.get("nzbUrl")):
        return "nzb"
    if _http_url(item.get("externalUrl")):
        return "externalUrl"
    yt_id = item.get("ytId")
    if isinstance(yt_id, str) and _YOUTUBE_ID_RE.fullmatch(yt_id):
        return "ytId"
    return ""


def parse_stream(item: object) -> dict[str, Any] | None:
    kind = classify_stream(item)
    if not kind or not isinstance(item, dict):
        return None
    raw_hints = item.get("behaviorHints")
    hints = raw_hints if isinstance(raw_hints, dict) else {}
    proxy = hints.get("proxyHeaders")
    request_headers = proxy.get("request") if isinstance(proxy, dict) else None
    stream: dict[str, Any] = {
        "kind": kind,
        "name": clean_text(item.get("name"), 120),
        "title": clean_text(item.get("title") or item.get("description"), 500),
        "headers": (
            sanitize_playback_headers(request_headers)
            if isinstance(request_headers, dict)
            else {}
        ),
        "not_web_ready": hints.get("notWebReady") is True,
        "binge_group": clean_text(hints.get("bingeGroup"), 120),
        "filename": clean_text(hints.get("filename"), 255),
        "size": _small_int(hints.get("videoSize"), maximum=2**50),
        "subtitles": _subtitle_list(item.get("subtitles")),
        # ADD-18: chaves ClearKey do fluxo DASH, se o stream as publica.
        "clear_keys": clear_keys(hints.get("clearKeys")),
        # DRM com servidor de licença (Widevine, PlayReady): não toca aqui.
        "drm": clean_text(hints.get("drm"), 24),
    }
    if hints.get("expires") is True:
        # ADD-09: o link vence; o app pede os streams de novo ao tocar.
        stream["expires"] = True
    described = f"{stream['name']} {stream['title']} {stream['filename']}"
    stream["quality"] = stream_quality(described)
    stream["audio"] = stream_audio(described)
    if kind == "url":
        stream["url"] = _http_url(item.get("url")) or server_path(item.get("url"))
        path = stream["url"].split("?", 1)[0].split("#", 1)[0].lower()
        stream["web_ready"] = not (
            stream["not_web_ready"] or path.endswith(_NOT_WEB_SUFFIXES)
        )
    elif kind == "infoHash":
        stream["info_hash"] = str(item["infoHash"]).lower()
        stream["file_idx"] = _small_int(item.get("fileIdx"))
        # ADD-08: trackers do próprio stream ajudam o motor a achar fontes.
        stream["trackers"] = list(addon_torrent.trackers(item.get("sources")))
        stream["web_ready"] = not (
            stream["not_web_ready"]
            or stream["filename"].lower().endswith(_NOT_WEB_SUFFIXES)
        )
    elif kind == "externalUrl":
        stream["external_url"] = _http_url(item.get("externalUrl"))
    elif kind == "acestream":
        stream["ace_id"] = acestream_id(item)
        # O motor entrega HLS.
        stream["web_ready"] = True
    elif kind == "nzb":
        # ADD-21: o agregador troca a URL, que costuma levar a chave do
        # indexador, por um id. ``servers`` traz senha de Usenet e é ignorado.
        stream["nzb_url"] = _http_url(item.get("nzbUrl"))
        stream["web_ready"] = not (
            stream["not_web_ready"]
            or stream["filename"].lower().endswith(_NOT_WEB_SUFFIXES)
        )
    else:
        stream["yt_id"] = str(item["ytId"])
    return stream


def parse_streams(raw: bytes | str | Mapping[str, Any]) -> list[dict[str, Any]]:
    data = _load_object(raw, RESPONSE_MAX_BYTES)
    streams: list[dict[str, Any]] = []
    raw_streams = data.get("streams")
    for item in raw_streams if isinstance(raw_streams, list) else []:
        parsed = parse_stream(item)
        if parsed is not None:
            streams.append(parsed)
        if len(streams) >= MAX_STREAMS:
            break
    return streams
