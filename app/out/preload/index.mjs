import { contextBridge, ipcRenderer } from "electron";
contextBridge.exposeInMainWorld("electron", {
  mpvPlay: (url, title) => ipcRenderer.invoke("mpv:play", url, title),
  shellOpen: (url) => ipcRenderer.invoke("shell:open", url),
  platform: process.platform
});
