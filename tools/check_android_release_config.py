#!/usr/bin/env python3
"""M2-RELEASE-CONFIG: recusa artefato Android com configuração incoerente.

O release conectado dependia de ``-PstreamworksCatalogUrl`` em tempo de build.
Com a configuração em runtime (M2-ENDPOINT) o valor virou apenas semente da
primeira execução, mas ele ainda entra no artefato — e uma semente inválida
(esquema errado, credencial embutida, ``127.0.0.1`` num APK distribuído)
produziria um release que nunca conecta e cuja causa só aparece no dispositivo.

Roda no job que empacota o APK/AAB e falha antes da publicação.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
ANDROID = ROOT / "apps/android/app"
GENERATED_BUILD_CONFIG = (
    ANDROID / "build/generated/source/buildConfig/release/com/streamworks/android"
    "/BuildConfig.java"
)
# Endereços que só resolvem na máquina de build; num APK distribuído são um
# endpoint morto.
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "10.0.2.2"}


def _fail(message: str) -> int:
    print(f"configuração de release Android incoerente: {message}", file=sys.stderr)
    return 1


def check_catalog_url(value: str) -> str:
    """Devolve o motivo da recusa, ou string vazia quando o valor é aceitável."""
    if not value:
        # Vazio é o modo standalone: legítimo e configurável no app.
        return ""
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"}:
        return f"STREAMWORKS_CATALOG_URL com esquema não suportado: {parsed.scheme!r}"
    if not parsed.hostname:
        return "STREAMWORKS_CATALOG_URL sem host"
    if parsed.username or parsed.password:
        return "STREAMWORKS_CATALOG_URL com credencial embutida"
    if parsed.hostname.lower() in _LOOPBACK_HOSTS:
        return (
            f"STREAMWORKS_CATALOG_URL aponta para {parsed.hostname}, que não existe "
            "no dispositivo do usuário"
        )
    if parsed.query or parsed.fragment:
        return "STREAMWORKS_CATALOG_URL deve ser só o endereço base"
    return ""


def _read_build_config(path: Path) -> str | None:
    if not path.is_file():
        return None
    match = re.search(
        r'STREAMWORKS_CATALOG_URL\s*=\s*"((?:[^"\\]|\\.)*)"',
        path.read_text(encoding="utf-8"),
    )
    if not match:
        return None
    return match.group(1)


def main(argv: list[str]) -> int:
    manifest = (ANDROID / "src/main/AndroidManifest.xml").read_text(encoding="utf-8")
    if 'android:networkSecurityConfig="@xml/network_security_config"' not in manifest:
        return _fail("manifest sem networkSecurityConfig")
    if 'android:allowBackup="false"' not in manifest:
        return _fail("manifest permite backup: o endpoint configurado vazaria")

    # A semente é validada no próprio build.gradle.kts, onde a propriedade é
    # lida e sem depender de Python (a imagem Android do CI não tem). Aqui ela
    # só é reconferida quando o BuildConfig gerado está por perto.
    build_config = Path(argv[1]) if len(argv) > 1 else GENERATED_BUILD_CONFIG
    value = _read_build_config(build_config)
    if value is None:
        print("configuração de release Android coerente: manifest validado")
        return 0
    reason = check_catalog_url(value.strip())
    if reason:
        return _fail(reason)

    mode = "standalone" if not value.strip() else f"conectado ({value.strip()})"
    print(f"configuração de release Android coerente: {mode}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
