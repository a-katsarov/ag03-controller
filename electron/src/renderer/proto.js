// Единственото място, което знае протокола на `ag03ctl serve` (docs/protocol.md).
//
// Останалият интерфейс работи с:
//   • състоянието във формата на протокола, с −∞ dB = -Infinity и ∞:1 = Infinity
//     (в протокола и двете са null);
//   • пътища в състоянието (ch1.eq.bands.Low.gain); към `set` ги превежда protoPath;
//   • нормализирани събития (normStatus, normPc, normPcLevels).
// При промяна на протокола се пипа само този файл.

// Мостът от preload.cjs (в тестовете под Node го няма).
const api = globalThis.window?.ag03;

/** Грешка от сървъра или от главния процес; code е стабилният ключ от протокола. */
export class ProtoError extends Error {
  constructor(message, code) {
    super(message);
    this.code = code || 'internal';
  }
}

/** Преводът на грешките на главния процес (code app_*) се задава от app.js. */
let appErrorText = (code, fallback) => fallback || code;
export const setAppErrorText = (fn) => { appErrorText = fn; };

export function errorText(r) {
  if (r?.code?.startsWith('app_')) return appErrorText(r.code, r.error);
  return r?.error || r?.code || '?';
}

/** Заявка; при {ok:false} хвърля ProtoError с текста (на езика на сесията) и кода. */
export async function request(cmd, args = {}) {
  const r = await api.request(cmd, args);
  if (!r || r.ok === false) throw new ProtoError(errorText(r), r?.code);
  return r;
}

export const onEvent = (cb) => api.onEvent(cb);

// ---------------------------------------------------------------------------
// Нормализиране
// ---------------------------------------------------------------------------
const DB_KEYS = new Set(['out_level', 'fx_send', 'dry_wet']);

/** dB: null -> -Infinity. */
export const dbIn = (v) => (v === null || v === undefined ? -Infinity : Number(v));
/** Съотношение: null -> Infinity. */
const ratioIn = (v) => (v === null || v === undefined ? Infinity : Number(v));
/** Към сървъра: безкрайностите са null. */
const out = (v) => (typeof v === 'number' && !Number.isFinite(v) ? null : v);

/** Състоянието от сървъра -> вътрешната форма (копие). */
export function normState(s) {
  if (!s) return null;
  const st = structuredClone(s);
  for (const ch of ['ch1', 'ch2']) {
    const c = st[ch];
    if (!c) continue;
    for (const k of Object.keys(c)) if (DB_KEYS.has(k)) c[k] = dbIn(c[k]);
    if (c.comp) c.comp.ratio = ratioIn(c.comp.ratio);
  }
  if (st.reverb) {
    st.reverb.out_level = dbIn(st.reverb.out_level);
    st.reverb.dry_wet = dbIn(st.reverb.dry_wet);
  }
  return st;
}

/** Стойност от отговора на set -> вътрешна (null според пътя). */
export function normValue(path, v) {
  const leaf = path.split('.').pop();
  if (DB_KEYS.has(leaf)) return dbIn(v);
  if (leaf === 'ratio') return ratioIn(v);
  return v;
}

/** Таблиците от hello / set_lang. */
export function normTables(t) {
  if (!t) throw new ProtoError('hello without tables', 'app_no_tables');
  return {
    ...t,
    ratios: t.ratios.map(ratioIn),
    faders: (t.faders || []).map(dbIn),
    rev_types: t.rev_types || [],
    amp_types: t.amp_types || [],
    band_types: t.band_types || {},
    reverb_params: t.reverb_params || {},
    to_pc_names: t.to_pc_names || {},
  };
}

const level = (v) => (v === null || v === undefined ? -Infinity : Number(v));

/** Кадър с нивата и положението на бутоните. compGain: {1, 2} в dB (null – няма данни). */
export function normStatus(ev) {
  const m = ev.meters || {};
  const meters = {};
  for (const k of Object.keys(m)) meters[k] = level(m[k]);
  const cg = ev.comp_gain || {};
  const gain = (v) => (v === undefined ? null : v === null ? -Infinity : Number(v));
  return {
    meters,
    compGain: { 1: gain('ch1' in cg ? cg.ch1 : cg[1]), 2: gain('ch2' in cg ? cg.ch2 : cg[2]) },
    switches: ev.switches || null,
    toPc: ev.to_pc ?? null,
    monitorMute: ev.monitor_mute ?? null,
  };
}

/** pc_levels: за всяка посока [L, R] в dBFS или null (няма нивомер). */
export function normPcLevels(ev) {
  const pair = (a) => (Array.isArray(a) ? [level(a[0]), level(a.length > 1 ? a[1] : a[0])] : null);
  return { sink: pair(ev.sink), source: pair(ev.source) };
}

const pcDev = (d) => (d
  ? { available: true, percent: Number(d.percent ?? 0), muted: !!d.mute }
  : { available: false, percent: 0, muted: false });

/** pc_get и събитието pc: {sink, source, meters}. */
export function normPc(r) {
  return { sink: pcDev(r.sink), source: pcDev(r.source), meters: typeof r.meters === 'boolean' ? r.meters : null };
}

// ---------------------------------------------------------------------------
// Команди
// ---------------------------------------------------------------------------
/** Състоянието на главния процес и сървъра: {backend, conn, version, lang, settings}. */
export const appStatus = () => api.request('app.status');
export const restartBackend = (demo) => api.request('app.restart', { demo });
export const quitApp = () => api.request('app.quit');
export const shotReady = (scenario) => api.request('app.shot-ready', { scenario });
/** Езикът: 'system' | 'en' | 'bg'; отговорът носи новите таблици. */
export const setLang = (lang) => api.request('app.set-lang', { lang });
// „За програмата“: само фиксирани идентификатори; адресите и пътищата са в src/main/legal.js.
/** В браузъра: 'project' | 'issues' | 'gpl'. */
export const openLink = (id) => request('app.open-link', { id });
/** Текст на лиценз: 'license' | 'notice' | 'electron'; {ok, file, text} или {ok: false, code, file}. */
export const readLegal = (id) => api.request('app.read-legal', { id });
/** LICENSES.chromium.html в браузъра по подразбиране. */
export const openChromiumLicenses = () => request('app.open-chromium-licenses');

/** {connected, seq, state}. */
export async function getState() {
  const r = await request('get_state');
  return { connected: !!r.connected, seq: r.seq ?? null, state: normState(r.state) };
}

/** Новото състояние идва после със събитие state (cause: refresh). */
export const refresh = () => request('refresh');

/** Път в състоянието -> път за set: ch1.eq.bands.Low.gain -> ch1.eq.Low.gain. */
export const protoPath = (path) => path.replace('.eq.bands.', '.eq.');

/**
 * Промяна по път в състоянието. Връща стойността, която миксерът наистина ползва
 * (вътрешна форма), или undefined, ако отговорът не я съдържа.
 */
export async function set(path, value) {
  const r = await request('set', { path: protoPath(path), value: out(value) });
  return 'value' in r ? normValue(path, r.value) : undefined;
}

export const setSwitch = (name, on) => request('switch', { name, on });
export const reverbType = (name) => request('reverb_type', { name });
export const reverbTime = (seconds) => request('reverb_time', { seconds });
export const ampType = (name) => request('amp_type', { name });

/** [{name, label, original}] – name е ключът, label е за показване. */
const presetsIn = (list) => (list || []).map((p) => (typeof p === 'string'
  ? { name: p, label: p, original: false }
  : { name: p.name, label: p.label ?? p.name, original: !!p.original }));

export async function presetList() {
  return presetsIn((await request('preset_list')).presets);
}
/** Връща новия списък (или null, ако отговорът не го носи). */
export async function presetSave(name) {
  const r = await request('preset_save', { name });
  return r.presets ? presetsIn(r.presets) : null;
}
export const presetLoad = (name) => request('preset_load', { name });
export async function presetDelete(name) {
  const r = await request('preset_delete', { name });
  return r.presets ? presetsIn(r.presets) : null;
}

export const meters = (on) => request('meters', { on });
/** Само в демо режим: „мести“ механичните превключватели TO PC и MONITOR MUTE. */
export function simPanel({ toPc, monitorMute }) {
  const args = {};
  if (toPc !== undefined) args.to_pc = toPc;
  if (monitorMute !== undefined) args.monitor_mute = monitorMute;
  return request('sim_panel', args);
}

/** Звукът на компютъра: kind = 'sink' (към AG03) или 'source' (запис от AG03). */
export const pcGet = async () => normPc(await request('pc_get'));
export const pcSetVolume = (kind, percent) => request('pc_set_volume', { kind, percent });
export const pcSetMute = (kind, on) => request('pc_set_mute', { kind, on });
export const pcMeters = (on) => request('pc_meters', { on });

/** Имената на събитията. */
export const EV = {
  connected: 'connected',
  disconnected: 'disconnected',
  state: 'state',
  status: 'status',
  pc: 'pc',
  pcLevels: 'pc_levels',
  toast: 'toast',
  firstBackup: 'first_backup',
  backend: 'backend',          // от главния процес: състоянието на самия процес
};
