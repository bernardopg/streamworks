import { app, BrowserWindow, shell } from "electron";
import { existsSync } from "fs";
import { join } from "path";
import { pathToFileURL } from "url";
import { isTrustedRendererUrl } from "./securityPolicy";

// `__dirname` vem do electron-vite 6, que o injeta no ESM do processo main
// (`import.meta.dirname`); declará-lo aqui duplicava o identificador.
export const PROCESS_STARTED_AT = Date.now() - Math.round(process.uptime() * 1000);
export let BACKEND_PORT = 8472;
export const BACKEND_HOST = "127.0.0.1";
export const ROOT = join(__dirname, "..", "..", "..", "..");
export let BACKEND_URL = `http://${BACKEND_HOST}:${BACKEND_PORT}`;

/** Só o Flatpak troca a porta. O preload lê a URL do ambiente deste processo. */
export function setBackendPort(port: number): void {
  BACKEND_PORT = port;
  BACKEND_URL = `http://${BACKEND_HOST}:${port}`;
  process.env.STREAMWORKS_BACKEND_URL = BACKEND_URL;
}
// Em todo pacote: um valor herdado do terminal mandaria a interface, com o token
// de controle, para um endereço que não é o do processo principal.
setBackendPort(BACKEND_PORT);

const RENDERER_ICON_PATH = join(__dirname, "..", "renderer", "icons", "icon-512.png");
export const WINDOW_ICON_PATH = [
  ...(app.isPackaged ? [RENDERER_ICON_PATH] : []),
  join(ROOT, "assets", "streamworks.png"),
  RENDERER_ICON_PATH,
].find((path) => existsSync(path));

export let isQuitting = false;

export function beginQuit(): void {
  isQuitting = true;
}

// ── Ring buffer de logs do servidor (para o painel Debug do renderer) ────────
interface LogEntry {
  ts: number;
  level: "info" | "warn" | "error";
  source: "server" | "main";
  text: string;
}
const LOG_RING_MAX = 500;
export const logRing: LogEntry[] = [];

function classifyLevel(text: string): LogEntry["level"] {
  const lower = text.toLowerCase();
  if (lower.includes("[error]") || lower.includes("error") || lower.includes("traceback"))
    return "error";
  if (lower.includes("[warn]") || lower.includes("warning")) return "warn";
  return "info";
}

export function pushLog(source: LogEntry["source"], text: string, level?: LogEntry["level"]): void {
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

export function safeHttpUrl(raw: string): string | null {
  try {
    const parsed = new URL(raw);
    if (!["http:", "https:"].includes(parsed.protocol)) return null;
    return parsed.toString();
  } catch {
    return null;
  }
}

export function openExternalSafe(raw: string): Promise<void> {
  const url = safeHttpUrl(raw);
  if (!url) return Promise.reject(new Error("URL externa bloqueada"));
  return shell.openExternal(url);
}

export function trustedRendererOptions() {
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

export function isTrustedRenderer(rawUrl: string): boolean {
  return isTrustedRendererUrl(rawUrl, trustedRendererOptions());
}
