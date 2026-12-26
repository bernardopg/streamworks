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
APP_TSX = ROOT / "apps" / "hub" / "src" / "renderer" / "src" / "App.tsx"
MAIN_DIR = ROOT / "apps" / "hub" / "src" / "main"
SECURITY_POLICY_TS = ROOT / "apps" / "hub" / "src" / "main" / "securityPolicy.ts"
ELECTRON_VITE_CONFIG = ROOT / "apps" / "hub" / "electron.vite.config.ts"
STATUS_OVERVIEW_TSX = (
    ROOT
    / "apps"
    / "hub"
    / "src"
    / "renderer"
    / "src"
    / "components"
    / "StatusOverview.tsx"
)
API_CLIENT_TS = ROOT / "apps" / "hub" / "src" / "renderer" / "src" / "api" / "client.ts"
WEB_TSCONFIG = ROOT / "apps" / "hub" / "tsconfig.web.json"
PACKAGE_JSON = ROOT / "apps" / "hub" / "package.json"
WEBUI_APP_JS = ROOT / "src" / "reporting" / "dashboard" / "app.js"
SERVER_PY = ROOT / "src" / "control_room_server.py"
VIDEOPLAYER_TSX = (
    ROOT
    / "apps"
    / "hub"
    / "src"
    / "renderer"
    / "src"
    / "components"
    / "VideoPlayer.tsx"
)


def _main_source() -> str:
    """Código do processo principal inteiro: o contrato vale em qualquer módulo."""
    return "\n".join(
        path.read_text(encoding="utf-8")
        for path in sorted(MAIN_DIR.glob("*.ts"))
        if not path.name.endswith((".test.ts", ".d.ts"))
    )


def test_app_uses_stable_player_mode_switch_callback() -> None:
    source = APP_TSX.read_text(encoding="utf-8")

    assert "const switchPlayerMode = useCallback" in source
    assert "onSwitchMode={switchPlayerMode}" in source
    assert "onSwitchMode={(mode) => setPlayer" not in source


def test_main_preload_path_supports_sandboxed_commonjs_output() -> None:
    source = _main_source()
    vite_config = ELECTRON_VITE_CONFIG.read_text(encoding="utf-8")

    assert "getPreloadPath" in source
    assert "index.cjs" in source
    assert 'format: "cjs"' in vite_config
    assert "secureWebPreferences(getPreloadPath())" in source


def test_hls_manifest_rewrite_uses_response_url_after_redirects() -> None:
    source = _main_source()

    assert "const responseUrl = resp.url || targetUrl" in source
    # O rewrite usa baseUrl, que parte de responseUrl mas é corrigido via
    # resolveFinalUrl quando resp.url vem vazio (host final pós-redirect).
    assert 'rewriteHlsManifest(buf.toString("utf-8"), baseUrl, context)' in source
    assert "let baseUrl = responseUrl" in source
    assert "targetUrl) ||" in source
    assert "responseUrl)" in source


def test_main_keeps_electron_security_preferences_enabled() -> None:
    source = _main_source()
    policy = SECURITY_POLICY_TS.read_text(encoding="utf-8")

    assert "bypassCSP" not in source
    assert "webSecurity: true" in policy
    assert "nodeIntegration: false" in policy
    assert "contextIsolation: true" in policy


def test_main_resolves_final_url_for_redirected_hls() -> None:
    """net.fetch deixa resp.url vazio após redirects. Sem resolver a URL final,
    segmentos com path absoluto (/hls/seg.ts) num manifest redirecionado vão
    para o host de origem → 403 → tela preta. resolveFinalUrl (net.request)
    obtém o host final pós-redirect para servir de base ao rewrite."""
    source = _main_source()
    assert "function resolveFinalUrl" in source
    assert "net.request" in source
    assert 'activeReq.on("redirect"' in source
    # O fluxo HLS usa a URL resolvida quando resp.url vem vazio.
    assert "if (!resp.url)" in source
    assert "resolveFinalUrl(targetUrl, headers)" in source


def test_main_enables_sandbox_with_commonjs_preload() -> None:
    """O preload CommonJS preserva a bridge com sandbox e isolamento ativos."""
    policy = SECURITY_POLICY_TS.read_text(encoding="utf-8")
    assert "sandbox: true" in policy
    assert "contextIsolation: true" in policy


def test_main_bridges_server_logs_to_renderer() -> None:
    """O painel Debug depende do ring buffer + IPC de logs."""
    source = _main_source()
    preload = (ROOT / "apps" / "hub" / "src" / "preload" / "index.ts").read_text(
        encoding="utf-8"
    )
    assert 'win.webContents.send("server:log"' in source
    assert 'handleTrustedIpc("logs:get"' in source
    assert "isTrustedRenderer(senderUrl)" in source
    assert "onServerLog" in preload
    assert "getServerLogs" in preload


def test_main_validates_external_and_protocol_urls() -> None:
    source = _main_source()

    assert "function safeHttpUrl" in source
    assert "function safePlaybackUrl" in source
    assert "Unsupported upstream protocol" in source
    assert "openExternalSafe(url)" in source
    assert "protocolo de playback bloqueado" in source


def test_preload_exposes_control_token_for_authenticated_local_api() -> None:
    preload = (ROOT / "apps" / "hub" / "src" / "preload" / "index.ts").read_text(
        encoding="utf-8"
    )
    client = (
        ROOT / "apps" / "hub" / "src" / "renderer" / "src" / "api" / "client.ts"
    ).read_text(encoding="utf-8")

    assert "controlToken" in preload
    assert "X-IPTV-Control-Token" in client


def test_electron_loads_validation_presets_from_backend_contract() -> None:
    client = API_CLIENT_TS.read_text(encoding="utf-8")
    status_overview = STATUS_OVERVIEW_TSX.read_text(encoding="utf-8")

    assert "fetchValidationPresets" in client
    assert "get('/api/presets')" in client
    assert "fetchValidationPresets()" in status_overview
    assert "const options = response.presets" in status_overview
    assert "const PRESETS" not in status_overview


def test_iptv_proto_prioritizes_binary_content_type_over_extension() -> None:
    """Streams MPEG-TS crus servidos numa URL .m3u8 (shorteners que
    redirecionam para video/mp2t) não podem ser reescritos como manifest —
    isso corrompe os bytes binários e causa tela preta no player."""
    source = _main_source()

    assert "video/mp2t" in source
    assert "ctIsBinaryMedia" in source
    # Decisão de tratar como HLS exige NÃO ser mídia binária.
    assert "!ctIsBinaryMedia" in source
    # Confirmação final por sniff dos primeiros bytes do corpo.
    assert "#EXTM3U" in source


def test_server_hls_detection_skips_binary_media_content_types() -> None:
    """O relay HLS Python não pode bufferizar (e truncar) um stream live
    MPEG-TS só porque a URL termina em .m3u8."""
    source = SERVER_PY.read_text(encoding="utf-8")

    assert "_BINARY_MEDIA_CONTENT_TYPES" in source
    assert "video/mp2t" in source
    # _looks_like_hls_manifest deve retornar False para mídia binária.
    assert "if ct in _BINARY_MEDIA_CONTENT_TYPES:" in source


def test_webui_backend_helpers_are_declared_and_detected_once() -> None:
    """As funções de backend do dashboard são declarações de verdade.

    Já estiveram entre parênteses, como `(async function detectBackend() {…});`:
    sem `()` no fim, isso é uma expressão descartada, nunca executada nem
    definida no escopo. Com isso, o estado do servidor, o mpv e o Kodi nunca
    funcionaram. A detecção roda uma vez, e a biblioteca espera por ela.
    """
    source = WEBUI_APP_JS.read_text(encoding="utf-8")

    for name in ("callBackend", "detectBackend", "playInMpv", "detectKodi"):
        assert f"  async function {name}(" in source
        assert f"(async function {name}(" not in source
    assert source.count("= detectBackend()") == 1
    assert "const backendReady = detectBackend();" in source
    assert "backendReady.then(startLibrary)" in source


def test_videoplayer_supports_dash_internally() -> None:
    """DASH (.mpd) deve tocar no player embutido via dash.js, não exigir mpv.
    Preserva ClearKey no proxy e normaliza MPDs abertos quando a rede falha."""
    source = VIDEOPLAYER_TSX.read_text(encoding="utf-8")
    pkg = json.loads(PACKAGE_JSON.read_text(encoding="utf-8"))
    assert "dashjs" in pkg.get("dependencies", {})
    # dash.js é carregado sob demanda (dynamic import) para code-split do bundle.
    assert "import('dashjs')" in source
    assert "const tryDash" in source
    assert "dashjs.MediaPlayer().create()" in source
    fallback = source.split("tryDash(url,", 1)[1].split("\n      })", 1)[0]
    assert "if (drm) drmFail()" in fallback
    assert "channel.clear_keys" in fallback and "tryDash(proxied, dashFail)" in fallback
    assert "if (isElectron()) desktopFallback()" in fallback
    assert "else tryNormalizedHls()" in fallback
    assert "addRequestInterceptor" in source
    # dash.js lança string crua ('MediaPlayer not initialized!') se destroy() vier
    # antes de initialize() terminar. Liberar sempre pelo helper guardado — e só
    # publicar no ref depois de initialize() — mantém a exceção dentro do
    # fallback em vez de virar unhandled rejection com o player preto.
    assert "function destroyDash(" in source
    assert "destroyDash(dashRef.current)" in source
    assert "destroyDash(player)" in source
    assert "dashRef.current.destroy()" not in source


def test_videoplayer_lazy_loads_players_for_bundle_split() -> None:
    """hls.js/mpegts.js/dashjs são carregados por dynamic import para tirar
    ~2MB do bundle inicial (cada um vira chunk próprio sob demanda)."""
    source = VIDEOPLAYER_TSX.read_text(encoding="utf-8")
    assert "import('hls.js')" in source
    assert "import('mpegts.js')" in source
    assert "import('dashjs')" in source
    # Imports estáticos devem ser apenas de tipo (não trazem o código no bundle).
    assert "import type Hls from 'hls.js'" in source
    assert "import type mpegts from 'mpegts.js'" in source


def test_frontend_typecheck_script_uses_supported_tsconfig() -> None:
    tsconfig = json.loads(WEB_TSCONFIG.read_text(encoding="utf-8"))
    scripts = json.loads(PACKAGE_JSON.read_text(encoding="utf-8"))["scripts"]

    ignore_deprecations = tsconfig["compilerOptions"].get("ignoreDeprecations")
    assert ignore_deprecations in (None, "5.0")
    assert "typecheck" in scripts
    assert "tsconfig.web.json" in scripts["typecheck"]
