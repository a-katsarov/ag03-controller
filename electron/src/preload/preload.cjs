// Мостът към интерфейса: само две функции. В пясъчника preload е CommonJS.
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('ag03', {
  /** Заявка към Python частта (или app.* към главния процес); връща {ok, ...}. */
  request: (cmd, args) => ipcRenderer.invoke('ag03:request', String(cmd), args === undefined ? {} : args),
  /** Абонамент за събития; връща функция за отписване. */
  onEvent: (cb) => {
    if (typeof cb !== 'function') return () => {};
    const listener = (_e, ev) => cb(ev);
    ipcRenderer.on('ag03:event', listener);
    return () => ipcRenderer.removeListener('ag03:event', listener);
  },
});
