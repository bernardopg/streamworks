import { app, nativeTheme, protocol, session } from "electron";
import { writeSync } from "fs";
import { join } from "path";
import { ADDON_LINK_SCHEME, findAddonLink } from "./addonLink";
import { createWindow, loadDesktopWindowPreferences, setupTray, showMainWindow } from "./desktop";
import { flatpakId } from "./flatpak";
import { deliverAddonLink, registerIpc, startUpdates } from "./ipc";
import { setupIptvProtocol } from "./iptvProtocol";
import { launcherReply } from "./launcher";
import { CONTROL_TOKEN, beginBackendReadyPolling, installBackendShutdown, isOwnBackendRequestAllowed, startOwnBackend, startPythonServer } from "./pythonBackend";
import { BACKEND_URL, trustedRendererOptions } from "./runtime";
import { contentSecurityPolicy, isAllowedPermission } from "./securityPolicy";

// Antes do tema, da inicialização gráfica e da trava de instância única.
// A escrita síncrona evita perder a resposta em pipes ao encerrar o processo.
const reply = launcherReply(process.argv, app.isPackaged, app.getVersion());
if (reply) {
  writeSync(reply.code === 0 ? 1 : 2, reply.text + "\n");
  process.exit(reply.code);
}

nativeTheme.themeSource = "dark";
app.setName("StreamWorks Hub");
if (process.platform === "linux" && app.isPackaged && !process.env.XDG_CACHE_HOME) {
  // O Chromium embute um fontconfig mais antigo que o de distros rolling;
  // compartilhar ~/.cache/fontconfig com o fontconfig do sistema gera avisos
  // de versão no startup e risco de corrupção cruzada de cache. Um cache
  // isolado por app elimina os dois. Precisa acontecer antes do primeiro
  // processo GPU/renderer, que herda este env.
  process.env.XDG_CACHE_HOME = join(app.getPath("home"), ".cache", "streamworks-hub");
}
if (process.platform === "linux") {
  const linuxApp = app as typeof app & { setDesktopName?: (name: string) => void };
  // No Flatpak o .desktop tem o nome do ID; é por ele que o Wayland acha o ícone.
  linuxApp.setDesktopName?.(`${flatpakId() ?? "streamworks"}.desktop`);
  app.commandLine.appendSwitch("class", "streamworks");
}

process.env.IPTV_CONTROL_TOKEN = CONTROL_TOKEN;

// Registrar esquema privilegiado ANTES de app.whenReady()
protocol.registerSchemesAsPrivileged([
  {
    scheme: "iptv",
    privileges: {
      secure: true,
      standard: true,
      stream: true,
      corsEnabled: true,
      supportFetchAPI: true,
    },
  },
]);

// Alguns compositors Wayland/GBM não suportam YUV_420_BIPLANAR para scanout.
if (process.platform === "linux") {
  // Prefere Wayland em compositors como Hyprland, mas permite fallback para X11.
  app.commandLine.appendSwitch("ozone-platform-hint", "auto");
  // Chromium 145+/Electron 42 pode tentar inicializar Vulkan em Wayland e
  // emitir ruído no startup. Mantemos VA-API ativo: HEVC/H.265 depende dele
  // em vários drivers Linux; só o caminho Vulkan é desativado.
  app.commandLine.appendSwitch("disable-vulkan");
  app.commandLine.appendSwitch("disable-vulkan-surface");
  app.commandLine.appendSwitch("disable-gpu-memory-buffer-video-frames");
  app.commandLine.appendSwitch(
    "disable-features",
    "Vulkan,VulkanFromANGLE,DefaultANGLEVulkan",
  );
  app.commandLine.appendSwitch("use-angle", "gl");
  app.commandLine.appendSwitch("enable-features", "PlatformHEVCDecoderSupport");
  // A VA-API fica ativa por padrão porque HEVC/H.265 depende dela em vários
  // drivers Linux. Em compositors wlroots o decoder rejeita frames de TS com
  // PTS/NAL quebrados e enche o log de "error decoding stream" — o playback já
  // cai no transcode fMP4, mas quem quiser silenciar troca decode de hardware
  // por software (funcional, mais CPU) com STREAMWORKS_HW_DECODE=0.
  if (process.env.STREAMWORKS_HW_DECODE === "0") {
    app.commandLine.appendSwitch("disable-accelerated-video-decode");
  }
  // Launchers que envolvem o app em `systemd-run --user --scope` (DMS/wofi/
  // fuzzel) herdam um ambiente onde o GPU process do Chromium às vezes falha
  // ao inicializar (`error_code=1002` → `GPU process isn't usable. Goodbye.`
  // → SIGTRAP). --disable-gpu-process-crash-limit faz o Chromium recriar o
  // GPU process (em software rendering, se necessário) em vez de sair com
  // FATAL. Mantém sandbox e aceleração de hardware no caso normal.
  app.commandLine.appendSwitch("disable-gpu-process-crash-limit");
}

// ── App lifecycle ──────────────────────────────────────────────────────────

const hasSingleInstanceLock = app.requestSingleInstanceLock();

if (!hasSingleInstanceLock) {
  app.quit();
} else {
  app.on("second-instance", (_event, argv) => {
    if (app.isReady()) showMainWindow();
    deliverAddonLink(findAddonLink(argv));
  });
  // macOS entrega o link por evento, não pelos argumentos.
  app.on("open-url", (event, url) => {
    event.preventDefault();
    deliverAddonLink(findAddonLink([url]));
    if (app.isReady()) showMainWindow();
  });

  app.whenReady().then(() => {
    // Em desenvolvimento o executável é o Electron genérico: registrar o
    // esquema apontaria o sistema para ele. O pacote (AUR, AppImage, deb)
    // registra pelo arquivo .desktop e aqui.
    // No Flatpak, o .desktop exportado registra o esquema e o app não troca o próprio arquivo.
    const flatpak = flatpakId();
    if (app.isPackaged && !flatpak) app.setAsDefaultProtocolClient(ADDON_LINK_SCHEME);
    if (app.isPackaged && !flatpak && process.platform === "linux") startUpdates();
    loadDesktopWindowPreferences();
    setupIptvProtocol();
    if (flatpak) {
      session.defaultSession.webRequest.onBeforeRequest({ urls: ["http://127.0.0.1/*"] }, (details, callback) => {
        callback({ cancel: !isOwnBackendRequestAllowed(details.url) });
      });
      // Sem `await`: a segurança e a janela ficam prontas antes de qualquer
      // evento, e uma segunda abertura encontra a janela já criada.
      void startOwnBackend();
    } else {
      startPythonServer();
    }

    // CSP do renderer Electron: o HTML não carrega CSP própria (a tag foi removida
    // para não bloquear o modo PWA no Safari/iPad). Aqui injetamos via session só
    // para o app nativo, mantendo o scheme iptv: e o host do backend Python.
    session.defaultSession.webRequest.onHeadersReceived((details, callback) => {
      // O React Refresh do Vite usa um pequeno bootstrap inline. Liberamos
      // inline somente quando o Electron carrega a URL efêmera do dev server;
      // builds empacotados continuam com script-src estrito.
      callback({
        responseHeaders: {
          ...details.responseHeaders,
          "Content-Security-Policy": [contentSecurityPolicy(Boolean(process.env.ELECTRON_RENDERER_URL), BACKEND_URL)],
        },
      });
    });

    session.defaultSession.setPermissionCheckHandler((webContents, permission, requestingOrigin) =>
      // requestingOrigin não traz path; a URL do webContents é o que permite
      // exigir /app na origem do backend.
      isAllowedPermission(
        permission,
        webContents?.getURL() || requestingOrigin,
        trustedRendererOptions(),
      ),
    );
    session.defaultSession.setPermissionRequestHandler((webContents, permission, callback) => {
      callback(isAllowedPermission(permission, webContents.getURL(), trustedRendererOptions()));
    });

    // Sem permissão para o StatusNotifier, a janela "minimizada" sumiria.
    if (!flatpak) setupTray();
    createWindow();
    if (!flatpak) beginBackendReadyPolling();

    app.on("activate", () => {
      showMainWindow();
    });
  });
}

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});

installBackendShutdown();
registerIpc();
