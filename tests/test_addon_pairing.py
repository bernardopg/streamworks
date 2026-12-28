"""ADD-05: instalar addon na TV por código. Tudo sintético, sem rede."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import addon_fetch
import addon_hub
import addon_pairing as ap
import control_room_server as crs
import device_tokens
import pytest
from addon_contract import AddonContractError
from addon_registry import AddonNeedsConfiguration, AddonRegistry
from test_addons import BASE, SECRET, FakeNet, manifest
from test_control_room_http_contracts import request, server_for

URL = f"{BASE}/manifest.json"


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def desk(clock: Clock) -> ap.PairingDesk:
    return ap.PairingDesk(clock=clock)


def accept(_url: object) -> tuple[str, dict[str, Any]]:
    return BASE, manifest()


def refuse(_url: object) -> tuple[str, dict[str, Any]]:
    raise AddonContractError("addon ruim")


def rejected(status: int, call: Callable[[], object]) -> ap.PairingError:
    with pytest.raises(ap.PairingError) as caught:
        call()
    assert caught.value.status == status
    return caught.value


def wrong_code(code: str) -> str:
    return code[:-1] + ("2" if code[-1] != "2" else "3")


def test_url_reaches_only_the_tv_and_the_sender_sees_the_result(desk) -> None:
    pair = desk.start()
    ticket = pair["ticket"]
    assert len(pair["code"]) == 6 and set(pair["code"]) <= set(ap.ALPHABET)
    assert pair["expires_in"] == 300
    assert desk.status(ticket=ticket) == {
        "status": "waiting",
        "expires_in": 300,
        "addon": None,
        "error": "",
    }
    typed = f" {pair['code'][:3].lower()}-{pair['code'][3:]} "
    sent = desk.send(typed, URL, accept)
    assert sent["addon"]["name"] == "Addon Sintético" and SECRET not in json.dumps(sent)

    # A TV pode repetir a consulta; quem enviou não recebe a URL.
    for _ in range(2):
        assert desk.status(ticket=ticket)["url"] == URL
    sender = desk.status(receipt=sent["receipt"])
    assert sender["status"] == "received" and "url" not in sender

    assert desk.finish(ticket, True, "ignorado") == {"status": "installed"}
    assert desk.status(receipt=sent["receipt"])["status"] == "installed"
    final = desk.status(ticket=ticket)
    assert final["error"] == "" and "url" not in final
    assert SECRET not in repr(desk._open)
    rejected(409, lambda: desk.finish(ticket, True, None))


def test_code_is_single_use_and_opens_nothing_else(desk) -> None:
    pair = desk.start()
    code = pair["code"]
    # O código não serve de bilhete nem de recibo.
    assert desk.status(ticket=code, receipt=code)["status"] == "expired"
    rejected(409, lambda: desk.finish(code, True, None))
    desk.send(code, URL, accept)
    rejected(404, lambda: desk.send(code, URL, accept))


@pytest.mark.parametrize("secret", [None, "", 7, "outro", "\ud800"])
def test_unknown_secret_reads_as_expired(desk, secret) -> None:
    desk.start()
    # Recibo vazio de quem ainda não recebeu envio não pode casar com "".
    assert desk.status(ticket=secret, receipt=secret) == {
        "status": "expired",
        "expires_in": 0,
        "addon": None,
        "error": "",
    }


def test_code_and_delivery_expire(desk, clock) -> None:
    pair = desk.start()
    clock.now += ap.CODE_SECONDS
    rejected(404, lambda: desk.send(pair["code"], URL, accept))
    assert desk.status(ticket=pair["ticket"])["status"] == "expired"

    pair = desk.start()
    clock.now += ap.CODE_SECONDS - 1
    desk.send(pair["code"], URL, accept)
    clock.now += ap.DELIVERY_SECONDS - 1
    assert desk.status(ticket=pair["ticket"])["url"] == URL
    # Terminar no último segundo ainda deixa o resultado visível.
    desk.finish(pair["ticket"], True, None)
    clock.now += ap.RESULT_SECONDS - 1
    assert desk.status(ticket=pair["ticket"])["status"] == "installed"
    clock.now += 1
    assert desk.status(ticket=pair["ticket"])["status"] == "expired"
    assert desk._open == []


def test_wrong_codes_lock_every_sender_until_the_window_passes(desk, clock) -> None:
    pair = desk.start()
    for guess in [None, "", "\ud800", *[wrong_code(pair["code"])] * 7]:
        rejected(404, lambda guess=guess: desk.send(guess, URL, accept))
        clock.now += 1
    # Nem o código certo passa durante o bloqueio, e nada é buscado.
    locked = rejected(429, lambda: desk.send(pair["code"], URL, pytest.fail))
    assert locked.retry_in == 290
    clock.now += locked.retry_in
    pair = desk.start()  # o código antigo venceu durante o bloqueio
    assert desk.send(pair["code"], URL, accept)["status"] == "received"


def test_bad_url_keeps_the_code_until_the_fifth_refusal(desk) -> None:
    pair = desk.start()
    for _ in range(ap.MAX_SENDS_PER_CODE - 1):
        with pytest.raises(AddonContractError):
            desk.send(pair["code"], URL, refuse)
        assert desk.status(ticket=pair["ticket"])["status"] == "waiting"
    with pytest.raises(AddonContractError):
        desk.send(pair["code"], URL, refuse)
    assert desk.status(ticket=pair["ticket"])["status"] == "expired"


def test_code_changes_while_the_manifest_is_fetched(desk, clock) -> None:
    def during(action: Callable[[], object]) -> Callable:
        def inspect(url: object) -> tuple[str, dict[str, Any]]:
            action()
            return accept(url)

        return inspect

    # Dois envios juntos: vale o que terminou antes.
    pair = desk.start()
    code = pair["code"]
    race = during(lambda: desk.send(code, URL, accept))
    rejected(404, lambda: desk.send(code, "outra", race))
    assert desk.status(ticket=pair["ticket"])["url"] == URL
    # O código venceu no meio da busca.
    late = desk.start()
    expire = during(lambda: setattr(clock, "now", clock.now + ap.CODE_SECONDS))
    rejected(404, lambda: desk.send(late["code"], URL, expire))


def test_simultaneous_sends_respect_the_limit(desk) -> None:
    pair = desk.start()
    limit = ap.MAX_SENDS_PER_CODE
    inside = threading.Barrier(limit + 1)
    release = threading.Event()

    def inspect(url: object) -> tuple[str, dict[str, Any]]:
        inside.wait(5)
        release.wait(5)
        return accept(url) if url == URL else refuse(url)

    urls = [*["ruim"] * (limit - 1), URL]
    with ThreadPoolExecutor(limit) as pool:
        sends = [pool.submit(desk.send, pair["code"], url, inspect) for url in urls]
        try:
            inside.wait(5)  # as cinco inspeções estão no ar
            for _ in range(2):  # o excesso não chega a inspecionar
                excess = rejected(
                    429, lambda: desk.send(pair["code"], URL, pytest.fail)
                )
                assert excess.retry_in == ap.POLL_SECONDS
        finally:
            release.set()
        for send in sends[:-1]:
            with pytest.raises(AddonContractError):
                send.result(5)
        assert sends[-1].result(5)["status"] == "received"
    assert desk.status(ticket=pair["ticket"])["url"] == URL


def test_refusals_keep_the_code_while_a_good_send_is_in_flight(desk) -> None:
    pair = desk.start()

    def refusals_first(url: object) -> tuple[str, dict[str, Any]]:
        for _ in range(ap.MAX_SENDS_PER_CODE - 1):
            with pytest.raises(AddonContractError):
                desk.send(pair["code"], URL, refuse)
        return accept(url)

    assert desk.send(pair["code"], URL, refusals_first)["status"] == "received"


def test_unexpected_failure_also_counts_as_a_refusal(desk) -> None:
    pair = desk.start()

    def crash(_url: object) -> tuple[str, dict[str, Any]]:
        raise OSError("disco")

    for _ in range(ap.MAX_SENDS_PER_CODE):
        with pytest.raises(OSError, match="disco"):
            desk.send(pair["code"], URL, crash)
    assert desk.status(ticket=pair["ticket"])["status"] == "expired"


def test_late_refusal_does_not_drop_a_delivered_url(desk) -> None:
    pair = desk.start()
    code = pair["code"]
    for _ in range(ap.MAX_SENDS_PER_CODE - 2):
        with pytest.raises(AddonContractError):
            desk.send(code, URL, refuse)

    def refuse_after_other_send(url: object) -> tuple[str, dict[str, Any]]:
        desk.send(code, URL, accept)
        return refuse(url)

    with pytest.raises(AddonContractError):
        desk.send(code, URL, refuse_after_other_send)
    assert desk.status(ticket=pair["ticket"])["url"] == URL


def test_finish_cancels_or_reports_the_failure(desk) -> None:
    pair = desk.start()
    rejected(409, lambda: desk.finish(pair["ticket"], True, None))
    assert desk.finish(pair["ticket"], False, "saiu") == {"status": "cancelled"}
    rejected(404, lambda: desk.send(pair["code"], URL, accept))

    for error, shown in [("sem\n espaço " + "x" * 300, 200), (None, 0)]:
        pair = desk.start()
        desk.send(pair["code"], URL, accept)
        assert desk.finish(pair["ticket"], False, error) == {"status": "failed"}
        message = desk.status(ticket=pair["ticket"])["error"]
        assert len(message) == shown and "\n" not in message


def test_open_codes_are_unique_and_limited(clock) -> None:
    codes = iter(["AAAAAA", "AAAAAA", "BBBBBB"])
    desk = ap.PairingDesk(clock=clock, make_code=lambda: next(codes))
    assert [desk.start()["code"] for _ in range(2)] == ["AAAAAA", "BBBBBB"]

    desk = ap.PairingDesk(clock=clock)
    for _ in range(ap.MAX_OPEN):
        desk.start()
    assert rejected(429, desk.start).retry_in == ap.CODE_SECONDS
    clock.now += ap.CODE_SECONDS
    assert desk.start()["code"]


@pytest.mark.parametrize(
    ("configured", "host", "proto", "base"),
    [
        ("https://hub.exemplo.invalid/app/", "x", "", "https://hub.exemplo.invalid"),
        ("", "192.168.0.10:8472", "", "http://192.168.0.10:8472"),
        ("hub", "hub.exemplo.invalid", "https", "https://hub.exemplo.invalid"),
        ("", "127.0.0.1:8472", "", None),
        ("", "[::1]:8472", "", None),
        ("", "localhost:8472", "", None),
        ("", "", "", None),
    ],
)
def test_page_url(configured, host, proto, base) -> None:
    url = ap.page_url("KTR4X9", configured=configured, host=host, proto=proto)
    assert url == (f"{base}/app/#/addon-code/KTR4X9" if base else "")


def test_handle_post_translates_refusals(desk) -> None:
    def post(path: str, payload: object, inspect=accept) -> ap.Response:
        return ap.handle_post(desk, inspect, path, payload, page=lambda _code: "")

    assert post(ap.START_PATH, [])[0] == 400
    status, pair = post(ap.START_PATH, {})
    assert status == 200 and pair["ok"] is True and pair["page_url"] == ""
    body = {"code": pair["code"], "url": URL}

    def configure(_url: object) -> tuple[str, dict[str, Any]]:
        raise AddonNeedsConfiguration(f"{BASE}/configure")

    status, answer = post(ap.SEND_PATH, body, configure)
    assert status == 200 and answer["ok"] is False
    assert answer["configure_url"] == f"{BASE}/configure"
    assert post(ap.SEND_PATH, body, refuse) == (
        400,
        {"ok": False, "error": "addon ruim"},
    )
    status, answer = post(ap.FINISH_PATH, {"ticket": "x"})
    assert status == 409 and "retry_in" not in answer
    for _ in range(ap.MAX_WRONG_CODES):
        assert post(ap.SEND_PATH, {"code": "x", "url": URL})[0] == 404
    status, answer = post(ap.SEND_PATH, body)
    assert status == 429 and 0 < answer["retry_in"] <= 300


@pytest.fixture
def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple]:
    net = FakeNet()
    net.add(BASE, manifest())
    monkeypatch.setattr(crs, "DATA_DIR", tmp_path)
    monkeypatch.setattr(crs, "_ADDON_PAIRING", ap.PairingDesk())
    monkeypatch.delenv("STREAMWORKS_HUB_URL", raising=False)
    registry = AddonRegistry(tmp_path, fetch=net)
    hub = addon_hub.AddonHub(registry, fetch=net)
    monkeypatch.setattr(crs, "_ADDON_HUB", (tmp_path, hub))
    _, tv = device_tokens.create(tmp_path, "tv")
    _, phone = device_tokens.create(tmp_path, "celular", ("catalog", "addons"))
    with server_for() as (port, _store):
        yield port, tv, phone, registry
    hub.close()


def test_routes_credentials_and_silence_in_logs(server, monkeypatch, capfd) -> None:
    port, tv, phone, registry = server
    monkeypatch.setattr(crs, "_log_requests_enabled", lambda: True)

    def post(path: str, body: dict, **auth: Any) -> tuple[int, dict]:
        status, headers, data = request(port, "POST", path, body, **auth)
        if status == 200:
            assert headers["Cache-Control"] == "no-store"
        return status, json.loads(data)

    for path in ap.DEVICE_SCOPES:
        assert post(path, {})[0] == 401
    status, pair = post(ap.START_PATH, {}, bearer=tv)
    assert status == 200 and pair["page_url"] == ""  # loopback não vai para o QR
    ticket = {"ticket": pair["ticket"]}
    body = {"code": pair["code"], "url": URL}
    # Ver o código na tela não basta: enviar exige a permissão de instalar.
    assert post(ap.SEND_PATH, body)[0] == 401
    assert post(ap.SEND_PATH, body, bearer=tv)[0] == 401
    assert post(ap.STATUS_PATH, ticket, bearer=tv)[1]["status"] == "waiting"

    status, sent = post(ap.SEND_PATH, body, bearer=phone)
    assert status == 200
    # O servidor só entrega: nada foi instalado no registro dele.
    assert registry.all() == []
    assert post(ap.STATUS_PATH, ticket, bearer=tv)[1]["url"] == URL
    done = {**ticket, "installed": True}
    assert post(ap.FINISH_PATH, done, bearer=tv)[1]["status"] == "installed"
    receipt = {"receipt": sent["receipt"]}
    assert post(ap.STATUS_PATH, receipt, token=True)[1]["status"] == "installed"

    logged = "".join(capfd.readouterr())
    for secret in (pair["code"], pair["ticket"], sent["receipt"], SECRET):
        assert secret not in logged
        for path in crs.DATA_DIR.rglob("*"):
            assert not path.is_file() or secret.encode() not in path.read_bytes()


def test_lone_surrogate_never_changes_the_pairing(server) -> None:
    port, tv, phone, registry = server
    bad = f"{BASE}-ruim"
    registry._fetch.add(bad, manifest(name="Lua \ud800"))

    def post(path: str, body: dict, bearer: str = tv) -> tuple[int, dict]:
        status, _, data = request(port, "POST", path, body, bearer=bearer)
        return status, json.loads(data)

    pair = post(ap.START_PATH, {})[1]
    ticket = {"ticket": pair["ticket"]}
    for url in (f"{bad}/manifest.json", f"{BASE}/\ud800"):
        status, answer = post(ap.SEND_PATH, {"code": pair["code"], "url": url}, phone)
        assert status == 400 and answer["ok"] is False
        status, answer = post(ap.STATUS_PATH, ticket)
        assert status == 200 and answer["status"] == "waiting"
    # A instalação comum usa a mesma conferência.
    assert post("/api/addons", {"url": bad}, phone)[0] == 400
    assert registry.all() == []

    sent = post(ap.SEND_PATH, {"code": pair["code"], "url": URL}, phone)
    assert sent[0] == 200
    failed = {**ticket, "installed": False}
    assert post(ap.FINISH_PATH, {**failed, "error": "sem \ud800"})[0] == 400
    status, answer = post(ap.STATUS_PATH, ticket)
    assert status == 200 and answer["url"] == URL
    assert post(ap.FINISH_PATH, {**failed, "error": "sem espaço 📺"})[0] == 200
    status, answer = post(ap.STATUS_PATH, {"receipt": sent[1]["receipt"]}, phone)
    assert (status, answer["status"]) == (200, "failed")
    assert answer["error"] == "sem espaço 📺"


def test_oversized_body_is_refused(server) -> None:
    port, tv, *_ = server
    raw = b"x" * (ap.MAX_BODY_BYTES + 1)
    status, _, data = request(port, "POST", ap.START_PATH, bearer=tv, raw=raw)
    assert status == 413 and json.loads(data)["error"] == "corpo grande demais"


def test_hub_address_goes_to_the_qr(server, monkeypatch) -> None:
    port, tv, *_ = server
    monkeypatch.setenv("STREAMWORKS_HUB_URL", "https://hub.exemplo.invalid")
    pair = json.loads(request(port, "POST", ap.START_PATH, {}, bearer=tv)[2])
    assert pair["page_url"] == (
        f"https://hub.exemplo.invalid/app/#/addon-code/{pair['code']}"
    )


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1/manifest.json",
        "https://192.168.0.1/manifest.json",
        "https://169.254.169.254/manifest.json",
        "http://1.1.1.1/manifest.json",
        "file:///etc/passwd",
        "internal://lista/0123456789",
    ],
)
def test_send_uses_the_ssrf_guard_of_the_installation(tmp_path, desk, url) -> None:
    # Busca de verdade: a guarda recusa antes de abrir conexão.
    registry = AddonRegistry(tmp_path, fetch=addon_fetch.fetch)
    pair = desk.start()
    with pytest.raises(AddonContractError, match="bloqueado|https://"):
        desk.send(pair["code"], url, registry.inspect)
    assert desk.status(ticket=pair["ticket"])["status"] == "waiting"


def test_gateway_forwards_exactly_these_routes() -> None:
    caddy = (Path(crs.ROOT) / "deploy/docker/Caddyfile").read_text(encoding="utf-8")
    block = caddy[caddy.index("@device_addons {") : caddy.index("handle @device_add")]
    forwarded = {
        word.removeprefix("/catalog") for word in block.split() if "addons/pair" in word
    }
    assert forwarded == set(ap.DEVICE_SCOPES)
