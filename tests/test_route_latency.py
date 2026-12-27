"""OPS-05: p50/p95 por rota do Control Room e alerta de lentidão."""

from __future__ import annotations

import threading

import pytest

import control_room_server as crs
import route_latency


@pytest.mark.parametrize(
    ("path", "key"),
    [
        ("/api/channel-groups", "/api/channel-groups"),
        ("/api/channel-groups?category=esportes", "/api/channel-groups"),
        ("/api/vod/series/123/episodes", "/api/vod/series"),
        ("/api/catalog-v2/chunks/4692ea36-1cbb/7", "/api/catalog-v2/chunks"),
        ("/api/logo-proxy?url=https://l.test/a.png", "/api/logo-proxy"),
        ("/api/addons/a1b2", "/api/addons"),
        ("/", "/"),
    ],
)
def test_route_key_drops_the_variable_part(path: str, key: str) -> None:
    assert route_latency.route_key(path) == key


def test_parse_limits_keeps_only_valid_api_routes() -> None:
    assert route_latency.parse_limits(
        "/api/logo-proxy=900, /api/x=abc,/fora=10,/api/y=0,lixo,/api/state=250.5"
    ) == {"/api/logo-proxy": 900.0, "/api/state": 250.5}
    assert route_latency.parse_limits("") == {}


def test_snapshot_reports_percentiles_and_alerts_only_with_enough_samples() -> None:
    latency = route_latency.RouteLatency(window=100)
    for ms in range(1, 101):
        latency.record("/api/channel-groups?q=x", float(ms))
    for _ in range(5):
        latency.record("/api/logo-proxy?url=a", 9000.0)
    snapshot = latency.snapshot()
    rows = {row["route"]: row for row in snapshot["routes"]}
    groups = rows["/api/channel-groups"]
    assert groups["count"] == 100
    assert groups["p50_ms"] == 50.0 and groups["p95_ms"] == 95.0
    assert groups["max_ms"] == 100.0 and groups["limit_ms"] == 1500.0
    # Mais lenta primeiro; o proxy de logo tem p95 alto mas só 5 amostras.
    assert snapshot["routes"][0]["route"] == "/api/logo-proxy"
    assert snapshot["alerts"] == []

    for _ in range(route_latency.MIN_SAMPLES):
        latency.record("/api/logo-proxy?url=b", 3000.0)
    alerts = latency.snapshot()["alerts"]
    assert alerts == [
        {"route": "/api/logo-proxy", "p95_ms": 9000.0, "limit_ms": 2000.0, "count": 25}
    ]
    # Limite próprio troca o padrão; rota sem limite não alerta.
    custom = latency.snapshot({"/api/channel-groups": 90.0})
    assert [a["route"] for a in custom["alerts"]] == ["/api/channel-groups"]


def test_window_keeps_only_recent_samples_and_routes_are_capped() -> None:
    latency = route_latency.RouteLatency(window=3)
    for ms in (1000.0, 1000.0, 1.0, 1.0, 1.0):
        latency.record("/api/state", ms)
    assert latency.snapshot()["routes"][0]["max_ms"] == 1.0
    for n in range(route_latency.MAX_ROUTES + 5):
        latency.record(f"/api/r{chr(97 + n % 26)}{'x' * (n // 26)}", 1.0)
    routes = {row["route"] for row in latency.snapshot()["routes"]}
    assert len(routes) == route_latency.MAX_ROUTES + 1
    assert route_latency.OTHER_ROUTE in routes


def test_record_is_thread_safe() -> None:
    latency = route_latency.RouteLatency(window=10_000)

    def hammer() -> None:
        for _ in range(500):
            latency.record("/api/state", 1.0)

    threads = [threading.Thread(target=hammer) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert latency.snapshot()["routes"][0]["count"] == 4000


def test_operations_route_exposes_latency_and_env_limits(monkeypatch, tmp_path) -> None:
    from test_control_room_http_contracts import payload, request, server_for

    monkeypatch.setattr(crs, "ROOT", tmp_path)
    monkeypatch.setattr(crs, "shutil_which", lambda _binary: None)
    monkeypatch.setattr(crs, "_ROUTE_LATENCY", route_latency.RouteLatency())
    monkeypatch.setenv("STREAMWORKS_LATENCY_LIMITS", "/api/state=0.000001")
    with server_for() as (port, _store):
        for _ in range(route_latency.MIN_SAMPLES):
            request(port, "GET", "/api/state")
        data = payload(request(port, "GET", "/api/operations/overview")[2])
    latency = data["latency"]
    routes = {row["route"]: row for row in latency["routes"]}
    assert routes["/api/state"]["count"] == route_latency.MIN_SAMPLES
    assert routes["/api/state"]["limit_ms"] == 0.000001
    assert [alert["route"] for alert in latency["alerts"]] == ["/api/state"]
    assert latency["window"] == 512


def test_304_expires_with_its_duration():
    latency = route_latency.RouteLatency(window=2)
    latency.record("/api/categories", 10, 304)
    latency.record("/api/categories", 20, 200)
    assert latency.snapshot()["routes"][0]["count_304"] == 1
    latency.record("/api/categories", 30, 500)
    assert latency.snapshot()["routes"][0]["count_304"] == 0


def test_overview_counts_conditional_reads(tmp_path, monkeypatch):
    import http.client
    from contextlib import closing
    from test_control_room_http_contracts import payload, server_for

    monkeypatch.setattr(crs, "ROOT", tmp_path)
    monkeypatch.setattr(crs, "_ROUTE_LATENCY", route_latency.RouteLatency())
    with server_for() as (port, _):
        with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=3)) as conn:
            conn.request("GET", "/api/state")
            first = conn.getresponse()
            first.read()
            conn.request(
                "GET", "/api/state", headers={"If-None-Match": first.getheader("ETag")}
            )
            second = conn.getresponse()
            assert second.status == 304
            second.read()
            conn.request("GET", "/api/operations/overview")
            rows = payload(conn.getresponse().read())["latency"]["routes"]
    row = next(r for r in rows if r["route"] == "/api/state")
    assert (row["count"], row["count_304"]) == (2, 1)
