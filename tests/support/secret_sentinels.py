"""Valores sentinela e a busca deles em qualquer texto que o sistema produz."""

from __future__ import annotations

import base64
import hashlib
from urllib.parse import unquote_to_bytes


class Sentinels:
    """Um valor por lugar que guarda credencial: ``nome -> miolo``.

    O miolo é só hexadecimal minúsculo, igual em URL, HTML, JSON e nome de
    host. O valor usado leva ainda ``/+=``, que muda ao ser codificado.
    """

    def __init__(self) -> None:
        self.cores: dict[str, str] = {}

    def core(self, name: str) -> str:
        return self.cores.setdefault(
            name, hashlib.sha256(name.encode()).hexdigest()[:20]
        )

    def value(self, name: str) -> str:
        return f"{self.core(name)}/+=z"

    def mac(self, name: str) -> str:
        """MAC de portal Stalker, que não aceita outro formato."""
        self.cores[name] = self.core(name)[:12]
        digits = self.cores[name].upper()
        return ":".join(digits[at : at + 2] for at in range(0, 12, 2))

    def known(self, name: str, value: str) -> str:
        """Credencial sorteada pelo próprio sistema, como o token de aparelho."""
        self.cores[name] = value.casefold()
        return value

    def found_in(self, data: bytes | str) -> set[str]:
        """Nomes dos segredos presentes, em claro ou codificados."""
        raw = data.encode() if isinstance(data, str) else data
        forms = [raw]
        for _ in range(2):
            decoded = unquote_to_bytes(forms[-1])
            if decoded == forms[-1]:
                break
            forms.append(decoded)
        plain = [form.lower() for form in forms]
        # O MAC também aparece sem os dois-pontos, ou com traço.
        plain += [form.replace(b":", b"").replace(b"-", b"") for form in plain]
        return {
            name
            for name, core in self.cores.items()
            if any(core.encode() in form for form in plain)
            or any(needle in form for needle in _base64(core) for form in forms)
        }


def _base64(core: str) -> set[bytes]:
    """O miolo em base64 nas três posições em que ele pode começar.

    ``usuário:senha`` de um cabeçalho Basic desloca a senha. Os caracteres das
    pontas misturam bits do vizinho e ficam de fora.
    """
    needles = set()
    for text in {core, core.upper()}:
        for shift, first in ((0, 0), (1, 2), (2, 3)):
            size = shift + len(text)
            encoded = base64.b64encode(bytes(shift) + text.encode())
            needle = encoded[first : size * 8 // 6]
            needles |= {needle, needle.replace(b"+", b"-").replace(b"/", b"_")}
    return needles
