const { contextBridge, ipcRenderer } = require('electron');

// レンダラー（アバター窓・操作パネル窓）とメインプロセスの安全な通信ブリッジ
const RECV = ['cursor-move', 'set-expr', 'play-motion', 'lock-changed', 'toggle-mic', 'reset-view', 'hud-cmd', 'avatar-state', 'toast', 'hud-mode', 'hud-layout', 'hit-test', 'avatar-frame', 'view-preset-changed'];
const SEND = ['set-locked', 'set-ignore-mouse', 'drag-start', 'drag-end', 'resize-window', 'set-view-preset', 'app-quit', 'avatar-hover', 'avatar-state', 'toast', 'hud-cmd', 'surface-down', 'hit-result', 'hud-press', 'hud-stuck'];

contextBridge.exposeInMainWorld('overlayAPI', {
  on: (ch, cb) => { if (RECV.includes(ch)) ipcRenderer.on(ch, (_e, v) => cb(v)); },
  send: (ch, v) => { if (SEND.includes(ch)) ipcRenderer.send(ch, v); },
  // 旧APIとの互換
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
