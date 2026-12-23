// Процесът на Python частта (ag03ctl serve): пускане, JSON Lines по stdin/stdout, спиране.
//
// Всичко, което главният процес знае за протокола, е тук: заявка {"id", "cmd", ...},
// отговор {"id", "ok", ...}, събитие {"event", ...}. Командите се пропускат само ако са
// в списъка ALLOWED, за да не може интерфейсът да праща произволни неща.

import { spawn } from 'node:child_process';
import { EventEmitter } from 'node:events';

// Командите на ag03ctl serve (docs/protocol.md). hello и set_lang праща само главният процес.
export const ALLOWED = new Set([
  'get_state', 'refresh',
  'set', 'switch', 'reverb_type', 'reverb_time', 'amp_type',
  'preset_list', 'preset_save', 'preset_load', 'preset_delete',
  'meters', 'sim_panel',
  'pc_get', 'pc_set_volume', 'pc_set_mute', 'pc_meters',
]);

// Бавни команди: пишат цялата памет на миксера или чакат PipeWire.
const SLOW = new Set(['preset_load', 'pc_meters', 'pc_get']);
const TIMEOUT_MS = 8000;
const SLOW_TIMEOUT_MS = 30000;
const STDERR_LINES = 60;

/**
 * Сървърът пише строг JSON (безкрайностите са null), но за всеки случай се приемат и
 * Infinity, -Infinity и NaN на json.dumps: заменят се извън низовете и стават числа.
 */
export function parseLine(line) {
  try {
    return JSON.parse(line);
  } catch {
    const marked = line.replace(/"(?:[^"\\]|\\.)*"|-?Infinity|NaN/g,
      (m) => (m[0] === '"' ? m : `"\\u0000${m}"`));   // в JSON текста – екранирано
    return JSON.parse(marked, (_k, v) => {
      if (typeof v !== 'string' || v[0] !== '\u0000') return v;
      return { '\u0000Infinity': Infinity, '\u0000-Infinity': -Infinity }[v] ?? NaN;
    });
  }
}

/**
 * Към сървъра: по договора безкрайностите са null (−∞ dB за нивата, ∞:1 за съотношението);
 * JSON.stringify и без това пише null за тях, а NaN не се праща никога.
 */
export function stringify(msg) {
  return JSON.stringify(msg, (_k, v) => (typeof v === 'number' && !Number.isFinite(v) ? null : v));
}

/** Грешка на главния процес: code (app_*) се превежда в интерфейса. */
function codedError(code, message) {
  const e = new Error(message);
  e.code = code;
  return e;
}

export class Backend extends EventEmitter {
  /**
   * @param {() => {command: string, args: string[], cwd?: string, env?: object, kind: string}} launch
   *   връща как да се пусне процесът (python3 … или фалшивата Python част за разработка)
   */
  constructor(launch) {
    super();
    this.launch = launch;
    this.child = null;
    this.nextId = 1;
    this.pending = new Map();
    this.stderr = [];
    this.status = { state: 'stopped' };
    this.stopping = null;
  }

  get alive() {
    return !!this.child && this.child.exitCode === null && this.child.signalCode === null;
  }

  setStatus(status) {
    this.status = status;
    this.emit('status', status);
  }

  /** Пуска процеса; при грешка при пускането статусът става 'error'. */
  start(opts) {
    const spec = this.launch(opts);
    this.stderr = [];
    this.spec = spec;
    this.startedAt = Date.now();
    this.setStatus({ state: 'starting', demo: !!opts.demo, kind: spec.kind });
    let child;
    try {
      child = spawn(spec.command, spec.args, {
        cwd: spec.cwd, env: spec.env, stdio: ['pipe', 'pipe', 'pipe'],
      });
    } catch (e) {
      this.failStart(e);
      return;
    }
    this.child = child;
    child.on('error', (e) => this.failStart(e));
    child.stdin.on('error', () => { /* затворен вход: процесът е спрял, обработва се в exit */ });

    let buf = '';
    child.stdout.setEncoding('utf8');
    child.stdout.on('data', (chunk) => {
      buf += chunk;
      let nl;
      while ((nl = buf.indexOf('\n')) >= 0) {
        const line = buf.slice(0, nl).trim();
        buf = buf.slice(nl + 1);
        if (line) this.onLine(line);
      }
    });
    let ebuf = '';
    child.stderr.setEncoding('utf8');
    child.stderr.on('data', (chunk) => {
      ebuf += chunk;
      const lines = ebuf.split('\n');
      ebuf = lines.pop();
      for (const l of lines) {
        this.stderr.push(l);
        if (process.env.AG03CTL_DEBUG) process.stderr.write(`[ag03ctl] ${l}\n`);
      }
      if (this.stderr.length > STDERR_LINES) this.stderr.splice(0, this.stderr.length - STDERR_LINES);
    });
    child.on('exit', (code, signal) => this.onExit(child, code, signal));
  }

  failStart(e) {
    const missing = e && e.code === 'ENOENT';
    this.child = null;
    this.rejectAll(codedError('app_backend_down', 'backend did not start'));
    this.setStatus({
      state: 'error',
      reason: missing ? 'no-python' : 'spawn',
      command: this.spec?.command,
      message: String(e?.message || e),
    });
  }

  onLine(line) {
    let msg;
    try {
      msg = parseLine(line);
    } catch {
      this.stderr.push(`(не е JSON) ${line}`);
      return;
    }
    if (msg && msg.id !== undefined && this.pending.has(msg.id)) {
      const p = this.pending.get(msg.id);
      this.pending.delete(msg.id);
      clearTimeout(p.timer);
      p.resolve(msg);
    } else if (msg && typeof msg.event === 'string') {
      this.emit('event', msg);
    }
  }

  onExit(child, code, signal) {
    if (child !== this.child) return;
    this.child = null;
    this.rejectAll(codedError('app_backend_down', 'backend stopped'));
    if (this.stopping) {
      this.setStatus({ state: 'stopped' });
      return;
    }
    const ranMs = Date.now() - this.startedAt;
    this.setStatus({
      state: 'exited', code, signal, ranMs,
      reason: this.guessReason(),
      stderr: this.stderr.slice(-20).join('\n'),
    });
  }

  /** По изхода на грешките – защо процесът не тръгна (за ясно съобщение в интерфейса). */
  guessReason() {
    const err = this.stderr.join('\n');
    if (/No module named ['"]?ag03ctl/.test(err)) return 'no-package';
    if (/invalid choice: 'serve'|argument cmd: invalid choice/.test(err)) return 'old-package';
    if (/ModuleNotFoundError|ImportError/.test(err)) return 'import';
    return 'crash';
  }

  rejectAll(err) {
    for (const p of this.pending.values()) {
      clearTimeout(p.timer);
      p.reject(err);
    }
    this.pending.clear();
  }

  /** Заявка към процеса; връща целия отговор ({id, ok, ...}). */
  request(cmd, args = {}) {
    if (!this.alive) return Promise.reject(codedError('app_backend_down', 'backend is not running'));
    const id = this.nextId++;
    const msg = { ...args, id, cmd };
    return new Promise((resolve, reject) => {
      const ms = SLOW.has(cmd) ? SLOW_TIMEOUT_MS : TIMEOUT_MS;
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(codedError('app_timeout', `no answer to ${cmd}`));
      }, ms);
      this.pending.set(id, { resolve, reject, timer });
      this.child.stdin.write(stringify(msg) + '\n');
    });
  }

  /**
   * Чисто спиране, за да се освободи MIDI портът: shutdown, после затворен вход,
   * после SIGTERM и накрая SIGKILL, всяко след изчакване.
   */
  stop() {
    if (this.stopping) return this.stopping;
    const child = this.child;
    if (!child || !this.alive) {
      this.child = null;
      this.setStatus({ state: 'stopped' });
      return Promise.resolve();
    }
    this.stopping = new Promise((resolve) => {
      let done = false;
      const timers = [];
      const finish = () => {
        if (done) return;
        done = true;
        timers.forEach(clearTimeout);
        resolve();
      };
      child.once('exit', finish);
      this.request('shutdown').catch(() => {});
      // docs/protocol.md: обикновено излиза за под 0,5 s; след 3 s – SIGKILL.
      timers.push(setTimeout(() => { try { child.stdin.end(); } catch { /* вече затворен */ } }, 800));
      timers.push(setTimeout(() => child.kill('SIGTERM'), 1800));
      timers.push(setTimeout(() => { child.kill('SIGKILL'); finish(); }, 3000));
    }).finally(() => {
      this.stopping = null;
    });
    return this.stopping;
  }

  /** Синхронно, при неочакван изход на главния процес: поне SIGTERM. */
  killNow() {
    if (this.alive) this.child.kill('SIGTERM');
  }
}
