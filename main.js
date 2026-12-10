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
let winSize = { width: 676, height: 540 };

// 動作確認用に設定の保存先を切り替えられるようにする（通常は未設定）
if (process.env.OVERLAY_USER_DATA) app.setPath('userData', process.env.OVERLAY_USER_DATA);

// マウス追従の基準：'primary' = メインモニターの中心、'avatar' = アバター窓の位置
let followBasis = 'primary';
// 操作パネルの表示状態
let avatarHover = false, hoverUntil = 0, toastUntil = 0;
let lastAvatarState = null;
const HUD_W = 430, HUD_H = 132;
const PANEL_RATIO = 0.78; // 窓の幅に対する「胸のあたり」の高さ（実写版のあご下に収まるパネル下端）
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
    fs.writeFileSync(CONFIG_PATH(), JSON.stringify({ ...cur, ...patch, layout: 2 }, null, 2));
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
        // Windows の createFromBitmap は BGRA 順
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

// アバター本体（キャラ全体の絵）の位置と大きさを画面座標で持ち、窓はそのうち「画面内に映る部分」だけを切り出す。
// 本体は画面の端からはみ出して置ける（上に寄せても、画面内に入っている体の部分は全部表示される）。
// 「体の下まで表示」OFF のときは本体の高さをバストアップまでにする。
let autoFit = true;
// 窓の幅＝キャラ全体の横幅（左右の肩・袖まで見切れない）。overlay.html の VIEWS.bust（幅1752・上端360）と対応
const VIEW_W = 1752, VIEW_TOP = 360;
const CONTENT_BOTTOM = 2336;                           // 絵の下端（パーカーの下端＝素材の下端）
const BUST_RATIO = 540 / 676;                          // 「体の下まで表示」OFF のときの縦横比
const FULL_RATIO = (CONTENT_BOTTOM - VIEW_TOP) / VIEW_W; // 頭の上〜体の下端まで
// 以前の版（カメラ幅約1167）で保存された幅を、頭の大きさが変わらないよう換算する倍率
const OLD_TO_NEW_W = VIEW_W / 1167;
const MIN_W = 300, MAX_W = 1500;
const MIN_VISIBLE = 90; // 本体のうち、最低これだけは画面内に残す（見失わないように）

let avatar = { x: 0, y: 0, w: 676 };
let lastFrameKey = '';
const avatarH = w => Math.round(w * (autoFit ? FULL_RATIO : BUST_RATIO));
function avatarRect() { return { x: Math.round(avatar.x), y: Math.round(avatar.y), width: avatar.w, height: avatarH(avatar.w) }; }

function layoutAvatar() {
  if (!win || win.isDestroyed()) return;
  let v = avatarRect();
  // 本体と一番重なっているモニターを基準に、少しは画面内に残るよう位置を制限
  const d = screen.getDisplayMatching(v).bounds;
  avatar.x = Math.max(d.x - v.width + MIN_VISIBLE, Math.min(d.x + d.width - MIN_VISIBLE, avatar.x));
  avatar.y = Math.max(d.y - v.height + MIN_VISIBLE, Math.min(d.y + d.height - MIN_VISIBLE, avatar.y));
  v = avatarRect();
  // 窓＝本体のうちモニター内に入る部分
  const x0 = Math.max(v.x, d.x), y0 = Math.max(v.y, d.y);
  const x1 = Math.min(v.x + v.width, d.x + d.width), y1 = Math.min(v.y + v.height, d.y + d.height);
  const r = { x: x0, y: y0, width: Math.max(1, x1 - x0), height: Math.max(1, y1 - y0) };
  winSize = { width: r.width, height: r.height };
  const f = { ox: v.x - r.x, oy: v.y - r.y, vw: v.width, vh: v.height };
  const key = JSON.stringify([r, f]);
  if (key === lastFrameKey) return;
  lastFrameKey = key;
  win.webContents.send('avatar-frame', f);
  win.setBounds(r);
}

function saveAvatar() { saveConfig({ x: Math.round(avatar.x), y: Math.round(avatar.y), width: avatar.w }); }

function resetPosition() {
  if (!win || win.isDestroyed()) return;
  const { workArea } = screen.getPrimaryDisplay();
  const w = 676;
  avatar = { x: workArea.x + workArea.width - w - 20, y: workArea.y + workArea.height - 560, w };
  layoutAvatar();
  saveAvatar();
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
      label: '体の下まで表示（OFF でバストアップまで）',
      type: 'checkbox',
      checked: autoFit,
      click: (item) => {
        autoFit = item.checked;
        saveConfig({ autoFit });
        layoutAvatar();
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
  // 以前の版の保存幅は換算（キャラの頭の大きさを保ったまま、左右に広げる）
  const savedW = cfg.width ? (cfg.layout === 2 ? cfg.width : cfg.width * OLD_TO_NEW_W) : 676;
  const width = Math.max(MIN_W, Math.min(MAX_W, Math.round(savedW)));
  const height = Math.round(width * BUST_RATIO);
  // 中心位置を保ったまま広げる
  const oldW = cfg.width || width;
  const x = typeof cfg.x === 'number' ? Math.round(cfg.x + (cfg.layout === 2 ? 0 : (oldW - width) / 2)) : workArea.x + workArea.width - width - 20;
  const y = typeof cfg.y === 'number' ? cfg.y : workArea.y + workArea.height - 560;
  avatar = { x, y, w: width };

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
  layoutAvatar();
  win.webContents.on('did-finish-load', () => { lastFrameKey = ''; layoutAvatar(); });
  // 解像度・モニター構成が変わったら合わせ直す
  const relayout = () => { lastFrameKey = ''; layoutAvatar(); };
  screen.on('display-metrics-changed', relayout);
  screen.on('display-added', relayout);
  screen.on('display-removed', relayout);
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
      avatar.x = pt.x - drag.offX; avatar.y = pt.y - drag.offY;
      layoutAvatar();
    }
    const b = win.getBounds();
    const v = avatarRect();
    let nx, ny;
    if (followBasis === 'primary') {
      // メインモニターの中心を「正面」とし、モニターの端を見たときに最大まで向く
      // （OBS 用にアバターを別モニターや画面外に置いても、ゲーム画面上のカーソルに合わせて自然に動く）
      const pd = screen.getPrimaryDisplay().bounds;
      nx = (pt.x - (pd.x + pd.width / 2)) / (pd.width / 2);
      ny = (pt.y - (pd.y + pd.height * 0.45)) / (pd.height / 2);
    } else {
      const disp = screen.getDisplayNearestPoint(pt).bounds;
      nx = (pt.x - (v.x + v.width * 0.5)) / Math.max(260, disp.width * 0.35);
      ny = (pt.y - (v.y + v.width * 0.3)) / Math.max(220, disp.height * 0.35);
    }
    nx = Math.max(-1, Math.min(1, nx));
    ny = Math.max(-1, Math.min(1, ny));
    win.webContents.send('cursor-move', { x: nx, y: ny });
    pollHover(pt, b);
    updateHud(pt, b);
  }, 16);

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
  const h = hud = new BrowserWindow({
    // OBS のウィンドウキャプチャ（タイトル空の electron.exe）がアバター窓と取り違えないよう、別のタイトルを付ける
    title: 'Live2D 操作パネル',
    width: HUD_W,
    height: HUD_H * 3,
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
  hud.setBounds(HUD_PARK);
  hud.loadFile('hud.html');
  hud.webContents.on('did-finish-load', () => {
    if (lastAvatarState) hud.webContents.send('avatar-state', lastAvatarState);
  });
  hud.on('closed', () => { if (hud === h) hud = null; });
  hud.webContents.setIgnoreMenuShortcuts(true);
}

// キャラに乗ったかの判定：カーソルが窓の中にある間、アバター窓に「その位置は不透明か」を定期的に問い合わせる。
// （以前はクリック透過窓のマウス転送に頼っていたが、Windows がしばらくすると転送用のマウスフックを外してしまい、
//   時間が経つとパネルが出ない＝移動できなくなっていた）
let hoverAsked = 0;
function pollHover(pt, b) {
  if (!inRect(pt, b) || isLocked) { avatarHover = false; return; }
  const now = Date.now();
  if (now - hoverAsked < 50) return;
  hoverAsked = now;
  const id = ++hitSeq;
  hitWait.set(id, 'hover');
  win.webContents.send('hit-test', { id, x: pt.x - b.x, y: pt.y - b.y });
  // 返事のないまま溜まらないように
  if (hitWait.size > 50) hitWait.clear();
}

let hitSeq = 0;
const hitWait = new Map();
const inRect = (pt, r) => pt.x >= r.x && pt.x < r.x + r.width && pt.y >= r.y && pt.y < r.y + r.height;

// 操作レイヤーはアバター窓の全体（パネルがはみ出すときは左右に広げた範囲）を覆う。
// ホバー中はこのレイヤーがマウスを受け取るので、キャラをそのままドラッグで移動・ホイールで拡大縮小できる。
function hudRect(b) {
  const w = Math.max(b.width, HUD_W);
  return { x: Math.round(b.x + b.width / 2 - w / 2), y: b.y, width: w, height: b.height };
}
// パネル（ボタン列）の下端：縦に長い窓でも胸のあたり
function panelBottom(b) {
  const v = avatarRect();
  const want = v.y - b.y + v.width * PANEL_RATIO - 6;
  return Math.round(Math.max(Math.min(110, b.height), Math.min(b.height - 4, want)));
}
// トーストだけ出すときの小さな範囲（クリックの邪魔をしない）
function toastRect(b) {
  return { x: Math.round(b.x + b.width / 2 - 150), y: Math.round(b.y + panelBottom(b) - HUD_H), width: 300, height: 34 };
}

let hudMode = 'off', hudBoundsKey = '', lastLayoutKey = '';
const HUD_PARK = { x: -32000, y: -32000, width: HUD_W, height: 120 }; // 非表示時の置き場所（画面の外）
// 余白をクリックしてレイヤーを消した直後は、もう一度キャラに乗るまで再表示しない
let missLock = false;
// パネル上でマウスボタンが押されている間は、パネルを絶対に消さない
// （押している途中で消すと、離した通知がパネルに届かず、以後のクリックがすべて無視されてしまう）
let hudPressedUntil = 0, missPending = false;
function setHudBounds(r) {
  const key = `${r.x},${r.y},${r.width},${r.height}`;
  if (key !== hudBoundsKey) { hudBoundsKey = key; hud.setBounds(r); }
}

function updateHud(pt, b) {
  if (!hud || hud.isDestroyed()) return;
  const now = Date.now();
  const visible = win.isVisible();
  const full = hudRect(b);
  // 移動中はレイヤーもカーソルと一緒に動く。範囲外に出たらボタンを離したとみなして終了（保険）
  // （画面端で窓が止まってもカーソルは先に進めるので、かなり余裕を持たせる）
  if (drag && !inRect(pt, { x: full.x - 300, y: full.y - 300, width: full.width + 600, height: full.height + 600 })) endDrag();
  // 表示のきっかけ：キャラの不透明な部分に乗った。表示中は操作レイヤーの範囲内にいる限り出し続ける
  if (visible && avatarHover && inRect(pt, b) && !missLock) hoverUntil = now + 450;
  // 余白クリックで消した後は、いったんキャラから外れてから乗り直したら再表示
  if (missLock && !avatarHover) missLock = 'armed';
  if (missLock === 'armed' && avatarHover) missLock = false;
  if (visible && !missLock && hudMode === 'full' && inRect(pt, full)) hoverUntil = now + 450;
  if (missLock) hoverUntil = 0;
  const pressed = now < hudPressedUntil;
  const wantFull = visible && (pressed || (!isLocked && (!!drag || now < hoverUntil)));
  const mode = wantFull ? 'full' : (visible && now < toastUntil ? 'toast' : 'off');
  if (process.env.OVERLAY_DEBUG && (now % 400 < 17)) dbg('tick', pt, 'hover', avatarHover, 'mode', mode);

  if (mode === 'off') {
    // 非表示は「隠す」ではなく画面の外へ移動する。
    // （focusable:false の窓を hide → showInactive すると、以後マウスを押した通知が届かなくなる＝
    //   しばらくすると移動もボタンもできなくなる原因だった）
    if (hudMode !== 'off') { setHudBounds(HUD_PARK); setHudProtection(false); lastLayoutKey = ''; }
  } else {
    const r = mode === 'full' ? full : toastRect(b);
    setHudBounds(r);
    const layout = { mode, panelBottom: panelBottom(b) };
    const lk = JSON.stringify(layout);
    if (lk !== lastLayoutKey) { lastLayoutKey = lk; hud.webContents.send('hud-layout', layout); }
    if (hudMode === 'off') {
      setHudProtection(true);
      if (!hud.isVisible()) hud.showInactive();
      hud.moveTop();
    }
  }
  if (mode !== hudMode) { dbg('hud-mode', mode); hudMode = mode; }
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
  drag = { offX: pt.x - avatar.x, offY: pt.y - avatar.y };
  dbg('drag-start', pt, avatar);
});
ipcMain.on('drag-end', endDrag);
function endDrag() {
  if (!drag) return;
  dbg('drag-end');
  drag = null;
  saveAvatar();
}
ipcMain.on('resize-window', (_e, factor) => {
  if (!win || win.isDestroyed() || isLocked) return;
  if (drag) return;
  const nw = Math.max(MIN_W, Math.min(MAX_W, Math.round(avatar.w * factor)));
  // 頭の位置（上端）と左右中央を基準にサイズ変更
  avatar.x = Math.round(avatar.x + (avatar.w - nw) * 0.5);
  avatar.w = nw;
  layoutAvatar();
  saveAvatar();
});
ipcMain.on('app-quit', () => app.quit());
ipcMain.on('avatar-hover', () => {}); // 旧バージョン互換（ホバーは pollHover で判定）
ipcMain.on('toast', (_e, msg) => toast(String(msg)));
ipcMain.on('avatar-state', (_e, st) => {
  lastAvatarState = st;
  if (hud && !hud.isDestroyed()) hud.webContents.send('avatar-state', st);
});
// 操作レイヤーでの押下：キャラの上ならドラッグ開始、透明な余白ならレイヤーを消して後ろのアプリに譲る
ipcMain.on('hud-press', (_e, down) => {
  hudPressedUntil = down ? Date.now() + 15000 : 0;
  if (!down && missPending) {
    // 余白クリック：ボタンを離してからパネルを消す（もう一度クリックすれば後ろのアプリに届く）
    missPending = false; hoverUntil = 0; missLock = true;
    dbg('surface-miss');
  }
});
// パネル窓の入力が詰まった（押した通知が届かなくなった）ときは作り直す
ipcMain.on('hud-stuck', () => {
  dbg('hud-stuck: recreate');
  if (hud && !hud.isDestroyed()) hud.destroy();
  hud = null; hudMode = 'off'; hudBoundsKey = ''; lastLayoutKey = ''; hudPressedUntil = 0; missPending = false;
  createHud();
});
ipcMain.on('surface-down', (_e, p) => {
  if (!win || win.isDestroyed() || !hud || hud.isDestroyed()) return;
  const hb = hud.getBounds(), b = win.getBounds();
  const id = ++hitSeq;
  hitWait.set(id, true);
  win.webContents.send('hit-test', { id, x: p.x + hb.x - b.x, y: p.y + hb.y - b.y });
});
ipcMain.on('hit-result', (_e, r) => {
  const kind = hitWait.get(r.id);
  if (!kind) return;
  hitWait.delete(r.id);
  if (kind === 'hover') {
    const over = !!r.opaque && !isLocked;
    if (over !== avatarHover) dbg('avatar-hover', over);
    avatarHover = over;
    return;
  }
  if (r.opaque) {
    if (isLocked || !win || win.isDestroyed()) return;
    const pt = screen.getCursorScreenPoint();
    drag = { offX: pt.x - avatar.x, offY: pt.y - avatar.y };
    dbg('drag-start(surface)', pt, avatar);
  } else {
    // 余白をクリックした：ボタンを離したらレイヤーを消す
    missPending = true;
  }
});
ipcMain.on('hud-cmd', (_e, c) => {
  dbg('hud-cmd', c);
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
