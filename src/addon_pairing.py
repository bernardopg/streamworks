"""Instalação de addon na TV por código curto (ADD-05).

A TV pede um código e o mostra. Quem tem permissão de gestão (Hub, PWA ou
celular) envia a URL do addon por esse código, e a TV a busca com o bilhete
que só ela recebeu. O servidor só leva a URL de um lado ao outro: quem instala
é a TV.

O que segura o código curto:

- vale 5 minutos e um envio aceito, e só serve para enviar: consultar exige o
  bilhete (TV) ou o recibo (quem enviou), de 256 bits;
- códigos errados contam juntos para todos os clientes; passado o limite,
  ninguém envia até a janela terminar, então trocar de cliente não ajuda;
- a URL passa pela validação de rede e de manifesto da instalação comum
  (:meth:`addon_registry.AddonRegistry.inspect`) antes de chegar à TV.

Tudo fica na memória do processo: a URL pode levar token e não vai para disco
nem log. Reiniciar o servidor invalida os códigos abertos.
"""

from __future__ import annotations

import ipaddress
import math
import secrets
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from http import HTTPStatus
from typing import Any
from urllib.parse import urlsplit

import addon_contract
from addon_contract import AddonContractError
from addon_registry import AddonNeedsConfiguration

START_PATH = "/api/addons/pair"
STATUS_PATH = "/api/addons/pair/status"
SEND_PATH = "/api/addons/pair/send"
FINISH_PATH = "/api/addons/pair/finish"
#: Escopo que o aparelho precisa em cada rota. Receber não altera o servidor;
#: enviar exige a mesma permissão de instalar.
DEVICE_SCOPES = {
    START_PATH: "catalog",
    STATUS_PATH: "catalog",
    FINISH_PATH: "catalog",
    SEND_PATH: "addons",
}
#: O corpo leva no máximo um código e uma URL de 4096 caracteres.
MAX_BODY_BYTES = 16_384

#: Sem 0/O, 1/I/L, que se confundem na tela da TV, e sem vogais.
ALPHABET = "23456789BCDFGHJKMNPQRSTVWXZ"
CODE_LENGTH = 6
CODE_SECONDS = 300
#: Depois do envio: prazo para a TV buscar a URL e responder.
DELIVERY_SECONDS = 300
#: O resultado fica visível a quem enviou por pelo menos este tempo.
RESULT_SECONDS = 60
POLL_SECONDS = 3
MAX_OPEN = 32
MAX_WRONG_CODES = 10
WRONG_CODE_WINDOW_SECONDS = 300
MAX_SENDS_PER_CODE = 5
MAX_ERROR_LENGTH = 200

_ADDON_FIELDS = ("id", "name", "version", "description", "logo")
#: A mesma mensagem para código errado, usado e vencido: não diz qual existe.
_BAD_CODE = "código inválido ou vencido: confira na TV ou peça outro"

Response = tuple[int, dict[str, Any]]
#: ``url -> (base, manifesto)``, ou :class:`AddonContractError`.
Inspector = Callable[[object], tuple[str, dict[str, Any]]]


class PairingError(Exception):
    """Pedido recusado; ``retry_in`` acompanha o bloqueio temporário."""

    def __init__(self, status: int, message: str, retry_in: int = 0) -> None:
        super().__init__(message)
        self.status = status
        self.retry_in = retry_in


@dataclass(eq=False)
class _Pairing:
    code: str
    ticket: str
    expires: float
    receipt: str = ""
    status: str = "waiting"
    #: Envios reservados, e quantos deles já terminaram em recusa.
    sends: int = 0
    refusals: int = 0
    url: str = ""
    addon: dict[str, Any] | None = None
    error: str = ""


def new_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))


def new_secret() -> str:
    return secrets.token_urlsafe(32)


def normalize_code(value: object) -> str:
    """O que a pessoa digitou, sem espaço nem hífen e em maiúsculas."""
    text = value if isinstance(value, str) else ""
    return "".join(text.replace("-", " ").split()).upper()


def _same(left: str, right: str) -> bool:
    # ``surrogatepass``: JSON aceita "\ud800", que o UTF-8 estrito recusa.
    return secrets.compare_digest(
        left.encode("utf-8", "surrogatepass"), right.encode("utf-8", "surrogatepass")
    )


class PairingDesk:
    """Códigos abertos do processo. Seguro entre threads."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        make_code: Callable[[], str] = new_code,
        make_secret: Callable[[], str] = new_secret,
    ) -> None:
        self._clock = clock
        self._make_code = make_code
        self._make_secret = make_secret
        self._lock = threading.Lock()
        self._open: list[_Pairing] = []
        self._wrong: deque[float] = deque()

    def _live(self) -> list[_Pairing]:
        """Descarta os vencidos e devolve os demais. Chamar com a trava."""
        now = self._clock()
        self._open = [item for item in self._open if item.expires > now]
        return self._open

    def _left(self, item: _Pairing) -> int:
        return max(0, math.ceil(item.expires - self._clock()))

    def start(self) -> dict[str, Any]:
        with self._lock:
            live = self._live()
            if len(live) >= MAX_OPEN:
                raise PairingError(
                    HTTPStatus.TOO_MANY_REQUESTS,
                    "há códigos demais abertos: tente de novo em instantes",
                    min(self._left(item) for item in live),
                )
            used = {item.code for item in live}
            code = self._make_code()
            while code in used:
                code = self._make_code()
            item = _Pairing(code, self._make_secret(), self._clock() + CODE_SECONDS)
            live.append(item)
            return {
                "code": code,
                "ticket": item.ticket,
                "expires_in": self._left(item),
                "poll_seconds": POLL_SECONDS,
            }

    def _claim(self, code: str) -> _Pairing:
        """Confere o código e reserva um envio, ou conta o código errado.

        A reserva sai sob a trava, antes da inspeção: envios simultâneos não
        passam do limite por código.
        """
        with self._lock:
            now = self._clock()
            while self._wrong and self._wrong[0] <= now - WRONG_CODE_WINDOW_SECONDS:
                self._wrong.popleft()
            if len(self._wrong) >= MAX_WRONG_CODES:
                raise PairingError(
                    HTTPStatus.TOO_MANY_REQUESTS,
                    "códigos errados demais: aguarde alguns minutos",
                    math.ceil(self._wrong[0] + WRONG_CODE_WINDOW_SECONDS - now),
                )
            found = None
            for item in self._live():
                if item.status == "waiting" and _same(item.code, code):
                    found = item
            if found is None:
                self._wrong.append(now)
                raise PairingError(HTTPStatus.NOT_FOUND, _BAD_CODE)
            if found.sends >= MAX_SENDS_PER_CODE:
                raise PairingError(
                    HTTPStatus.TOO_MANY_REQUESTS,
                    "há envios demais com este código: aguarde o resultado deles",
                    POLL_SECONDS,
                )
            found.sends += 1
            return found

    def _refused(self, item: _Pairing) -> None:
        """Descarta o código quando todos os envios dele terminaram em recusa.

        Conta só as recusas concluídas: um envio bom ainda em inspeção não
        perde o código por causa dos outros.
        """
        with self._lock:
            item.refusals += 1
            if item.refusals >= MAX_SENDS_PER_CODE and item.status == "waiting":
                self._open = [other for other in self._open if other is not item]

    def send(self, code: object, url: object, inspect: Inspector) -> dict[str, Any]:
        item = self._claim(normalize_code(code))
        try:
            # Fora da trava: a busca do manifesto pode levar segundos.
            base_url, manifest = inspect(url)
        except Exception:
            # Falha inesperada também gasta o envio; sem contá-la, o código
            # ficaria preso no limite sem nunca ser descartado.
            self._refused(item)
            raise
        with self._lock:
            # Durante a busca o código pode ter vencido ou sido usado.
            if item not in self._live() or item.status != "waiting":
                raise PairingError(HTTPStatus.NOT_FOUND, _BAD_CODE)
            item.status = "received"
            item.receipt = self._make_secret()
            item.url = addon_contract.manifest_url(base_url)
            item.addon = {name: manifest.get(name) or "" for name in _ADDON_FIELDS}
            item.expires = self._clock() + DELIVERY_SECONDS
            return {
                "status": item.status,
                "receipt": item.receipt,
                "expires_in": self._left(item),
                "poll_seconds": POLL_SECONDS,
                "addon": item.addon,
            }

    def _find(self, field: str, secret: object) -> _Pairing | None:
        if not isinstance(secret, str) or not secret:
            return None
        found = None
        for item in self._live():
            if _same(getattr(item, field), secret):
                found = item
        return found

    def status(self, *, ticket: object = None, receipt: object = None) -> dict:
        """Estado para a TV (``ticket``) ou para quem enviou (``receipt``)."""
        with self._lock:
            owner = self._find("ticket", ticket)
            item = owner or self._find("receipt", receipt)
            if item is None:
                return {
                    "status": "expired",
                    "expires_in": 0,
                    "addon": None,
                    "error": "",
                }
            body = {
                "status": item.status,
                "expires_in": self._left(item),
                "addon": item.addon,
                "error": item.error,
            }
            if owner and item.status == "received":
                body["url"] = item.url
            return body

    def finish(self, ticket: object, installed: bool, error: object) -> dict[str, Any]:
        with self._lock:
            item = self._find("ticket", ticket)
            if item is None or item.status not in {"waiting", "received"}:
                raise PairingError(
                    HTTPStatus.CONFLICT, "este código já terminou ou venceu"
                )
            if item.status == "waiting":
                if installed:
                    raise PairingError(
                        HTTPStatus.CONFLICT, "nenhum addon foi enviado por este código"
                    )
                item.status = "cancelled"
            else:
                if not installed and isinstance(error, str):
                    if not addon_contract.encodable(error):
                        raise PairingError(
                            HTTPStatus.BAD_REQUEST, "motivo com caractere inválido"
                        )
                    item.error = " ".join(error.split())[:MAX_ERROR_LENGTH]
                item.status = "installed" if installed else "failed"
            item.url = ""
            item.expires = max(item.expires, self._clock() + RESULT_SECONDS)
            return {"status": item.status}


def page_url(code: str, *, configured: str, host: str, proto: str) -> str:
    """Endereço da PWA com o código, para o QR; vazio quando não se sabe.

    ``configured`` é o ``STREAMWORKS_HUB_URL`` do dono. Sem ele vale o ``Host``
    do pedido, já conferido pelo servidor, a não ser o de loopback: é o que o
    gateway repassa, e não serve em outro aparelho.
    """
    base = configured.strip().rstrip("/").removesuffix("/app")
    if not base.startswith(("http://", "https://")):
        name = (urlsplit(f"//{host}").hostname or "").lower()
        try:
            local = ipaddress.ip_address(name).is_loopback
        except ValueError:
            local = name in {"", "localhost"}
        if local:
            return ""
        base = f"{'https' if proto == 'https' else 'http'}://{host}"
    return f"{base}/app/#/addon-code/{code}"


def handle_post(
    desk: PairingDesk,
    inspect: Inspector,
    path: str,
    payload: object,
    *,
    page: Callable[[str], str],
) -> Response:
    """Rotas ``/api/addons/pair*``. A credencial já foi conferida."""
    if not isinstance(payload, dict):
        return HTTPStatus.BAD_REQUEST, {"ok": False, "error": "corpo inválido"}
    try:
        if path == START_PATH:
            body = desk.start()
            body["page_url"] = page(body["code"])
        elif path == STATUS_PATH:
            body = desk.status(
                ticket=payload.get("ticket"), receipt=payload.get("receipt")
            )
        elif path == SEND_PATH:
            body = desk.send(payload.get("code"), payload.get("url"), inspect)
        else:
            body = desk.finish(
                payload.get("ticket"),
                payload.get("installed") is True,
                payload.get("error"),
            )
    except AddonNeedsConfiguration as exc:
        # Como na instalação: o app abre a página e espera a URL nova.
        return HTTPStatus.OK, {
            "ok": False,
            "error": str(exc),
            "configure_url": exc.configure_url,
        }
    except AddonContractError as exc:
        return HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)}
    except PairingError as exc:
        refusal: dict[str, Any] = {"ok": False, "error": str(exc)}
        if exc.retry_in:
            refusal["retry_in"] = exc.retry_in
        return exc.status, refusal
    return HTTPStatus.OK, {"ok": True, **body}
