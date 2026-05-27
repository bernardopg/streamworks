import {
  app,
  BrowserWindow,
  shell,
  ipcMain,
  nativeTheme,
  session,
  net,
  protocol,
} from "electron";
import { join, dirname } from "path";
import { fileURLToPath } from "url";
import { spawn, execFile, ChildProcess } from "child_process";
import { existsSync } from "fs";
import { randomBytes } from "crypto";

const __dirname = dirname(fileURLToPath(import.meta.url));

nativeTheme.themeSource = "dark";
const CONTROL_TOKEN = randomBytes(32).toString("base64url");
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

// Wayland/GBM não suporta YUV_420_BIPLANAR para scanout — forçar path de software
if (process.platform === "linux") {
  app.commandLine.appendSwitch("disable-gpu-memory-buffer-video-frames");
  app.commandLine.appendSwitch(
    "disable-features",
    "VaapiVideoDecoder,VaapiVideoEncoder,Vulkan",
  );
  app.commandLine.appendSwitch("enable-features", "PlatformHEVCDecoderSupport");
}

const BACKEND_PORT = 8472;
const BACKEND_HOST = "127.0.0.1";
const STREAM_PROBE_TIMEOUT_MS = 8000;
const ROOT = join(__dirname, "..", "..", "..");
const SERVER_SCRIPT = join(ROOT, "src", "control_room_server.py");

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

function openExternalSafe(raw: string): Promise<void> {
  const url = safeHttpUrl(raw);
  if (!url) return Promise.reject(new Error("URL externa bloqueada"));
  return shell.openExternal(url);
}

function getPreloadPath(): string {
  const mjsPreload = join(__dirname, "..", "preload", "index.mjs");
  if (existsSync(mjsPreload)) return mjsPreload;
  return join(__dirname, "..", "preload", "index.js");
}

let mainWindow: BrowserWindow | null = null;
let pythonServer: ChildProcess | null = null;
let cachedMpvPath: string | null | undefined;

const UPSTREAM_HEADERS = {
  "User-Agent":
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
  Accept: "*/*",
  "Accept-Encoding": "identity",
  Connection: "keep-alive",
};

// ── HLS manifest URL rewriter ──────────────────────────────────────────────

function resolveSegmentUrl(segment: string, base: URL): string {
  try {
    return new URL(segment, base).toString();
  } catch {
    return segment;
  }
}

function rewriteHlsManifest(manifest: string, baseUrl: string): string {
  let base: URL;
  try {
    base = new URL(baseUrl);
  } catch {
    return manifest;
  }
  const proxyBase = "iptv://stream?url=";

  return manifest
    .split("\n")
    .map((line) => {
      const trimmed = line.trim();
      if (trimmed === "") return line;
      if (trimmed.startsWith("#")) {
        return line.replace(/URI="([^"]+)"/g, (_m, uri) => {
          return `URI="${proxyBase}${encodeURIComponent(resolveSegmentUrl(uri, base))}"`;
        });
      }
      return proxyBase + encodeURIComponent(resolveSegmentUrl(trimmed, base));
    })
    .join("\n");
}

// ── iptv:// protocol handler (native Electron, usa net.fetch) ─────────────

function setupIptvProtocol(): void {
  session.defaultSession.protocol.handle("iptv", async (request) => {
    let targetUrl: string;
    try {
      const parsed = new URL(request.url);
      const urlParam = parsed.searchParams.get("url");
      if (!urlParam)
        return new Response("Missing url parameter", { status: 400 });
      const safeUrl = safeHttpUrl(urlParam);
      if (!safeUrl)
        return new Response("Unsupported upstream protocol", { status: 400 });
      targetUrl = safeUrl;
    } catch {
      return new Response("Bad request", { status: 400 });
    }

    try {
      const resp = await net.fetch(targetUrl, {
        bypassCustomProtocolHandlers: true,
        headers: UPSTREAM_HEADERS,
      } as RequestInit);

      const contentType = resp.headers.get("content-type") ?? "";
      const responseUrl = resp.url || targetUrl;
      const isHls =
        contentType.includes("mpegurl") ||
        /\.m3u8?($|\?)/i.test(targetUrl) || // .m3u8 e .m3u
        /\.m3u8?($|\?)/i.test(responseUrl) || // redirects podem trocar host/path
        contentType.includes("x-mpegurl");

      const outHeaders: Record<string, string> = {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
      };

      if (isHls) {
        const text = await resp.text();
        const rewritten = rewriteHlsManifest(text, responseUrl);
        outHeaders["Content-Type"] =
          "application/vnd.apple.mpegurl; charset=utf-8";
        return new Response(rewritten, {
          status: resp.status,
          headers: outHeaders,
        });
      }

      outHeaders["Content-Type"] = contentType || "application/octet-stream";
      return new Response(resp.body, {
        status: resp.status,
        headers: outHeaders,
      });
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : String(err);
      console.error("[iptv-proto] upstream error:", msg);
      return new Response(`Proxy error: ${msg}`, { status: 502 });
    }
  });

  console.log("[proto] iptv:// handler registrado");
}

// ── Python backend (optional — needed for channel data) ────────────────────

function startPythonServer(): void {
  if (pythonServer) return;

  if (!existsSync(SERVER_SCRIPT)) {
    console.warn("[main] server script not found:", SERVER_SCRIPT);
    return;
  }

  pythonServer = spawn(
    "python3",
    [
      "-u",
      SERVER_SCRIPT,
      "--host",
      BACKEND_HOST,
      "--port",
      String(BACKEND_PORT),
    ],
    {
      cwd: ROOT,
      stdio: ["ignore", "pipe", "pipe"],
      detached: false,
      env: {
        ...process.env,
        PYTHONUNBUFFERED: "1",
        IPTV_CONTROL_TOKEN: CONTROL_TOKEN,
      },
    },
  );

  pythonServer.stdout?.on("data", (data) => {
    const line = data.toString().trim();
    if (line) console.log("[server]", line);
  });
  pythonServer.stderr?.on("data", (data) => {
    const text = data.toString().trim();
    if (text) console.log("[server]", text);
  });
  pythonServer.on("close", (code) => {
    console.log(`[main] server exited (code ${code})`);
    pythonServer = null;
  });
}

function stopPythonServer(): void {
  if (pythonServer) {
    pythonServer.kill("SIGTERM");
    pythonServer = null;
  }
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
): Promise<{
  ok: boolean;
  status?: number;
  contentType?: string;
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

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), STREAM_PROBE_TIMEOUT_MS);
  try {
    // GET sem Range: servidores de live MPEG-TS geralmente não suportam range requests
    // e retornam 416 ou erros incorretos. net.fetch resolve quando os headers chegam,
    // antes de ler o body — seguro para streams infinitos.
    const resp = await net.fetch(url, {
      bypassCustomProtocolHandlers: true,
      headers: UPSTREAM_HEADERS,
      signal: controller.signal,
    } as RequestInit);

    const status = resp.status;
    const contentType = resp.headers.get("content-type") ?? "";

    // Aborta para fechar a conexão — streams live ficam abertos indefinidamente
    controller.abort();

    // 416 = "Range Not Satisfiable" → servidor vivo, apenas não suporta range (normal em live)
    // 405 = "Method Not Allowed" → servidor vivo
    const alive =
      (status >= 200 && status < 400) ||
      status === 416 ||
      status === 405;

    return { ok: alive, status, contentType };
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
  } finally {
    clearTimeout(timer);
  }
}

// ── Window ─────────────────────────────────────────────────────────────────

function createWindow(): void {
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1024,
    minHeight: 640,
    backgroundColor: "#07070D",
    titleBarStyle: "hidden",
    titleBarOverlay: {
      color: "#07070D",
      symbolColor: "#7C3AED",
      height: 36,
    },
    webPreferences: {
      preload: getPreloadPath(),
      contextIsolation: true,
      nodeIntegration: false,
      webSecurity: true,
    },
    show: false,
    icon: existsSync(join(ROOT, "assets", "icon.png"))
      ? join(ROOT, "assets", "icon.png")
      : undefined,
  });

  mainWindow.once("ready-to-show", () => mainWindow?.show());

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    void openExternalSafe(url).catch((err) => {
      console.warn("[main] blocked external URL:", err.message);
    });
    return { action: "deny" };
  });

  if (process.env.ELECTRON_RENDERER_URL) {
    mainWindow.loadURL(process.env.ELECTRON_RENDERER_URL);
  } else {
    mainWindow.loadFile(join(__dirname, "..", "renderer", "index.html"));
  }
}

// ── App lifecycle ──────────────────────────────────────────────────────────

app.whenReady().then(() => {
  setupIptvProtocol();
  startPythonServer();
  createWindow();

  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on("window-all-closed", () => {
  stopPythonServer();
  if (process.platform !== "darwin") app.quit();
});

app.on("before-quit", () => stopPythonServer());

// ── IPC handlers ───────────────────────────────────────────────────────────

ipcMain.handle("mpv:play", async (_event, url: string, title: string) => {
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
      ["--title=" + title, "--force-media-title=" + title, playbackUrl],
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

ipcMain.handle("mpv:check", async () => ({
  available: Boolean(await findMpvPath()),
}));

ipcMain.handle("stream:probe", async (_event, url: string) => probeStream(url));

ipcMain.handle("shell:open", async (_event, url: string) => {
  try {
    await openExternalSafe(url);
    return { ok: true };
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    return { ok: false, error: msg };
  }
});
