const { app, BrowserWindow, Tray, Menu, globalShortcut, ipcMain, screen, nativeImage } = require('electron');
const path = require('path');
const fs = require('fs');

let win = null;
let tray = null;
let cursorTimer = null;
let isLocked = false; // true のときはキャラ本体も含め完全クリック透過
let alwaysOnTop = true;

const CONFIG_PATH = () => path.join(app.getPath('userData'), 'overlay-config.json');

function loadConfig() {
  try {
    return JSON.parse(fs.readFileSync(CONFIG_PATH(), 'utf8'));
  } catch {
    return {};
  }
}

function saveConfig(patch) {
  try {
    const cur = loadConfig();
    fs.writeFileSync(CONFIG_PATH(), JSON.stringify({ ...cur, ...patch }, null, 2));
  } catch {
    // 保存失敗時は無視
  }
}

// タスクトレイ用の簡易アイコン（16x16 シアン色のアイコンをメモリ上で生成）
function createTrayIcon() {
  const size = 16;
  const buf = Buffer.alloc(size * size * 4);
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const dx = x - 7.5, dy = y - 8.5;
      const inCircle = dx * dx + dy * dy <= 34;
      const inEarL = y >= 1 && y <= 6 && x >= 2 && x <= 6 && (x - 2) <= (y - 1) * 1.1;
      const inEarR = y >= 1 && y <= 6 && x >= 9 && x <= 13 && (13 - x) <= (y - 1) * 1.1;
      const i = (y * size + x) * 4;
      if (inCircle || inEarL || inEarR) {
        // BGRA ではなく RGBA (createFromBitmap は Windows で BGRA)
        buf[i] = 242;     // B
        buf[i + 1] = 200; // G
        buf[i + 2] = 94;  // R
        buf[i + 3] = 255; // A
      }
    }
  }
  return nativeImage.createFromBitmap(buf, { width: size, height: size });
}

function setLockState(locked) {
  isLocked = locked;
  if (win && !win.isDestroyed()) {
    win.setIgnoreMouseEvents(locked, { forward: true });
    win.webContents.send('lock-changed', locked);
  }
  updateTrayMenu();
}

function resetPosition() {
  if (!win || win.isDestroyed()) return;
  const { workArea } = screen.getPrimaryDisplay();
  const w = 420, h = 540;
  const x = workArea.x + workArea.width - w - 20;
  const y = workArea.y + workArea.height - h - 10;
  win.setResizable(true);
  win.setBounds({ x, y, width: w, height: h });
  win.setResizable(false);
  saveConfig({ x, y, width: w, height: h });
  win.webContents.send('reset-view');
}

function updateTrayMenu() {
  if (!tray) return;
  const exprNames = ['通常', '笑顔', '怒り', '悲しい', '驚き', 'ジト目', 'ウインク', '照れ'];
  const menu = Menu.buildFromTemplate([
    { label: 'Live2D VTuber オーバーレイ', enabled: false },
    { type: 'separator' },
    {
      label: 'クリック透過ロック (Ctrl+Shift+L)',
      type: 'checkbox',
      checked: isLocked,
      click: (item) => setLockState(item.checked)
    },
    {
      label: '常に最前面に表示',
      type: 'checkbox',
      checked: alwaysOnTop,
      click: (item) => {
        alwaysOnTop = item.checked;
        if (win && !win.isDestroyed()) win.setAlwaysOnTop(alwaysOnTop, 'screen-saver');
      }
    },
    {
      label: '表示 / 非表示 (Ctrl+Shift+H)',
      click: () => {
        if (!win || win.isDestroyed()) return;
        if (win.isVisible()) win.hide(); else win.show();
      }
    },
    {
      label: 'マイク口パク切替 (Ctrl+Shift+M)',
      click: () => { if (win && !win.isDestroyed()) win.webContents.send('toggle-mic'); }
    },
    {
      label: '表情を切り替え',
      submenu: exprNames.map((name, idx) => ({
        label: `${idx + 1}. ${name} (Ctrl+Shift+${idx + 1})`,
        click: () => { if (win && !win.isDestroyed()) win.webContents.send('set-expr', idx); }
      }))
    },
    { type: 'separator' },
    { label: '位置とサイズを右下に戻す', click: resetPosition },
    { label: '終了', click: () => app.quit() }
  ]);
  tray.setContextMenu(menu);
}

function createWindow() {
  const cfg = loadConfig();
  const { workArea } = screen.getPrimaryDisplay();
  const width = cfg.width || 420;
  const height = cfg.height || 540;
  const x = typeof cfg.x === 'number' ? cfg.x : workArea.x + workArea.width - width - 20;
  const y = typeof cfg.y === 'number' ? cfg.y : workArea.y + workArea.height - height - 10;

  win = new BrowserWindow({
    x,
    y,
    width,
    height,
    transparent: true,
    frame: false,
    thickFrame: false,
    hasShadow: false,
    resizable: false,
    maximizable: false,
    minimizable: false,
    fullscreenable: false,
    alwaysOnTop: true,
    skipTaskbar: false,
    backgroundColor: '#00000000',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      backgroundThrottling: false
    }
  });
  win.removeMenu();

  // フルスクリーン以外の最前面レイヤーに配置
  win.setAlwaysOnTop(true, 'screen-saver');
  win.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  win.loadFile('overlay.html');

  // 画面全体のマウス座標を60fpsで送信（他アプリ操作中でも視線と顔が追従する）
  cursorTimer = setInterval(() => {
    if (!win || win.isDestroyed()) return;
    const pt = screen.getCursorScreenPoint();
    const b = win.getBounds();
    const disp = screen.getDisplayNearestPoint(pt).bounds;
    const cx = b.x + b.width * 0.5;
    const cy = b.y + b.height * 0.36;
    const nx = Math.max(-1, Math.min(1, (pt.x - cx) / Math.max(260, disp.width * 0.35)));
    const ny = Math.max(-1, Math.min(1, (pt.y - cy) / Math.max(220, disp.height * 0.35)));
    win.webContents.send('cursor-move', { x: nx, y: ny });
  }, 16);

  win.on('moved', () => {
    if (!win || win.isDestroyed()) return;
    const b = win.getBounds();
    saveConfig({ x: b.x, y: b.y, width: b.width, height: b.height });
  });

  win.on('closed', () => {
    if (cursorTimer) clearInterval(cursorTimer);
    win = null;
  });
}

// IPC ハンドラ
ipcMain.on('set-locked', (_e, locked) => setLockState(!!locked));
ipcMain.on('set-ignore-mouse', (_e, ignore) => {
  if (!win || win.isDestroyed()) return;
  if (isLocked) {
    win.setIgnoreMouseEvents(true, { forward: true });
  } else {
    win.setIgnoreMouseEvents(!!ignore, { forward: true });
  }
});
ipcMain.on('move-window-by', (_e, { dx, dy }) => {
  if (!win || win.isDestroyed() || isLocked) return;
  const b = win.getBounds();
  win.setPosition(Math.round(b.x + dx), Math.round(b.y + dy));
});
ipcMain.on('resize-window', (_e, factor) => {
  if (!win || win.isDestroyed() || isLocked) return;
  const b = win.getBounds();
  const nw = Math.max(240, Math.min(920, Math.round(b.width * factor)));
  const nh = Math.max(300, Math.min(1150, Math.round(b.height * factor)));
  // 右下アンカー気味にサイズ変更して画面外に飛び出しにくくする（resizable: false でも setBounds 前に一時許可）
  const nx = Math.round(b.x + (b.width - nw) * 0.5);
  const ny = Math.round(b.y + (b.height - nh));
  win.setResizable(true);
  win.setBounds({ x: nx, y: ny, width: nw, height: nh });
  win.setResizable(false);
  saveConfig({ x: nx, y: ny, width: nw, height: nh });
});
ipcMain.on('app-quit', () => app.quit());

app.whenReady().then(() => {
  createWindow();

  tray = new Tray(createTrayIcon());
  tray.setToolTip('Live2D VTuber オーバーレイ');
  tray.on('click', () => {
    if (!win || win.isDestroyed()) return;
    if (!win.isVisible()) win.show();
    win.focus();
  });
  updateTrayMenu();

  // グローバルショートカット登録（他アプリ操作中でも表情切替・ロック切替可能）
  for (let i = 1; i <= 8; i++) {
    globalShortcut.register(`CommandOrControl+Shift+${i}`, () => {
      if (win && !win.isDestroyed()) win.webContents.send('set-expr', i - 1);
    });
  }
  globalShortcut.register('CommandOrControl+Shift+L', () => setLockState(!isLocked));
  globalShortcut.register('CommandOrControl+Shift+H', () => {
    if (!win || win.isDestroyed()) return;
    if (win.isVisible()) win.hide(); else win.show();
  });
  globalShortcut.register('CommandOrControl+Shift+M', () => {
    if (win && !win.isDestroyed()) win.webContents.send('toggle-mic');
  });
});

app.on('will-quit', () => {
  globalShortcut.unregisterAll();
});

app.on('window-all-closed', () => {
  app.quit();
});
