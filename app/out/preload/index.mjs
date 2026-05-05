import { contextBridge, ipcRenderer } from "electron";
contextBridge.exposeInMainWorld("electron", {
  mpvPlay: (url, title) => ipcRenderer.invoke("mpv:play", url, title),
  mpvCheck: () => ipcRenderer.invoke("mpv:check"),
  shellOpen: (url) => ipcRenderer.invoke("shell:open", url),
  streamProbe: (url) => ipcRenderer.invoke("stream:probe", url),
  platform: process.platform
});
