// Входната точка на интерфейса: събития от сървъра (ag03ctl serve), екрани, действия.

import * as proto from './proto.js';
import { Store } from './store.js';
import { makeScales } from './scale.js';
import { loadLocale, t } from './i18n.js';
import { h } from './dom.js';
import { Controls } from './ui/controls.js';
import { MeterLoop } from './ui/meter.js';
import { toast, promptDialog, confirmDialog, closePopovers } from './ui/overlays.js';
import { aboutDialog } from './ui/about.js';
import * as P from './panels.js';
import * as S from './screens.js';

const SHOT = new URLSearchParams(location.search).get('shot');
const root = document.getElementById('app');
const COMMAND_INTERVAL_MS = 33;

const ctx = {
  store: null,
  tables: null,
  scales: null,
  C: new Controls(),
  loop: new MeterLoop({ alwaysRun: !!SHOT }),
  live: { status: null, pcLevels: null },
  ui: { selected: { ch1: 'Low', ch2: 'Low' } },
  conn: { connected: false, model: '', firmware: '', demo: false, message: '' },
  pc: { sink: { available: false, percent: 0, muted: false }, source: { available: false, percent: 0, muted: false }, meters: false },
  presets: { list: [], current: null },
  systemLang: 'en',
  backend: { state: 'starting' },
  lang: 'en',
  langPref: 'system',
  version: '',
  resetMeters: [],
  popovers: {},
  simControls: [],
  view: null,
  update: () => scheduleUpdate(),
  presetLabel() {
    const p = ctx.presets.list.find((x) => x.name === ctx.presets.current);
    if (!p) return t('preset.none_selected');
    return p.label;
  },
};

ctx.store = new Store({
  onError: (err) => {
    toast(err.message, 'error');
    resync();
  },
});
proto.setAppErrorText((code, fallback) => {
  const k = `err.${code}`;
  const s = t(k);
  return s === k ? fallback || code : s;
});

// ---------------------------------------------------------------------------
// Обновяване на контролите (най-много веднъж на кадър)
// ---------------------------------------------------------------------------
let updateQueued = false;
function scheduleUpdate() {
  if (updateQueued) return;
  updateQueued = true;
  const run = () => {
    updateQueued = false;
    if (ctx.view !== 'main') return;
    ctx.C.update();
    for (const c of ctx.simControls) c.update();
  };
  if (document.hidden) setTimeout(run, 16);
  else requestAnimationFrame(run);
}
ctx.store.subscribe(() => scheduleUpdate());

async function resync() {
  try {
    const r = await proto.getState();
    if (r.connected) ctx.store.replace(r.state, r.seq);
  } catch { /* при прекъсване идва disconnected */ }
}

// ---------------------------------------------------------------------------
// Ограничено пращане на команди извън set (звук на компютъра, време на ефекта)
// ---------------------------------------------------------------------------
const throttles = new Map();
function throttled(key, final, fn) {
  let th = throttles.get(key);
  if (!th) { th = { last: -Infinity, timer: null, fn: null }; throttles.set(key, th); }
  th.fn = fn;
  const fire = () => {
    clearTimeout(th.timer);
    th.timer = null;
    th.last = performance.now();
    const f = th.fn;
    th.fn = null;
    if (f) f();
  };
  const wait = th.last + COMMAND_INTERVAL_MS - performance.now();
  if (final || wait <= 0) fire();
  else if (!th.timer) th.timer = setTimeout(fire, wait);
}

const fail = (err) => toast(err.message || String(err), 'error');

// ---------------------------------------------------------------------------
// Действия
// ---------------------------------------------------------------------------
ctx.act = {
  setSwitch(name, on) {
    const path = `switches.${name}`;
    const prev = ctx.store.get(path);
    ctx.store.guardSwitch(name);
    ctx.store.setLocal(path, on);
    proto.setSwitch(name, on).catch((e) => { ctx.store.setLocal(path, prev); fail(e); });
  },

  // Типът и времето на ефекта и типът на усилвателя: оптимистично, а точното състояние
  // идва със събитие state (cause: reverb / amp).
  reverbType(id) {
    ctx.store.setLocal('reverb.type', id);
    ctx.store.setLocal('reverb.time', ctx.tables.reverb_params?.[id]?.RevTime ?? null);
    proto.reverbType(id).catch((e) => { fail(e); resync(); });
  },

  reverbTime(seconds, final) {
    ctx.store.setLocal('reverb.time', seconds);
    ctx.store.setLocal('reverb.type', 'Default');
    throttled('reverb_time', final, () => proto.reverbTime(seconds)
      .then((r) => { if (final && r.seconds !== undefined) ctx.store.setLocal('reverb.time', r.seconds); })
      .catch((e) => { fail(e); resync(); }));
  },

  ampType(id) {
    ctx.store.setLocal('amp.type', id);
    proto.ampType(id).catch((e) => { fail(e); resync(); });
  },

  simPanel({ toPc, monitorMute }) {
    ctx.store.applyPanel(toPc, monitorMute);
    proto.simPanel({ toPc, monitorMute }).catch(fail);
  },

  async refresh() {
    closePopovers();
    try {
      await proto.refresh();            // новото състояние идва със state (cause: refresh)
      toast(t('refresh.done'));
    } catch (e) {
      fail(e);
    }
  },

  async presetLoad(p) {
    closePopovers();
    try {
      await proto.presetLoad(p.name);   // състоянието идва със state (cause: preset)
      ctx.presets.current = p.name;
      scheduleUpdate();
      toast(t('preset.loadedToast', { name: p.label }));
    } catch (e) {
      fail(e);
    }
  },

  async presetSave() {
    closePopovers();
    const cur = ctx.presets.list.find((x) => x.name === ctx.presets.current);
    const name = await promptDialog({
      title: t('preset.saveTitle'),
      label: t('preset.nameLabel'),
      value: cur && !cur.original ? cur.name : '',
      submitLabel: t('preset.save'),
      async onSubmit(n) {
        // Оригиналните настройки не се презаписват: сървърът връща preset_protected.
        const exists = ctx.presets.list.find((x) => !x.original && x.name === n);
        if (exists) {
          const yes = await confirmDialog({
            title: t('preset.replaceTitle'), text: t('preset.replaceText', { name: n }), confirmLabel: t('preset.replace'),
          });
          if (!yes) return t('preset.replaceCancelled');
        }
        try {
          const list = await proto.presetSave(n);
          if (list) ctx.presets.list = list;
          return null;
        } catch (e) {
          return e.message;
        }
      },
    });
    if (!name) return;
    toast(t('preset.savedToast', { name }));
    ctx.presets.current = name;
    await loadPresets();
  },

  async presetDelete(p) {
    closePopovers();
    const name = p.label;
    const yes = await confirmDialog({
      title: t('preset.deleteTitle'), text: t('preset.deleteText', { name }), confirmLabel: t('preset.delete'), danger: true,
    });
    if (!yes) return;
    try {
      const list = await proto.presetDelete(p.name);
      if (ctx.presets.current === p.name) ctx.presets.current = null;
      toast(t('preset.deletedToast', { name }));
      if (list) { ctx.presets.list = list; scheduleUpdate(); } else await loadPresets();
    } catch (e) {
      fail(e);
    }
  },

  pcVolume(kind, percent, final) {
    ctx.pc[kind].percent = percent;
    scheduleUpdate();
    throttled(`pc-${kind}`, final, () => proto.pcSetVolume(kind, percent)
      .then((r) => {
        if (final && r.percent !== undefined) { ctx.pc[kind].percent = r.percent; scheduleUpdate(); }
      })
      .catch(fail));
  },

  pcMute(kind, on) {
    ctx.pc[kind].muted = on;
    scheduleUpdate();
    proto.pcSetMute(kind, on)
      .then((r) => { if (r.on !== undefined) { ctx.pc[kind].muted = !!r.on; scheduleUpdate(); } })
      .catch((e) => { ctx.pc[kind].muted = !on; scheduleUpdate(); fail(e); });
  },

  /** Индикаторите за компютъра; настройката я пази сървърът. */
  pcMetersSet(on) {
    const prev = ctx.pc.meters;
    ctx.pc.meters = on;
    if (!on) ctx.live.pcLevels = null;
    scheduleUpdate();
    proto.pcMeters(on)
      .then((r) => { ctx.pc.meters = !!r.on; scheduleUpdate(); })
      .catch((e) => { ctx.pc.meters = prev; scheduleUpdate(); fail(e); });
  },

  restart(demo) {
    closePopovers();
    ctx.conn = { connected: false, model: '', firmware: '', demo, message: '' };
    showView('connecting');
    proto.restartBackend(demo);
  },

  async setLang(pref) {
    const r = await proto.setLang(pref);
    if (!r.ok) { fail(new Error(proto.errorText(r))); return; }
    await applyLanguage(r.lang, r.pref, r.hello);
  },

  about() {
    closePopovers();
    return aboutDialog({ version: ctx.version, model: ctx.conn.model, firmware: ctx.conn.firmware });
  },

  quit() { proto.quitApp(); },
  minimize() { window.ag03.request('app.minimize'); },
};

// ---------------------------------------------------------------------------
// Данни при свързване
// ---------------------------------------------------------------------------
async function loadPresets() {
  try {
    ctx.presets.list = await proto.presetList();
    ctx.popovers.presets?.refresh();
    scheduleUpdate();
  } catch (e) {
    fail(e);
  }
}

function applyPc(r) {
  ctx.pc.sink = r.sink;
  ctx.pc.source = r.source;
  if (r.meters !== null) ctx.pc.meters = r.meters;
  scheduleUpdate();
}

async function loadPc() {
  try {
    applyPc(await proto.pcGet());
  } catch {
    // Без PipeWire/pactl (pactl_missing): редовете остават изключени с бележка.
  }
}

function setTables(tables) {
  ctx.tables = proto.normTables(tables);
  ctx.scales = makeScales(ctx.tables);
}

// ---------------------------------------------------------------------------
// Екрани
// ---------------------------------------------------------------------------
function buildMain() {
  closePopovers();
  ctx.C = new Controls();
  ctx.loop.clear();
  ctx.resetMeters = [];
  ctx.simControls = [];
  const app = h('div', { class: 'app' },
    P.header(ctx),
    h('main', { class: 'main' },
      h('div', { class: 'main__left' },
        P.channelPanel(ctx, 1),
        P.channelPanel(ctx, 2),
        P.ampPanel(ctx)),
      h('aside', { class: 'main__right' },
        P.effectPanel(ctx),
        P.outputsPanel(ctx))));
  root.replaceChildren(app);
  ctx.C.update();
  ctx.loop.start();
}

function showView(view) {
  const same = view === ctx.view;
  ctx.view = view;
  document.title = t('app.windowTitle') + (ctx.conn.demo ? ` ${t('app.titleDemo')}` : '');
  const screen = (el) => root.replaceChildren(h('div', { class: 'app app--screen' }, P.windowBar(ctx.act), el));
  if (view !== 'main') {
    ctx.loop.halt();
    closePopovers();
  }
  switch (view) {
    case 'connecting':
      screen(S.connectingScreen());
      break;
    case 'waiting':
      screen(S.waitingScreen({ message: ctx.conn.message, onDemo: () => ctx.act.restart(true) }));
      break;
    case 'error':
      screen(S.errorScreen({ status: ctx.backend, onRetry: () => ctx.act.restart(ctx.backend.demo) }));
      break;
    case 'main':
      if (!same) buildMain();
      break;
    default:
      break;
  }
  shotCheck();
}

function tryMain() {
  if (ctx.conn.connected && ctx.tables && ctx.store.state) showView('main');
}

// ---------------------------------------------------------------------------
// Събития
// ---------------------------------------------------------------------------
function onBackend(st) {
  ctx.backend = st;
  if (st.hello?.tables) setTables(st.hello.tables);
  if (typeof st.hello?.settings?.pc_meters === 'boolean') ctx.pc.meters = st.hello.settings.pc_meters;
  if (typeof st.demo === 'boolean' && !ctx.conn.connected) ctx.conn.demo = st.demo;
  switch (st.state) {
    case 'starting':
    case 'stopped':
      ctx.store.resetSeq();             // нов процес: seq започва отначало
      if (ctx.view !== 'connecting') {
        ctx.conn.connected = false;
        showView('connecting');
      }
      break;
    case 'running':
      // Връзката може да е станала преди hello; ако connected не е дошло – get_state.
      if (st.hello?.connected && !ctx.conn.connected) catchUp(st.hello);
      tryMain();
      break;
    case 'exited':
      if (st.ranMs > 10000) showView('connecting');   // главният процес я пуска отново
      else showView('error');
      break;
    case 'error':
      showView('error');
      break;
    default:
      break;
  }
}

async function catchUp(hello) {
  try {
    const r = await proto.getState();
    if (!r.connected || ctx.conn.connected) return;
    onConnected({ model: hello.device?.model, firmware: hello.device?.firmware, demo: hello.demo, seq: r.seq, state: r.state, normalized: true });
  } catch { /* идва disconnected */ }
}

async function onConnected(ev) {
  ctx.conn = { connected: true, model: ev.model || '', firmware: ev.firmware || '', demo: !!ev.demo, message: '' };
  ctx.store.replace(ev.normalized ? ev.state : proto.normState(ev.state), ev.seq);
  ctx.live.status = null;
  tryMain();
  proto.meters(true).catch(() => {});
  await Promise.all([loadPresets(), loadPc()]);
  presetsLoaded = true;
  shotCheck();
}

function onDisconnected(ev) {
  ctx.conn.connected = false;
  ctx.conn.message = ev.message || '';
  ctx.live.status = null;
  for (const r of ctx.resetMeters) r();
  if (ctx.view === 'waiting') {
    const d = root.querySelector('.screen__detail');
    if (d) d.textContent = ctx.conn.message;
    else showView('waiting');
  } else {
    showView('waiting');
  }
}

function onStatus(ev) {
  const st = proto.normStatus(ev);
  ctx.live.status = st;
  ctx.store.applySwitches(st.switches);
  ctx.store.applyPanel(st.toPc, st.monitorMute);
}

proto.onEvent((ev) => {
  switch (ev.event) {
    case proto.EV.backend: onBackend(ev); break;
    case proto.EV.connected: onConnected(ev); break;
    case proto.EV.disconnected: onDisconnected(ev); break;
    case proto.EV.state: ctx.store.replace(proto.normState(ev.state), ev.seq); break;
    case proto.EV.status: onStatus(ev); break;
    case proto.EV.pc: applyPc(proto.normPc(ev)); break;
    case proto.EV.pcLevels: ctx.live.pcLevels = proto.normPcLevels(ev); break;
    case proto.EV.toast: toast(ev.text || proto.errorText({ code: ev.code })); break;
    case proto.EV.firstBackup: toast(t('preset.firstBackup', { name: ev.label || '' })); loadPresets(); break;
    default: break;
  }
});

// Скрит прозорец – без нива (пести процесора и USB трафика). meters спира и pc_levels,
// а настройката pc_meters (която сървърът пази) не се пипа.
document.addEventListener('visibilitychange', () => {
  if (!ctx.conn.connected || SHOT) return;
  proto.meters(!document.hidden).catch(() => {});
});

// ---------------------------------------------------------------------------
// Език
// ---------------------------------------------------------------------------
async function applyLanguage(lang, pref, hello) {
  ctx.lang = lang;
  ctx.langPref = pref;
  await loadLocale(lang);
  if (hello?.tables) setTables(hello.tables);
  const v = ctx.view;
  ctx.view = null;
  showView(v || 'connecting');
}

// ---------------------------------------------------------------------------
// Режим за снимки (AG03CTL_SHOT): сценарий -> сигнал към главния процес
// ---------------------------------------------------------------------------
let shotDone = false;
let presetsLoaded = false;

/** За снимките с пресети: в празната временна папка се запазва един примерен пресет. */
async function ensureSamplePreset() {
  if (ctx.presets.list.some((p) => !p.original)) return;
  try {
    ctx.presets.list = (await proto.presetSave('Podcast')) || ctx.presets.list;
  } catch { /* снимката става и без него */ }
}

const SHOT_ACTIONS = {
  main: () => {},
  'demo-menu': () => ctx.popovers.sim?.show(),
  'preset-menu': async () => { await ensureSamplePreset(); ctx.popovers.presets?.show(); },
  menu: () => ctx.popovers.menu?.show(),
  'save-dialog': () => { ctx.act.presetSave(); },
  'delete-dialog': async () => {
    await ensureSamplePreset();
    ctx.act.presetDelete(ctx.presets.list.find((p) => !p.original) || ctx.presets.list[0]);
  },
  about: () => { ctx.act.about(); },
  // Подизгледите на „За програмата“ (текстовете се четат от файловете на програмата)
  'about-license': async () => { await ctx.act.about().open('license'); },
  'about-notices': async () => { await ctx.act.about().open('notices'); },
  // Главният процес търси лицензите в несъществуваща папка: бележка вместо текст
  'about-missing': async () => { await ctx.act.about().open('notices'); },
  // Клавиатура: къде е фокусът при отваряне, в подизглед и след „Назад“ (бутона и Alt+←)
  'about-keys': async () => {
    const a = ctx.act.about();
    const at = () => document.activeElement?.textContent.trim() || document.activeElement?.tagName;
    const r = { open: at() };
    await a.open('license');
    r.license = at();
    r.licenseScrollFocusable = document.querySelector('.about__scroll')?.tabIndex === 0;
    document.querySelector('.about__back').click();
    r.afterBack = at();
    await a.open('notices');
    r.notices = at();
    document.activeElement.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowLeft', altKey: true, bubbles: true }));
    r.afterAltLeft = at();
    r.mainVisible = !document.querySelector('.about__main').hidden;
    console.log(`ABOUTKEYS ${JSON.stringify(r)}`);
  },
  // Точките на EQ: смяната на усилването на една лента не мърда другите точки (в пиксели)
  'eq-stable': async () => {
    await SHOT_ACTIONS.overlap();
    const wait = (ms) => new Promise((r) => setTimeout(r, ms));
    const round = (v) => Math.round(v * 1000) / 1000;
    const pos = () => {
      const o = {};
      document.querySelectorAll('.ch').forEach((chEl, i) => chEl.querySelectorAll('.graph--eq .graph-node').forEach((n) => {
        const b = n.getBoundingClientRect();
        o[`ch${i + 1}.${n.dataset.band}`] = [b.left + b.width / 2, b.top + b.height / 2];
      }));
      return o;
    };
    const cases = [];
    for (const ch of ['ch1', 'ch2']) {
      for (const band of ['Low', 'MidLow', 'MidHigh', 'High']) {
        const key = `${ch}.${band}`;
        const path = `${ch}.eq.bands.${band}.gain`;
        const g0 = ctx.store.get(path);
        const before = pos();
        ctx.store.edit(path, ctx.scales.eqGain.snap(g0 <= 0 ? g0 + 6 : g0 - 6), true);
        await wait(700);
        const after = pos();
        const move = (k) => Math.hypot(after[k][0] - before[k][0], after[k][1] - before[k][1]);
        const others = Object.keys(before).filter((k) => k !== key).map(move);
        cases.push({ band: key, gain: [g0, ctx.store.get(path)], own: round(move(key)), othersMax: round(Math.max(...others)) });
        ctx.store.edit(path, g0, true);
        await wait(700);
      }
    }
    const ok = cases.every((c) => c.othersMax < 0.01 && c.own > 1);
    console.log(`EQSTABLE ${JSON.stringify({ ok, cases })}`);
  },
  // Застъпващи се ленти (случаят от снимката на собственика) и включени компресори
  overlap: async () => {
    const e = (p, v) => ctx.store.edit(p, v, true);
    const edits = {
      'ch1.hpf.on': true, 'ch1.hpf.freq': 80, 'ch1.eq.on': true, 'ch1.comp.on': true,
      'ch1.eq.bands.Low.type': 'peak', 'ch1.eq.bands.Low.freq': 190, 'ch1.eq.bands.Low.gain': 4, 'ch1.eq.bands.Low.q': 0.7,
      'ch1.eq.bands.MidLow.freq': 750, 'ch1.eq.bands.MidLow.gain': 0, 'ch1.eq.bands.MidLow.q': 4.5,
      'ch1.eq.bands.MidHigh.freq': 2000, 'ch1.eq.bands.MidHigh.gain': 2,
      'ch2.hpf.on': true, 'ch2.hpf.freq': 125, 'ch2.eq.on': true, 'ch2.comp.on': true,
      'ch2.eq.bands.Low.type': 'shelf', 'ch2.eq.bands.Low.freq': 106, 'ch2.eq.bands.Low.gain': -4,
      'ch2.eq.bands.MidLow.freq': 180, 'ch2.eq.bands.MidLow.gain': 3, 'ch2.eq.bands.MidLow.q': 1,
      'ch2.eq.bands.High.type': 'shelf', 'ch2.eq.bands.High.freq': 4500, 'ch2.eq.bands.High.gain': 3,
      'switches.ch1_compeq': true,
    };
    for (const [p, v] of Object.entries(edits)) {
      if (p.startsWith('switches.')) ctx.act.setSwitch(p.split('.')[1], v);
      else e(p, v);
    }
    await new Promise((r) => setTimeout(r, 1500));
  },
  // Току-що избран звук: копчетата идват от състоянието
  voice: async () => {
    ctx.act.ampType('E. Guitar – Crunch');
    await new Promise((r) => setTimeout(r, 1200));
    await logAmpValues();
  },
  // Преместено копче (amp.type става custom), PRESENCE (79 стъпки) и LOW; после се
  // сравнява показаното с върнатото от сървъра
  'knob-custom': async () => {
    ctx.act.ampType('E. Guitar – Distortion');
    await new Promise((r) => setTimeout(r, 900));
    ctx.store.edit('amp.output', 7.3, true);
    ctx.store.edit('amp.high', false, true);
    // PRESENCE има 79 стъпки: 2,0 се прихваща до 2,1; стрелка надолу трябва да стигне 1,9
    const pres = await ctx.store.editNow('amp.presence', 2.0);
    await new Promise((r) => setTimeout(r, 600));
    const shown = ctx.store.get('amp.presence');
    document.querySelector('.knob--presence .knob__dial')
      ?.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }));
    await new Promise((r) => setTimeout(r, 1200));
    console.log(`PRESENCE ${JSON.stringify({ sent: 2.0, echoed: pres, shown, afterArrowDown: ctx.store.get('amp.presence') })}`);
    await logAmpValues();
  },
  // Самопроверка на връзката (само за разработка; selftest.js не влиза в AppImage)
  selftest: async () => { const m = await import('./selftest.js'); await m.selftest(ctx); },
};

/** За проверка на подредбата: ръбовете на основните блокове (AG03CTL_DEBUG ги показва). */
function logGeometry() {
  const q = {
    header: '.app-header', title: '.hdr__title', close: '.app-header .sq:last-of-type',
    left: '.main__left', right: '.main__right', ch1Title: '.ch--1 .ch__title',
    in1: '.ch--1 .ch__meter:first-child', out1: '.ch--1 .ch__meter:last-child', amp: '.amp',
    fx: '.side--fx', out: '.side--out',
  };
  const r = {};
  for (const [k, sel] of Object.entries(q)) {
    const b = document.querySelector(sel)?.getBoundingClientRect();
    if (b) r[k] = [Math.round(b.left), Math.round(b.top), Math.round(b.right), Math.round(b.bottom)];
  }
  r.scroll = [document.documentElement.scrollWidth, document.documentElement.scrollHeight];
  console.log(`GEOMETRY ${JSON.stringify(r)}`);
  console.log(`MEASURE ${JSON.stringify(measureOnCurve())}`);
  console.log(`AMPCHECK ${JSON.stringify(checkAmpLayout())}`);
}

/**
 * За проверка на панела на усилвателя: всичко е вътре в лицето му, нищо не се застъпва
 * и няма отрязан текст (бутоните на звука, HIGH/LOW, надписите на копчетата).
 */
function checkAmpLayout() {
  const R = (el) => el.getBoundingClientRect();
  const face = R(document.querySelector('.amp__face'));
  const issues = [];
  const inside = (name, r) => {
    if (r.left < face.left - 0.5 || r.right > face.right + 0.5 || r.top < face.top - 0.5 || r.bottom > face.bottom + 0.5) {
      issues.push(`${name} outside face`);
    }
  };
  const overlap = (a, b) => a.left < b.right - 0.5 && b.left < a.right - 0.5 && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5;
  const named = (sel) => [...document.querySelectorAll(sel)].map((el, i) => [`${sel}#${i}`, el]);
  const blocks = [
    ...named('.amp__top'), ...named('.amp__voices'), ...named('.amp__sens'), ...named('.knob--amp'), ...named('.amp__power'),
  ];
  for (const [n, el] of blocks) inside(n, R(el));
  for (let i = 0; i < blocks.length; i++) {
    for (let j = i + 1; j < blocks.length; j++) {
      if (overlap(R(blocks[i][1]), R(blocks[j][1]))) issues.push(`${blocks[i][0]} overlaps ${blocks[j][0]}`);
    }
  }
  for (const el of document.querySelectorAll('.amp .hw-toggle, .knob--amp .knob__label, .amp__desc, .bh, .seg')) {
    if (el.scrollWidth > el.clientWidth + 1) issues.push(`text cut: ${el.textContent.trim()}`);
  }
  for (const sel of document.querySelectorAll('.bands select')) {
    // Отрязан ли е избраният текст в падащия списък (ширината на текста срещу полето)
    const c = document.createElement('canvas').getContext('2d');
    const cs = getComputedStyle(sel);
    c.font = `${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`;
    const w = c.measureText(sel.options[sel.selectedIndex]?.text || '').width;
    if (w + 24 > sel.clientWidth) issues.push(`select text cut: ${sel.options[sel.selectedIndex]?.text}`);
  }
  const amp = R(document.querySelector('.amp'));
  return {
    ok: issues.length === 0, knobs: document.querySelectorAll('.knob--amp').length,
    amp: [Math.round(amp.left), Math.round(amp.top), Math.round(amp.right), Math.round(amp.bottom)], issues,
  };
}

/**
 * За проверка: колко пиксела са центровете на точките на EQ (от собствената крива на лентата
 * си, а при shelf – от пунктира към платото) и живата точка на компресора (от неговата крива)
 * при своето x, линейно между върховете.
 */
function measureOnCurve() {
  // Пътят може да е от няколко части (M … L … M … L …): събират се в една линия по x.
  const pts = (d) => (d || '').replace(/M/g, 'L').replace(/^L/, '').split(' L').map((p) => p.split(',').map(Number));
  // Chromium подрежда в 1/64 px, затова центърът на точка може да е до ~0,02 px пред първия
  // връх на линията (пунктирът на shelf започва точно при точката); 0,05 px допуск по x.
  const EDGE = 0.05;
  const yAt = (line, x) => {
    for (let i = 0; i < line.length - 1; i++) {
      const [x0, y0] = line[i];
      const [x1, y1] = line[i + 1];
      if (x >= x0 - EDGE && x <= x1 + EDGE) return x1 === x0 ? y0 : y0 + ((y1 - y0) * (x - x0)) / (x1 - x0);
    }
    return NaN;
  };
  const out = { max: 0 };
  const note = (dev) => { if (Number.isFinite(dev)) out.max = Math.max(out.max, dev); return Math.round(dev * 1000) / 1000; };
  document.querySelectorAll('.ch').forEach((chEl, i) => {
    const res = { eq: {}, dot: null };
    const eq = chEl.querySelector('.graph--eq');
    const box = eq.getBoundingClientRect();
    eq.querySelectorAll('.graph-node').forEach((n) => {
      // Shelf: точката е на нивото на платото (пунктира), иначе върху собствената крива
      const guide = eq.querySelector(`.eq__shelf-guide[data-band="${n.dataset.band}"]`)?.getAttribute('d');
      // Равна лента (напр. Peak с 0 dB) няма собствена крива: точката е върху линията за 0 dB
      const own = eq.querySelector(`.eq__band-curve[data-band="${n.dataset.band}"]`).getAttribute('d');
      const line = pts(guide || own || 'M28,56 L430,56');
      const r = n.getBoundingClientRect();
      const x = r.left + r.width / 2 - box.left;
      const y = r.top + r.height / 2 - box.top;
      res.eq[n.dataset.band] = note(Math.abs(y - yAt(line, x)));
    });
    const comp = chEl.querySelector('.graph--comp');
    const dot = comp.querySelector('.comp__live');
    const cx = Number(dot.getAttribute('cx'));
    if (cx >= 0) res.dot = note(Math.abs(Number(dot.getAttribute('cy')) - yAt(pts(comp.querySelector('.comp__curve').getAttribute('d')), cx)));
    else res.dot = 'hidden';
    out[`ch${i + 1}`] = res;
  });
  out.max = Math.round(out.max * 1000) / 1000;
  return out;
}

/** За проверка: стойностите на усилвателя в интерфейса, в полетата и при сървъра (get_state). */
async function logAmpValues() {
  const ui = { ...ctx.store.get('amp') };
  const fields = {};
  document.querySelectorAll('.knob--amp').forEach((el) => {
    const k = [...el.classList].find((c) => c.startsWith('knob--') && c !== 'knob--amp')?.slice(6);
    fields[k] = el.querySelector('.knob__field').value;
  });
  let server = null;
  try { server = (await proto.getState()).state.amp; } catch { /* без връзка */ }
  const same = !!server && Object.keys(server).every((k) => Object.is(server[k], ui[k]));
  console.log(`AMPVALUES ${JSON.stringify({ same, ui, server, fields })}`);
}

function shotCheck() {
  if (!SHOT || shotDone) return;
  const sc = SHOT.split('@')[0];
  const wantView = sc === 'waiting' || sc === 'error' ? sc : 'main';
  if (ctx.view !== wantView) return;
  if (wantView === 'main' && !presetsLoaded) return;
  shotDone = true;
  setTimeout(async () => {
    await (SHOT_ACTIONS[sc] || (() => {}))();
    if (wantView === 'main') logGeometry();
    setTimeout(() => proto.shotReady(SHOT), 400);
  }, wantView === 'main' ? 1200 : 300);
}

// ---------------------------------------------------------------------------
// Старт
// ---------------------------------------------------------------------------
async function boot() {
  const st = await window.ag03.request('app.status');
  ctx.version = st.version;
  ctx.lang = st.lang;
  ctx.langPref = st.settings?.lang || 'system';
  ctx.systemLang = st.systemLang || 'en';
  await loadLocale(ctx.lang);
  showView('connecting');
  onBackend(st.backend);
  if (st.conn?.event === 'connected') {
    // Кешираното connected може да е старо: после get_state с по-нов seq.
    onConnected(st.conn).then(resync);
  } else if (st.conn?.event === 'disconnected') {
    onDisconnected(st.conn);
  }
}

boot().catch((e) => {
  root.replaceChildren(h('pre', { class: 'screen__pre' }, String(e.stack || e)));
});
