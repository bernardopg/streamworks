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

import contextlib
import hashlib
import html
import io
import json
import re
import threading
import time
import unicodedata
from collections import deque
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
SHORT_TOKEN = "portal_short_token"
#: O motivo mais útil vence quando vários endereços da API falham.
_REASONS = (INVALID, SHORT_TOKEN, REFUSED)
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
#: Token menor que isto é recusado: tirá-lo dos textos apagaria pedaço de nome.
MIN_TOKEN = 8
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


def _plain(text: str) -> str:
    """Uma decodificação de ``%xx`` e de entidades, sem disfarce de Unicode.

    Letra larga (``ＡＢ``) vira a comum e o caractere invisível sai: na tela o
    texto seria lido como a credencial.
    """
    folded = unicodedata.normalize("NFKC", html.unescape(unquote(text)))
    visible = "".join(
        ch
        for ch in folded
        if ch.isspace() or unicodedata.category(ch) not in {"Cf", "Cc", "Cs"}
    )
    return " ".join(visible.split())


def _decoded(text: str) -> str | None:
    """``text`` decodificado até não mudar mais; ``None`` se não acaba."""
    for _pass in range(_MAX_PASSES):
        plain = _plain(text)
        if plain == text:
            return text
        text = plain
    return None


def _hosts(portal: str) -> set[str]:
    """O host do portal como foi escrito e nas duas formas de um nome IDN."""
    host = urlsplit(portal).hostname or ""
    forms = {host}
    for convert in (
        lambda: host.encode("idna").decode("ascii"),
        lambda: host.encode("ascii").decode("idna"),
    ):
        with contextlib.suppress(UnicodeError):
            forms.add(convert())
    return {form for form in forms if form}


# Portal que cola HTML ou propaganda com link no nome do canal.
# Só etiqueta conhecida: "Jornal <Um>" é título.
_MARKUP_RE = re.compile(
    r"</?(?:a|b|br|center|div|em|font|h[1-6]|i|iframe|img|p|script|span|strong|style"
    r"|svg|u)\b[^<>]*>|\bhttps?://\S*",
    re.IGNORECASE,
)


class Secrets:
    """O que não pode aparecer em texto nenhum: MAC, host do portal e tokens."""

    def __init__(self, account: str, *tokens: str) -> None:
        portal, _, address = account.partition("#mac=")
        # Todo separador que ``normalize_mac`` ignora, em qualquer posição.
        digits = re.sub(r"[^0-9A-Za-z]", "", address)
        found = [r"(?:[\s:.+-]|%3A|%20|%2D|%2E)*".join(map(re.escape, digits))]
        for host in _hosts(portal):
            secret = re.escape(host)
            # Host de rede local sem ponto ("nas") apagaria pedaço de palavra.
            found.append(
                secret
                if "." in host or len(host) >= MIN_TOKEN
                else rf"(?<![^\W_]){secret}(?![^\W_])"
            )
        for token in tokens:
            forms = {token, _decoded(token) or token, quote(token, safe="")}
            found.extend(re.escape(form) for form in forms)
        self._pattern = re.compile("|".join(found), re.IGNORECASE)

    def text(self, value: object, limit: int) -> str:
        """Texto do portal sem as credenciais (há portal que põe o MAC no nome).

        O filtro só para quando nada mais muda: quem lê adiante decodifica as
        entidades de novo, e ``&amp;#58;`` viraria ``:`` depois de conferido.
        O corte é conferido também: ele pode deixar no fim um host que antes
        era começo de palavra.
        """
        text = value[:_MAX_TEXT] if isinstance(value, str) else ""
        # Surrogate isolado (``\\ud800`` no JSON) não cabe em UTF-8.
        text = re.sub(r"[\ud800-\udfff]", " ", text)
        for _pass in range(_MAX_PASSES):
            clean = addon_contract.clean_text(text, _MAX_TEXT)
            clean = _MARKUP_RE.sub(" ", self._pattern.sub("", clean))
            clean = addon_contract.clean_text(clean, _MAX_TEXT)
            if clean != text:
                text = clean
            elif self.reveals(text):
                # Só está à mostra decodificado: o texto passa a ser esse.
                text = self._pattern.sub("", _decoded(text) or "")
            elif len(text) > limit:
                text = text[:limit].strip()
            else:
                return text
        return ""

    def reveals(self, value: str) -> bool:
        """O texto leva uma credencial, mesmo codificada (entidade ou ``%xx``)?"""
        text = value
        for _pass in range(_MAX_PASSES):
            if self._pattern.search(text):
                return True
            plain = _plain(text)
            if plain == text:
                return False
            text = plain
        return True


class Budget:
    """Bytes que uma operação ainda pode receber do portal, renovações inclusas."""

    def __init__(self, left: int) -> None:
        self.left = left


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
        #: Os últimos tokens: um portal pode repetir o que acabou de trocar.
        self._tokens: deque[str] = deque(maxlen=8)

    # -- pedidos ---------------------------------------------------------------

    def _get(
        self,
        endpoint: str,
        token: str,
        params: Mapping[str, str],
        *,
        limit: int,
        budget: Budget,
        deadline: float,
    ) -> Any:
        """O ``js`` de uma resposta do portal.

        Toda resposta sai do ``budget``, também a que será descartada.
        """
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
                limit=max(0, min(limit, budget.left)),
                timeout=min(REQUEST_SECONDS, remaining),
                headers=headers,
            )
        except AddonFetchError as exc:
            if exc.category in {"http_401", "http_403"}:
                raise AddonFetchError(REFUSED) from exc
            raise
        finally:
            budget.left -= body.tell()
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
        return payload["js"]

    def _handshake(self, endpoint: str, budget: Budget, deadline: float) -> str:
        """Token novo, já ativado pelo perfil."""
        answer = _object(
            self._get(
                endpoint,
                "",
                {"type": "stb", "action": "handshake", "token": ""},
                limit=_SMALL_BYTES,
                budget=budget,
                deadline=deadline,
            )
        )
        token = answer.get("token")
        # O token vai num cabeçalho: nada de quebra de linha.
        if not isinstance(token, str) or not _TOKEN_RE.fullmatch(token):
            raise AddonFetchError(INVALID)
        if len(_decoded(token) or "") < MIN_TOKEN:
            raise AddonFetchError(SHORT_TOKEN)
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
                budget=budget,
                deadline=deadline,
            )
        )
        # ``status`` sozinho não basta: há portal que manda 1 para conta boa. A
        # mensagem não é repassada, porque costuma citar o MAC.
        if _flag(profile.get("blocked")) or (
            _number(profile.get("status"))
            and (profile.get("block_msg") or profile.get("msg"))
        ):
            raise AddonFetchError(REFUSED)
        return token

    def _session(self, budget: Budget, deadline: float) -> tuple[str, str]:
        """``(endereço da API, token)``; faz o handshake se não há token.

        Um handshake por vez: em muitos portais o token novo derruba o
        anterior, e dois pedidos juntos ficariam se derrubando.
        """
        # A vez também tem prazo: outra carga pode estar no meio de um handshake.
        if not self._lock.acquire(timeout=max(deadline - self._clock(), 0)):
            raise AddonFetchError("timeout")
        try:
            if self._token:
                return self._endpoints[0], self._token
            failure: AddonFetchError | None = None
            for endpoint in list(self._endpoints):
                try:
                    self._token = self._handshake(endpoint, budget, deadline)
                except AddonFetchError as exc:
                    # Endereço errado responde 404 ou uma página; rede fora do
                    # ar ou bloqueada não melhora no próximo.
                    if exc.category not in _REASONS and not (
                        exc.category.startswith("http_")
                    ):
                        raise
                    if failure is None or _rank(exc) > _rank(failure):
                        failure = exc
                    continue
                self._tokens.append(self._token)
                self._endpoints.remove(endpoint)
                self._endpoints.insert(0, endpoint)
                return endpoint, self._token
            raise failure or AddonFetchError(INVALID)
        finally:
            self._lock.release()

    def _call(
        self,
        params: Mapping[str, str],
        pick: Callable[[Any], T],
        *,
        limit: int,
        budget: Budget,
        deadline: float,
    ) -> Reply[T]:
        """Um pedido autenticado; token recusado é renovado uma vez."""
        renewed = False
        while True:
            endpoint, token = self._session(budget, deadline)
            try:
                answer = self._get(
                    endpoint,
                    token,
                    params,
                    limit=limit,
                    budget=budget,
                    deadline=deadline,
                )
                secrets = Secrets(self._account, token, *self._tokens)
                return Reply(pick(answer), secrets)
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
        budget = Budget(max_bytes)
        groups: dict[str, str] = {}
        genres = self._call(
            {"type": "itv", "action": "get_genres"},
            _genres,
            limit=_SMALL_BYTES,
            budget=budget,
            deadline=deadline,
        )
        for row in genres.value:
            name = genres.secrets.text(row.get("title"), 60)
            groups[str(row.get("id"))] = (
                _adult_group(name) if _flag(row.get("censored")) else name
            )
        seen: set[str] = set()
        received = 0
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
                limit=_PAGE_BYTES,
                budget=budget,
                deadline=deadline,
            )
            rows, total = reply.value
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
        if (
            not name
            or not 0 < len(command) <= _MAX_LINK
            or not addon_contract.encodable(command)
        ):
            return None
        group = groups.get(str(row.get("tv_genre_id")), "")
        if _flag(row.get("censored")):
            group = _adult_group(group)
        logo = row.get("logo")
        # Logo no host do portal, ou com MAC ou token, entregaria a credencial.
        if (
            not isinstance(logo, str)
            or len(logo) > _MAX_LINK
            or not addon_contract.encodable(logo)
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
            budget=Budget(_SMALL_BYTES),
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
            budget=Budget(_GUIDE_BYTES),
            deadline=self._clock() + GUIDE_SECONDS,
        )

    def xmltv(self, channels: Iterable[tuple[str, str]]) -> bytes:
        """O guia em XMLTV para os canais ``(id no portal, id no guia)``."""
        data, secrets = self._guide()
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


def _rank(failure: AddonFetchError) -> int:
    """Código HTTP vale menos que qualquer resposta do portal."""
    category = failure.category
    return _REASONS.index(category) if category in _REASONS else -1


def _adult_group(name: str) -> str:
    if name.endswith(_ADULT_MARK):
        return name
    return f"{name} {_ADULT_MARK}".strip()


def _stamp(epoch: int) -> str:
    return time.strftime("%Y%m%d%H%M%S +0000", time.gmtime(epoch))
