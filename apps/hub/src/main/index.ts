import {
  app,
  BrowserWindow,
  Menu,
  shell,
  ipcMain,
  nativeTheme,
  nativeImage,
  session,
  net,
  protocol,
  Tray,
  Notification,
  screen,
} from "electron";
import type { Event, IpcMainInvokeEvent, NativeImage } from "electron";
import { join } from "path";
import { Updates, releases } from "./updates";
import { pathToFileURL } from "url";
import { spawn, execFile, ChildProcess } from "child_process";
import { cpSync, existsSync, mkdirSync, writeSync } from "fs";
import { randomBytes } from "crypto";
import { Readable } from "node:stream";
import {
  isBackendPortConflict,
  isCompatibleBackendState,
  terminateChildProcess,
} from "./backendLifecycle";
import {
  contentSecurityPolicy,
  IPC_UNTRUSTED_ORIGIN,
  isAllowedPermission,
  isTrustedRendererUrl,
  secureWebPreferences,
  TRUSTED_IPC_CHANNELS,
} from "./securityPolicy";
import { PlaybackContexts, UPSTREAM_HEADERS, upstreamHeaders, sanitizePlaybackHeaders,
  rewriteHlsManifest, resolveSegmentUrl, ffmpegHeaderLines, mpvHeaderArgs, mpvLiveArgs,
} from "./playbackHeaders";
import type { PlaybackHeaders } from "./playbackHeaders";
import { createStreamGate } from "./streamGate";
import { createOriginHlsNegotiator, isReconnectableLive, reconnectingLiveBody, type ReopenUpstream } from "./liveRelay";
import {
  DAMAGED_VIDEO_PROBE_SECONDS,
  damageProbeArgs,
  needsVideoReencode,
} from "./damagedVideo";
import { BOOT_ID, emitEvent, setEventsRoot } from "./events";
import { launcherReply } from "./launcher";
import { ADDON_LINK_SCHEME, findAddonLink } from "./addonLink";
import {
  initialWindowBounds,
  loadWindowPreferences,
  MIN_WINDOW_SIZE,
  saveWindowPreferences,
  type WindowPreferences,
} from "./windowPreferences";

// Antes do tema, da inicialização gráfica e da trava de instância única.
// A escrita síncrona evita perder a resposta em pipes ao encerrar o processo.
const reply = launcherReply(process.argv, app.isPackaged, app.getVersion());
if (reply) {
  writeSync(reply.code === 0 ? 1 : 2, reply.text + "\n");
  process.exit(reply.code);
}

// `__dirname` vem do electron-vite 6, que o injeta no ESM do processo main
// (`import.meta.dirname`); declará-lo aqui duplicava o identificador.
const PROCESS_STARTED_AT = Date.now() - Math.round(process.uptime() * 1000);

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
  linuxApp.setDesktopName?.("streamworks.desktop");
  app.commandLine.appendSwitch("class", "streamworks");
}

const CONTROL_TOKEN = randomBytes(32).toString("base64url");
process.env.IPTV_CONTROL_TOKEN = CONTROL_TOKEN;

// ── Ring buffer de logs do servidor (para o painel Debug do renderer) ────────
interface LogEntry {
  ts: number;
  level: "info" | "warn" | "error";
  source: "server" | "main";
  text: string;
}
const LOG_RING_MAX = 500;
const logRing: LogEntry[] = [];

function classifyLevel(text: string): LogEntry["level"] {
  const lower = text.toLowerCase();
  if (lower.includes("[error]") || lower.includes("error") || lower.includes("traceback"))
    return "error";
  if (lower.includes("[warn]") || lower.includes("warning")) return "warn";
  return "info";
}

function pushLog(source: LogEntry["source"], text: string, level?: LogEntry["level"]): void {
  const entry: LogEntry = {
    ts: Date.now(),
    level: level ?? classifyLevel(text),
    source,
    text,
  };
  logRing.push(entry);
  if (logRing.length > LOG_RING_MAX) logRing.splice(0, logRing.length - LOG_RING_MAX);
  // Empurra para todas as janelas abertas (renderer assina via window.electron.onServerLog).
  for (const win of BrowserWindow.getAllWindows()) {
    win.webContents.send("server:log", entry);
  }
}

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

const BACKEND_PORT = 8472;
const BACKEND_HOST = "127.0.0.1";
const BACKEND_WATCHDOG_INTERVAL_MS = 5000;
const BACKEND_WATCHDOG_FAILURE_LIMIT = 2;
const BACKEND_PROBE_TIMEOUT_MS = 2000;
const STREAM_PROBE_TIMEOUT_MS = 8000;
const ROOT = join(__dirname, "..", "..", "..", "..");
const BACKEND_URL = `http://${BACKEND_HOST}:${BACKEND_PORT}`;
const RENDERER_ICON_PATH = join(__dirname, "..", "renderer", "icons", "icon-512.png");
const RENDERER_TRAY_ICON_PATH = join(__dirname, "..", "renderer", "icons", "streamworks-tray-32.png");
const RUNTIME_TEMPLATE_ROOT = join(process.resourcesPath, "streamworks-template");
const PACKAGED_PYTHON_PATH = join(process.resourcesPath, "python", "bin", "python3");
const WINDOW_ICON_PATH = [
  ...(app.isPackaged ? [RENDERER_ICON_PATH] : []),
  join(ROOT, "assets", "streamworks.png"),
  RENDERER_ICON_PATH,
].find((path) => existsSync(path));
const TRAY_ICON_PATH = [
  ...(app.isPackaged ? [RENDERER_TRAY_ICON_PATH] : []),
  join(ROOT, "apps", "hub", "src", "renderer", "public", "icons", "streamworks-tray-32.png"),
  RENDERER_TRAY_ICON_PATH,
].find((path) => existsSync(path));

let tray: Tray | null = null;
let isQuitting = false;
let packagedWorkspaceRoot: string | null | undefined;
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

function loadDesktopWindowPreferences(): void {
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

function windowPreferencesSnapshot(): { minimizeToTray: boolean; trayAvailable: boolean } {
  return { minimizeToTray: minimizeToTrayEnabled, trayAvailable: tray !== null };
}

function setMinimizeToTray(enabled: boolean): { minimizeToTray: boolean; trayAvailable: boolean } {
  minimizeToTrayEnabled = enabled;
  const saved = persistWindowPreferences();
  if (!saved) pushLog("main", "não foi possível salvar preferência de minimizar para a bandeja", "warn");
  return windowPreferencesSnapshot();
}

function safeHttpUrl(raw: string): string | null {
  try {
    const parsed = new URL(raw);
    if (!["http:", "https:"].includes(parsed.protocol)) return null;
    return parsed.toString();
  } catch {
    return null;
  }
}

function safePlaybackUrl(raw: string): string | null {
  try {
    const parsed = new URL(raw);
    if (!["http:", "https:", "rtmp:", "rtmps:", "rtsp:", "udp:"].includes(parsed.protocol)) {
      return null;
    }
    return parsed.toString();
  } catch {
    return null;
  }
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

function openExternalSafe(raw: string): Promise<void> {
  const url = safeHttpUrl(raw);
  if (!url) return Promise.reject(new Error("URL externa bloqueada"));
  return shell.openExternal(url);
}

function getPreloadPath(): string {
  const cjsPreload = join(__dirname, "..", "preload", "index.cjs");
  if (existsSync(cjsPreload)) return cjsPreload;
  return join(__dirname, "..", "preload", "index.js");
}

function trustedRendererOptions() {
  return {
    backendUrl: BACKEND_URL,
    rendererFileUrl: pathToFileURL(
      join(__dirname, "..", "renderer", "index.html"),
    ).toString(),
    ...(process.env.ELECTRON_RENDERER_URL
      ? { devUrl: process.env.ELECTRON_RENDERER_URL }
      : {}),
  };
}

function isTrustedRenderer(rawUrl: string): boolean {
  return isTrustedRendererUrl(rawUrl, trustedRendererOptions());
}

function handleTrustedIpc(
  channel: (typeof TRUSTED_IPC_CHANNELS)[number],
  listener: (event: IpcMainInvokeEvent, ...args: any[]) => unknown,
): void {
  ipcMain.handle(channel, (event, ...args) => {
    const senderUrl = event.senderFrame?.url ?? event.sender.getURL();
    if (!isTrustedRenderer(senderUrl)) {
      throw new Error(`${IPC_UNTRUSTED_ORIGIN}: ${channel}`);
    }
    return listener(event, ...args);
  });
}

let mainWindow: BrowserWindow | null = null;
// ADD-04: link `streamworks://addon?url=…` que chegou e o renderer ainda não
// pegou (app aberto pelo link, ou janela ainda carregando).
let pendingAddonLink: string | null = findAddonLink(process.argv);

function deliverAddonLink(url: string | null): void {
  if (!url) return;
  pendingAddonLink = url;
  // Só o aviso vai por evento; a URL sai por `addon:take-link`, que confere a
  // origem do renderer como os demais canais.
  if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send("addon:link");
}
let pythonServer: ChildProcess | null = null;
let cachedMpvPath: string | null | undefined;
let cachedFfmpegPath: string | null | undefined;
let backendPortConflictHandled = false;
let externalBackendResponding = false;
let readyNotificationSent = false;
let backendRestartTimer: ReturnType<typeof setTimeout> | null = null;
let backendReadyTimer: ReturnType<typeof setTimeout> | null = null;
let backendReadyGeneration = 0;
let externalBackendWatchdogTimer: ReturnType<typeof setTimeout> | null = null;
let externalBackendWatchdogFailures = 0;
let backendRestartAttempts = 0;
let backendShutdownPromise: Promise<void> | null = null;

const playbackContexts = new PlaybackContexts();

function parseHlsLines(manifest: string): string[] {
  return manifest
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line.length > 0);
}

// Chromium descarta Cookie em redirects automáticos. Cada salto recebe o
// contexto declarado, sem compartilhar cookies pela session do renderer.
async function fetchUpstream(url: string, headers: PlaybackHeaders, signal?: AbortSignal): Promise<Response> {
  let current = url;
  for (let hop = 0; hop <= 8; hop++) {
    const result = await new Promise<Response | string>((resolve, reject) => {
      const req = net.request({ url: current, redirect: "manual", useSessionCookies: !headers.Cookie, referrerPolicy: headers.Referer ? "unsafe-url" : undefined });
      const abort = () => { cleanup(); req.abort(); };
      const cleanup = () => signal?.removeEventListener("abort", abort);
      // ClientRequest é Writable: close pode ocorrer após enviar o GET,
      // enquanto a resposta ainda é infinita. O cleanup pertence à resposta.
      req.on("error", (error) => { cleanup(); reject(error); });
      if (signal?.aborted) { reject(new Error("Upstream aborted")); req.abort(); return; }
      signal?.addEventListener("abort", abort, { once: true });
      for (const [name, value] of Object.entries(headers)) req.setHeader(name, value);
      req.on("redirect", (_status, _method, redirectUrl) => {
        const next = safeHttpUrl(redirectUrl);
        cleanup();
        if (next) resolve(next);
        else reject(new Error("Unsupported upstream redirect"));
        req.abort();
      });
      req.on("response", (incoming) => {
        const source = incoming as unknown as Readable;
        source.on("end", cleanup);
        source.on("close", cleanup);
        source.on("error", cleanup);
        const responseHeaders = new Headers();
        for (const [name, value] of Object.entries(incoming.headers)) {
          responseHeaders.set(name, Array.isArray(value) ? value.join(", ") : value);
        }
        const upstream = new AbortController();
        upstream.signal.addEventListener("abort", abort, { once: true });
        const nullBody = [204, 205, 304].includes(incoming.statusCode);
        if (nullBody) source.resume();
        const body = nullBody ? null : abortableBody(Readable.toWeb(source) as ReadableStream<Uint8Array>, upstream);
        const response = new Response(body, { status: incoming.statusCode, headers: responseHeaders });
        // Guarda a URL real para resolver os caminhos relativos do HLS.
        Object.defineProperty(response, "url", { value: current });
        resolve(response);
      });
      req.end();
    });
    if (typeof result !== "string") return result;
    current = result;
  }
  throw new Error("Too many upstream redirects");
}

async function fetchUpstreamText(url: string, headers: PlaybackHeaders): Promise<string> {
  const resp = await fetchUpstream(url, headers);
  return resp.text();
}

function pickHlsVariant(manifest: string, baseUrl: string): string {
  const lines = parseHlsLines(manifest);
  let pendingBandwidth = -1;
  let bestBandwidth = -1;
  let bestUrl = "";

  for (const line of lines) {
    if (line.startsWith("#EXT-X-STREAM-INF")) {
      const match = /(?:^|,)BANDWIDTH=(\d+)/.exec(line);
      pendingBandwidth = match ? Number(match[1]) : 0;
      continue;
    }
    if (line.startsWith("#")) continue;
    if (pendingBandwidth >= 0) {
      if (pendingBandwidth >= bestBandwidth) {
        bestBandwidth = pendingBandwidth;
        bestUrl = resolveSegmentUrl(line, new URL(baseUrl));
      }
      pendingBandwidth = -1;
    }
  }

  return bestUrl || baseUrl;
}

function parseHlsTargetDuration(manifest: string): number {
  const match = /^#EXT-X-TARGETDURATION:(\d+)/m.exec(manifest);
  return match ? Math.max(1, Number(match[1])) : 6;
}

function parseHlsSegments(manifest: string, baseUrl: string): string[] {
  const base = new URL(baseUrl);
  return parseHlsLines(manifest)
    .filter((line) => !line.startsWith("#"))
    .map((line) => resolveSegmentUrl(line, base));
}

async function createHlsTsRelayResponse(targetUrl: string, headers: PlaybackHeaders): Promise<Response> {
  let mediaUrl = targetUrl;
  const initialManifest = await fetchUpstreamText(targetUrl, headers);
  if (initialManifest.includes("#EXT-X-STREAM-INF")) {
    mediaUrl = pickHlsVariant(initialManifest, targetUrl);
  }

  const sent = new Set<string>();
  let cancelled = false;
  const gate = createStreamGate<Uint8Array>();
  const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

  const body = new ReadableStream<Uint8Array>({
    async start(controller) {
      gate.attach(controller);
      let failures = 0;
      try {
        while (!cancelled) {
          let manifest: string;
          try {
            manifest = await fetchUpstreamText(mediaUrl, headers);
            failures = 0;
          } catch (err) {
            // Uma playlist que falha uma vez não encerra o live; o player
            // ainda tem buffer para cobrir alguns segundos de retentativa.
            if (++failures > 5) throw err;
            await sleep(1000 * failures);
            continue;
          }
          const targetDuration = parseHlsTargetDuration(manifest);
          const segments = parseHlsSegments(manifest, mediaUrl);
          const pending = segments.filter((segment) => !sent.has(segment));
          const batch = sent.size === 0 ? pending.slice(-2) : pending;

          for (const segment of batch) {
            if (cancelled) break;
            sent.add(segment);
            try {
              const resp = await fetchUpstream(segment, headers);
              if (!resp.ok) continue;
              gate.enqueue(new Uint8Array(await resp.arrayBuffer()));
            } catch {
              // segmento perdido vira um salto curto; o gap é pulado no renderer
            }
          }

          if (manifest.includes("#EXT-X-ENDLIST")) break;
          await sleep(Math.max(1000, targetDuration * 500));
        }
        gate.close();
      } catch (err) {
        gate.error(err);
      }
    },
    cancel() {
      cancelled = true;
      gate.release();
    },
  });

  return new Response(body, {
    status: 200,
    headers: {
      "Access-Control-Allow-Origin": "*",
      "Content-Type": "video/mp2t",
    },
  });
}

async function findFfmpegPath(): Promise<string | null> {
  if (cachedFfmpegPath !== undefined) return cachedFfmpegPath;

  const candidates = ["/usr/bin/ffmpeg", "/bin/ffmpeg", "/usr/local/bin/ffmpeg"];
  for (const candidate of candidates) {
    if (existsSync(candidate)) {
      cachedFfmpegPath = candidate;
      return candidate;
    }
  }

  cachedFfmpegPath = await new Promise<string | null>((resolve) => {
    execFile("which", ["ffmpeg"], (err, stdout) => {
      const found = stdout.toString().trim();
      resolve(err || !found ? null : found);
    });
  });
  return cachedFfmpegPath;
}

/**
 * Roda a janela de diagnóstico e diz se o vídeo precisa ser recodificado.
 *
 * Best-effort: qualquer falha responde `false` e mantém o caminho barato
 * (`-c:v copy`). Um diagnóstico que trava não pode segurar o fallback.
 */
async function probeVideoReencode(
  ffmpegPath: string,
  targetUrl: string,
  headerLines: string,
  userAgent: string,
): Promise<{ reencode: boolean; duration: number | null }> {
  return new Promise((resolve) => {
    let stderr = "";
    let settled = false;
    const finish = (damaged: boolean) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      try { probe.kill("SIGKILL"); } catch { /* já encerrado */ }
      const match = /Duration: (\d+):(\d+):(\d+(?:\.\d+)?)/.exec(stderr);
      const duration = match ? Number(match[1]) * 3600 + Number(match[2]) * 60 + Number(match[3]) : null;
      resolve({ reencode: damaged, duration });
    };
    const probe = spawn(
      ffmpegPath,
      damageProbeArgs(targetUrl, headerLines, userAgent),
      { stdio: ["ignore", "ignore", "pipe"] },
    );
    // Teto duro: origem que nunca responde não pode adiar o fallback para sempre.
    const timer = setTimeout(() => finish(false), DAMAGED_VIDEO_PROBE_SECONDS * 4000);
    probe.stderr?.on("data", (chunk: Buffer) => { stderr += chunk.toString("utf-8"); });
    probe.on("error", () => finish(false));
    probe.on("close", () => finish(needsVideoReencode(stderr)));
  });
}

async function createHlsTranscodeResponse(targetUrl: string, headers: PlaybackHeaders, startMs: number, metadata: boolean, signal: AbortSignal): Promise<Response> {
  const ffmpegPath = await findFfmpegPath();
  if (!ffmpegPath) {
    return new Response("ffmpeg não encontrado para transcodificar áudio incompatível", { status: 503 });
  }

  const headerLines = ffmpegHeaderLines(headers);

  // Este é o último recurso: hls.js e o relay TS já falharam. Se o vídeo chega
  // corrompido da origem, `-c:v copy` propaga o defeito e o Chromium devolve
  // MEDIA_ERR_DECODE — o fallback falharia pelo mesmo motivo do caminho direto.
  const diagnostic = startMs ? null : await probeVideoReencode(ffmpegPath, targetUrl, headerLines, headers["User-Agent"]);
  if (metadata) {
    return Response.json({ duration: diagnostic?.duration }, { headers: { "Access-Control-Allow-Origin": "*" } });
  }
  if (signal.aborted) return new Response(null, { status: 499 });
  // A cópia após -ss inclui o GOP anterior. Descarte-o para respeitar o destino.
  const reencode = startMs > 0 || diagnostic?.reencode;
  const videoArgs = reencode
    ? ["-c:v", "libx264", "-preset", "veryfast", "-b:v", "2M", "-maxrate", "2.5M",
       "-bufsize", "4M", "-profile:v", "high", "-pix_fmt", "yuv420p"]
    : ["-c:v", "copy"];
  if (reencode) {
    pushLog("main", "[ffmpeg] convertendo vídeo para H.264", "info");
  }

  const child = spawn(
    ffmpegPath,
    [
      "-hide_banner",
      "-loglevel", "warning",
      // Input MPEG-TS de IPTV costuma vir com PTS faltante e frames AAC
      // truncados; sem isto o re-codificador (-c:a aac) morre em exit 255.
      // Sem o índice do MKV, -ss pode ler minutos de vídeo pela rede
      // antes de alcançar o primeiro quadro solicitado.
      "-fflags", startMs ? "+discardcorrupt+genpts+igndts" : "+discardcorrupt+genpts+igndts+ignidx",
      "-err_detect", "ignore_err",
      "-user_agent", headers["User-Agent"],
      "-headers", `${headerLines}\r\n`,
      // Origem live que fecha a conexão não pode encerrar o fMP4 do player.
      // reconnect_at_eof só vale para TS live: em HLS refaria cada segmento e
      // num arquivo (mp4/mkv) reabriria o VOD em loop infinito no fim.
      // reconnect_streamed segue a mesma regra: em lista HLS sem Content-Length
      // o FFmpeg a pediria de novo sem pausa.
      "-reconnect", "1", "-reconnect_delay_max", "5",
      ...(/\.(ts|m2ts|mpegts)($|\?)/i.test(new URL(targetUrl).pathname) ? ["-reconnect_streamed", "1", "-reconnect_at_eof", "1"] : []),
      ...(startMs ? ["-ss", (startMs / 1000).toFixed(3)] : []),
      "-i", targetUrl,
      "-map", "0:v:0",
      "-map", "0:a:0?",
      ...videoArgs,
      "-c:a", "aac",
      "-b:a", "128k",
      "-movflags", "frag_keyframe+empty_moov+default_base_moof",
      "-f", "mp4",
      "pipe:1",
    ],
    { stdio: ["ignore", "pipe", "pipe"] },
  );

  child.stderr?.on("data", (chunk: Buffer) => {
    const text = chunk.toString("utf-8").trim();
    if (text) pushLog("main", `[ffmpeg] ${text}`, "warn");
  });

  // ffmpeg segue drenando stdout depois que o consumidor cancela; sem o portão,
  // o enqueue tardio roda dentro de um handler síncrono de socket e derruba o
  // main process com ERR_INVALID_STATE.
  const gate = createStreamGate<Uint8Array>();

  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      gate.attach(controller);
      child.stdout?.on("data", (chunk: Buffer) => gate.enqueue(new Uint8Array(chunk)));
      child.stdout?.on("end", () => gate.close());
      child.stdout?.on("error", (err: Error) => gate.error(err));
      child.on("error", (err: Error) => gate.error(err));
      child.on("close", (code) => {
        if (code && code !== 0) pushLog("main", `[ffmpeg] transcode exited with code ${code}`, "warn");
        gate.close();
      });
    },
    cancel() {
      gate.release();
      if (!child.killed) child.kill("SIGTERM");
    },
  });

  return new Response(body, {
    status: 200,
    headers: {
      "Access-Control-Allow-Origin": "*",
      "Content-Type": "video/mp4",
    },
  });
}

// Mantém o probe como fallback para respostas sem URL final. O transporte
// controlado já conserva a base real, inclusive os headers em cada redirect.
async function resolveFinalUrl(url: string, headers: PlaybackHeaders): Promise<string> {
  return (await probeStream(url, headers)).finalUrl || url;
}

// ── iptv:// protocol handler (native Electron, usa net.request) ─────────────

function abortableBody(
  source: ReadableStream<Uint8Array> | null,
  upstream: AbortController,
): ReadableStream<Uint8Array> | null {
  if (!source) return null;
  const reader = source.getReader();
  return new ReadableStream<Uint8Array>({
    async pull(controller) {
      try {
        const next = await reader.read();
        if (next.done) controller.close();
        else controller.enqueue(next.value);
      } catch (err) {
        controller.error(err);
      }
    },
    cancel(reason) {
      upstream.abort(reason);
    },
  });
}

function setupIptvProtocol(): void {
  session.defaultSession.protocol.handle("iptv", async (request) => {
    let targetUrl: string;
    let context: string | undefined;
    let headers = upstreamHeaders({});
    try {
      const parsed = new URL(request.url);
      context = parsed.searchParams.get("context") || undefined;
      if (context) {
        const specific = playbackContexts.get(context);
        if (!specific) return new Response("Unknown playback context", { status: 403 });
        headers = upstreamHeaders(specific);
      }
      const urlParam = parsed.searchParams.get("url");
      if (!urlParam)
        return new Response("Missing url parameter", { status: 400 });
      const safeUrl = safeHttpUrl(urlParam);
      if (!safeUrl)
        return new Response("Unsupported upstream protocol", { status: 400 });
      targetUrl = safeUrl;
      if (parsed.searchParams.get("mode") === "hls-ts") {
        return createHlsTsRelayResponse(targetUrl, headers);
      }
      if (parsed.searchParams.get("mode") === "hls-transcode") {
        const start = parsed.searchParams.get("startMs") ?? "0";
        if (!/^\d{1,8}$/.test(start) || Number(start) > 86400000) return new Response(null, { status: 400 });
        return createHlsTranscodeResponse(targetUrl, headers, Number(start), parsed.searchParams.get("metadata") === "1", request.signal);
      }
    } catch {
      return new Response("Bad request", { status: 400 });
    }

    // VOD progressivo (MP4/MKV) só é seekable se o Range do <video> chegar ao
    // upstream e o 206 voltar com Content-Range. Sem isso o Chromium recebe o
    // arquivo desde o byte 0 a cada seek e o filme reinicia em 00:00.
    const range = request.headers.get("range");
    // Quando o <video> aborta a requisição (seek, troca de canal), o Electron
    // cancela o stream devolvido pelo handler, mas não repassa isso ao corpo do
    // net.fetch. Sem abortar à mão a conexão upstream segue aberta; seis delas
    // esgotam o pool por host do Chromium e todo stream daquele host trava.
    const upstream = new AbortController();
    const liveHint = new URL(request.url).searchParams.get("live") === "1";
    const reopenLive: ReopenUpstream = async (signal) => {
      const next = await fetchUpstream(targetUrl, headers, signal);
      // 502 de limite de conexões ou página HTML não são mídia: conta como falha.
      if (next.ok && !/^text\//i.test(next.headers.get("content-type") ?? "")) return next.body;
      await next.body?.cancel().catch(() => {});
      return null;
    };
    try {
      const resp = await fetchUpstream(targetUrl, range ? { ...headers, Range: range } : headers, upstream.signal);

      const contentType = resp.headers.get("content-type") ?? "";
      const ctBase = contentType.toLowerCase().split(";")[0].trim();
      const responseUrl = resp.url || targetUrl;

      // Content-Type binário de mídia tem prioridade absoluta: alguns servidores
      // entregam MPEG-TS cru numa URL terminada em .m3u8 (ex: shorteners que
      // redirecionam para video/mp2t). Reescrever esses bytes como texto de
      // manifest os corrompe → tela preta. Nunca tratar como HLS nesse caso.
      const BINARY_MEDIA_CT = new Set([
        "video/mp2t",
        "video/mpeg",
        "audio/mp2t",
        "video/mp4",
        "application/mp4",
        "video/webm",
        "video/ogg",
      ]);
      const ctIsBinaryMedia = BINARY_MEDIA_CT.has(ctBase);
      const ctIsHls =
        ctBase.includes("mpegurl") || ctBase.includes("x-mpegurl");

      const outHeaders: Record<string, string> = {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
      };

      // Heurística por extensão só vale quando o servidor não declarou um
      // content-type de mídia binária explícito.
      const extLooksHls =
        /\.m3u8?($|\?)/i.test(targetUrl) || /\.m3u8?($|\?)/i.test(responseUrl);
      // Há servidor de filmes que entrega o manifesto como `text/plain`, com
      // nome `.txt` ou sem extensão nenhuma. O sniff abaixo confirma.
      const textBody = ctBase === "text/plain" && !range && resp.status === 200;
      const maybeHls = !ctIsBinaryMedia && (ctIsHls || extLooksHls || textBody);

      if (maybeHls) {
        // Confirma por sniff dos primeiros bytes: HLS real começa com #EXTM3U.
        // Não use arrayBuffer() antes de confirmar: alguns shorteners anunciam
        // .m3u8 mas redirecionam para MPEG-TS contínuo; bufferizar isso trava
        // para sempre e o player fica carregando.
        const reader = resp.body?.getReader();
        if (!reader) {
          outHeaders["Content-Type"] = contentType || "application/octet-stream";
          return new Response(null, { status: resp.status, headers: outHeaders });
        }
        const firstRead = await reader.read();
        const firstChunk = firstRead.value ?? new Uint8Array();
        const head = Buffer.from(firstChunk.subarray(0, 16)).toString("utf-8").trimStart();
        if (head.startsWith("#EXTM3U")) {
          const chunks = [firstChunk];
          let done = firstRead.done;
          while (!done) {
            const next = await reader.read();
            done = next.done;
            if (next.value) chunks.push(next.value);
          }
          // Transportes antigos podem deixar resp.url vazio; sem a URL final,
          // segmentos relativos resolvem no host errado. O probe usa o
          // mesmo contexto para obter a base correta do rewrite.
          let baseUrl = responseUrl;
          if (!resp.url) {
            const finalUrl = await resolveFinalUrl(targetUrl, headers);
            if (finalUrl) baseUrl = finalUrl;
          }
          const buf = Buffer.concat(chunks.map((chunk) => Buffer.from(chunk)));
          const rewritten = rewriteHlsManifest(buf.toString("utf-8"), baseUrl, context);
          outHeaders["Content-Type"] =
            "application/vnd.apple.mpegurl; charset=utf-8";
          return new Response(rewritten, {
            status: resp.status,
            headers: outHeaders,
          });
        }
        // Não era manifest — repassa o primeiro chunk já lido e continua o
        // stream sem bufferizar. Isso cobre .m3u8 que vira MPEG-TS live.
        outHeaders["Content-Type"] = contentType || "application/octet-stream";
        const body = reconnectingLiveBody(reader, liveHint ? reopenLive : null, upstream, firstChunk);
        return new Response(body, { status: resp.status, headers: outHeaders });
      }

      outHeaders["Content-Type"] = contentType || "application/octet-stream";
      for (const name of ["Content-Length", "Content-Range", "Accept-Ranges"]) {
        const value = resp.headers.get(name);
        if (value) outHeaders[name] = value;
      }
      // Só o stream principal marcado pelo renderer (live=1) é religado: um
      // segmento, chave ou init em octet-stream chunked também chega sem
      // Content-Length e não pode ser reaberto nem alinhado como TS.
      const live = liveHint && resp.status === 200 && resp.body
        && isReconnectableLive(contentType, resp.headers.get("content-length"), Boolean(range));
      return new Response(live ? reconnectingLiveBody(resp.body!.getReader(), reopenLive, upstream) : abortableBody(resp.body, upstream), {
        status: resp.status,
        headers: outHeaders,
      });
    } catch (err: unknown) {
      // A mensagem vem do upstream: sem quebra de linha, não forja entrada no log.
      // Remover (e não trocar por espaço) é a forma que a query js/log-injection
      // do CodeQL reconhece como sanitização.
      const msg = (err instanceof Error ? err.message : String(err)).replace(/\n|\r/g, "");
      console.error("[iptv-proto] upstream error:", msg);
      return new Response(`Proxy error: ${msg}`, { status: 502 });
    }
  });

  console.log("[proto] iptv:// handler registrado");
}

// ── Python backend (optional — needed for channel data) ────────────────────

const REQUIRED_BACKEND_API_VERSION = 2;
const REQUIRED_BACKEND_CAPABILITY = "scoped_job_control";

async function probeExistingBackend(
  requireWebApp = false,
  requireCompatible = false,
): Promise<boolean> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), BACKEND_PROBE_TIMEOUT_MS);
  timeout.unref();
  try {
    const resp = await net.fetch(`${BACKEND_URL}/api/state`, {
      bypassCustomProtocolHandlers: true,
      headers: { "X-IPTV-Control-Token": CONTROL_TOKEN },
      signal: controller.signal,
    } as RequestInit);
    if (!resp.ok) return false;

    const state: unknown = await resp.json();
    if (typeof state !== "object" || state === null || !("ok" in state) || state.ok !== true) {
      return false;
    }
    if (
      requireCompatible
      && !isCompatibleBackendState(
        state,
        REQUIRED_BACKEND_API_VERSION,
        REQUIRED_BACKEND_CAPABILITY,
        requireWebApp,
      )
    ) {
      return false;
    }
    return !requireWebApp || ("web_app" in state && state.web_app === true);
  } catch {
    return false;
  } finally {
    clearTimeout(timeout);
  }
}

function stopBackendReadyPolling(): void {
  backendReadyGeneration += 1;
  if (backendReadyTimer) {
    clearTimeout(backendReadyTimer);
    backendReadyTimer = null;
  }
}

function beginBackendReadyPolling(): void {
  stopBackendReadyPolling();
  const generation = backendReadyGeneration;
  void notifyWhenBackendReady(0, generation);
}

async function notifyWhenBackendReady(attempt: number, generation: number): Promise<void> {
  if (isQuitting || generation !== backendReadyGeneration || attempt >= 20) return;
  if (await probeExistingBackend(false, true)) {
    if (isQuitting || generation !== backendReadyGeneration) return;
    backendRestartAttempts = 0;
    if (!readyNotificationSent && Notification.isSupported()) {
      new Notification({
        title: "StreamWorks Hub",
        body: "Biblioteca e serviços locais estão prontos.",
        icon: WINDOW_ICON_PATH,
        silent: true,
      }).show();
    }
    readyNotificationSent = true;
    return;
  }
  if (isQuitting || generation !== backendReadyGeneration) return;
  backendReadyTimer = setTimeout(() => {
    backendReadyTimer = null;
    void notifyWhenBackendReady(attempt + 1, generation);
  }, 600);
  backendReadyTimer.unref();
}

function stopExternalBackendWatchdog(): void {
  if (externalBackendWatchdogTimer) {
    clearTimeout(externalBackendWatchdogTimer);
    externalBackendWatchdogTimer = null;
  }
  externalBackendWatchdogFailures = 0;
}

function scheduleExternalBackendWatchdog(): void {
  if (
    isQuitting ||
    !backendPortConflictHandled ||
    !externalBackendResponding ||
    externalBackendWatchdogTimer
  ) {
    return;
  }
  externalBackendWatchdogTimer = setTimeout(() => {
    externalBackendWatchdogTimer = null;
    void checkExternalBackendHealth();
  }, BACKEND_WATCHDOG_INTERVAL_MS);
  externalBackendWatchdogTimer.unref();
}

async function checkExternalBackendHealth(): Promise<void> {
  if (isQuitting || !backendPortConflictHandled || !externalBackendResponding) return;
  const responding = await probeExistingBackend(false, true);
  if (isQuitting || !backendPortConflictHandled || !externalBackendResponding) return;
  if (responding) {
    externalBackendWatchdogFailures = 0;
    scheduleExternalBackendWatchdog();
    return;
  }

  externalBackendWatchdogFailures += 1;
  if (externalBackendWatchdogFailures < BACKEND_WATCHDOG_FAILURE_LIMIT) {
    scheduleExternalBackendWatchdog();
    return;
  }

  pushLog(
    "main",
    "backend externo parou de responder; iniciando backend próprio",
    "warn",
  );
  stopExternalBackendWatchdog();
  backendPortConflictHandled = false;
  externalBackendResponding = false;
  scheduleBackendRestart("backend externo indisponível");
}

async function handleBackendPortConflict(): Promise<void> {
  if (backendPortConflictHandled) return;
  backendPortConflictHandled = true;

  externalBackendResponding = await probeExistingBackend();
  const compatibleBackendResponding =
    externalBackendResponding && await probeExistingBackend(false, true);
  if (compatibleBackendResponding) {
    const message =
      `porta ${BACKEND_PORT} já está em uso; reaproveitando backend existente em ${BACKEND_URL}. ` +
      "O controle será autenticado pelo cookie local emitido pelo próprio backend.";
    console.info("[main]", message);
    pushLog("main", message, "info");
    scheduleExternalBackendWatchdog();
    return;
  }

  if (externalBackendResponding) {
    const message =
      `porta ${BACKEND_PORT} ocupada por um backend StreamWorks incompatível. ` +
      "Feche a versão antiga e abra o app novamente para habilitar os controles.";
    console.error("[main]", message);
    pushLog("main", message, "error");
    return;
  }

  const message =
    `porta ${BACKEND_PORT} já está em uso, mas ${BACKEND_URL}/api/state não respondeu. ` +
    "Feche o processo que ocupa a porta 8472 e abra o app novamente.";
  console.error("[main]", message);
  pushLog("main", message, "error");
}

function scheduleBackendRestart(reason: string): void {
  if (isQuitting || backendPortConflictHandled || backendRestartTimer || pythonServer) return;
  const delay = Math.min(10_000, 750 * (2 ** Math.min(backendRestartAttempts, 4)));
  backendRestartAttempts += 1;
  pushLog("main", `reiniciando backend em ${delay}ms (${reason})`, "warn");
  backendRestartTimer = setTimeout(() => {
    backendRestartTimer = null;
    if (isQuitting || backendPortConflictHandled) return;
    startPythonServer();
    beginBackendReadyPolling();
  }, delay);
  backendRestartTimer.unref();
}

function prepareBackendWorkspace(): string | null {
  // A raiz também define onde a trilha de eventos é gravada, para que Hub e
  // backend escrevam no mesmo arquivo.
  if (!app.isPackaged) {
    setEventsRoot(ROOT);
    return ROOT;
  }
  if (packagedWorkspaceRoot !== undefined) {
    setEventsRoot(packagedWorkspaceRoot);
    return packagedWorkspaceRoot;
  }

  if (!existsSync(RUNTIME_TEMPLATE_ROOT)) {
    const message = `runtime template not found: ${RUNTIME_TEMPLATE_ROOT}`;
    console.error("[main]", message);
    pushLog("main", message, "error");
    packagedWorkspaceRoot = null;
    return null;
  }

  const workspace = join(app.getPath("userData"), "workspace");
  try {
    mkdirSync(workspace, { recursive: true });
    // Código e renderer acompanham cada atualização; config do operador é criada
    // só na primeira execução para não sobrescrever fontes e preferências locais.
    for (const entry of ["src", "apps"]) {
      cpSync(join(RUNTIME_TEMPLATE_ROOT, entry), join(workspace, entry), {
        recursive: true,
        force: true,
      });
    }
    const config = join(workspace, "config");
    if (!existsSync(config)) {
      cpSync(join(RUNTIME_TEMPLATE_ROOT, "config"), config, {
        recursive: true,
      });
    }
    cpSync(join(RUNTIME_TEMPLATE_ROOT, "streamworks"), join(workspace, "streamworks"), {
      force: true,
    });
    packagedWorkspaceRoot = workspace;
    setEventsRoot(workspace);
    return workspace;
  } catch (err: unknown) {
    const detail = err instanceof Error ? err.message : String(err);
    const message = `failed to prepare packaged workspace: ${detail}`;
    console.error("[main]", message);
    pushLog("main", message, "error");
    packagedWorkspaceRoot = null;
    return null;
  }
}

function startPythonServer(): void {
  if (pythonServer) return;
  stopExternalBackendWatchdog();
  backendPortConflictHandled = false;
  externalBackendResponding = false;

  const workspace = prepareBackendWorkspace();
  if (!workspace) return;
  const serverScript = join(workspace, "src", "control_room_server.py");
  if (!existsSync(serverScript)) {
    console.warn("[main] server script not found:", serverScript);
    return;
  }

  let pythonExecutable = "python3";
  if (app.isPackaged && existsSync(PACKAGED_PYTHON_PATH)) {
    pythonExecutable = PACKAGED_PYTHON_PATH;
    const message = `usando runtime Python portátil: ${pythonExecutable}`;
    console.log("[main]", message);
    pushLog("main", message);
  } else if (app.isPackaged) {
    const message =
      `runtime Python portátil ausente em ${PACKAGED_PYTHON_PATH}; ` +
      "usando python3 do PATH como fallback";
    console.warn("[main]", message);
    pushLog("main", message, "warn");
  }

  const child = spawn(
    pythonExecutable,
    [
      "-I",
      "-u",
      serverScript,
      "--host",
      BACKEND_HOST,
      "--port",
      String(BACKEND_PORT),
    ],
    {
      cwd: workspace,
      stdio: ["ignore", "pipe", "pipe"],
      // Process group próprio: se o Electron morrer abruptamente (SIGKILL/
      // GPU crash), o Python filho seria reparentado para init e continuaria
      // ocupando a porta 8472, confundindo o próximo lançamento (entra no
      // branch "reaproveitando backend" com estado inconsistente → tela
      // preta). Com detached=true podemos matar todo o grupo (-pid) no
      // shutdown. O `child.unref()` fica de fora: precisamos do PID vivo.
      detached: true,
      env: sanitizedPythonEnvironment(),
    },
  );
  pythonServer = child;
  const spawnedAt = Date.now();
  emitEvent("process", "backend_spawn", {
    ok: true,
    component: "hub",
    port: BACKEND_PORT,
    packaged: app.isPackaged,
  });

  child.stdout?.on("data", (data) => {
    const line = data.toString().trim();
    if (line) {
      console.log("[server]", line);
      pushLog("server", line);
    }
  });
  child.stderr?.on("data", (data) => {
    const text = data.toString().trim();
    if (!text) return;

    // EADDRINUSE é um fluxo recuperável: o Hub reaproveita o backend já ativo.
    // Não espelhar a linha crua "[error]" no Debug evita um falso alarme e a
    // mensagem consolidada abaixo descreve o estado que realmente importa.
    if (isBackendPortConflict(null, text)) {
      console.info("[server] backend já ativo; verificando instância existente");
      void handleBackendPortConflict();
      return;
    }

    console.log("[server]", text);
    // stderr do pipeline traz [info]/[warn]/[error] — classifyLevel resolve.
    pushLog("server", text);
  });
  child.on("error", (err) => {
    const message = `falha ao iniciar backend Python: ${err.message}`;
    console.error("[main]", message);
    pushLog("main", message, "error");
    emitEvent("process", "backend_spawn", {
      ok: false,
      component: "hub",
      error: err.message,
    });
  });
  child.on("close", (code) => {
    const portConflict = isBackendPortConflict(code);
    console.log(
      portConflict
        ? `[main] backend filho encerrou: porta ${BACKEND_PORT} já atendida`
        : `[main] server exited (code ${code})`,
    );
    emitEvent("process", "backend_exit", {
      ok: code === 0 || portConflict,
      component: "hub",
      durationMs: Date.now() - spawnedAt,
      code,
      port_conflict: portConflict,
    });
    // A mensagem consolidada de handleBackendPortConflict é o único log do
    // caso recuperável; não duplicar a saída do filho no painel Debug.
    if (portConflict) {
      void handleBackendPortConflict();
    } else if (backendPortConflictHandled) {
      const level = externalBackendResponding ? "warn" : "error";
      pushLog("main", `server exited (code ${code})`, level);
    } else {
      pushLog("main", `server exited (code ${code})`, "warn");
    }
    const wasCurrentServer = pythonServer === child;
    if (wasCurrentServer) pythonServer = null;
    if (wasCurrentServer && !backendPortConflictHandled) {
      scheduleBackendRestart(`saída ${code ?? "desconhecida"}`);
    }
  });
}

function stopPythonServer(): Promise<void> {
  stopBackendReadyPolling();
  stopExternalBackendWatchdog();
  if (backendRestartTimer) {
    clearTimeout(backendRestartTimer);
    backendRestartTimer = null;
  }
  if (backendShutdownPromise) return backendShutdownPromise;
  const child = pythonServer;
  pythonServer = null;
  if (!child) return Promise.resolve();

  // Backend é spawnado com detached:true (process group próprio). Matar só o
  // PID deixaria netos (ex.: mpv spawnado pelo servidor) vivos. Mata o grupo
  // inteiro (-pid) para garantir liberação da porta e limpeza completa.
  const childWithGroup = child as ChildProcess & { pid: number };
  const killProcessGroup = (signal: NodeJS.Signals): boolean => {
    const pid = childWithGroup.pid;
    if (!pid) return false;
    try {
      process.kill(-pid, signal);
      return true;
    } catch {
      // Grupo pode já ter saído; cai de volta para o kill direto do child.
      return child.kill(signal);
    }
  };

  const shutdown = terminateChildProcess(child, {
    kill: killProcessGroup,
  }).then((result) => {
    const level = result === "killed" || result === "force-timeout" ? "warn" : "info";
    pushLog("main", `backend shutdown: ${result}`, level);
  });
  const trackedShutdown = shutdown.finally(() => {
    if (backendShutdownPromise === trackedShutdown) backendShutdownPromise = null;
  });
  backendShutdownPromise = trackedShutdown;
  return trackedShutdown;
}

function sanitizedPythonEnvironment(): NodeJS.ProcessEnv {
  const env: NodeJS.ProcessEnv = { ...process.env };
  const unsafePythonKeys = new Set(["PYTHONHOME", "PYTHONPATH", "PYTHONUSERBASE"]);
  for (const key of Object.keys(env)) {
    if (unsafePythonKeys.has(key.toUpperCase())) delete env[key];
  }
  env.PYTHONNOUSERSITE = "1";
  env.PYTHONUNBUFFERED = "1";
  env.IPTV_CONTROL_TOKEN = CONTROL_TOKEN;
  // Backend herda o boot_id do Hub: os eventos dos dois processos ficam na
  // mesma linha do tempo do diagnóstico.
  env.IPTV_BOOT_ID = BOOT_ID;
  return env;
}

async function findMpvPath(): Promise<string | null> {
  if (cachedMpvPath !== undefined) return cachedMpvPath;

  const candidates = ["/usr/bin/mpv", "/bin/mpv", "/usr/local/bin/mpv"];
  for (const candidate of candidates) {
    if (existsSync(candidate)) {
      cachedMpvPath = candidate;
      return candidate;
    }
  }

  cachedMpvPath = await new Promise<string | null>((resolve) => {
    execFile("which", ["mpv"], (err, stdout) => {
      const found = stdout.toString().trim();
      resolve(err || !found ? null : found);
    });
  });
  return cachedMpvPath;
}

async function probeStream(
  url: string,
  headers: PlaybackHeaders = UPSTREAM_HEADERS,
): Promise<{
  ok: boolean;
  status?: number;
  contentType?: string;
  finalUrl?: string;
  error?: string;
  errorCode?: string;
}> {
  let parsed: URL;
  try {
    parsed = new URL(url);
  } catch {
    return { ok: false, error: "URL malformada — impossível conectar", errorCode: "bad_url" };
  }

  if (!["http:", "https:"].includes(parsed.protocol)) {
    // RTMP/RTSP/outros — não há como fazer probe HTTP; assume alive para o player tentar
    return { ok: true };
  }

  try {
    // Probe por headers via net.request. net.fetch pode ficar preso em origens
    // live que redirecionam para MPEG-TS infinito; aqui resolvemos assim que os
    // headers chegam e abortamos o corpo.
    return await new Promise<{
      ok: boolean;
      status?: number;
      contentType?: string;
      finalUrl?: string;
      error?: string;
      errorCode?: string;
    }>((resolve) => {
      let finalUrl = url;
      let settled = false;
      let req: ReturnType<typeof net.request> | null = null;
      const timer = setTimeout(() => {
        settle({ ok: false, error: "Timeout — origem não respondeu no prazo", errorCode: "timeout" });
      }, STREAM_PROBE_TIMEOUT_MS);
      const settle = (result: {
        ok: boolean;
        status?: number;
        contentType?: string;
        finalUrl?: string;
        error?: string;
        errorCode?: string;
      }): void => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        try { req?.abort(); } catch { /* noop */ }
        resolve(result);
      };
      const open = (requestUrl: string, hop: number): void => {
        try {
          const activeReq = net.request({ url: requestUrl, redirect: "manual", referrerPolicy: headers.Referer ? "unsafe-url" : undefined });
          req = activeReq;
          for (const [k, v] of Object.entries(headers)) activeReq.setHeader(k, v);
          activeReq.on("redirect", (_status, _method, redirectUrl) => {
            const safe = safeHttpUrl(redirectUrl);
            if (!safe || hop >= 8) {
              settle({ ok: false, error: "Redirect inválido ou cadeia longa", errorCode: "redirect" });
              return;
            }
            finalUrl = safe;
            req = null;
            activeReq.abort();
            open(safe, hop + 1);
          });
          activeReq.on("response", (resp) => {
            const status = resp.statusCode;
            const header = resp.headers["content-type"];
            const contentType = Array.isArray(header) ? header[0] : (header ?? "");
            const alive =
              (status >= 200 && status < 400) ||
              status === 416 ||
              status === 405;
            resp.on("data", () => {});
            resp.on("error", () => {});
            settle({ ok: alive, status, contentType, finalUrl });
          });
          activeReq.on("error", (err) => {
            if (req === activeReq) settle({ ok: false, error: err.message, errorCode: "network" });
          });
          activeReq.end();
        } catch (err) {
          const msg = err instanceof Error ? err.message : String(err);
          settle({ ok: false, error: msg, errorCode: "network" });
        }
      };
      open(url, 0);
    });
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    const lower = msg.toLowerCase();

    // Categorização de falhas de rede para mensagens mais úteis no renderer
    if (lower.includes("abort") || lower.includes("timed out")) {
      return { ok: false, error: "Timeout — origem não respondeu no prazo", errorCode: "timeout" };
    }
    if (lower.includes("econnrefused") || lower.includes("connection refused")) {
      return { ok: false, error: "Conexão recusada — servidor não está ouvindo nessa porta", errorCode: "refused" };
    }
    if (lower.includes("enotfound") || lower.includes("getaddrinfo") || lower.includes("dns")) {
      return { ok: false, error: "Host não encontrado — falha de DNS ou domínio inválido", errorCode: "dns" };
    }
    if (lower.includes("econnreset") || lower.includes("connection reset")) {
      return { ok: false, error: "Conexão resetada pelo servidor", errorCode: "reset" };
    }
    if (lower.includes("certificate") || lower.includes("ssl") || lower.includes("tls")) {
      return { ok: false, error: "Erro de certificado TLS — servidor com HTTPS inválido", errorCode: "tls" };
    }
    return { ok: false, error: msg, errorCode: "network" };
  }
}

// ── Window ─────────────────────────────────────────────────────────────────

function showMainWindow(): void {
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
  isQuitting = true;
  app.quit();
}

function trayImage(): NativeImage | null {
  if (!TRAY_ICON_PATH) return null;
  const image = nativeImage.createFromPath(TRAY_ICON_PATH);
  if (image.isEmpty()) return null;
  return image.resize({ width: 22, height: 22 });
}

function setupTray(): void {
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

function createWindow(): void {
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

  const revealWindow = (): void => {
    if (!mainWindow || mainWindow.isDestroyed() || mainWindow.isVisible()) return;
    mainWindow.show();
    // `boot_ready_ms` conta do início do processo até a janela visível, que é
    // o tempo que o usuário percebe — não o `ready` do Electron.
    emitEvent("process", "boot_ready", {
      ok: true,
      component: "hub",
      durationMs: Date.now() - PROCESS_STARTED_AT,
    });
  };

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
    if (app.isPackaged) app.setAsDefaultProtocolClient(ADDON_LINK_SCHEME);
    if (app.isPackaged && process.platform === "linux") startUpdates();
    loadDesktopWindowPreferences();
    setupIptvProtocol();
    startPythonServer();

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
          "Content-Security-Policy": [contentSecurityPolicy(Boolean(process.env.ELECTRON_RENDERER_URL))],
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

    setupTray();
    createWindow();
    beginBackendReadyPolling();

    app.on("activate", () => {
      showMainWindow();
    });
  });
}

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});

// ── Rede de segurança para o backend Python órfão ───────────────────────────
// `before-quit` (acima) só roda em saídas normais. Se o Electron morrer de
// forma abrupta (SIGKILL, GPU crash via SIGTRAP, OOM kill), o Node não passa
// pelo `before-quit` e o filho Python — spawnado com `detached: true` — fica
// reparentado para init, mantendo a porta 8472 ocupada e corrompendo o próximo
// lançamento. Estes handlers cobrem os caminhos restantes.
function killBackendProcessGroupSync(): void {
  const child = pythonServer as (ChildProcess & { pid?: number }) | null;
  if (!child || child.exitCode !== null || child.signalCode !== null) return;
  const pid = child.pid;
  pythonServer = null;
  if (!pid) return;
  try {
    // SIGTERM para o grupo inteiro; força saída limpa do servidor (libera porta).
    process.kill(-pid, "SIGTERM");
  } catch {
    /* grupo já saiu */
  }
}

// `exit` roda em TUDO que não seja SIGKILL/SIGSEGV não-tratado (incluindo
// SIGTRAP do GPU crash, SIGINT, SIGTERM, app.exit()). Síncrono, sem async.
process.on("exit", killBackendProcessGroupSync);
// Sinais fatais: disparam app.quit() (que aciona before-quit) mas registramos
// também para garantir execução mesmo se before-quit for interrompido.
for (const signal of ["SIGINT", "SIGTERM", "SIGHUP"] as NodeJS.Signals[]) {
  process.on(signal, () => {
    killBackendProcessGroupSync();
    app.quit();
  });
}

let exitAfterBackendShutdown = false;
app.on("before-quit", (event) => {
  isQuitting = true;
  if (exitAfterBackendShutdown) {
    return;
  }
  if (!pythonServer) {
    void stopPythonServer();
    return;
  }
  event.preventDefault();
  exitAfterBackendShutdown = true;
  void stopPythonServer().finally(() => app.exit(0));
});

// ── IPC handlers ───────────────────────────────────────────────────────────

let updates: Updates | undefined;

function startUpdates(): void {
  const service = new Updates({
    current: app.getVersion(),
    file: process.arch === "x64" && process.env.APPDIR &&
      process.execPath.startsWith(process.env.APPDIR + "/") ? process.env.APPIMAGE : undefined,
    home: app.getPath("home"),
    data: app.getPath("userData"),
    key: join(process.resourcesPath, "streamworks-release-key.asc"),
    changed: state => {
      if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send("updates:changed", state);
    },
    notify: version => {
      if (Notification.isSupported()) {
        new Notification({
          title: `StreamWorks Hub ${version} disponível`,
          body: "Veja a atualização em Configurações → Desktop.",
          silent: true,
        }).show();
      }
    },
  });
  updates = service;
  setTimeout(() => {
    void service.check();
    setInterval(() => void service.check(), 86_400_000).unref();
  }, 30_000).unref();
}

handleTrustedIpc("updates:request", async (_event, action: unknown) => {
  if (!updates) return null;
  if (action === "release" && updates.state.version) {
    await shell.openExternal(releases + "/tag/v" + updates.state.version);
  }
  if (action === "enable" || action === "disable" || action === "install") {
    return updates.request(action);
  }
  return updates.state;
});

handleTrustedIpc("window:minimize", async () => {
  mainWindow?.minimize();
});

handleTrustedIpc("window:toggle-maximize", async () => {
  if (!mainWindow || mainWindow.isDestroyed()) return { maximized: false };
  if (mainWindow.isMaximized()) {
    mainWindow.unmaximize();
    return { maximized: false };
  }
  mainWindow.maximize();
  return { maximized: true };
});

handleTrustedIpc("window:close", async () => {
  mainWindow?.close();
});

handleTrustedIpc("window:get-preferences", async () => windowPreferencesSnapshot());

handleTrustedIpc("window:set-minimize-to-tray", async (_event, enabled: unknown) => {
  if (typeof enabled !== "boolean") throw new Error("preferência de bandeja inválida");
  return setMinimizeToTray(enabled);
});

handleTrustedIpc("mpv:play", async (_event, url: string, title: string, headers: unknown, live: unknown) => {
  const playbackUrl = safePlaybackUrl(url);
  if (!playbackUrl) {
    return { ok: false, error: "protocolo de playback bloqueado" };
  }
  const mpvPath = await findMpvPath();
  if (!mpvPath)
    return {
      ok: false,
      error: "mpv não encontrado no PATH nem nos caminhos padrão do sistema",
    };

  try {
    const child = spawn(
      mpvPath,
      ["--title=" + title, "--force-media-title=" + title, ...mpvHeaderArgs(headers), ...mpvLiveArgs(live, playbackUrl), playbackUrl],
      {
        detached: true,
        stdio: "ignore",
      },
    );
    child.unref();
    return { ok: true };
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    return { ok: false, error: msg };
  }
});

handleTrustedIpc("mpv:check", async () => ({
  available: Boolean(await findMpvPath()),
}));

// Lê só o começo do candidato .m3u8; 3 s bastam para um manifesto pequeno.
async function fetchManifestHead(url: string, headers: PlaybackHeaders): Promise<string | null> {
  const upstream = new AbortController();
  const timer = setTimeout(() => upstream.abort(), 3000);
  try {
    const resp = await fetchUpstream(url, headers, upstream.signal);
    if (!resp.ok || !resp.body) return null;
    const reader = resp.body.getReader();
    const chunks: Uint8Array[] = [];
    let size = 0;
    while (size < 8192) {
      const next = await reader.read();
      if (next.done) break;
      chunks.push(next.value);
      size += next.value.length;
    }
    return Buffer.concat(chunks).subarray(0, 8192).toString("utf8");
  } finally {
    clearTimeout(timer);
    upstream.abort();
  }
}

const negotiateOriginHls = createOriginHlsNegotiator((url) => fetchManifestHead(url, UPSTREAM_HEADERS));

handleTrustedIpc("stream:probe", async (_event, url: string, input: unknown) => {
  const headers = sanitizePlaybackHeaders(input);
  const upstream = upstreamHeaders(headers);
  // Headers privados da fonte mudam a resposta; o cache por host não os conhece.
  const playbackUrl = Object.keys(headers).length ? null : await negotiateOriginHls(url);
  const result = playbackUrl
    ? { ok: true, status: 200, contentType: "application/x-mpegurl", finalUrl: playbackUrl }
    : await probeStream(url, upstream);
  return {
    ...result,
    playbackUrl: playbackUrl ?? undefined,
    playbackContext: result.ok ? playbackContexts.create(headers) : undefined,
  };
});

handleTrustedIpc("addon:take-link", () => {
  const url = pendingAddonLink;
  pendingAddonLink = null;
  return url;
});

handleTrustedIpc("shell:open", async (_event, url: string) => {
  try {
    await openExternalSafe(url);
    return { ok: true };
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    return { ok: false, error: msg };
  }
});

// Snapshot do ring buffer — usado pelo painel Debug ao montar (antes do stream live).
handleTrustedIpc("logs:get", async () => logRing.slice());
handleTrustedIpc("logs:clear", async () => {
  logRing.length = 0;
  return { ok: true };
});
