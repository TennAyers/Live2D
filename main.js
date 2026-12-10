const { app, BrowserWindow, Tray, Menu, globalShortcut, ipcMain, screen, nativeImage } = require('electron');
const path = require('path');
const fs = require('fs');

let win = null;
let hud = null; // 操作パネル専用の窓（画面キャプチャから除外され、配信に映らない）
let tray = null;
let cursorTimer = null;
let isLocked = false; // true のときはキャラ本体も含め完全クリック透過
let alwaysOnTop = true;
// ドラッグ中の状態（メインプロセス側でカーソル位置から絶対座標で移動。サイズは固定）
let drag = null; // { offX, offY, w, h }
// 現在のウィンドウサイズ（DPI 丸めで getBounds() のサイズがずれて肥大化するのを防ぐため自前で保持）
let winSize = { width: 420, height: 540 };

// 動作確認用に設定の保存先を切り替えられるようにする（通常は未設定）
if (process.env.OVERLAY_USER_DATA) app.setPath('userData', process.env.OVERLAY_USER_DATA);

// マウス追従の基準：'primary' = メインモニターの中心、'avatar' = アバター窓の位置
let followBasis = 'primary';
// 操作パネルの表示状態
let avatarHover = false, hoverUntil = 0, toastUntil = 0;
let hudShown = false, hudBar = false, lastAvatarState = null;
const HUD_W = 400, HUD_H = 132;
const dbg = (...a) => { if (process.env.OVERLAY_DEBUG) console.log(...a); };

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
  if (win && !win.isDestroyed()) win.webContents.send('lock-changed', locked);
  toast(locked ? 'クリック透過ロック ON（Ctrl+Shift+L で解除）' : 'クリック透過ロック OFF');
  updateTrayMenu();
}

// サイズを固定したまま位置・サイズを設定する（setResizable の切替はしない：
// 透過フレームレスウィンドウでトグルすると Windows がタイトルバーと背景を描いてしまう）
// 「画面の下まで表示」：窓の下端をいるモニターの底面まで自動で伸ばし、体が見切れないようにする
let autoFit = true;
const BUST_RATIO = 540 / 420;          // 通常（バストアップ）の縦横比
const FULL_RATIO = (2336 - 260) / 1089; // 頭の上〜足元まで全部見えるときの縦横比（overlay.html の VIEWS.bust と対応）
function fitHeight(x, y, width) {
  const d = screen.getDisplayNearestPoint({ x: Math.round(x + width / 2), y: Math.round(y + 20) }).bounds;
  const toBottom = d.y + d.height - Math.round(y);
  return Math.max(Math.round(width * 0.9), Math.min(Math.round(width * FULL_RATIO), toBottom));
}

function applyBounds(x, y, width, height) {
  if (!win || win.isDestroyed()) return;
  if (autoFit) height = fitHeight(x, y, width);
  winSize = { width, height };
  win.setBounds({ x: Math.round(x), y: Math.round(y), width, height });
}

function resetPosition() {
  if (!win || win.isDestroyed()) return;
  const { workArea } = screen.getPrimaryDisplay();
  const w = 420, h = 540;
  const x = workArea.x + workArea.width - w - 20;
  const y = workArea.y + workArea.height - h - 10;
  applyBounds(x, y, w, h);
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
      label: 'マウス追従の基準',
      submenu: [
        { label: 'メインモニター（配信向け）', type: 'radio', checked: followBasis === 'primary', click: () => { followBasis = 'primary'; saveConfig({ followBasis }); } },
        { label: 'アバターの位置', type: 'radio', checked: followBasis === 'avatar', click: () => { followBasis = 'avatar'; saveConfig({ followBasis }); } }
      ]
    },
    {
      label: '画面の下まで表示（縦に自動で伸ばす）',
      type: 'checkbox',
      checked: autoFit,
      click: (item) => {
        autoFit = item.checked;
        saveConfig({ autoFit });
        if (win && !win.isDestroyed()) {
          const b = win.getBounds();
          applyBounds(b.x, b.y, winSize.width, Math.round(winSize.width * BUST_RATIO));
          saveConfig({ x: b.x, y: b.y, ...winSize });
        }
      }
    },
    {
      label: '表示 / 非表示 (Ctrl+Shift+H)',
      click: () => {
        if (!win || win.isDestroyed()) return;
        toggleVisible();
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
  // 過去のバージョンで肥大化したサイズが保存されていても範囲内に戻す
  const width = Math.max(240, Math.min(920, Math.round(cfg.width || 420)));
  const height = Math.max(300, Math.min(1150, Math.round(cfg.height || 540)));
  const x = typeof cfg.x === 'number' ? cfg.x : workArea.x + workArea.width - width - 20;
  const y = typeof cfg.y === 'number' ? cfg.y : workArea.y + workArea.height - height - 10;

  if (cfg.followBasis === 'avatar') followBasis = 'avatar';
  if (cfg.autoFit === false) autoFit = false;
  winSize = { width, height };
  win = new BrowserWindow({
    title: '',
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
  if (autoFit) applyBounds(x, y, width, height);
  // 解像度・モニター構成が変わったら高さを合わせ直す
  screen.on('display-metrics-changed', () => { const b = win && !win.isDestroyed() && win.getBounds(); if (b) applyBounds(b.x, b.y, winSize.width, winSize.height); });
  // アバター窓は常にクリック透過（マウス移動だけ受け取ってホバーを判定）。
  // 透過窓でクリック透過の ON/OFF を切り替えると、Windows が窓の上端に白いタイトルバー領域を
  // 描いてしまう（配信にも映る白い帯の原因）ため、一度も切り替えない。移動・拡大縮小は操作パネルで行う。
  win.setIgnoreMouseEvents(true, { forward: true });
  // ページタイトル（空のときはアプリ名 live2d-vtuber-overlay）を表示させない
  win.on('page-title-updated', e => e.preventDefault());
  win.setTitle('');

  // フルスクリーン以外の最前面レイヤーに配置
  win.setAlwaysOnTop(true, 'screen-saver');
  win.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  win.loadFile('overlay.html');

  // 画面全体のマウス座標を60fpsで送信（他アプリ操作中でも視線と顔が追従する）
  cursorTimer = setInterval(() => {
    if (!win || win.isDestroyed()) return;
    const pt = screen.getCursorScreenPoint();
    if (drag) {
      applyBounds(pt.x - drag.offX, pt.y - drag.offY, drag.w, drag.h);
    }
    const b = win.getBounds();
    let nx, ny;
    if (followBasis === 'primary') {
      // メインモニターの中心を「正面」とし、モニターの端を見たときに最大まで向く
      // （OBS 用にアバターを別モニターや画面外に置いても、ゲーム画面上のカーソルに合わせて自然に動く）
      const pd = screen.getPrimaryDisplay().bounds;
      nx = (pt.x - (pd.x + pd.width / 2)) / (pd.width / 2);
      ny = (pt.y - (pd.y + pd.height * 0.45)) / (pd.height / 2);
    } else {
      const disp = screen.getDisplayNearestPoint(pt).bounds;
      nx = (pt.x - (b.x + b.width * 0.5)) / Math.max(260, disp.width * 0.35);
      ny = (pt.y - (b.y + b.height * 0.36)) / Math.max(220, disp.height * 0.35);
    }
    nx = Math.max(-1, Math.min(1, nx));
    ny = Math.max(-1, Math.min(1, ny));
    win.webContents.send('cursor-move', { x: nx, y: ny });
    updateHud(pt, b);
  }, 16);

  win.on('moved', () => {
    if (!win || win.isDestroyed() || drag) return;
    const b = win.getBounds();
    saveConfig({ x: b.x, y: b.y, ...winSize });
  });

  win.on('closed', () => {
    if (cursorTimer) clearInterval(cursorTimer);
    win = null;
    if (hud && !hud.isDestroyed()) hud.destroy();
  });

  createHud();
}

// ---------- 操作パネル窓 ----------
// アバター窓には操作UIを一切描かず、別窓に分ける。
// setContentProtection(true) で Windows の画面キャプチャ（OBS の画面/ウィンドウキャプチャ）から除外されるので、
// 自分の画面ではホバーで操作できるが、配信・録画には映らない。
function createHud() {
  hud = new BrowserWindow({
    // OBS のウィンドウキャプチャ（タイトル空の electron.exe）がアバター窓と取り違えないよう、別のタイトルを付ける
    title: 'Live2D 操作パネル',
    width: HUD_W,
    height: HUD_H,
    show: false,
    transparent: true,
    frame: false,
    thickFrame: false,
    hasShadow: false,
    resizable: false,
    maximizable: false,
    minimizable: false,
    fullscreenable: false,
    focusable: false,
    skipTaskbar: true,
    alwaysOnTop: true,
    backgroundColor: '#00000000',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      backgroundThrottling: false
    }
  });
  hud.removeMenu();
  // 動作確認時だけ OVERLAY_HUD_CAPTURE=1 でキャプチャに映るようにできる（通常は常に除外）
  hud.setAlwaysOnTop(true, 'screen-saver', 1);
  hud.on('page-title-updated', e => e.preventDefault());
  hud.setTitle('Live2D 操作パネル');
  hud.loadFile('hud.html');
  hud.webContents.on('did-finish-load', () => {
    if (lastAvatarState) hud.webContents.send('avatar-state', lastAvatarState);
  });
  hud.on('closed', () => { hud = null; });
}

const inRect = (pt, r) => pt.x >= r.x && pt.x < r.x + r.width && pt.y >= r.y && pt.y < r.y + r.height;

function hudRect(b) {
  return {
    x: Math.round(b.x + b.width / 2 - HUD_W / 2),
    // 縦に長い窓でも、バストアップ相当（胸のあたり）の高さに出す
    y: Math.round(b.y + Math.min(b.height, b.width * BUST_RATIO) - HUD_H - 2),
    width: HUD_W,
    height: HUD_H
  };
}

function updateHud(pt, b) {
  if (!hud || hud.isDestroyed()) return;
  const now = Date.now();
  const r = hudRect(b);
  const visible = win.isVisible();
  // 移動中はパネルもカーソルと一緒に動くので、カーソルがパネルの外に出たらボタンを離したとみなして終了（保険）
  if (drag && !inRect(pt, { x: r.x - 40, y: r.y - 40, width: r.width + 80, height: r.height + 80 })) endDrag();
  if (visible && ((avatarHover && inRect(pt, b)) || (hudShown && hudBar && inRect(pt, r)))) hoverUntil = now + 450;
  // ドラッグ中はパネルの「移動」ボタンがマウスを捕まえているので表示したままにする
  const bar = visible && !isLocked && (!!drag || now < hoverUntil);
  const show = bar || (visible && now < toastUntil);

  if (show) {
    hud.setBounds(r);
    if (!hudShown) { setHudProtection(true); hud.showInactive(); hud.moveTop(); hudShown = true; }
  } else if (hudShown) {
    hud.hide(); hudShown = false;
    setHudProtection(false);
  }
  if (bar !== hudBar) {
    hudBar = bar;
    // パネル窓もクリック透過は切り替えない（白い帯の原因）。トーストだけ出ている間も表示のみ
    hud.webContents.send('hud-mode', { bar });
  }
}

// パネルを画面キャプチャから除外する設定は、パネルを出している間だけ有効にする。
// （除外付きの窓が存在すると、Windows の画面キャプチャでアバター窓の上端に白い帯が合成されることがあるため、
//   ふだんは除外窓を一切置かない）
function setHudProtection(on) {
  if (!hud || hud.isDestroyed() || process.env.OVERLAY_HUD_CAPTURE) return;
  hud.setContentProtection(on);
}

function toast(msg) {
  toastUntil = Date.now() + 1900;
  if (hud && !hud.isDestroyed()) hud.webContents.send('toast', msg);
}

function toggleVisible() {
  if (!win || win.isDestroyed()) return;
  if (win.isVisible()) win.hide(); else win.show();
}

// IPC ハンドラ
ipcMain.on('set-locked', (_e, locked) => setLockState(!!locked));
// 旧バージョン互換：アバター窓のクリック透過は切り替えない（白い帯の原因になるため）
ipcMain.on('set-ignore-mouse', () => {});
ipcMain.on('drag-start', () => {
  if (!win || win.isDestroyed() || isLocked) return;
  const pt = screen.getCursorScreenPoint();
  const b = win.getBounds();
  drag = { offX: pt.x - b.x, offY: pt.y - b.y, w: winSize.width, h: winSize.height };
  dbg('drag-start', pt, b);
});
ipcMain.on('drag-end', endDrag);
function endDrag() {
  if (!drag) return;
  dbg('drag-end');
  drag = null;
  if (!win || win.isDestroyed()) return;
  const b = win.getBounds();
  saveConfig({ x: b.x, y: b.y, ...winSize });
}
ipcMain.on('resize-window', (_e, factor) => {
  if (!win || win.isDestroyed() || isLocked) return;
  if (drag) return;
  const b = win.getBounds();
  const nw = Math.max(240, Math.min(920, Math.round(winSize.width * factor)));
  const nh = Math.max(300, Math.min(1150, Math.round(nw * BUST_RATIO)));
  // 頭の位置（上端）を基準に左右中央でサイズ変更。自動で下まで伸ばす設定なら高さは fitHeight で決まる
  const nx = Math.round(b.x + (winSize.width - nw) * 0.5);
  const ny = autoFit ? b.y : Math.round(b.y + (winSize.height - nh));
  applyBounds(nx, ny, nw, nh);
  saveConfig({ x: nx, y: ny, ...winSize });
});
ipcMain.on('app-quit', () => app.quit());
ipcMain.on('avatar-hover', (_e, over) => { avatarHover = !!over; });
ipcMain.on('toast', (_e, msg) => toast(String(msg)));
ipcMain.on('avatar-state', (_e, st) => {
  lastAvatarState = st;
  if (hud && !hud.isDestroyed()) hud.webContents.send('avatar-state', st);
});
ipcMain.on('hud-cmd', (_e, c) => {
  if (!c || typeof c.type !== 'string') return;
  if (c.type === 'lock') { setLockState(true); return; }
  if (c.type === 'quit') { app.quit(); return; }
  if (win && !win.isDestroyed()) win.webContents.send('hud-cmd', c);
});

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
  globalShortcut.register('CommandOrControl+Shift+H', toggleVisible);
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
