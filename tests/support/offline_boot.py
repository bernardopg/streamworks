"""Sobe um módulo do projeto (``modulo.main()``) sem alcançar a rede externa.

Uso: ``python offline_boot.py <modulo> [argumentos]``, com ``src/`` e
``tools/ci`` no ``PYTHONPATH``. O serviço externo que ``OFFLINE_REDIRECTS``
lista (``{"https://api.telegram.org": "http://127.0.0.1:…"}``) vai para o
servidor falso; qualquer outro endereço falha como um DNS fora do ar. O
``sitecustomize`` da raiz de teste liga a trava em todo Python que o job abre.
"""

import importlib
import json
import os
import socket
import sys
import urllib.request

LOCAL = {"", "127.0.0.1", "::1", "localhost", "0.0.0.0", None}
REDIRECTS = json.loads(os.environ.get("OFFLINE_REDIRECTS", "{}"))

_getaddrinfo = socket.getaddrinfo
_connect = socket.socket.connect
_sendto = socket.socket.sendto
_urlopen = urllib.request.urlopen


def getaddrinfo(host, *args, **kwargs):
    name = host.decode() if isinstance(host, bytes) else host
    if name not in LOCAL:
        raise socket.gaierror(socket.EAI_NONAME, "sem rede no teste")
    return _getaddrinfo(host, *args, **kwargs)


def connect(self, address):
    if isinstance(address, tuple) and address[0] not in LOCAL:
        raise OSError("sem rede no teste")
    return _connect(self, address)


def sendto(self, data, *args):
    if isinstance(args[-1], tuple) and args[-1][0] not in LOCAL:
        raise OSError("sem rede no teste")
    return _sendto(self, data, *args)


def urlopen(request, *args, **kwargs):
    if isinstance(request, str):
        request = urllib.request.Request(request)
    for real, fake in REDIRECTS.items():
        if request.full_url.startswith(real):
            request.full_url = fake + request.full_url.removeprefix(real)
    return _urlopen(request, *args, **kwargs)


def install():
    # Antes de importar o projeto: ``from urllib.request import urlopen``.
    socket.getaddrinfo = getaddrinfo
    socket.socket.connect = connect
    socket.socket.sendto = sendto
    urllib.request.urlopen = urlopen


def main():
    name = sys.argv[1]
    if name == "control_room_server":
        # Estes clientes não passam pelo ``urlopen``.
        import remote_servers
        import tracking_services

        tracking = REDIRECTS.get("https://api.trakt.tv", "")
        for service in (tracking_services.Trakt, tracking_services.Simkl):
            service.api = tracking
        tracking_services.Trakt.auth = tracking
        remote_servers.RemoteServers.__init__.__kwdefaults__["plex_tv"] = REDIRECTS.get(
            "https://plex.tv", ""
        )
    sys.argv = [name, *sys.argv[2:]]
    raise SystemExit(importlib.import_module(name).main())


if __name__ == "__main__":
    main()
