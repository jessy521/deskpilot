// The only things the page can do: call the bridge's commands, pair a phone or browser, open https links.
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('lapwing', {
  call: (cmd, args) => ipcRenderer.invoke('call', cmd, args),
  pairStart: (args) => ipcRenderer.invoke('pair-start', args),
  pairCancel: () => ipcRenderer.invoke('pair-cancel'),
  onPair: (fn) => ipcRenderer.on('pair-event', (_e, ev) => fn(ev)),
  open: (url) => ipcRenderer.invoke('open', url),
  pickFolder: () => ipcRenderer.invoke('pick-folder'),
  onShowPage: (fn) => ipcRenderer.on('show-page', (_e, page) => fn(page)),
  theme: () => ipcRenderer.invoke('theme'),
  menu: (items) => ipcRenderer.invoke('menu', items),
  onTheme: (fn) => ipcRenderer.on('theme', (_e, t) => fn(t)),
});
