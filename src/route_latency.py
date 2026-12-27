"""Latência por rota do Control Room, em memória (OPS-05).

A demora de 150 s do proxy de logo no primeiro acesso (2026-12-09) só
apareceu porque o log de requisições estava ligado à mão. Cada requisição
``/api/`` já vira um evento com a duração (``iptv_events``), mas nada o
agregava. Aqui cada rota guarda as últimas ``window`` durações; o resumo dá
p50, p95 e máximo, e marca alerta quando o p95 de uma rota vigiada passa do
limite dela.

O estado é do processo: reinício zera a janela, o que é o certo para um
número que descreve o agora.
"""

from __future__ import annotations

import math
import re
import threading
from collections import deque
from collections.abc import Mapping

#: Rotas vigiadas e o limite do p95 em milissegundos. O proxy de logo chegou
#: a 150 s; a busca de grupos responde em menos de 1 s com o índice carregado.
DEFAULT_LIMITS: dict[str, float] = {
    "/api/logo-proxy": 2000.0,
    "/api/channel-groups": 1500.0,
}
#: Abaixo disto o p95 não quer dizer nada e o alerta não dispara.
MIN_SAMPLES = 20
MAX_ROUTES = 64
OTHER_ROUTE = "/api/(outras)"
# Segmento que é nome de rota: letras, com sufixo de versão ("catalog-v2").
# Identificador (hash, número, "a1b2") encerra a rota.
_WORD_RE = re.compile(r"^[a-z][a-z._-]{0,31}(?:-v\d+)?$")


def route_key(path: str) -> str:
    """Rota sem a parte variável: ``/api/vod/series/123/episodes`` vira
    ``/api/vod/series``. Até três segmentos, e só segmentos que são palavra."""
    parts = [part for part in path.split("?", 1)[0].split("/") if part]
    kept: list[str] = []
    for part in parts[:3]:
        if not _WORD_RE.match(part):
            break
        kept.append(part)
    return "/" + "/".join(kept) if kept else "/"


def parse_limits(text: str) -> dict[str, float]:
    """``/api/logo-proxy=2000,/api/channel-groups=1500``; item inválido sai."""
    limits: dict[str, float] = {}
    for item in text.split(","):
        route, _, value = item.strip().partition("=")
        try:
            limit = float(value)
        except ValueError:
            continue
        if route.startswith("/api/") and limit > 0:
            limits[route] = limit
    return limits


def _percentile(sorted_values: list[float], fraction: float) -> float:
    """Percentil por posição mais próxima (nearest-rank)."""
    rank = max(1, math.ceil(fraction * len(sorted_values)))
    return sorted_values[rank - 1]


class RouteLatency:
    """Janela das últimas durações por rota."""

    def __init__(self, window: int = 512) -> None:
        self._window = window
        self._lock = threading.Lock()
        self._routes: dict[str, deque[tuple[float, bool]]] = {}

    def record(self, path: str, duration_ms: float, status: int = 0) -> None:
        key = route_key(path)
        with self._lock:
            samples = self._routes.get(key)
            if samples is None:
                if len(self._routes) >= MAX_ROUTES:
                    key = OTHER_ROUTE
                    samples = self._routes.get(key)
                if samples is None:
                    samples = deque(maxlen=self._window)
                    self._routes[key] = samples
            samples.append((float(duration_ms), status == 304))

    def snapshot(self, limits: Mapping[str, float] | None = None) -> dict[str, object]:
        """Resumo por rota (mais lenta primeiro) e os alertas de p95."""
        limits = DEFAULT_LIMITS if limits is None else limits
        with self._lock:
            copies = {route: list(values) for route, values in self._routes.items()}
        routes: list[dict[str, object]] = []
        alerts: list[dict[str, object]] = []
        # Rota só existe depois da primeira amostra: a lista nunca é vazia.
        for route, samples in copies.items():
            values = sorted(ms for ms, _ in samples)
            p95 = _percentile(values, 0.95)
            limit = limits.get(route)
            row: dict[str, object] = {
                "route": route,
                "count": len(values),
                "count_304": sum(hit for _, hit in samples),
                "p50_ms": round(_percentile(values, 0.5), 1),
                "p95_ms": round(p95, 1),
                "max_ms": round(values[-1], 1),
                "limit_ms": limit,
            }
            routes.append(row)
            if limit is not None and len(values) >= MIN_SAMPLES and p95 > limit:
                alerts.append(
                    {
                        "route": route,
                        "p95_ms": round(p95, 1),
                        "limit_ms": limit,
                        "count": len(values),
                    }
                )
        routes.sort(key=lambda row: -float(str(row["p95_ms"])))
        return {
            "window": self._window,
            "min_samples": MIN_SAMPLES,
            "routes": routes,
            "alerts": alerts,
        }
