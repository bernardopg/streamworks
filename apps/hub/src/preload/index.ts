import type { UpdateBridge } from "./updates";
import { contextBridge, ipcRenderer } from "electron";
import type { IpcRendererEvent } from "electron";

contextBridge.exposeInMainWorld("electron", {
  mpvPlay: (url: string, title: string, headers?: Record<string, string>, live?: boolean) =>
    ipcRenderer.invoke("mpv:play", url, title, headers, live),
  onMpvClosed: (cb: (url: string) => void) => {
    const listener = (_e: IpcRendererEvent, url: string): void => cb(url);
    ipcRenderer.on("mpv:closed", listener);
    return () => ipcRenderer.removeListener("mpv:closed", listener);
  },
  mpvCheck: () => ipcRenderer.invoke("mpv:check"),
  shellOpen: (url: string) => ipcRenderer.invoke("shell:open", url),
  streamProbe: (url: string, headers?: Record<string, string>) => ipcRenderer.invoke("stream:probe", url, headers),
  getWindowPreferences: () => ipcRenderer.invoke("window:get-preferences"),
  setMinimizeToTray: (enabled: boolean) =>
    ipcRenderer.invoke("window:set-minimize-to-tray", enabled),
  windowMinimize: () => ipcRenderer.invoke("window:minimize"),
  windowToggleMaximize: () => ipcRenderer.invoke("window:toggle-maximize"),
  windowClose: () => ipcRenderer.invoke("window:close"),
  // Logs para o painel Debug: snapshot + assinatura ao stream live.
  getServerLogs: () => ipcRenderer.invoke("logs:get"),
  clearServerLogs: () => ipcRenderer.invoke("logs:clear"),
  onServerLog: (cb: (entry: unknown) => void) => {
    const listener = (_e: IpcRendererEvent, entry: unknown): void => cb(entry);
    ipcRenderer.on("server:log", listener);
    // Retorna unsubscribe para o renderer remover no cleanup do effect.
    return () => ipcRenderer.removeListener("server:log", listener);
  },
  // ADD-04: link `streamworks://addon` recebido pelo sistema.
  takeAddonLink: () => ipcRenderer.invoke("addon:take-link"),
  onAddonLink: (cb: () => void) => {
    const listener = (): void => cb();
    ipcRenderer.on("addon:link", listener);
    return () => ipcRenderer.removeListener("addon:link", listener);
  },
  backendUrl: process.env.STREAMWORKS_BACKEND_URL ?? "http://127.0.0.1:8472",
  controlToken: process.env.IPTV_CONTROL_TOKEN ?? "",
  platform: process.platform,
});

const updates: UpdateBridge = {
  request: action => ipcRenderer.invoke("updates:request", action),
  subscribe: listener => {
    const receive = (_event: IpcRendererEvent, state: Parameters<typeof listener>[0]) => listener(state);
    ipcRenderer.on("updates:changed", receive);
    return () => { ipcRenderer.removeListener("updates:changed", receive); };
  },
};
contextBridge.exposeInMainWorld("streamworksUpdates", updates);
