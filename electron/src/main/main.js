// Главният процес: прозорец, сигурност, Python частта (ag03ctl serve) и режим за снимки.

import { app, BrowserWindow, ipcMain, Menu, protocol, screen, session, shell } from 'electron';
import { promises as fs, readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { ALLOWED, Backend } from './backend.js';
import { LEGAL_MAX_BYTES, legalFiles, legalTextPath, linkUrl } from './legal.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const APP_ROOT = path.resolve(HERE, '..', '..');            // electron/ (или app.asar)
const RENDERER = path.join(APP_ROOT, 'src', 'renderer');
const PRELOAD = path.join(APP_ROOT, 'src', 'preload', 'preload.cjs');
const ICON = path.join(APP_ROOT, 'build', 'icons', '512x512.png');

// Пакетирано: ag03ctl е копиран в resources/py; при разработка е в корена на проекта.
const PY_ROOT = app.isPackaged ? path.join(process.resourcesPath, 'py') : path.resolve(APP_ROOT, '..');
// Лицензите за „За програмата“ (виж legal.js); снимката about-missing ги търси другаде.
const LEGAL = legalFiles({
  packaged: app.isPackaged, resourcesPath: process.resourcesPath, execPath: process.execPath, appRoot: APP_ROOT,
});
let legal = LEGAL;

const argv = process.argv.slice(1);
const flag = (name) => argv.includes(name);
const switchValue = (name) => {
  const a = argv.find((x) => x.startsWith(`${name}=`));
  return a ? a.slice(name.length + 1) : null;
};

const START_DEMO = flag('--demo') || !['', '0', undefined].includes(process.env.AG03CTL_DEMO);
const SHOT = process.env.AG03CTL_SHOT || '';
const SHOT_STATES = (process.env.AG03CTL_SHOT_STATE || 'main').split(',').map((s) => s.trim()).filter(Boolean);

const WIN_W = 1500;
const WIN_H = 880;

const CSP = [
  "default-src 'none'", "script-src 'self'", "style-src 'self'", "img-src 'self' data:",
  "font-src 'self'", "connect-src 'self'", "media-src 'none'", "object-src 'none'",
  "base-uri 'none'", "form-action 'none'", "frame-ancestors 'none'",
].join('; ');

const MIME = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8', '.svg': 'image/svg+xml', '.png': 'image/png',
};

// Папка за данните на Chromium: --user-data-dir=… или ~/.config/io.github.ag03ctl
const userData = switchValue('--user-data-dir');
app.setPath('userData', userData ? path.resolve(userData) : path.join(app.getPath('appData'), 'io.github.ag03ctl'));

// ---------------------------------------------------------------------------
// Настройки на интерфейса (userData/settings.json): засега само езикът.
// Индикаторите за компютъра (pc_meters) ги пази Python частта.
// ---------------------------------------------------------------------------
const SETTINGS_FILE = path.join(app.getPath('userData'), 'settings.json');
const LANG_PREFS = ['system', 'en', 'bg'];
let settings = { lang: 'system' };
try {
  settings = { ...settings, ...JSON.parse(readFileSync(SETTINGS_FILE, 'utf8')) };
} catch { /* няма файл: настройките по подразбиране */ }
if (!LANG_PREFS.includes(settings.lang)) settings.lang = 'system';

async function saveSettings() {
  await fs.mkdir(path.dirname(SETTINGS_FILE), { recursive: true });
  const tmp = `${SETTINGS_FILE}.tmp`;
  await fs.writeFile(tmp, JSON.stringify(settings, null, 1));
  await fs.rename(tmp, SETTINGS_FILE);
}

let shotLang = null;   // езикът на текущата снимка (сценарий „main@bg“)

/** Езикът на системата: български, ако първият предпочитан е bg*, иначе английски. */
function systemLang() {
  const prefs = app.getPreferredSystemLanguages?.() || [];
  const first = (prefs[0] || app.getLocale() || 'en').toLowerCase();
  return first.startsWith('bg') ? 'bg' : 'en';
}

function effectiveLang() {
  if (shotLang) return shotLang;
  return settings.lang === 'system' ? systemLang() : settings.lang;
}

protocol.registerSchemesAsPrivileged([
  { scheme: 'app', privileges: { standard: true, secure: true, supportFetchAPI: true } },
]);

// ---------------------------------------------------------------------------
// Python частта
// ---------------------------------------------------------------------------
function launchSpec({ demo, python }) {
  const env = { ...process.env, PYTHONUNBUFFERED: '1', PYTHONIOENCODING: 'utf-8' };
  delete env.AG03CTL_DEMO;            // демото се задава само с --demo, за да може да се изключи
  delete env.ELECTRON_RUN_AS_NODE;
  env.AG03CTL_LANG = effectiveLang();  // и съобщенията преди hello да са на правилния език
  env.PYTHONPATH = PY_ROOT + (env.PYTHONPATH ? path.delimiter + env.PYTHONPATH : '');
  return {
    kind: 'python',
    command: python || process.env.AG03CTL_PYTHON || 'python3',
    args: ['-B', '-s', '-m', 'ag03ctl', 'serve', ...(demo ? ['--demo'] : [])],
    cwd: PY_ROOT,
    env,
  };
}

const backend = new Backend(launchSpec);
let hello = null;          // отговорът на hello (протокол, демо, таблици)
let lastConn = null;       // последното connected/disconnected – за прозорец, зареден по-късно
let demo = START_DEMO;
let win = null;
let restartTimer = null;

function sendToUi(ev) {
  if (win && !win.isDestroyed()) win.webContents.send('ag03:event', ev);
}

function publicStatus() {
  return { ...backend.status, demo, hello };
}

backend.on('event', (ev) => {
  if (ev.event === 'connected' || ev.event === 'disconnected') lastConn = ev;
  sendToUi(ev);
});

backend.on('status', (st) => {
  if (st.state === 'exited' && st.ranMs > 10000 && !quitting) {
    // Работила е и е паднала: нов опит, без екран с грешка.
    sendToUi({ event: 'toast', code: 'app_backend_restart' });
    clearTimeout(restartTimer);
    restartTimer = setTimeout(() => startBackend({ demo }), 1500);
  }
  sendToUi({ event: 'backend', ...publicStatus() });
});

async function startBackend(opts) {
  clearTimeout(restartTimer);
  await backend.stop();
  hello = null;
  lastConn = null;
  demo = !!opts.demo;
  backend.start(opts);
  if (!backend.alive) return;
  try {
    const r = await backend.request('hello', { lang: effectiveLang() });
    if (!r.ok) throw new Error(r.error || 'hello failed');
    hello = r;
    if (typeof r.demo === 'boolean') demo = r.demo;
    backend.setStatus({ state: 'running', kind: backend.spec.kind });
  } catch (e) {
    if (backend.status.state === 'starting') {
      // Процесът е жив, но не говори протокола (стара версия на ag03ctl без serve и т.н.).
      backend.setStatus({
        state: 'error', reason: backend.alive ? 'no-hello' : backend.guessReason(),
        message: e.message, stderr: backend.stderr.slice(-20).join('\n'),
      });
    }
  }
}

// ---------------------------------------------------------------------------
// Заявки от интерфейса
// ---------------------------------------------------------------------------
const shotWaiters = new Map();

/** Текстът на лиценз (app.read-legal); липсващ файл е отговор с грешка, не срив. */
async function readLegal(file) {
  try {
    const st = await fs.stat(file);
    if (!st.isFile() || st.size > LEGAL_MAX_BYTES) throw new Error('not a licence file');
    return { ok: true, file, text: await fs.readFile(file, 'utf8') };
  } catch (e) {
    return { ok: false, code: 'app_legal_missing', file, error: `${file}: ${e.code || e.message}` };
  }
}

async function appCommand(cmd, args) {
  switch (cmd) {
    case 'app.status':
      return {
        ok: true, backend: publicStatus(), conn: lastConn,
        version: app.getVersion(), electron: process.versions.electron,
        packaged: app.isPackaged, lang: effectiveLang(), systemLang: systemLang(), settings: { ...settings },
      };
    case 'app.minimize':
      win?.minimize();
      return { ok: true };
    case 'app.set-lang': {
      if (!LANG_PREFS.includes(args?.lang)) return { ok: false, error: 'Невалиден език' };
      settings.lang = args.lang;
      await saveSettings().catch(() => {});
      const lang = effectiveLang();
      if (backend.alive && hello) {
        // Python частта превежда съобщенията си и връща таблиците с новите надписи.
        try {
          const r = await backend.request('set_lang', { lang });
          if (r.ok) hello = { ...hello, lang: r.lang, tables: r.tables || hello.tables };
        } catch { /* остават старите надписи */ }
      }
      return { ok: true, lang, pref: settings.lang, hello };
    }

    // „За програмата“: само фиксирани идентификатори, никога адрес или път от интерфейса
    case 'app.open-link': {
      const url = linkUrl(args?.id);
      if (!url) return { ok: false, code: 'app_bad_request', error: 'unknown link' };
      try {
        await shell.openExternal(url);
        return { ok: true };
      } catch (e) {
        return { ok: false, code: 'app_open_failed', error: e.message };
      }
    }
    case 'app.read-legal': {
      const file = legalTextPath(args?.id, legal);
      if (!file) return { ok: false, code: 'app_bad_request', error: 'unknown licence text' };
      return readLegal(file);
    }
    case 'app.open-chromium-licenses': {
      const file = legal.chromium;
      try {
        await fs.access(file);
      } catch (e) {
        return { ok: false, code: 'app_legal_missing', file, error: `${file}: ${e.code || e.message}` };
      }
      const problem = await shell.openPath(file);
      return problem ? { ok: false, code: 'app_open_failed', error: problem } : { ok: true };
    }

    case 'app.restart':
      startBackend({ demo: args && 'demo' in args ? !!args.demo : demo });
      return { ok: true };
    case 'app.quit':
      app.quit();
      return { ok: true };
    case 'app.shot-ready': {
      const w = shotWaiters.get(String(args?.scenario));
      if (w) w(args);
      return { ok: true };
    }
    default:
      return { ok: false, code: 'app_bad_request', error: `unknown command ${cmd}` };
  }
}

ipcMain.handle('ag03:request', async (event, cmd, args) => {
  const url = event.senderFrame?.url || '';
  if (!url.startsWith('app://ui/')) return { ok: false, code: 'app_denied', error: 'denied' };
  if (typeof cmd !== 'string') return { ok: false, code: 'app_bad_request', error: 'bad command' };
  if (args !== undefined && (args === null || typeof args !== 'object' || Array.isArray(args))) {
    return { ok: false, code: 'app_bad_request', error: 'bad arguments' };
  }
  if (cmd.startsWith('app.')) return appCommand(cmd, args);
  if (!ALLOWED.has(cmd)) return { ok: false, code: 'app_bad_request', error: `unknown command ${cmd}` };
  try {
    return await backend.request(cmd, args || {});
  } catch (e) {
    return { ok: false, code: e.code || 'app_backend_down', error: e.message };
  }
});

// ---------------------------------------------------------------------------
// Прозорец
// ---------------------------------------------------------------------------
function createWindow() {
  let width = WIN_W;
  let height = WIN_H;
  if (!SHOT) {
    const wa = screen.getPrimaryDisplay().workAreaSize;
    width = Math.min(width, wa.width);
    height = Math.min(height, wa.height);
  }
  // Без рамка: заглавната лента на интерфейса (макет v8) има свои бутони за смаляване и
  // затваряне и служи за местене на прозореца (-webkit-app-region: drag).
  win = new BrowserWindow({
    width, height, useContentSize: true,
    minWidth: 1200, minHeight: 760,
    frame: false,
    show: false,
    title: 'AG03',
    icon: ICON,
    backgroundColor: '#e8e8e8',
    autoHideMenuBar: true,
    webPreferences: {
      preload: PRELOAD,
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
      spellcheck: false,
      devTools: !app.isPackaged,
      backgroundThrottling: !SHOT,
      // Снимки: рисуване извън екрана (без прозорец и с надеждно прерисуване).
      offscreen: !!SHOT,
    },
  });
  win.removeMenu();
  const wc = win.webContents;
  wc.setWindowOpenHandler(() => ({ action: 'deny' }));
  wc.on('will-navigate', (e, url) => { if (!url.startsWith('app://ui/')) e.preventDefault(); });
  wc.on('will-redirect', (e, url) => { if (!url.startsWith('app://ui/')) e.preventDefault(); });
  if (!SHOT) win.once('ready-to-show', () => win.show());
  if (process.env.AG03CTL_DEBUG) {
    wc.on('console-message', (e) => process.stderr.write(`[ui] ${e.message}\n`));
  }
  win.on('closed', () => { win = null; });
  return win;
}

// Файлове извън src/renderer под фиксирани имена: иконата на програмата за „За програмата“.
const UI_ASSETS = { '/app-icon.png': ICON };

async function serveApp(req) {
  const url = new URL(req.url);
  if (url.host !== 'ui') return new Response('', { status: 404 });
  const rel = decodeURIComponent(url.pathname === '/' ? '/index.html' : url.pathname);
  const asset = Object.hasOwn(UI_ASSETS, rel) ? UI_ASSETS[rel] : null;
  const file = asset || path.normalize(path.join(RENDERER, rel));
  if (!asset && !file.startsWith(RENDERER + path.sep)) return new Response('', { status: 403 });
  try {
    const body = await fs.readFile(file);
    return new Response(body, {
      headers: {
        'content-type': MIME[path.extname(file)] || 'application/octet-stream',
        'content-security-policy': CSP,
        'x-content-type-options': 'nosniff',
      },
    });
  } catch {
    return new Response('', { status: 404 });
  }
}

// ---------------------------------------------------------------------------
// Снимки за разработка: AG03CTL_SHOT=/път/представка, AG03CTL_SHOT_STATE=main,waiting,…
// ---------------------------------------------------------------------------
const SHOT_BACKEND = {
  waiting: { demo: false },                                // без миксер: екранът „Търся AG03…“
  error: { demo: false, python: '/nonexistent/python3' },  // липсва python3
};
// about-missing: файловете с лицензите липсват (бележката вместо текста)
const SHOT_LEGAL = {
  'about-missing': legalFiles({ packaged: true, resourcesPath: '/nonexistent/resources', execPath: '/nonexistent/ag03ctl', appRoot: APP_ROOT }),
};

async function runShots() {
  for (const sc of SHOT_STATES) {
    const [name, lang] = sc.split('@');
    shotLang = lang === 'bg' || lang === 'en' ? lang : null;
    const opts = SHOT_BACKEND[name] || { demo: true };
    legal = SHOT_LEGAL[name] || LEGAL;
    const ready = new Promise((resolve) => {
      shotWaiters.set(sc, resolve);
      setTimeout(() => resolve({ timeout: true }), 20000);
    });
    await startBackend(opts);
    await win.loadURL(`app://ui/index.html?shot=${encodeURIComponent(sc)}`);
    const r = await ready;
    shotWaiters.delete(sc);
    await new Promise((res) => setTimeout(res, 500));
    // Скритият прозорец не прерисува сам всичко: пълно прерисуване преди снимката.
    win.webContents.invalidate();
    await new Promise((res) => setTimeout(res, 300));
    const img = await win.webContents.capturePage();
    const out = `${SHOT}-${sc.replace('@', '-')}.png`;
    await fs.writeFile(out, img.toPNG());
    const size = img.getSize();
    process.stdout.write(`снимка: ${out} ${size.width}x${size.height}${r.timeout ? ' (без сигнал за готовност)' : ''}\n`);
  }
  app.quit();
}

// ---------------------------------------------------------------------------
// Жизнен цикъл
// ---------------------------------------------------------------------------
let quitting = false;

app.on('before-quit', (e) => {
  if (quitting) return;
  quitting = true;
  if (backend.alive) {
    e.preventDefault();
    backend.stop().finally(() => app.quit());
  }
});
app.on('window-all-closed', () => app.quit());
process.on('exit', () => backend.killNow());
for (const sig of ['SIGINT', 'SIGTERM', 'SIGHUP']) process.on(sig, () => app.quit());

app.on('web-contents-created', (_e, contents) => {
  contents.on('will-attach-webview', (e) => e.preventDefault());
});

const single = SHOT || START_DEMO ? true : app.requestSingleInstanceLock();
if (!single) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (win) {
      if (win.isMinimized()) win.restore();
      win.focus();
    }
  });

  app.whenReady().then(async () => {
    Menu.setApplicationMenu(null);
    session.defaultSession.setPermissionRequestHandler((_wc, _perm, cb) => cb(false));
    session.defaultSession.setPermissionCheckHandler(() => false);
    session.defaultSession.webRequest.onBeforeRequest((details, cb) => {
      // Никакво съдържание отвън: само app:// и вградените data:/devtools адреси.
      const ok = /^(app|data|devtools|chrome-extension):/.test(details.url);
      cb({ cancel: !ok });
    });
    protocol.handle('app', serveApp);
    createWindow();
    if (SHOT) {
      runShots().catch((e) => {
        process.stderr.write(`снимките се провалиха: ${e.stack || e}\n`);
        app.exit(1);
      });
      return;
    }
    startBackend({ demo: START_DEMO });
    win.loadURL('app://ui/index.html');
  });
}
