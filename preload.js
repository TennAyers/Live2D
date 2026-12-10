const { contextBridge, ipcRenderer } = require('electron');

// レンダラーからメインプロセスへの安全な通信ブリッジ
contextBridge.exposeInMainWorld('overlayAPI', {
  onCursor: (cb) => ipcRenderer.on('cursor-move', (_e, pos) => cb(pos)),
  onExpr: (cb) => ipcRenderer.on('set-expr', (_e, idx) => cb(idx)),
  onLockChanged: (cb) => ipcRenderer.on('lock-changed', (_e, locked) => cb(locked)),
  onToggleMic: (cb) => ipcRenderer.on('toggle-mic', () => cb()),
  onResetView: (cb) => ipcRenderer.on('reset-view', () => cb()),
  setLocked: (locked) => ipcRenderer.send('set-locked', locked),
  setIgnoreMouse: (ignore) => ipcRenderer.send('set-ignore-mouse', ignore),
  dragStart: () => ipcRenderer.send('drag-start'),
  dragEnd: () => ipcRenderer.send('drag-end'),
  resizeWindow: (scale) => ipcRenderer.send('resize-window', scale),
  quit: () => ipcRenderer.send('app-quit')
});
