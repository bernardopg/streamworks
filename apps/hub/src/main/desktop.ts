import { app, BrowserWindow, dialog, Menu, nativeImage, screen, session, Tray, type Event, type NativeImage } from "electron";
import { existsSync } from "fs";
import { join } from "path";
import { emitEvent } from "./events";
import { flatpakId } from "./flatpak";
import { secureWebPreferences } from "./securityPolicy";
import { isOwnBackendListening, onOwnBackendLost, probeExistingBackend, retryOwnBackend, waitForOwnBackend } from "./pythonBackend";
import { BACKEND_URL, PROCESS_STARTED_AT, ROOT, WINDOW_ICON_PATH, beginQuit, isQuitting, isTrustedRenderer, openExternalSafe, pushLog } from "./runtime";
import {
  initialWindowBounds,
  loadWindowPreferences,
  MIN_WINDOW_SIZE,
  saveWindowPreferences,
  type WindowPreferences,
} from "./windowPreferences";

const RENDERER_TRAY_ICON_PATH = join(__dirname, "..", "renderer", "icons", "streamworks-tray-32.png");
const TRAY_ICON_PATH = [
  ...(app.isPackaged ? [RENDERER_TRAY_ICON_PATH] : []),
  join(ROOT, "apps", "hub", "src", "renderer", "public", "icons", "streamworks-tray-32.png"),
  RENDERER_TRAY_ICON_PATH,
].find((path) => existsSync(path));

let tray: Tray | null = null;
export let mainWindow: BrowserWindow | null = null;
// GNOME e alguns compositors Wayland não expõem um StatusNotifier visível.
// No Linux, o padrão permanece desligado; a preferência pode ser alterada na UI.
const DEFAULT_MINIMIZE_TO_TRAY =
  process.platform !== "linux" || process.env.STREAMWORKS_CLOSE_TO_TRAY === "1";
let minimizeToTrayEnabled = DEFAULT_MINIMIZE_TO_TRAY;
let windowState: Pick<WindowPreferences, "bounds" | "maximized"> = {};
const WINDOW_STATE_SAVE_DELAY_MS = 500;

function windowPreferencesPath(): string {
  return join(app.getPath("userData"), "window-preferences.json");
}

export function loadDesktopWindowPreferences(): void {
  const stored = loadWindowPreferences(windowPreferencesPath(), {
    minimizeToTray: DEFAULT_MINIMIZE_TO_TRAY,
  });
  minimizeToTrayEnabled = stored.minimizeToTray;
  windowState = { bounds: stored.bounds, maximized: stored.maximized };
}

function persistWindowPreferences(): boolean {
  return saveWindowPreferences(windowPreferencesPath(), {
    minimizeToTray: minimizeToTrayEnabled,
    ...(windowState.bounds ? { bounds: windowState.bounds } : {}),
    ...(windowState.maximized ? { maximized: true } : {}),
  });
}

/** Guarda tamanho/posição "normais" e o estado maximizado para o próximo start. */
function trackWindowState(win: BrowserWindow): void {
  let timer: NodeJS.Timeout | null = null;
  const capture = (): void => {
    if (win.isDestroyed() || win.isMinimized() || win.isFullScreen()) return;
    windowState = { bounds: win.getNormalBounds(), maximized: win.isMaximized() };
  };
  const schedule = (): void => {
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => {
      timer = null;
      capture();
      persistWindowPreferences();
    }, WINDOW_STATE_SAVE_DELAY_MS);
    timer.unref();
  };
  for (const event of ["resize", "move", "maximize", "unmaximize"] as const) {
    win.on(event as "resize", schedule);
  }
  win.on("close", () => {
    if (timer) clearTimeout(timer);
    capture();
    persistWindowPreferences();
  });
}

interface WindowPreferencesSnapshot {
  minimizeToTray: boolean;
  trayAvailable: boolean;
  /** Só aparece no Flatpak: a interface explica o que o sandbox não alcança. */
  flatpak?: true;
}

export function windowPreferencesSnapshot(): WindowPreferencesSnapshot {
  return {
    minimizeToTray: minimizeToTrayEnabled,
    trayAvailable: tray !== null,
    ...(flatpakId() ? { flatpak: true } : {}),
  };
}

export function setMinimizeToTray(enabled: boolean): WindowPreferencesSnapshot {
  minimizeToTrayEnabled = enabled;
  const saved = persistWindowPreferences();
  if (!saved) pushLog("main", "não foi possível salvar preferência de minimizar para a bandeja", "warn");
  return windowPreferencesSnapshot();
}

function safeLogUrl(raw: string): string {
  try {
    const parsed = new URL(raw);
    parsed.username = "";
    parsed.password = "";
    parsed.search = "";
    parsed.hash = "";
    return parsed.toString();
  } catch {
    return "[URL inválida]";
  }
}

function getPreloadPath(): string {
  const cjsPreload = join(__dirname, "..", "preload", "index.cjs");
  if (existsSync(cjsPreload)) return cjsPreload;
  return join(__dirname, "..", "preload", "index.js");
}

// ── Window ─────────────────────────────────────────────────────────────────

export function showMainWindow(): void {
  if (!mainWindow || mainWindow.isDestroyed()) {
    createWindow();
    return;
  }
  if (mainWindow.isMinimized()) mainWindow.restore();
  if (!mainWindow.isVisible()) mainWindow.show();
  mainWindow.focus();
}

function hideMainWindow(): void {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  mainWindow.hide();
}

function canHideMainWindowToTray(): boolean {
  return tray !== null && minimizeToTrayEnabled;
}

function quitFromTray(): void {
  beginQuit();
  app.quit();
}

function trayImage(): NativeImage | null {
  if (!TRAY_ICON_PATH) return null;
  const image = nativeImage.createFromPath(TRAY_ICON_PATH);
  if (image.isEmpty()) return null;
  return image.resize({ width: 22, height: 22 });
}

export function setupTray(): void {
  if (tray) return;

  const image = trayImage();
  if (!image) {
    const message = "tray indisponivel: ícone do StreamWorks não foi encontrado";
    console.warn("[main]", message);
    pushLog("main", message, "warn");
    return;
  }
  try {
    tray = new Tray(image);
  } catch (err) {
    const message = `tray indisponivel: ${err instanceof Error ? err.message : String(err)}`;
    console.warn("[main]", message);
    pushLog("main", message, "warn");
    return;
  }
  tray.setToolTip("StreamWorks Hub");
  tray.setContextMenu(
    Menu.buildFromTemplate([
      {
        label: "Abrir StreamWorks",
        click: showMainWindow,
      },
      {
        label: "Minimizar para o applet",
        click: hideMainWindow,
      },
      { type: "separator" },
      {
        label: "Sair",
        click: quitFromTray,
      },
    ]),
  );

  tray.on("click", showMainWindow);
  tray.on("double-click", showMainWindow);
}

export function createWindow(): void {
  // O 1º item é o monitor principal: sem histórico, o padrão é limitado a ele.
  const workAreas = [
    screen.getPrimaryDisplay().workArea,
    ...screen.getAllDisplays().map((display) => display.workArea),
  ];
  mainWindow = new BrowserWindow({
    ...initialWindowBounds(windowState.bounds, workAreas),
    minWidth: MIN_WINDOW_SIZE.width,
    minHeight: MIN_WINDOW_SIZE.height,
    backgroundColor: "#07070D",
    // Janela sem moldura nativa: os três controles ficam no mesmo header do
    // renderer e não disputam espaço com busca ou status.
    frame: false,
    webPreferences: secureWebPreferences(getPreloadPath()),
    show: false,
    icon: WINDOW_ICON_PATH,
  });

  if (process.platform === "win32") {
    mainWindow.setAppDetails({
      appId: "com.streamworks.hub",
      appIconPath: WINDOW_ICON_PATH,
      appIconIndex: 0,
      relaunchCommand: process.execPath,
      relaunchDisplayName: "StreamWorks Hub",
    });
  }

  if (windowState.maximized) mainWindow.maximize();
  trackWindowState(mainWindow);

  // Uma vez só: depois dela, janela fora da tela é escolha de quem minimizou ou
  // escondeu, e a rede de segurança de 12 s abaixo a traria de volta.
  // A segunda instância também pode mostrá-la antes do `ready-to-show`.
  let revealed = false;
  const markRevealed = (): void => {
    if (revealed) return;
    revealed = true;
    // `boot_ready_ms` conta do início do processo até a janela visível, que é
    // o tempo que o usuário percebe — não o `ready` do Electron.
    emitEvent("process", "boot_ready", {
      ok: true,
      component: "hub",
      durationMs: Date.now() - PROCESS_STARTED_AT,
    });
  };
  const revealWindow = (): void => {
    if (revealed || !mainWindow || mainWindow.isDestroyed()) return;
    if (mainWindow.isVisible()) { revealed = true; return; }
    mainWindow.show();
    markRevealed();
  };

  mainWindow.once("show", markRevealed);
  mainWindow.once("ready-to-show", revealWindow);
  mainWindow.webContents.once("did-finish-load", () => setTimeout(revealWindow, 100));
  // Streams IPTV com PTS quebrado fazem o mpegts.js emitir um warning por
  // frame de áudio. Sem agrupar, o buffer de logs vira 100% ruído e some com
  // o resto. Chave = mensagem sem números → colapsa todas as variações.
  const repeatedWarnings = new Map<string, number>();
  mainWindow.webContents.on("console-message", (details) => {
    if (details.level !== "error" && details.level !== "warning") return;
    const level = details.level === "error" ? "error" : "warn";
    let text = `renderer ${details.level}: ${details.message} (${details.sourceId}:${details.lineNumber})`;
    if (level === "warn") {
      const key = details.message.replace(/[\d.]+/g, "#");
      const count = (repeatedWarnings.get(key) ?? 0) + 1;
      repeatedWarnings.set(key, count);
      if (count > 1 && count % 100 !== 0) return;
      if (count > 1) text += ` [${count}x repetido]`;
    }
    pushLog("main", text, level);
    console.error(`[main] ${text}`);
    if (level === "error") {
      emitEvent("renderer", "console_error", {
        ok: false,
        error: details.message,
        source: details.sourceId,
        line: details.lineNumber,
      });
    }
  });
  mainWindow.webContents.on("did-fail-load", (_event, code, description, url) => {
    const text = `renderer load falhou (${code}): ${description} — ${url}`;
    pushLog("main", text, "error");
    console.error(`[main] ${text}`);
    // `url` pode conter credencial de playlist: só o código e a descrição vão
    // para a trilha.
    emitEvent("renderer", "did_fail_load", { ok: false, code, error: description });
  });
  mainWindow.webContents.on("preload-error", (_event, preloadPath, error) => {
    const text = `preload falhou em ${preloadPath}: ${error.message}`;
    pushLog("main", text, "error");
    console.error(`[main] ${text}`);
    emitEvent("renderer", "preload_error", { ok: false, error: error.message });
  });
  // Reveia a janela depois de um tempo razoável como rede de segurança para
  // o caso de `ready-to-show` não disparar (ex.: renderer lento num backend
  // remoto). Antes era 3s, o que mostrava a tela com `backgroundColor` antes
  // do conteúdo pintar (sintoma de "tela preta"). 12s cobre inicializações
  // frias sem revelar cedo demais no caso normal.
  setTimeout(revealWindow, 12000).unref();

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    void openExternalSafe(url).catch((err) => {
      console.warn("[main] blocked external URL:", err.message);
    });
    return { action: "deny" };
  });
  mainWindow.webContents.on("will-navigate", (event, url) => {
    if (isTrustedRenderer(url)) return;
    event.preventDefault();
    pushLog("main", `navegação bloqueada: ${safeLogUrl(url)}`, "warn");
  });

  const minimizableWindow = mainWindow as BrowserWindow & {
    on(event: "minimize", listener: (event: Event) => void): BrowserWindow;
  };

  minimizableWindow.on("minimize", (event: Event) => {
    if (!canHideMainWindowToTray()) return;
    event.preventDefault();
    hideMainWindow();
  });

  mainWindow.on("close", (event) => {
    if (isQuitting || !canHideMainWindowToTray()) return;
    event.preventDefault();
    hideMainWindow();
  });

  if (process.env.ELECTRON_RENDERER_URL) {
    const devWindow = mainWindow;
    void clearStaleServiceWorkers().then(() => devWindow.loadURL(process.env.ELECTRON_RENDERER_URL!));
  } else {
    void loadRendererWithFallback(mainWindow);
  }
}

// Versões anteriores registravam o service worker da PWA também no Electron.
// Persistido no perfil, ele interceptava a navegação do start seguinte para
// /app/ e ela nunca concluía (janela vazia; o hub-e2e falhava em ~50% dos
// segundos starts). Limpar antes de carregar resolve perfis antigos; o
// renderer não registra mais dentro do Electron.
let staleServiceWorkersCleared: Promise<void> | null = null;

function clearStaleServiceWorkers(): Promise<void> {
  staleServiceWorkersCleared ??= session.defaultSession
    .clearStorageData({ storages: ["serviceworkers", "cachestorage"] })
    .catch((err: unknown) => {
      const detail = err instanceof Error ? err.message : String(err);
      pushLog("main", `limpeza de service workers falhou: ${detail}`, "warn");
    });
  return staleServiceWorkersCleared;
}

async function loadRendererWithFallback(window: BrowserWindow): Promise<void> {
  const renderer = join(__dirname, "..", "renderer", "index.html");
  await clearStaleServiceWorkers();
  if (flatpakId()) {
    await loadOwnBackendRenderer(window);
    return;
  }
  // O backend serve o mesmo build e emite o cookie HttpOnly usado pelos
  // controles. Manter renderer e API na mesma origem também permite reutilizar
  // com segurança um backend já ativo na porta 8472 em qualquer plataforma.
  if (await loadBackendRenderer(window)) return;
  try {
    await window.loadFile(renderer);
    return;
  } catch (err) {
    const detail = err instanceof Error ? err.message : String(err);
    pushLog("main", `renderer local falhou; tentando PWA local: ${detail}`, "warn");
  }

  pushLog("main", "renderer e PWA local indisponíveis", "error");
}

/**
 * Flatpak: a interface só abre no backend que este processo iniciou. O renderer
 * local não serve de reserva, porque chamaria a API sem saber quem responde.
 */
async function loadOwnBackendRenderer(window: BrowserWindow): Promise<void> {
  let loadedUrl = "";
  let recovering = false;
  // Vale para a abertura e para cada queda depois dela: o mesmo prazo, o mesmo
  // diálogo e um só de cada vez.
  const recover = async (): Promise<void> => {
    if (recovering) return;
    recovering = true;
    try {
      while (!window.isDestroyed() && !isQuitting) {
        const failure = await waitForOwnBackend();
        if (window.isDestroyed() || isQuitting) return;
        if (!failure) {
          const url = BACKEND_URL;
          // Reinício na mesma porta não recarrega: a página retoma sozinha.
          if (loadedUrl !== url && (await loadBackendRenderer(window))) loadedUrl = url;
          if (loadedUrl === url && isOwnBackendListening()) return;
          // Caiu durante o carregamento: espera o próximo reinício.
          if (!isOwnBackendListening()) continue;
        }
        if (window.isDestroyed() || isQuitting) return;
        window.show();
        const { response } = await dialog.showMessageBox(window, {
          type: "error",
          title: "StreamWorks Hub",
          message: loadedUrl ? "O servidor local do Hub parou." : "O servidor local do Hub não iniciou.",
          detail: `Motivo: ${failure ?? "a interface não carregou"}. Seus dados foram mantidos.`,
          buttons: ["Tentar de novo", "Sair"],
          defaultId: 0,
          cancelId: 1,
        });
        if (response !== 0) {
          app.quit();
          return;
        }
        await retryOwnBackend();
      }
    } finally {
      recovering = false;
    }
  };
  onOwnBackendLost(() => void recover());
  await recover();
}

async function loadBackendRenderer(window: BrowserWindow): Promise<boolean> {
  for (let attempt = 0; attempt < 20; attempt += 1) {
    if (window.isDestroyed()) return false;
    if (await probeExistingBackend(true, true)) {
      try {
        await window.loadURL(`${BACKEND_URL}/app/`);
        return true;
      } catch (err) {
        const detail = err instanceof Error ? err.message : String(err);
        pushLog("main", `PWA do backend falhou; usando renderer local: ${detail}`, "warn");
        return false;
      }
    }
    await new Promise((resolve) => setTimeout(resolve, 300));
  }
  return false;
}
