import { app, ipcMain, Notification, shell, type IpcMainInvokeEvent } from "electron";
import { spawn, execFile } from "child_process";
import { existsSync } from "fs";
import { join } from "path";
import { findAddonLink } from "./addonLink";
import { mainWindow, setMinimizeToTray, windowPreferencesSnapshot } from "./desktop";
import { probePlayback } from "./iptvProtocol";
import { mpvHeaderArgs, mpvLiveArgs } from "./playbackHeaders";
import { isTrustedRenderer, logRing, openExternalSafe } from "./runtime";
import { IPC_UNTRUSTED_ORIGIN, TRUSTED_IPC_CHANNELS } from "./securityPolicy";
import { Updates, releases } from "./updates";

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

// ADD-04: link `streamworks://addon?url=…` que chegou e o renderer ainda não
// pegou (app aberto pelo link, ou janela ainda carregando).
let pendingAddonLink: string | null = findAddonLink(process.argv);

export function deliverAddonLink(url: string | null): void {
  if (!url) return;
  pendingAddonLink = url;
  // Só o aviso vai por evento; a URL sai por `addon:take-link`, que confere a
  // origem do renderer como os demais canais.
  if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send("addon:link");
}

let cachedMpvPath: string | null | undefined;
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

let updates: Updates | undefined;

export function startUpdates(): void {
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

export function registerIpc(): void {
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
      // ADD-21: quem abriu uma transmissão para este mpv a encerra quando ele fecha.
      const closed = (): void => {
        if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send("mpv:closed", url);
      };
      child.once("exit", closed);
      child.once("error", closed);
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

  handleTrustedIpc("stream:probe", (_event, url: string, input: unknown) => probePlayback(url, input));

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
}
