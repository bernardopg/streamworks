"""Regressões de integração do app Electron/React.

Estes testes protegem contratos pequenos que já quebraram reprodução live:
- o player não pode ser reinicializado por callbacks inline recriados em cada re-render;
- o preload precisa apontar para o arquivo gerado pelo electron-vite;
- respostas binárias do servidor local devem ignorar disconnects normais do cliente.
"""

from __future__ import annotations

from pathlib import Path
import json

ROOT = Path(__file__).resolve().parents[1]
APP_TSX = ROOT / "app" / "src" / "renderer" / "src" / "App.tsx"
MAIN_TS = ROOT / "app" / "src" / "main" / "index.ts"
STATUS_OVERVIEW_TSX = (
    ROOT / "app" / "src" / "renderer" / "src" / "components" / "StatusOverview.tsx"
)
API_CLIENT_TS = ROOT / "app" / "src" / "renderer" / "src" / "api" / "client.ts"
WEB_TSCONFIG = ROOT / "app" / "tsconfig.web.json"
PACKAGE_JSON = ROOT / "app" / "package.json"


def test_app_uses_stable_player_mode_switch_callback() -> None:
    source = APP_TSX.read_text(encoding="utf-8")

    assert "const switchPlayerMode = useCallback" in source
    assert "onSwitchMode={switchPlayerMode}" in source
    assert "onSwitchMode={(mode) => setPlayer" not in source


def test_main_preload_path_supports_electron_vite_mjs_output() -> None:
    source = MAIN_TS.read_text(encoding="utf-8")

    assert "getPreloadPath" in source
    assert "index.mjs" in source
    assert "preload: getPreloadPath()" in source


def test_hls_manifest_rewrite_uses_response_url_after_redirects() -> None:
    source = MAIN_TS.read_text(encoding="utf-8")

    assert "const responseUrl = resp.url || targetUrl" in source
    assert "rewriteHlsManifest(text, responseUrl)" in source
    assert "targetUrl) ||" in source
    assert "responseUrl)" in source


def test_main_keeps_electron_security_preferences_enabled() -> None:
    source = MAIN_TS.read_text(encoding="utf-8")

    assert "bypassCSP" not in source
    assert "webSecurity: true" in source
    assert "nodeIntegration: false" in source
    assert "contextIsolation: true" in source


def test_main_validates_external_and_protocol_urls() -> None:
    source = MAIN_TS.read_text(encoding="utf-8")

    assert "function safeHttpUrl" in source
    assert "function safePlaybackUrl" in source
    assert "Unsupported upstream protocol" in source
    assert "openExternalSafe(url)" in source
    assert "protocolo de playback bloqueado" in source


def test_preload_exposes_control_token_for_authenticated_local_api() -> None:
    preload = (ROOT / "app" / "src" / "preload" / "index.ts").read_text(
        encoding="utf-8"
    )
    client = (
        ROOT / "app" / "src" / "renderer" / "src" / "api" / "client.ts"
    ).read_text(encoding="utf-8")

    assert "controlToken" in preload
    assert "X-IPTV-Control-Token" in client


def test_electron_loads_validation_presets_from_backend_contract() -> None:
    client = API_CLIENT_TS.read_text(encoding="utf-8")
    status_overview = STATUS_OVERVIEW_TSX.read_text(encoding="utf-8")

    assert "fetchValidationPresets" in client
    assert "get('/api/presets')" in client
    assert "fetchValidationPresets()" in status_overview
    assert "response.presets.map" in status_overview
    assert "const PRESETS" not in status_overview


def test_frontend_typecheck_script_uses_supported_tsconfig() -> None:
    tsconfig = json.loads(WEB_TSCONFIG.read_text(encoding="utf-8"))
    scripts = json.loads(PACKAGE_JSON.read_text(encoding="utf-8"))["scripts"]

    ignore_deprecations = tsconfig["compilerOptions"].get("ignoreDeprecations")
    assert ignore_deprecations in (None, "5.0")
    assert "typecheck" in scripts
    assert "tsconfig.web.json" in scripts["typecheck"]
