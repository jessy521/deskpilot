// Lapwing control panel: a window over the agent's own config, keychain and logs.
// Every action goes through deskpilot_agent/panel_api.py (JSON in, JSON out), so the panel and the agent
// never disagree. API keys only travel from this window to the keychain, never back.
const { app, BrowserWindow, ipcMain, shell } = require('electron');
const { spawn } = require('node:child_process');
const path = require('node:path');
const fs = require('node:fs');

const DESKTOP = path.resolve(__dirname, '..');
// Installed on Windows, the panel lives in <Lapwing>\panel and the bridge is <Lapwing>\lapwing-cli.exe panel-api.
// From the repo it's the agent's venv Python.
const INSTALLED_CLI = path.join(path.dirname(process.execPath), '..', 'lapwing-cli.exe');
const BRIDGE = app.isPackaged && fs.existsSync(INSTALLED_CLI)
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
  'audit', 'log', 'settings', 'set_settings', 'mcp_list', 'mcp_save', 'mcp_remove', 'mcp_check', 'restart_agent']);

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
function pairOnce(onEvent) {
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
    proc.stdin.end('{}');
    pairing = proc;
  });
}

let win = null;
let pairing = null;

function createWindow() {
  win = new BrowserWindow({
    width: 1120, height: 760, minWidth: 820, minHeight: 560,
    title: 'Lapwing',
    icon: ICON,
    autoHideMenuBar: true,
    backgroundColor: '#101114',
    webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, sandbox: true,
      nodeIntegration: false },
  });
  win.loadFile(path.join(__dirname, 'index.html'));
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
ipcMain.handle('pair-start', () =>
  pairOnce((ev) => win && win.webContents.send('pair-event', ev)).finally(() => { pairing = null; }));
ipcMain.handle('pair-cancel', () => { if (pairing) pairing.kill(); return true; });
ipcMain.handle('open', (_e, url) => { if (/^https:\/\//.test(url)) shell.openExternal(url); });

// one panel window: opening it again (tray, Start menu) brings the existing one forward
if (!app.requestSingleInstanceLock()) app.quit();
app.on('second-instance', () => {
  if (!win) return;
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
