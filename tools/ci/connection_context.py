#!/usr/bin/env python3
"""Contexto de conexão do run: VPN, egress, rede, DNS e proxy.

Coletado uma vez no início de cada run (full e daily) e embutido no run-state
(``connection``), no histórico de performance (benchmark) e na notificação
Telegram de início. Best-effort: qualquer sonda que falha vira campo ausente,
nunca exceção — o run não pode falhar por causa do diagnóstico.

Roda dentro do container (network: host), então interface/podemos ver o túnel
do host e o IP público reflete a VPN ativa no momento da coleta.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _run(cmd: list[str], timeout: int = 6) -> str:
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def _egress_info() -> dict[str, Any]:
    """IP público + geolocalização + flag de exit Mullvad (endpoint gratuito)."""
    # Três tentativas: na full 5f9f2154 (2026-09-30), logo após recriar os
    # containers, uma única resposta não-JSON virou "VPN inativa" e a full
    # rodou com 32 workers em vez dos 56 calibrados para o túnel.
    raw = ""
    data = None
    for attempt in range(3):
        if attempt:
            time.sleep(2 * attempt)
        raw = _run(
            ["curl", "-sS", "--max-time", "8", "https://am.i.mullvad.net/json"],
            timeout=10,
        )
        try:
            data = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            data = None
        if isinstance(data, dict):
            break
    if not raw:
        # Fallback legado do runner: só o IP.
        ip = _run(["curl", "-sS", "--max-time", "5", "ifconfig.me"])
        return {"ip": ip or None, "source": "ifconfig.me"}
    if not isinstance(data, dict):
        return {"source": "am.i.mullvad.net", "parse_error": True}
    return {
        "ip": data.get("ip"),
        "country": data.get("country"),
        "city": data.get("city"),
        "organization": data.get("organization"),
        "asn_organization": data.get("asn_organization"),
        "mullvad_exit_ip": bool(data.get("mullvad_exit_ip")),
        "ipv6": data.get("ipv6"),
        "source": "am.i.mullvad.net",
    }


def _vpn_info() -> dict[str, Any]:
    route = _run(["ip", "route", "get", "1.1.1.1"])
    iface = None
    tokens = route.split()
    for index, part in enumerate(tokens):
        if part == "dev" and index + 1 < len(tokens):
            iface = tokens[index + 1]
            break
    if not iface:
        # Containers frequentemente não têm o binário `ip`; /proc/net/route
        # expõe a rota default (destination 00000000) do netns compartilhado.
        try:
            for line in (
                Path("/proc/net/route").read_text(encoding="utf-8").splitlines()[1:]
            ):
                fields = line.split()
                if len(fields) > 1 and fields[1] == "00000000":
                    iface = fields[0]
                    break
        except OSError:
            pass
    info: dict[str, Any] = {
        "default_interface": iface,
        "tunnel_interface": bool(iface)
        and any(marker in (iface or "") for marker in ("mullvad", "wg", "tun")),
    }
    # CLI do Mullvad existe no host; dentro do container normalmente não há.
    status = _run(["mullvad", "status", "--location"], timeout=4) or _run(
        ["mullvad", "status"], timeout=4
    )
    connected = False
    if status:
        first_line = status.splitlines()[0].strip().lower()
        connected = first_line.startswith("connected")
        info["client"] = "mullvad"
        info["client_connected"] = connected
        info["client_status"] = " ".join(status.split())[:200]
    elif info["tunnel_interface"]:
        info["client"] = "wireguard/tun"
        info["client_connected"] = True
    else:
        info["client"] = (
            "mullvad"
            if Path("/usr/bin/mullvad").exists()
            or Path("/usr/local/bin/mullvad").exists()
            else None
        )
        info["client_connected"] = False
    info["active"] = bool(connected or info["tunnel_interface"])
    return info


def _dns_info() -> dict[str, Any]:
    nameservers: list[str] = []
    try:
        for line in Path("/etc/resolv.conf").read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("nameserver "):
                nameservers.append(line.split(maxsplit=1)[1])
    except OSError:
        pass
    info: dict[str, Any] = {
        "resolv_conf": nameservers,
        "iptv_nameservers_env": os.environ.get("IPTV_DNS_NAMESERVERS") or None,
    }
    # Unbound do compose (172.28.0.53) responde pelo container? Marca presença.
    probe = _run(
        [
            "python3",
            "-c",
            (
                "import socket;s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);"
                "s.settimeout(2);"
                "s.sendto(b'\\x00\\x00\\x01\\x00\\x00\\x01\\x00\\x00\\x00\\x00\\x00\\x00\\x00',"
                '("172.28.0.53",53));'
                "print('ok' if s.recvfrom(512)[0] else 'empty')"
            ),
        ],
        timeout=5,
    )
    info["unbound"] = probe == "ok"
    return info


def _proxy_info() -> dict[str, Any]:
    def _brief(value: str | None) -> str | None:
        if not value:
            return None
        # Não vaza credenciais, caminhos nem query strings.
        candidate = value if "://" in value else f"//{value}"
        parsed = urlsplit(candidate)
        host = parsed.hostname
        if not host:
            return None
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        try:
            port = parsed.port
        except ValueError:
            port = None
        authority = f"{host}:{port}" if port is not None else host
        return f"{parsed.scheme}://{authority}" if parsed.scheme else authority

    all_proxy = os.environ.get("ALL_PROXY") or os.environ.get("all_proxy")
    info: dict[str, Any] = {
        "http_proxy": _brief(
            os.environ.get("HTTP_PROXY") or os.environ.get("http_proxy")
        ),
        "https_proxy": _brief(
            os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
        ),
        "all_proxy": _brief(all_proxy),
        "no_proxy": os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or None,
    }
    if all_proxy and "9050" in all_proxy:
        info["tor_socks"] = True
        probe = _run(
            [
                "curl",
                "-sS",
                "--max-time",
                "4",
                "--socks5-hostname",
                "127.0.0.1:9050",
                "https://check.torproject.org/api/ip",
            ],
            timeout=6,
        )
        info["tor_reachable"] = bool(probe)
    else:
        info["tor_socks"] = False
    return info


def collect() -> dict[str, Any]:
    egress = _egress_info()
    vpn = _vpn_info()
    context: dict[str, Any] = {
        "schema": "streamworks-connection-context/v1",
        "collected_at": _now_iso(),
        "run_id": os.environ.get("STREAMWORKS_RUN_ID") or None,
        "run_kind": os.environ.get("STREAMWORKS_RUN_KIND") or None,
        "preset": os.environ.get("STREAMWORKS_RUN_PRESET") or None,
        "egress": egress,
        "vpn": vpn,
        "dns": _dns_info(),
        "proxy": _proxy_info(),
        "hostname": os.uname().nodename,
    }
    context["summary"] = summarize(context)
    return context


def summarize(context: dict[str, Any]) -> str:
    """Linha humana para a notificação Telegram."""
    egress = context.get("egress") or {}
    vpn = context.get("vpn") or {}
    proxy = context.get("proxy") or {}
    if vpn.get("client") == "mullvad" and not vpn.get("active"):
        vpn_label = "Mullvad DESLIGADA"
    elif (
        egress.get("mullvad_exit_ip")
        or vpn.get("client") == "mullvad"
        and vpn.get("active")
    ):
        relay = vpn.get("client_status") or "conectado"
        vpn_label = f"Mullvad ON ({relay})"[:80]
    elif vpn.get("tunnel_interface"):
        vpn_label = f"Túnel ativo ({vpn.get('default_interface')})"
    else:
        vpn_label = "VPN desligada (egress direto)"
    location = " / ".join(
        str(part) for part in (egress.get("city"), egress.get("country")) if part
    )
    org = egress.get("organization") or egress.get("asn_organization") or "?"
    proxy_label = proxy.get("all_proxy") or proxy.get("http_proxy")
    parts = [
        f"VPN: {vpn_label}",
        f"Egress: {egress.get('ip') or '?'} ({location or '?'}, {org})",
        f"Rede: {vpn.get('default_interface') or '?'}",
        f"DNS: {', '.join((context.get('dns') or {}).get('resolv_conf') or ['?'])}",
    ]
    if proxy_label:
        parts.append(f"Proxy: {proxy_label}")
    return " · ".join(parts)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="grava o JSON neste caminho")
    parser.add_argument(
        "--format",
        choices=("json", "text"),
        default="json",
        help="saída: json completo ou linha-resumo para Telegram",
    )
    args = parser.parse_args()
    context = collect()
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(context, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    if args.format == "text":
        print(context.get("summary") or "")
    else:
        print(json.dumps(context, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
