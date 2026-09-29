"""Vocabulário determinístico de slugs de canal — stdlib-only.

O mesmo vocabulário atende às duas curadorias versionadas:
``config/logo_aliases.txt`` (logo) e ``config/channel_countries.txt`` (país).
Quem cura copia o slug de um arquivo para o outro, então só pode existir UMA
implementação — caso contrário "Slopes | Galxy TV 3" resolveria como ``slopes``
num arquivo e como ``slopes-galxy-3`` no outro.

Fica em módulo próprio porque ``iptv_catalog.py`` é intencionalmente
stdlib-only e não pode importar ``iptv_logo`` (que puxa ``aiohttp``). Aqui só
entram ``re`` e ``unicodedata``.
"""

from __future__ import annotations

import re
import unicodedata


def logo_slug(value: str) -> str:
    """Título → slug de busca (minúsculas, sem acento, `-` como separador)."""
    value = value.replace("&", " and ")
    ascii_value = (
        unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    )
    ascii_value = re.sub(
        r"\b(?:fhd|uhd|hd|sd|4k|backup|live|canal|channel|tv|\d{3,4}p)\b",
        "",
        ascii_value.casefold(),
    )
    return re.sub(r"[^a-z0-9]+", "-", ascii_value).strip("-")


# Ruído de contêiner que vaza de slugs/nomes de fonte para títulos upstream
# ("brasil br tenorioabs", "playlist m3u8 brasil br iprtl freetv",
# "... infantil disc iptv nexus repo 002"). Nenhum canal real se chama assim;
# ``\b`` impede tocar "Discovery" (só "disc" isolado). Usado só em variantes
# extras de busca — recall aditivo, sem alterar as chaves existentes.
CONTAINER_NOISE_RE = re.compile(
    r"\b(?:playlist|playlists|lista|listas|m3u8?|repo|repos|readme|read|raw|"
    r"github|gitlab|main|master|index|indices|disc|nexus)\b"
)

# Palavras legítimas que também ocorrem em slugs de fonte e NÃO são ruído
# (identidade editorial ou cobertas pela chave country separada).
NOISE_KEEP = frozenset({"global", "iptv", "live", "freetv", "free", "tv"})


def source_noise_tokens(source: str) -> set[str]:
    """Tokens do slug da fonte candidatos a ruído no título."""
    return {
        token
        for token in re.split(r"[^a-z0-9]+", source.casefold())
        if len(token) >= 4 and token not in NOISE_KEEP and not token.isdigit()
    }


# Palavras de país que vazam para o título junto com o ruído de contêiner
# ("jtbc brasil br tenorioabs"). Removidas só na variante denoised (o país já
# é chave separada da busca), nunca nas chaves atuais.
COUNTRY_WORDS = {
    "br": {"brasil", "brazil", "brazilian", "brasileiro", "brasileira", "br"},
    "us": {"usa", "america", "american", "americana", "americano", "eeuu", "us"},
    "mx": {"mexico", "mexicano", "mexicana", "mx"},
    "ar": {"argentina", "argentino", "argentina", "argentine", "ar"},
    "cl": {"chile", "chileno", "chilena", "cl"},
    "co": {"colombia", "colombiano", "colombiana", "co"},
    "ve": {"venezuela", "venezolano", "venezolana", "ve"},
    "pe": {"peru", "peruano", "peruana", "pe"},
    "pt": {"portugal", "portugues", "portuguesa", "pt"},
    "es": {"espana", "spain", "spanish", "espanhol", "espanhola", "es"},
    "it": {"italia", "italy", "italiano", "italiana", "it"},
    "fr": {"franca", "france", "french", "frances", "fr"},
    "uk": {"uk", "britain", "british", "england", "english", "reino", "unido"},
    "gb": {"gb", "britain", "british", "england", "english", "reino", "unido"},
    "de": {"germany", "deutschland", "german", "alemao", "alema", "de"},
    "ru": {"russia", "russian", "russo", "russa", "ru"},
    "ua": {"ukraine", "ucrania", "ucraniano", "ucraniana", "ua"},
    "in": {"india", "indian", "indio", "in"},
    "ca": {"canada", "canadian", "canadense", "ca"},
}


# Geo global aplicada SOMENTE em títulos já comprovadamente poluídos (com
# ruído de fonte/contêiner). Títulos limpos ("TV Brasil") nunca são tocados,
# então não há regressão nos acertos atuais: o pior caso de um falso positivo
# é uma variante extra que erra como as demais. Necessário porque parte do
# upstream rotula o país errado (ex.: "jtbc brasil br tenorioabs" com
# country=us), onde o mapa por código não alcança "brasil"/"br".
GEO_GLOBAL = frozenset(
    {
        "brasil",
        "brazil",
        "brasileiro",
        "brasileira",
        "br",
        "portugal",
        "mexico",
        "argentina",
        "chile",
        "colombia",
        "venezuela",
        "peru",
        "uruguai",
        "paraguai",
        "espana",
        "spain",
        "italia",
        "italy",
        "franca",
        "france",
        "alemanha",
        "deutschland",
        "usa",
        "america",
        "europa",
        "latina",
        "latin",
        "latino",
    }
)


def denoise_logo_title(title: str, noise: set[str], country_code: str = "") -> str:
    """Remove do título tokens de ruído (fonte + contêiner + país)."""
    folded = unicodedata.normalize("NFKD", title.casefold())
    folded = "".join(ch for ch in folded if not unicodedata.combining(ch))
    folded = re.sub(r"\s+", " ", folded).strip()
    text = folded
    if noise:
        pattern = r"\b(?:" + "|".join(sorted(re.escape(tok) for tok in noise)) + r")\b"
        text = re.sub(pattern, " ", text)
    text = CONTAINER_NOISE_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if text == folded:
        return folded
    # Título poluído confirmado: aplica o geo do código e, em seguida, o geo
    # global para alcançar palavras de país com rótulo errado no upstream.
    # Títulos limpos retornam intactos acima: nenhuma chave nova é criada.
    geo = COUNTRY_WORDS.get((country_code or "").casefold(), set())
    if geo:
        pattern = r"\b(?:" + "|".join(sorted(re.escape(tok) for tok in geo)) + r")\b"
        text = re.sub(pattern, " ", text)
        text = re.sub(r"\s+", " ", text).strip()
    pattern = r"\b(?:" + "|".join(sorted(GEO_GLOBAL)) + r")\b"
    text = re.sub(pattern, " ", text)
    # Números avulsos de lote ("repo 002") também são contêiner.
    text = re.sub(r"\b\d{2,}\b", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def lookup_slugs(
    title: str, tvg_id: str, country_code: str, source: str = ""
) -> list[str]:
    """Extrai aliases determinísticos sem fazer correspondência fuzzy."""
    primary_title = title.split("•", 1)[0]
    channel_title = primary_title.split(" | ", 1)[0]
    tvg_without_country = re.sub(r"\.[a-z]{2,3}(?:\([^)]*\))?$", "", tvg_id.casefold())
    values = [
        logo_slug(title),
        logo_slug(primary_title),
        logo_slug(channel_title),
        logo_slug(tvg_without_country),
    ]
    # A edição "Slopes (USA)" pode trazer uma bandeira entre parênteses depois
    # do país; a marca continua sendo "Slopes" nas duas curadorias.
    without_usa = re.sub(
        r"\s*\((?:USA|EUA)\)(?:\s*\([\U0001f1e6-\U0001f1ff]{2}\))?$",
        "",
        channel_title,
        flags=re.I,
    )
    if without_usa != channel_title:
        values.append(logo_slug(without_usa))
    # Variante com ruído de contêiner removido (slugs de fonte vazados para o
    # título + generics de playlist). Aditiva: nunca remove as chaves acima,
    # só acrescenta chances de acerto para títulos como "jtbc brasil br
    # tenorioabs" ou "... disc iptv nexus repo 002".
    denoised = denoise_logo_title(title, source_noise_tokens(source), country_code)
    if denoised and denoised.casefold() != title.casefold():
        values.append(logo_slug(denoised))
        values.append(logo_slug(denoised.split("•", 1)[0].split(" | ", 1)[0]))
    code_prefix = f"{country_code}-"
    values.extend(
        value.removeprefix(code_prefix)
        for value in list(values)
        if value.startswith(code_prefix)
    )
    return list(dict.fromkeys(value for value in values if value))
