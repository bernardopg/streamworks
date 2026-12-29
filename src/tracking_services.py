"""Clientes HTTP do Trakt e do SIMKL (ADD-11).

Só a conversa com cada serviço: login por código de dispositivo, renovação,
scrobble e lista "para assistir". Conta, fila e rotas ficam em :mod:`tracking`.

Documentação oficial em que este módulo se baseia:

- Trakt: https://developer.trakt.tv/docs/authentication-oauth,
  https://developer.trakt.tv/docs/rate-limiting e
  https://trakt.docs.apiary.io/ (scrobble e códigos do login);
- SIMKL: https://api.simkl.org/api-reference/pin,
  https://api.simkl.org/conventions/headers,
  https://api.simkl.org/guides/scrobble e https://api.simkl.org/guides/sync.

O identificador do aplicativo vem da configuração do usuário. A falha sai como
:class:`ServiceError`, com categoria curta: nem a mensagem do serviço nem a URL
entram nela, porque as duas podem repetir uma credencial.
"""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

import addon_fetch
from addon_fetch import AddonFetchError

RESPONSE_MAX_BYTES = 8 * 1024 * 1024
TIMEOUT_SECONDS = 15.0
#: A partir daqui os dois serviços contam o título como assistido.
WATCHED_PERCENT = 80.0
WATCHLIST_MAX = 200
APP_NAME = "streamworks"
APP_VERSION = "1"

Exchange = Callable[..., tuple[int, Mapping[str, str], bytes]]

MESSAGES = {
    "timeout": "o serviço não respondeu a tempo",
    "network": "não foi possível conectar ao serviço",
    "too_large": "a resposta do serviço passou do limite de tamanho",
    "invalid": "o serviço respondeu algo que não é o esperado",
    "rate_limit": "o serviço pediu para esperar antes de tentar de novo",
    "auth": "a autorização venceu ou foi retirada: conecte de novo",
    "app": "o serviço recusou o identificador do aplicativo",
    "unavailable": "o serviço está fora do ar",
    "paused": "a conta está pausada",
    "refused": "o serviço recusou o pedido",
}


class ServiceError(Exception):
    """``category`` é segura para log e API; ``retry`` diz se vale repetir."""

    def __init__(
        self,
        category: str,
        *,
        retry: bool = False,
        retry_after: int = 0,
        uncertain: bool = False,
    ) -> None:
        super().__init__(category)
        self.category = category
        self.retry = retry
        self.retry_after = retry_after
        #: O pedido saiu e a resposta não veio: pode ter sido processado.
        self.uncertain = uncertain


def message(category: str) -> str:
    return MESSAGES.get(category, MESSAGES["refused"])


@dataclass(frozen=True)
class Tokens:
    access: str
    refresh: str = ""
    #: Segundos até vencer; 0 quando o serviço não informa.
    expires_in: int = 0


@dataclass(frozen=True)
class DeviceCode:
    device_code: str
    user_code: str
    verification_url: str
    expires_in: int
    interval: int


def _text(value: object, limit: int = 4096) -> str:
    if not isinstance(value, str) or not value or len(value) > limit:
        return ""
    # Vai para cabeçalho HTTP e para a tela: só ASCII imprimível.
    return value if value.isascii() and value.isprintable() else ""


def _seconds(value: object, default: int, limit: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return int(value) if 0 < value <= limit else default


def _retry_after(headers: Mapping[str, str]) -> int:
    raw = headers.get("retry-after", "")
    return min(int(raw), 24 * 3600) if raw.isdigit() and len(raw) < 9 else 60


def _title_row(kind: str, item: object) -> dict[str, Any] | None:
    if not isinstance(item, dict) or not isinstance(item.get("title"), str):
        return None
    raw_ids = item.get("ids")
    ids = raw_ids if isinstance(raw_ids, dict) else {}
    imdb = str(ids.get("imdb") or "")
    tmdb = str(ids.get("tmdb") or "")
    year = item.get("year")
    return {
        "kind": kind,
        "title": item["title"][:200],
        "year": year if type(year) is int else None,
        "imdb": imdb if re.fullmatch(r"tt\d{5,12}", imdb) else "",
        "tmdb": int(tmdb) if tmdb.isdigit() and len(tmdb) < 10 else None,
    }


def _rows(kind: str, field: str, body: object) -> list[dict[str, Any]]:
    if not isinstance(body, list):
        return []
    found = (
        _title_row(kind, entry.get(field)) for entry in body if isinstance(entry, dict)
    )
    return [row for row in found if row is not None]


class _Service(ABC):
    id = ""
    name = ""
    #: Chaves de :mod:`secret_store`; só a primeira é obrigatória.
    keys: tuple[str, ...] = ()
    site = ""

    def __init__(
        self,
        credential: Callable[[str], str],
        *,
        exchange: Exchange = addon_fetch.exchange,
    ) -> None:
        self._credential = credential
        self._exchange = exchange

    @property
    def client_id(self) -> str:
        return self._credential(self.keys[0])

    def _call(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str],
        payload: Mapping[str, Any] | None = None,
        body_matters: bool = True,
    ) -> tuple[int, Mapping[str, str], Any]:
        body = None if payload is None else json.dumps(payload).encode()
        try:
            status, received, raw = self._exchange(
                method,
                url,
                headers={"Content-Type": "application/json", **headers},
                body=body,
                limit=RESPONSE_MAX_BYTES,
                timeout=TIMEOUT_SECONDS,
            )
        except AddonFetchError as exc:
            if 200 <= exc.status < 300 and not body_matters:
                # Aceito; só o corpo, que não muda nada aqui, veio ruim.
                return exc.status, {}, None
            category = exc.category if exc.category in MESSAGES else "network"
            raise ServiceError(
                category, retry=True, uncertain=exc.sent and not exc.status
            ) from exc
        try:
            return status, received, json.loads(raw) if raw else None
        except (ValueError, RecursionError):
            return status, received, None

    def _check(self, status: int, headers: Mapping[str, str]) -> None:
        if 200 <= status < 300:
            return
        if status == 429:
            raise ServiceError(
                "rate_limit", retry=True, retry_after=_retry_after(headers)
            )
        if status >= 500:
            # 504: o pedido passou do gateway deles e a resposta não voltou.
            raise ServiceError("unavailable", retry=True, uncertain=status == 504)
        if status == 401:
            raise ServiceError("auth")
        if status == 403:
            raise ServiceError("app")
        raise ServiceError("refused")

    def _verification_url(self, value: object) -> str:
        """O link que a pessoa abre: só ``https`` e só do próprio serviço."""
        text = _text(value, 300)
        try:
            parsed = urlsplit(text)
        except ValueError:
            return f"https://{self.site}/"
        host = (parsed.hostname or "").lower()
        if parsed.scheme == "https" and (
            host == self.site or host.endswith("." + self.site)
        ):
            return text
        return f"https://{self.site}/"

    def _device_code(self, body: Any, device_code: str) -> DeviceCode:
        user_code = _text(body.get("user_code"), 32)
        if not device_code or not user_code:
            raise ServiceError("invalid")
        return DeviceCode(
            device_code=device_code,
            user_code=user_code,
            verification_url=self._verification_url(
                body.get("verification_uri") or body.get("verification_url")
            ),
            expires_in=_seconds(body.get("expires_in"), 600, 3600),
            interval=_seconds(body.get("interval"), 5, 60),
        )

    # O contrato de cada serviço.

    @abstractmethod
    def start_login(self) -> DeviceCode:
        """Pede o código que a pessoa digita no site do serviço."""

    @abstractmethod
    def poll(self, code: DeviceCode) -> tuple[str, Tokens | None]:
        """``(pending | slow_down | denied | expired | ok, tokens)``."""

    @abstractmethod
    def refresh(self, refresh_token: str) -> Tokens:
        """Troca o ``refresh_token`` por tokens novos."""

    @abstractmethod
    def identity(self, token: str) -> str:
        """Id da conta que não muda com o nome; vazio se a resposta não o traz."""

    @abstractmethod
    def scrobble(self, token: str, action: str, title: Mapping[str, Any]) -> None:
        """Envia ``start``, ``pause`` ou ``stop`` de um título identificado."""

    @abstractmethod
    def watchlist(self, token: str, check: Callable[[], None]) -> list[dict[str, Any]]:
        """Títulos marcados para assistir; ``check`` roda antes de cada pedido."""


def _tokens(body: Any) -> Tokens:
    access = _text(body.get("access_token")) if isinstance(body, dict) else ""
    if not access:
        raise ServiceError("invalid")
    return Tokens(
        access=access,
        refresh=_text(body.get("refresh_token")),
        expires_in=_seconds(body.get("expires_in"), 0, 10 * 365 * 24 * 3600),
    )


class Trakt(_Service):
    id = "trakt"
    name = "Trakt"
    keys = ("TRAKT_CLIENT_ID", "TRAKT_CLIENT_SECRET")
    site = "trakt.tv"
    api = "https://api.trakt.tv"
    #: O login tem host próprio desde a documentação nova.
    auth = "https://auth.trakt.tv"

    _POLL = {
        400: "pending",
        404: "expired",
        409: "expired",
        410: "expired",
        418: "denied",
        429: "slow_down",
    }

    def _headers(self, token: str = "") -> dict[str, str]:
        return {
            "trakt-api-version": "2",
            "trakt-api-key": self.client_id,
            **({"Authorization": f"Bearer {token}"} if token else {}),
        }

    def _app(self) -> dict[str, str]:
        secret = self._credential("TRAKT_CLIENT_SECRET")
        return {
            "client_id": self.client_id,
            # Aplicativo novo pode não ter segredo: nesse caso o campo não vai.
            **({"client_secret": secret} if secret else {}),
        }

    def start_login(self) -> DeviceCode:
        status, headers, body = self._call(
            "POST",
            f"{self.auth}/oauth/device/code",
            headers=self._headers(),
            payload={"client_id": self.client_id},
        )
        if status in {400, 401, 404}:
            raise ServiceError("app")
        self._check(status, headers)
        if not isinstance(body, dict):
            raise ServiceError("invalid")
        return self._device_code(body, _text(body.get("device_code")))

    def poll(self, code: DeviceCode) -> tuple[str, Tokens | None]:
        status, headers, body = self._call(
            "POST",
            f"{self.auth}/oauth/device/token",
            headers=self._headers(),
            payload={"code": code.device_code, **self._app()},
        )
        if status in self._POLL:
            return self._POLL[status], None
        if status == 401:
            raise ServiceError("app")
        self._check(status, headers)
        return "ok", _tokens(body)

    def refresh(self, refresh_token: str) -> Tokens:
        status, headers, body = self._call(
            "POST",
            f"{self.auth}/oauth/token",
            headers=self._headers(),
            payload={
                "refresh_token": refresh_token,
                **self._app(),
                "redirect_uri": "urn:ietf:wg:oauth:2.0:oob",
                "grant_type": "refresh_token",
            },
        )
        if status in {400, 401, 403}:
            raise ServiceError("auth")
        self._check(status, headers)
        return _tokens(body)

    def identity(self, token: str) -> str:
        status, headers, body = self._call(
            "GET", f"{self.api}/users/settings", headers=self._headers(token)
        )
        self._check(status, headers)
        # O ``slug`` vem do nome da pessoa e muda com ele: só o ``uuid`` serve.
        user = body.get("user") if isinstance(body, dict) else None
        ids = user.get("ids") if isinstance(user, dict) else None
        return _text(ids.get("uuid"), 100) if isinstance(ids, dict) else ""

    def scrobble(self, token: str, action: str, title: Mapping[str, Any]) -> None:
        ids = title["ids"]
        payload: dict[str, Any] = {"progress": title["progress"]}
        if title["kind"] == "movie":
            payload["movie"] = {"ids": ids}
        else:
            payload["show"] = {"ids": ids}
            payload["episode"] = {
                "season": title["season"],
                "number": title["episode"],
            }
        status, headers, _body = self._call(
            "POST",
            f"{self.api}/scrobble/{action}",
            headers=self._headers(token),
            payload=payload,
            body_matters=False,
        )
        # 409: este título acabou de ser marcado. Já está lá.
        if status != 409:
            self._check(status, headers)

    def watchlist(self, token: str, check: Callable[[], None]) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        for kind, group, field in (
            ("movie", "movies", "movie"),
            ("series", "shows", "show"),
        ):
            check()
            status, headers, body = self._call(
                "GET",
                f"{self.api}/sync/watchlist/{group}?page=1&limit=100",
                headers=self._headers(token),
            )
            self._check(status, headers)
            if not isinstance(body, list):
                raise ServiceError("invalid")
            found += _rows(kind, field, body)
        return found[:WATCHLIST_MAX]


class Simkl(_Service):
    """SIMKL pelo fluxo de PIN (V1).

    O V2 existe e é o recomendado, mas o V1 é o que não pede segredo do
    aplicativo e está descrito por inteiro. O token dele dura anos e não tem
    renovação: quando o serviço o recusa, a pessoa conecta de novo.
    """

    id = "simkl"
    name = "SIMKL"
    keys = ("SIMKL_CLIENT_ID",)
    site = "simkl.com"
    api = "https://api.simkl.com"

    def _url(self, path: str) -> str:
        query = urlencode(
            {
                "client_id": self.client_id,
                "app-name": APP_NAME,
                "app-version": APP_VERSION,
            }
        )
        return f"{self.api}{path}?{query}"

    def _headers(self, token: str = "") -> dict[str, str]:
        return {
            "simkl-api-key": self.client_id,
            **({"Authorization": f"Bearer {token}"} if token else {}),
        }

    def start_login(self) -> DeviceCode:
        status, headers, body = self._call(
            "GET", self._url("/oauth/pin"), headers=self._headers()
        )
        if status in {400, 401, 404, 412}:
            raise ServiceError("app")
        self._check(status, headers)
        if not isinstance(body, dict):
            raise ServiceError("invalid")
        # ``device_code`` é um valor fixo no V1: quem identifica é o PIN.
        return self._device_code(body, _text(body.get("user_code"), 32))

    def poll(self, code: DeviceCode) -> tuple[str, Tokens | None]:
        status, headers, body = self._call(
            "GET",
            self._url(f"/oauth/pin/{quote(code.device_code, safe='')}"),
            headers=self._headers(),
        )
        if status == 429:
            return "slow_down", None
        if status in {404, 410}:
            return "expired", None
        self._check(status, headers)
        if not isinstance(body, dict):
            raise ServiceError("invalid", retry=True)
        if body.get("result") != "OK":
            return "pending", None
        return "ok", _tokens(body)

    def refresh(self, refresh_token: str) -> Tokens:
        raise ServiceError("auth")

    def identity(self, token: str) -> str:
        status, headers, body = self._call(
            "POST",
            self._url("/users/settings"),
            headers=self._headers(token),
            payload={},
        )
        self._check(status, headers)
        account = body.get("account") if isinstance(body, dict) else None
        found = account.get("id") if isinstance(account, dict) else None
        return str(found) if type(found) is int and found > 0 else ""

    def scrobble(self, token: str, action: str, title: Mapping[str, Any]) -> None:
        payload: dict[str, Any] = {"progress": title["progress"]}
        if title["kind"] == "movie":
            payload["movie"] = {"ids": title["ids"]}
        else:
            payload["show"] = {"ids": title["ids"]}
            payload["episode"] = {
                "season": title["season"],
                "number": title["episode"],
            }
        status, headers, body = self._call(
            "POST",
            self._url(f"/scrobble/{action}"),
            headers=self._headers(token),
            payload=payload,
            body_matters=False,
        )
        if status == 409:
            return
        if status == 400 and "RATE_LIMIT" in json.dumps(body):
            # Trava de 20 s por usuário, que chega como 400.
            raise ServiceError("rate_limit", retry=True, retry_after=20)
        self._check(status, headers)

    def watchlist(self, token: str, check: Callable[[], None]) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        for kind, group, field in (
            ("movie", "movies", "movie"),
            ("series", "shows", "show"),
            ("series", "anime", "show"),
        ):
            check()
            status, headers, body = self._call(
                "GET",
                self._url(f"/sync/all-items/{group}/plantowatch"),
                headers=self._headers(token),
            )
            self._check(status, headers)
            # Lista vazia volta como ``null``.
            if body is not None and not isinstance(body, dict):
                raise ServiceError("invalid")
            found += _rows(kind, field, (body or {}).get(group))
        return found[:WATCHLIST_MAX]


SERVICES: tuple[type[_Service], ...] = (Trakt, Simkl)
