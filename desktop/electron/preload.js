const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('desktopApp', Object.freeze({
  platform: process.platform,
  onDataChanged: (callback) => {
    const listener = () => callback();
    ipcRenderer.on('desktop:data-changed', listener);
    return () => ipcRenderer.removeListener('desktop:data-changed', listener);
  },
  version: () => ipcRenderer.invoke('desktop:version'),
  printHtml: (html) => ipcRenderer.invoke('desktop:print-html', html),
  windowControl: (action) => ipcRenderer.invoke('desktop:window-control', action),
  windowState: () => ipcRenderer.invoke('desktop:window-state'),
  onWindowState: (callback) => {
    const listener = (_event, state) => callback(state);
    ipcRenderer.on('desktop:window-state', listener);
    return () => ipcRenderer.removeListener('desktop:window-state', listener);
  },
}));
