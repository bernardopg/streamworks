import { contextBridge, ipcRenderer } from "electron";
contextBridge.exposeInMainWorld("electron", {
  mpvPlay: (url, title) => ipcRenderer.invoke("mpv:play", url, title),
  mpvCheck: () => ipcRenderer.invoke("mpv:check"),
  shellOpen: (url) => ipcRenderer.invoke("shell:open", url),
  streamProbe: (url) => ipcRenderer.invoke("stream:probe", url),
  controlToken: process.env.IPTV_CONTROL_TOKEN ?? "",
  platform: process.platform
});
