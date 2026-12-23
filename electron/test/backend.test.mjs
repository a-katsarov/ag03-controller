// Процесът на сървъра: JSON, заявки и чисто спиране – с истинския `ag03ctl serve --demo`.
// Данните на сървъра отиват във временна папка (XDG_CONFIG_HOME), не в ~/.config.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { Backend, parseLine, stringify } from '../src/main/backend.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');

test('parseLine приема и Infinity/NaN на json.dumps, но не пипа низовете', () => {
  const m = parseLine('{"a": -Infinity, "b": Infinity, "c": NaN, "d": "x -Infinity y"}');
  assert.equal(m.a, -Infinity);
  assert.equal(m.b, Infinity);
  assert.ok(Number.isNaN(m.c));
  assert.equal(m.d, 'x -Infinity y');
});

test('stringify: безкрайностите стават null (договорът)', () => {
  assert.equal(stringify({ v: -Infinity, r: Infinity, n: 1 }), '{"v":null,"r":null,"n":1}');
});

function serveBackend(xdg) {
  return new Backend(({ demo }) => ({
    kind: 'python',
    command: 'python3',
    args: ['-B', '-s', '-m', 'ag03ctl', 'serve', ...(demo ? ['--demo'] : [])],
    cwd: ROOT,
    env: { ...process.env, PYTHONPATH: ROOT, XDG_CONFIG_HOME: xdg, AG03CTL_LANG: 'bg' },
  }));
}

test('заявки, събития и спиране с ag03ctl serve --demo', async () => {
  const xdg = fs.mkdtempSync(path.join(os.tmpdir(), 'ag03-electron-test-'));
  const b = serveBackend(xdg);
  const events = [];
  b.on('event', (e) => events.push(e));
  b.start({ demo: true });
  try {
    const hello = await b.request('hello', { lang: 'bg' });
    assert.equal(hello.ok, true);
    assert.equal(hello.protocol, 1);
    assert.equal(hello.tables.ratios.at(-1), null);
    assert.ok(hello.tables.rev_types.some((x) => x.id === 'factory'));
    for (let i = 0; i < 50 && !events.some((e) => e.event === 'connected'); i++) await new Promise((r) => setTimeout(r, 100));
    const conn = events.find((e) => e.event === 'connected');
    assert.ok(conn, 'няма connected');
    const r = await b.request('set', { path: 'ch1.comp.ratio', value: Infinity });
    assert.equal(r.ok, true);
    assert.equal(r.value, null);
    const r2 = await b.request('set', { path: 'ch1.eq.MidHigh.freq', value: 1234 });
    assert.equal(r2.value, 1250);
    const st = events.filter((e) => e.event === 'state');
    assert.ok(st.length >= 2 && st.at(-1).seq > conn.seq, 'state със seq след всяка промяна');
    const bad = await b.request('set', { path: 'ch3.pan', value: 0 });
    assert.equal(bad.ok, false);
    assert.equal(bad.code, 'unknown_path');
  } finally {
    const t0 = Date.now();
    await b.stop();
    assert.equal(b.alive, false);
    assert.ok(Date.now() - t0 < 2500, 'shutdown трябва да спре процеса бързо');
    fs.rmSync(xdg, { recursive: true, force: true });
  }
});

test('усилвателят през ag03ctl serve --demo: копче, HIGH/LOW, смяна на звук', async () => {
  const xdg = fs.mkdtempSync(path.join(os.tmpdir(), 'ag03-electron-test-'));
  const b = serveBackend(xdg);
  const states = [];
  b.on('event', (e) => { if (e.event === 'state' || e.event === 'connected') states.push(e.state); });
  b.start({ demo: true });
  try {
    const hello = await b.request('hello', { lang: 'en' });
    for (const k of ['gain', 'bass', 'middle', 'treble', 'presence', 'master', 'output', 'high']) {
      assert.ok(hello.tables.paths.includes(`amp.${k}`), `amp.${k} липсва в tables.paths`);
    }
    for (let i = 0; i < 50 && !states.length; i++) await new Promise((r) => setTimeout(r, 100));
    const out = await b.request('set', { path: 'amp.output', value: 6.75 });
    assert.equal(out.ok, true);
    assert.equal(out.value, 6.8);                   // 128 стъпки
    assert.equal(states.at(-1).amp.output, 6.8);
    assert.equal(states.at(-1).amp.type, 'custom');
    const hi = await b.request('set', { path: 'amp.high', value: false });
    assert.equal(hi.value, false);
    assert.equal(states.at(-1).amp.high, false);
    const voice = hello.tables.amp_types.find((a) => a.id !== 'factory').id;
    const r = await b.request('amp_type', { name: voice });
    assert.equal(r.ok, true);
    const amp = states.at(-1).amp;
    assert.equal(amp.type, voice);
    for (const k of ['gain', 'treble', 'presence', 'master', 'output']) {
      assert.ok(typeof amp[k] === 'number' && amp[k] >= 0 && amp[k] <= 10, `amp.${k} = ${amp[k]}`);
    }
  } finally {
    await b.stop();
    fs.rmSync(xdg, { recursive: true, force: true });
  }
});

test('липсващ python3 -> статус error/no-python', async () => {
  const b = new Backend(() => ({ kind: 'python', command: '/nonexistent/python3', args: [] }));
  const st = new Promise((resolve) => b.on('status', (s) => { if (s.state === 'error') resolve(s); }));
  b.start({ demo: false });
  const s = await st;
  assert.equal(s.reason, 'no-python');
});
