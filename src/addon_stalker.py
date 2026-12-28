"""Portal Stalker/Ministra (MAG) como provedor embutido (ADD-09, experimental).

O usuário informa o endereço do portal e o MAC do aparelho. Aqui fica só o
diálogo com o portal; banco, protocolo e releitura são de ``addon_lists``:

- *handshake*: devolve um token, que vale enquanto o portal quiser. Resposta
  de acesso negado ou fora do formato renova o token uma vez e repete o pedido;
- *perfil*: ativa o token e diz se a conta está bloqueada;
- *gêneros* e lista **paginada** de canais;
- *link*: o endereço do fluxo expira, então é pedido na hora de tocar;
- *guia*: ``get_epg_info``, convertido em XMLTV para o índice das listas.

Portal e MAC são credenciais: nenhum texto que sai daqui os leva (nome de
canal, grupo, logo, guia, erro). A exceção é o link do fluxo, que o próprio
portal monta e o player precisa abrir, como a URL de um canal Xtream.

Só biblioteca padrão; a rede é a de ``addon_fetch`` (SSRF, tamanho e prazo).
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from typing import Any, Generic, NamedTuple, TypeVar
from urllib.parse import quote, unquote, urlencode, urlsplit
from xml.sax.saxutils import escape, quoteattr

import addon_contract
from addon_fetch import AddonFetchError

#: Endereço do guia guardado na lista: interno, sem portal nem MAC.
GUIDE_BASE = "internal://portal/"
REFUSED = "portal_refused"
INVALID = "portal_invalid"
NO_LINK = "portal_no_link"
#: Falhas que um token novo pode resolver.
_RENEWABLE = {REFUSED, INVALID, NO_LINK}

REQUEST_SECONDS = 20.0
#: A lista inteira: o portal entrega perto de 14 canais por página.
LOAD_SECONDS = 300.0
#: Menor que o prazo do agregador para streams (12 s).
LINK_SECONDS = 10.0
GUIDE_SECONDS = 60.0
GUIDE_HOURS = 18
MAX_PAGES = 3000
_SMALL_BYTES = 1024 * 1024
_PAGE_BYTES = 4 * 1024 * 1024
_GUIDE_BYTES = 32 * 1024 * 1024
_MAX_LINK = 2000
#: Texto do portal lido antes do corte final; e quantas vezes ele é decodificado.
_MAX_TEXT = 8192
_MAX_PASSES = 8
#: Token menor que isto só é filtrado como palavra: "1" apagaria todo "1".
_LONG_TOKEN = 6
#: 2100-01-01: acima disso o horário do guia é lixo.
_MAX_EPOCH = 4_102_444_800

_USER_AGENT = (
    "Mozilla/5.0 (QtEmbedded; U; Linux; C) AppleWebKit/533.3 (KHTML, like Gecko) "
    "MAG200 stbapp ver: 2 rev: 250 Safari/533.3"
)
_MAC_RE = re.compile(r"[0-9A-Fa-f]{12}")
_TOKEN_RE = re.compile(r"[\x21-\x7e]{1,512}")
#: Marca de grupo adulto que as listas já escondem.
_ADULT_MARK = "18+ XXX"
_ID_RE = re.compile(r"[0-9]{1,12}")

T = TypeVar("T")


def normalize_mac(value: object) -> str:
    """``00:1A:79:AB:CD:EF`` a partir do que o usuário digitou, ou vazio."""
    if not isinstance(value, str):
        return ""
    digits = re.sub(r"[\s:.-]", "", value)
    if not _MAC_RE.fullmatch(digits):
        return ""
    digits = digits.upper()
    return ":".join(digits[index : index + 2] for index in range(0, 12, 2))


def account_url(portal: str, mac: str) -> str:
    """Portal e MAC num texto só, para a coluna de URL do banco das listas."""
    return f"{portal}#mac={mac}"


class Secrets:
    """O que não pode aparecer em texto nenhum: MAC, host do portal e token."""

    def __init__(self, account: str, token: str = "") -> None:
        portal, _, address = account.partition("#mac=")
        # Todo separador que ``normalize_mac`` ignora, em qualquer posição.
        digits = re.sub(r"[^0-9A-Za-z]", "", address)
        mac = r"(?:[\s:.+-]|%3A|%20|%2D|%2E)*".join(map(re.escape, digits))
        host = re.escape(urlsplit(portal).hostname or "")
        found = [mac, rf"(?<!\w){host}(?![\w-])"]
        for form in dict.fromkeys((token, quote(token, safe=""))) if token else ():
            secret = re.escape(form)
            found.append(
                secret if len(token) >= _LONG_TOKEN else rf"(?<!\w){secret}(?!\w)"
            )
        self._pattern = re.compile("|".join(found), re.IGNORECASE)

    def text(self, value: object, limit: int) -> str:
        """Texto do portal sem as credenciais (há portal que põe o MAC no nome).

        O filtro vem antes do corte e só para quando nada mais muda: quem lê
        adiante decodifica as entidades de novo, e ``&amp;#58;`` viraria ``:``
        depois de conferido.
        """
        text = value[:_MAX_TEXT] if isinstance(value, str) else ""
        for _pass in range(_MAX_PASSES):
            clean = addon_contract.clean_text(text, _MAX_TEXT)
            clean = addon_contract.clean_text(self._pattern.sub("", clean), _MAX_TEXT)
            if clean == text:
                return text[:limit].strip()
            text = clean
        return ""

    def reveals(self, value: str) -> bool:
        """O texto leva uma credencial, mesmo codificada (entidade ou ``%xx``)?"""
        text = value
        for _pass in range(_MAX_PASSES):
            if self._pattern.search(text):
                return True
            plain = addon_contract.clean_text(unquote(text), len(text))
            if plain == text:
                return False
            text = plain
        return True


def endpoints(portal: str) -> list[str]:
    """Onde a API pode estar, do mais ao menos provável.

    O usuário cola o endereço da tela do aparelho (``…/c/``); a API fica ao
    lado, em ``portal.php`` ou ``server/load.php`` conforme a instalação.
    """
    parsed = urlsplit(portal)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    path = parsed.path.rstrip("/")
    if path.endswith(".php"):
        return [origin + path]
    base = origin + path.removesuffix("/c")
    found = [f"{base}/portal.php", f"{base}/server/load.php"]
    if base.endswith("/stalker_portal"):
        found.reverse()
    else:
        found.append(f"{origin}/stalker_portal/server/load.php")
    return found


def _flag(value: object) -> bool:
    """Marca do portal: ``1``, ``"1"``, ``true`` ou ``"true"``."""
    return value is True or str(value).lower() == "true" or _number(value) != 0


def _number(value: object) -> int:
    """Inteiro do portal, que ora vem número, ora texto; zero se não for."""
    text = str(value)
    return int(text) if _ID_RE.fullmatch(text) else 0


def _identifier(value: object) -> str:
    text = str(value)
    return text if _ID_RE.fullmatch(text) else ""


def _object(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise AddonFetchError(INVALID)
    return value


def _genres(value: Any) -> list[dict[str, Any]]:
    # Sem os gêneros os canais adultos perderiam a marca: não se segue sem eles.
    if not isinstance(value, list):
        raise AddonFetchError(INVALID)
    return [row for row in value if isinstance(row, dict)]


def _page(value: Any) -> tuple[list[Any], int]:
    page = _object(value)
    rows = page.get("data")
    if not isinstance(rows, list):
        raise AddonFetchError(INVALID)
    return rows, _number(page.get("total_items"))


def _link(value: Any) -> str:
    """A URL de um ``cmd`` (``ffmpeg http://…``: o nome do player vem junto)."""
    command = _object(value).get("cmd")
    for part in command.split() if isinstance(command, str) else []:
        if part.startswith(("http://", "https://")) and len(part) <= _MAX_LINK:
            return part
    raise AddonFetchError(NO_LINK)


def _guide(value: Any) -> dict[str, Any]:
    data = _object(value).get("data")
    # O PHP escreve um mapa vazio como ``[]``.
    return data if isinstance(data, dict) else {}


class Reply(NamedTuple, Generic[T]):
    """Uma resposta e a sessão que a recebeu: o token pode ser renovado depois."""

    value: T
    secrets: Secrets
    size: int


class Portal:
    """A sessão com um portal: um token por vez, renovado quando vence."""

    def __init__(
        self,
        account: str,
        download: Callable[..., None],
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._account = account
        self._portal, _, self._mac = account.partition("#mac=")
        self._download = download
        self._clock = clock
        self._lock = threading.Lock()
        self._endpoints = endpoints(self._portal)
        self._token = ""

    # -- pedidos ---------------------------------------------------------------

    def _get(
        self,
        endpoint: str,
        token: str,
        params: Mapping[str, str],
        *,
        limit: int,
        deadline: float,
    ) -> tuple[Any, int]:
        """O ``js`` de uma resposta do portal e o tamanho dela em bytes."""
        remaining = deadline - self._clock()
        if remaining <= 0:
            raise AddonFetchError("timeout")
        headers = {
            "User-Agent": _USER_AGENT,
            "X-User-Agent": "Model: MAG250; Link: WiFi",
            "Referer": self._portal,
            "Cookie": f"mac={quote(self._mac, safe='')}; stb_lang=pt; timezone=UTC",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        body = io.BytesIO()
        try:
            self._download(
                f"{endpoint}?{urlencode({**params, 'JsHttpRequest': '1-xml'})}",
                body,
                limit=limit,
                timeout=min(REQUEST_SECONDS, remaining),
                headers=headers,
            )
        except AddonFetchError as exc:
            if exc.category in {"http_401", "http_403"}:
                raise AddonFetchError(REFUSED) from exc
            raise
        raw = body.getvalue()
        # Token vencido costuma vir com HTTP 200 e este texto no lugar do JSON.
        if b"authorization failed" in raw[:512].lower():
            raise AddonFetchError(REFUSED)
        try:
            payload = json.loads(raw)
        except (ValueError, RecursionError) as exc:
            raise AddonFetchError(INVALID) from exc
        if not isinstance(payload, dict) or "js" not in payload:
            raise AddonFetchError(INVALID)
        return payload["js"], len(raw)

    def _handshake(self, endpoint: str, deadline: float) -> str:
        """Token novo, já ativado pelo perfil."""
        answer = _object(
            self._get(
                endpoint,
                "",
                {"type": "stb", "action": "handshake", "token": ""},
                limit=_SMALL_BYTES,
                deadline=deadline,
            )[0]
        )
        token = answer.get("token")
        # O token vai num cabeçalho: nada de quebra de linha.
        if not isinstance(token, str) or not _TOKEN_RE.fullmatch(token):
            raise AddonFetchError(INVALID)
        profile = _object(
            self._get(
                endpoint,
                token,
                {
                    "type": "stb",
                    "action": "get_profile",
                    "stb_type": "MAG250",
                    "hd": "1",
                    "auth_second_step": "0",
                    "not_valid_token": "0",
                },
                limit=_SMALL_BYTES,
                deadline=deadline,
            )[0]
        )
        # ``status`` sozinho não basta: há portal que manda 1 para conta boa. A
        # mensagem não é repassada, porque costuma citar o MAC.
        if _flag(profile.get("blocked")) or (
            _number(profile.get("status"))
            and (profile.get("block_msg") or profile.get("msg"))
        ):
            raise AddonFetchError(REFUSED)
        return token

    def _session(self, deadline: float) -> tuple[str, str]:
        """``(endereço da API, token)``; faz o handshake se não há token.

        Um handshake por vez: em muitos portais o token novo derruba o
        anterior, e dois pedidos juntos ficariam se derrubando.
        """
        with self._lock:
            if self._token:
                return self._endpoints[0], self._token
            failure: AddonFetchError | None = None
            for endpoint in list(self._endpoints):
                try:
                    self._token = self._handshake(endpoint, deadline)
                except AddonFetchError as exc:
                    # Endereço errado responde 404 ou uma página; rede fora do
                    # ar ou bloqueada não melhora no próximo.
                    if exc.category not in _RENEWABLE and not (
                        exc.category.startswith("http_")
                    ):
                        raise
                    # O motivo mais útil vence: recusa, formato, código HTTP.
                    if (
                        failure is None
                        or failure.category.startswith("http_")
                        or exc.category == REFUSED
                    ):
                        failure = exc
                    continue
                self._endpoints.remove(endpoint)
                self._endpoints.insert(0, endpoint)
                return endpoint, self._token
            raise failure or AddonFetchError(INVALID)

    def _call(
        self,
        params: Mapping[str, str],
        pick: Callable[[Any], T],
        *,
        limit: int,
        deadline: float,
    ) -> Reply[T]:
        """Um pedido autenticado; token recusado é renovado uma vez."""
        renewed = False
        while True:
            endpoint, token = self._session(deadline)
            try:
                answer, size = self._get(
                    endpoint, token, params, limit=limit, deadline=deadline
                )
                return Reply(pick(answer), Secrets(self._account, token), size)
            except AddonFetchError as exc:
                if exc.category not in _RENEWABLE:
                    raise
                with self._lock:
                    # Outro pedido pode já ter renovado: o token dele fica.
                    if self._token == token:
                        self._token = ""
                if renewed:
                    raise
                renewed = True

    # -- conteúdo --------------------------------------------------------------

    def channels(
        self, key: str, *, max_items: int = 600_000, max_bytes: int = 256 * 1024 * 1024
    ) -> Iterator[dict[str, Any]]:
        """Canais do portal como itens da lista ``key``, página a página.

        Passar de ``max_items`` canais, de ``max_bytes`` somados ou do teto de
        páginas aborta a leitura: quem chama descarta o que já veio.
        """
        deadline = self._clock() + LOAD_SECONDS
        groups: dict[str, str] = {}
        genres = self._call(
            {"type": "itv", "action": "get_genres"},
            _genres,
            limit=_SMALL_BYTES,
            deadline=deadline,
        )
        for row in genres.value:
            name = genres.secrets.text(row.get("title"), 60)
            groups[str(row.get("id"))] = (
                _adult_group(name) if _flag(row.get("censored")) else name
            )
        seen: set[str] = set()
        received = 0
        left = max_bytes - genres.size
        for page in range(1, MAX_PAGES + 1):
            reply = self._call(
                {
                    "type": "itv",
                    "action": "get_ordered_list",
                    "genre": "*",
                    "fav": "0",
                    "sortby": "number",
                    "p": str(page),
                },
                _page,
                limit=max(0, min(_PAGE_BYTES, left)),
                deadline=deadline,
            )
            rows, total = reply.value
            left -= reply.size
            fresh = 0
            for row in rows:
                ref = _identifier(row.get("id")) if isinstance(row, dict) else ""
                if not ref or ref in seen:
                    continue
                if len(seen) >= max_items:
                    raise AddonFetchError("too_large")
                seen.add(ref)
                fresh += 1
                item = self._item(key, ref, row, groups, reply.secrets)
                if item is not None:
                    yield item
            received += len(rows)
            # Página vazia ou repetida (portal que ignora ``p``) é o fim, mesmo
            # que o total anunciado seja maior: ele conta canais escondidos.
            if not fresh or (total and received >= total):
                return
        raise AddonFetchError("too_large")

    @staticmethod
    def _item(
        key: str,
        ref: str,
        row: dict[str, Any],
        groups: Mapping[str, str],
        secrets: Secrets,
    ) -> dict[str, Any] | None:
        name = secrets.text(row.get("name"), 200)
        command = row.get("cmd")
        command = command.strip() if isinstance(command, str) else ""
        if not name or not 0 < len(command) <= _MAX_LINK or not _valid(command):
            return None
        group = groups.get(str(row.get("tv_genre_id")), "")
        if _flag(row.get("censored")):
            group = _adult_group(group)
        logo = row.get("logo")
        # Logo no host do portal, ou com MAC ou token, entregaria a credencial.
        if (
            not isinstance(logo, str)
            or len(logo) > _MAX_LINK
            or not _valid(logo)
            or secrets.reveals(logo)
        ):
            logo = ""
        return {
            "id": hashlib.sha256(f"stalker:{ref}".encode()).hexdigest()[:16],
            "kind": "tv",
            "name": name,
            "grp": group,
            "logo": logo,
            # O comando do canal, que só vira URL em :meth:`link`.
            "url": command,
            "headers": {},
            "series_id": "",
            "series": "",
            "season": None,
            "episode": None,
            # O ``c`` separa o número: ``guide_key`` apaga "720" e "1080" soltos.
            "tvg_id": secrets.text(row.get("xmltv_id"), 200) or f"portal.{key}c{ref}",
            "stream_ref": ref,
            "archive_days": 0,
        }

    def link(self, command: str) -> str:
        """O endereço do fluxo, novo a cada pedido."""
        return self._call(
            {
                "type": "itv",
                "action": "create_link",
                "cmd": command,
                "forced_storage": "undefined",
                "disable_ad": "0",
            },
            _link,
            limit=_SMALL_BYTES,
            deadline=self._clock() + LINK_SECONDS,
        ).value

    def has_guide(self) -> bool:
        """O portal tem programação de algum canal agora?"""
        return any(self._guide(1).value.values())

    def _guide(self, hours: int = GUIDE_HOURS) -> Reply[dict[str, Any]]:
        """Programação por id de canal; vazia se o portal não tem guia."""
        return self._call(
            {"type": "itv", "action": "get_epg_info", "period": str(hours)},
            _guide,
            limit=_GUIDE_BYTES,
            deadline=self._clock() + GUIDE_SECONDS,
        )

    def xmltv(self, channels: Iterable[tuple[str, str]]) -> bytes:
        """O guia em XMLTV para os canais ``(id no portal, id no guia)``."""
        data, secrets, _size = self._guide()
        lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<tv>"]
        done: set[str] = set()
        for ref, guide_id in channels:
            rows = data.get(ref)
            # Dois canais com o mesmo id de guia: a grade entra uma vez.
            if not isinstance(rows, list) or guide_id in done:
                continue
            done.add(guide_id)
            for row in rows:
                if isinstance(row, dict):
                    lines.extend(self._programme(guide_id, row, secrets))
        return "\n".join([*lines, "</tv>"]).encode("utf-8")

    @staticmethod
    def _programme(guide_id: str, row: dict[str, Any], secrets: Secrets) -> list[str]:
        # Só o horário em segundos: o de texto vem no fuso do portal.
        start = _number(row.get("start_timestamp"))
        stop = _number(row.get("stop_timestamp"))
        title = secrets.text(row.get("name"), 200)
        if not title or not 0 < start < stop < _MAX_EPOCH:
            return []
        description = secrets.text(row.get("descr"), 600)
        return [
            f"<programme start={quoteattr(_stamp(start))} "
            f"stop={quoteattr(_stamp(stop))} channel={quoteattr(guide_id)}>"
            f"<title>{escape(title)}</title><desc>{escape(description)}</desc>"
            "</programme>"
        ]


def _valid(text: str) -> bool:
    """Sem surrogate isolado: ``\\ud800`` no JSON não vira UTF-8."""
    return not re.search(r"[\ud800-\udfff]", text)


def _adult_group(name: str) -> str:
    if name.endswith(_ADULT_MARK):
        return name
    return f"{name} {_ADULT_MARK}".strip()


def _stamp(epoch: int) -> str:
    return time.strftime("%Y%m%d%H%M%S +0000", time.gmtime(epoch))
