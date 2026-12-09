// Lapwing control panel: a window over the agent's own config, keychain and logs.
// Every action goes through deskpilot_agent/panel_api.py (JSON in, JSON out), so the panel and the agent
// never disagree. API keys only travel from this window to the keychain, never back.
const { app, BrowserWindow, dialog, ipcMain, Menu, shell, systemPreferences, nativeTheme } = require('electron');
const { spawn } = require('node:child_process');
const path = require('node:path');
const fs = require('node:fs');
const os = require('node:os');

const DESKTOP = path.resolve(__dirname, '..');
// Installed on Windows, the panel lives in <Lapwing>\panel and the bridge is <Lapwing>\lapwing-cli.exe panel-api.
// From the repo it's the agent's venv Python.
// On the Mac it is Lapwing.app/Contents/Resources/Lapwing Panel.app, next to Resources/agent/lapwing.
const INSTALLED_CLI = process.platform === 'darwin'
  ? path.join(path.dirname(process.execPath), '..', '..', '..', 'agent', 'lapwing')
  : path.join(path.dirname(process.execPath), '..', 'lapwing-cli.exe');
// (the Mac panel keeps Electron's executable name, so app.isPackaged is false there: the path alone decides)
const BRIDGE = (app.isPackaged || process.platform === 'darwin') && fs.existsSync(INSTALLED_CLI)
  ? { exe: INSTALLED_CLI, args: ['panel-api'], cwd: path.dirname(INSTALLED_CLI) }
  : {
    exe: process.env.LAPWING_PYTHON ||
      [path.join(DESKTOP, '.venv', 'bin', 'python'), path.join(DESKTOP, '.venv', 'Scripts', 'python.exe')]
        .find((p) => fs.existsSync(p)) || 'python3',
    args: ['-m', 'deskpilot_agent.panel_api'],
    cwd: DESKTOP,
  };
const ICON = [path.join(__dirname, 'lapwing.png'), path.join(DESKTOP, 'deskpilot_agent', 'assets', 'lapwing.png')]
  .find((p) => fs.existsSync(p));

const COMMANDS = new Set(['overview', 'models', 'set_providers', 'set_key', 'test_model', 'phones', 'remove_phone',
  'audit', 'log', 'settings', 'set_settings', 'mcp_list', 'mcp_save', 'mcp_remove', 'mcp_check', 'restart_agent',
  'policy_get', 'policy_set', 'policy_resume', 'policy_pause', 'policy_app_key', 'policy_app_search',
  'invite_create', 'invite_list', 'invite_stop']);

// One long-running bridge (`panel_api serve`) answers every call, so a page change doesn't start a new Python.
// It's started on first use and again if it ever exits; answers are matched to calls by id.
let server = null;
let nextId = 1;
const waiting = new Map();

function startServer() {
  const proc = spawn(BRIDGE.exe, [...BRIDGE.args, 'serve'], { cwd: BRIDGE.cwd, windowsHide: true });
  let out = '', err = '';
  proc.stdout.on('data', (d) => {
    out += d;
    let i;
    while ((i = out.indexOf('\n')) >= 0) {
      const line = out.slice(0, i).trim();
      out = out.slice(i + 1);
      let msg;
      try { msg = JSON.parse(line); } catch { continue; }
      const done = waiting.get(msg.id);
      if (done) { waiting.delete(msg.id); delete msg.id; done(msg); }
    }
  });
  proc.stderr.on('data', (d) => { err = (err + d).slice(-4000); });
  const fail = (why) => {
    if (server === proc) server = null;
    for (const done of waiting.values()) done({ ok: false, error: why });
    waiting.clear();
  };
  proc.on('error', (e) => fail(`couldn't start ${BRIDGE.exe}: ${e.message}`));
  proc.on('close', () => fail(err.trim().split('\n').pop() || 'the agent bridge stopped'));
  proc.stdin.on('error', () => {});  // it exited: 'close' above answers the waiting calls
  return proc;
}

function call(cmd, args) {
  if (!server) server = startServer();
  const id = nextId++;
  return new Promise((resolve) => {
    waiting.set(id, resolve);
    server.stdin.write(JSON.stringify({ id, cmd, args: args || {} }) + '\n');
  });
}

// Pairing streams QR events and is cancelled by killing it, so it runs as its own one-shot process.
function pairOnce(args, onEvent) {
  return new Promise((resolve) => {
    const proc = spawn(BRIDGE.exe, [...BRIDGE.args, 'pair'], { cwd: BRIDGE.cwd, windowsHide: true });
    let out = '', err = '', last = null;
    proc.stdout.on('data', (d) => {
      out += d;
      let i;
      while ((i = out.indexOf('\n')) >= 0) {
        const line = out.slice(0, i).trim();
        out = out.slice(i + 1);
        if (!line) continue;
        try {
          const msg = JSON.parse(line);
          if (msg.event) onEvent(msg);
          else last = msg;
        } catch { /* not ours */ }
      }
    });
    proc.stderr.on('data', (d) => { err += d; });
    proc.on('error', (e) => resolve({ ok: false, error: `couldn't start ${BRIDGE.exe}: ${e.message}` }));
    proc.on('close', () => resolve(last || { ok: false, error: (err.trim().split('\n').pop() || 'no answer') }));
    proc.stdin.end(JSON.stringify(args));
    pairing = proc;
  });
}

let win = null;
let pairing = null;

function createWindow() {
  const mac = process.platform === 'darwin';
  const win11 = MICA;
  win = new BrowserWindow({
    width: 1080, height: 720, minWidth: 820, minHeight: 540,
    title: 'Lapwing',
    icon: ICON,
    autoHideMenuBar: true,
    show: false,
    // the sidebar shows the system's own material through the page: macOS vibrancy, Windows 11 Mica
    ...(mac ? { titleBarStyle: 'hiddenInset', trafficLightPosition: { x: 18, y: 18 }, vibrancy: 'sidebar',
      visualEffectState: 'followWindow', backgroundColor: '#00000000' } : {}),
    ...(win11 ? { backgroundMaterial: 'mica', backgroundColor: '#00000000' } : {}),
    webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, sandbox: true,
      nodeIntegration: false },
  });
  win.once('ready-to-show', () => win.show());
  win.loadFile(path.join(__dirname, 'index.html'), { query: { page: startPage(process.argv) } });
  // links (key pages) open in the browser, never inside the panel
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith('https://')) shell.openExternal(url);
    return { action: 'deny' };
  });
  win.webContents.on('will-navigate', (e) => e.preventDefault());
}

ipcMain.handle('call', (_e, cmd, args) => {
  if (!COMMANDS.has(cmd)) return { ok: false, error: `unknown command ${cmd}` };
  return call(cmd, args);
});
ipcMain.handle('pair-start', (_e, args) => {
  const a = args || {};
  const clean = { kind: a.kind === 'browser' ? 'browser' : 'phone', preset: typeof a.preset === 'string' ? a.preset : undefined };
  return pairOnce(clean, (ev) => win && win.webContents.send('pair-event', ev)).finally(() => { pairing = null; });
});
ipcMain.handle('pair-cancel', () => { if (pairing) pairing.kill(); return true; });
// Mica needs Windows 11 (build 22000+); elsewhere the sidebar gets a plain color instead of a material
const MICA = process.platform === 'win32' && Number(os.release().split('.')[2]) >= 22000;

// the look the page should match: platform and the user's own accent color
function theme() {
  let accent = null;
  try { accent = '#' + systemPreferences.getAccentColor().slice(0, 6); } catch { /* not on Linux */ }
  return { platform: process.platform, accent, dark: nativeTheme.shouldUseDarkColors,
    material: process.platform === 'darwin' || MICA };
}
ipcMain.handle('theme', () => theme());
// a real system popup menu for "⋯" buttons: [{ id, label }] in, the chosen id (or null) out
ipcMain.handle('menu', (_e, items) => new Promise((resolve) => {
  let chosen = null;
  const menu = Menu.buildFromTemplate((Array.isArray(items) ? items : []).slice(0, 20).map((it) =>
    it === '-' ? { type: 'separator' } : { label: String(it.label).slice(0, 80), click: () => { chosen = String(it.id); } }));
  menu.popup({ window: win, callback: () => setImmediate(() => resolve(chosen)) });
}));
nativeTheme.on('updated', () => win && win.webContents.send('theme', theme()));
systemPreferences.on?.('accent-color-changed', () => win && win.webContents.send('theme', theme()));
// a folder for a permission rule, shown as ~/… when it's in the home folder
ipcMain.handle('pick-folder', async () => {
  const r = await dialog.showOpenDialog(win, { properties: ['openDirectory', 'createDirectory'] });
  if (r.canceled || !r.filePaths.length) return null;
  const home = os.homedir();
  const p = r.filePaths[0];
  return p === home ? '~' : p.startsWith(home + path.sep) ? '~' + p.slice(home.length).replaceAll(path.sep, '/') : p;
});
ipcMain.handle('open', (_e, url) => { if (/^https:\/\//.test(url)) shell.openExternal(url); });

// which page to open: `--page=permissions` (the menu bar's Permissions… item)
function startPage(argv) {
  const a = (argv || []).find((x) => /^--page=[a-z]+$/.test(x));
  return a ? a.slice(7) : '';
}

// one panel window: opening it again (tray, Start menu) brings the existing one forward
if (!app.requestSingleInstanceLock()) app.quit();
app.on('second-instance', (_e, argv) => {
  if (!win) return;
  const page = startPage(argv);
  if (page) win.webContents.send('show-page', page);
  if (win.isMinimized()) win.restore();
  win.focus();
});
if (process.platform === 'win32') app.setAppUserModelId('Lapwing.Panel');

app.whenReady().then(() => {
  createWindow();
  app.on('activate', () => { if (BrowserWindow.getAllWindows().length === 0) createWindow(); });
});
app.on('window-all-closed', () => { if (process.platform !== 'darwin') app.quit(); });
app.on('will-quit', () => { if (server) server.kill(); });
