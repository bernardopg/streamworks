import { contextBridge, ipcRenderer } from "electron";

contextBridge.exposeInMainWorld("electron", {
  mpvPlay: (url: string, title: string) =>
    ipcRenderer.invoke("mpv:play", url, title),
  mpvCheck: () => ipcRenderer.invoke("mpv:check"),
  shellOpen: (url: string) => ipcRenderer.invoke("shell:open", url),
  streamProbe: (url: string) => ipcRenderer.invoke("stream:probe", url),
  controlToken: process.env.IPTV_CONTROL_TOKEN ?? "",
  platform: process.platform,
});
