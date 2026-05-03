import { contextBridge, ipcRenderer } from 'electron'

contextBridge.exposeInMainWorld('electron', {
  mpvPlay: (url: string, title: string) => ipcRenderer.invoke('mpv:play', url, title),
  shellOpen: (url: string) => ipcRenderer.invoke('shell:open', url),
  platform: process.platform,
})
