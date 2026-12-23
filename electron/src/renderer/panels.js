// Панелите на главния екран по одобрения макет v8 (research/mockup/Main.dc.html):
// заглавна лента, двата канала, усилвателят (AMP SIM), ефектът и изходите.
//
// Тук е структурата и връзките с хранилището; видът е в styles/app.css. Текстовете са в
// i18n/*.json; надписите на типовете, които сървърът дава (hello.tables), се ползват там,
// където макетът няма свой по-кратък текст.

import { h, s, icon, setText, setAttr } from './dom.js';
import { t } from './i18n.js';
import { compMakeupDb } from './dsp.js';
import { defaultFor } from './defaults.js';
import * as F from './format.js';
import { RangeScale } from './scale.js';
import { ampKnobs, knobPath, knobStart, sensState, stepUntilChanged, KNOB_DEFAULT } from './amp.js';
import {
  knob, ampKnobDefs, sliderRow, valueField, toggle, hwToggle, select, switchControl,
} from './ui/controls.js';
import { meter } from './ui/meter.js';
import { eqGraph, compGraph, BAND_COLORS } from './ui/graphs.js';
import { popover } from './ui/overlays.js';

const BANDS = ['Low', 'MidLow', 'MidHigh', 'High'];
const COMP_KEYS = ['threshold', 'ratio', 'gain'];
const TICKS = [['−6', -6], ['−18', -18], ['−30', -30], ['−60', -59]];
const TICKS_SHORT = [['−6', -6], ['−30', -30], ['−60', -59]];

/** {get, set, def} за път в състоянието; set(v, final) минава през store.edit. */
const bind = (store, path) => ({
  get: () => store.get(path),
  set: (v, final) => store.edit(path, v, final),
  def: defaultFor(path),
});

function textUpdater(el, fn) {
  return { el, update: () => setText(el, fn()) };
}

/** Бутон за вкл./изкл. с иконата „захранване“ (HPF, компресор, еквалайзер). */
function powerToggle(C, { ariaLabel, get, set, className = 'pw' }) {
  return C.add(toggle({ label: icon('power', 20), ariaLabel, title: ariaLabel, get, set, className }));
}

// ---------------------------------------------------------------------------
// Заглавна лента (и бутоните на прозореца – той е без рамка)
// ---------------------------------------------------------------------------
function windowButtons(act) {
  const min = h('button', { type: 'button', class: 'sq', 'aria-label': t('win.minimize'), title: t('win.minimize') }, '–');
  const close = h('button', { type: 'button', class: 'sq', 'aria-label': t('win.close'), title: t('win.close') }, '×');
  min.addEventListener('click', () => act.minimize());
  close.addEventListener('click', () => act.quit());
  return [h('span', { class: 'hdr__gap' }), min, close];
}

/** Тясна лента за екраните без миксер: заглавие и бутоните на прозореца. */
export function windowBar(act) {
  return h('header', { class: 'app-header app-header--bare' },
    h('span', { class: 'hdr__title' }, t('app.title')),
    h('span', { class: 'hdr__spacer' }),
    windowButtons(act));
}

export function header(ctx) {
  const { C, act } = ctx;
  const chip = h('span', { class: 'hdr__chip' });
  C.add(textUpdater(chip, () => [ctx.conn.model || 'AG03', ctx.conn.firmware, 'USB'].filter(Boolean).join(' · ')));

  let demoBtn = null;
  let simPop = null;
  if (ctx.conn.demo) {
    demoBtn = h('button', { type: 'button', class: 'pill pill--demo', title: t('demo.badgeTitle') }, t('demo.badge'), icon('chevron', 11));
    simPop = popover({ button: demoBtn, label: t('sim.title'), className: 'popover--sim', content: () => simMenu(ctx) });
  }

  const presetBtn = h('button', { type: 'button', class: 'pill pill--preset' });
  const presetName = h('span', { class: 'pill__text' });
  presetBtn.append(presetName, icon('chevron', 11));
  C.add(textUpdater(presetName, () => ctx.presetLabel()));
  const presetPop = popover({ button: presetBtn, label: t('preset.listTitle'), className: 'popover--presets', content: () => presetMenu(ctx, presetPop) });

  const saveBtn = h('button', { type: 'button', class: 'pill' }, t('preset.saveAs'));
  saveBtn.addEventListener('click', () => act.presetSave());

  const refresh = h('button', { type: 'button', class: 'sq', 'aria-label': t('header.refresh'), title: t('header.refresh') }, icon('refresh', 16));
  refresh.addEventListener('click', () => act.refresh());

  const menuBtn = h('button', { type: 'button', class: 'sq', 'aria-label': t('menu.title'), title: t('menu.title') }, icon('menu', 16));
  const menuPop = popover({ button: menuBtn, label: t('menu.title'), className: 'popover--menu', content: () => mainMenu(ctx, menuPop) });

  ctx.popovers = { sim: simPop, presets: presetPop, menu: menuPop };

  return h('header', { class: 'app-header' },
    h('span', { class: 'hdr__title' }, t('app.title')),
    chip, demoBtn, simPop?.el,
    h('span', { class: 'hdr__spacer' }),
    h('span', { class: 'lab' }, t('preset.label')),
    presetBtn, presetPop.el, saveBtn, refresh, menuBtn, menuPop.el,
    windowButtons(act));
}

function simMenu(ctx) {
  const { act, store } = ctx;
  const toPc = Object.entries(ctx.tables.to_pc_names).map(([v, l]) => hwToggle({
    label: l, title: `TO PC: ${l}`,
    get: () => store.get('panel.to_pc') === Number(v),
    set: () => act.simPanel({ toPc: Number(v) }),
  }));
  const mon = hwToggle({
    label: 'MONITOR MUTE', title: t('sim.monitorMute'),
    get: () => store.get('panel.monitor_mute'), set: (v) => act.simPanel({ monitorMute: v }),
  });
  ctx.simControls = [...toPc, mon];
  for (const c of ctx.simControls) c.update();
  return [
    h('strong', { class: 'popover__title' }, t('sim.title')),
    h('p', { class: 'popover__note' }, t('sim.note')),
    h('span', { class: 'lab' }, 'TO PC'),
    h('div', { class: 'sim__topc', role: 'group', 'aria-label': t('sim.toPc') }, toPc.map((c) => c.el)),
    h('div', { class: 'sim__mon' }, mon.el),
  ];
}

function presetMenu(ctx, pop) {
  const { act, presets } = ctx;
  const rows = presets.list.map((p) => {
    const current = presets.current === p.name;
    const b = h('button', { type: 'button', class: `preset-row${current ? ' is-current' : ''}`, 'aria-current': current ? 'true' : null },
      h('span', { class: 'preset-row__name' }, p.label),
      current ? h('span', { class: 'preset-row__note' }, t('preset.loaded')) : null);
    b.addEventListener('click', () => act.presetLoad(p));
    return b;
  });
  if (!rows.length) rows.push(h('p', { class: 'popover__note' }, t('preset.none')));
  // Изтрива се избраният (зареденият) пресет; оригиналните настройки са защитени.
  const cur = presets.list.find((p) => p.name === presets.current);
  const del = h('button', { type: 'button', class: 'menu__item', disabled: !cur || cur.original }, t('preset.deleteSelected'));
  del.addEventListener('click', () => { pop.hide(); act.presetDelete(cur); });
  return [h('div', { class: 'preset-list' }, rows), h('hr', { class: 'popover__sep' }), del,
    h('p', { class: 'popover__note' }, t('preset.shared'))];
}

function mainMenu(ctx, pop) {
  const { act } = ctx;
  const item = (label, fn) => {
    const b = h('button', { type: 'button', class: 'menu__item' }, label);
    b.addEventListener('click', () => { pop.hide(); fn(); });
    return b;
  };
  const sysName = ctx.systemLang === 'bg' ? 'Български' : 'English';
  const langs = [['system', t('lang.system', { lang: sysName })], ['en', 'English'], ['bg', 'Български']].map(([code, label]) => {
    const on = ctx.langPref === code;
    const b = h('button', { type: 'button', class: `menu__item menu__radio${on ? ' is-on' : ''}`, role: 'menuitemradio', 'aria-checked': on ? 'true' : 'false' },
      h('span', { class: 'menu__dot', 'aria-hidden': 'true' }), label);
    b.addEventListener('click', () => { pop.hide(); act.setLang(code); });
    return b;
  });
  return [
    h('span', { class: 'lab menu__label' }, t('lang.title')),
    h('div', { class: 'menu__group', role: 'group', 'aria-label': t('lang.title') }, langs),
    h('hr', { class: 'popover__sep' }),
    ctx.conn.demo ? item(t('menu.leaveDemo'), () => act.restart(false)) : item(t('menu.startDemo'), () => act.restart(true)),
    item(t('menu.about'), () => act.about()),
  ];
}

// ---------------------------------------------------------------------------
// Канал
// ---------------------------------------------------------------------------
export function channelPanel(ctx, n) {
  const { store, scales, tables, C, act, loop } = ctx;
  const ch = `ch${n}`;
  const chTitle = t(`${ch}.title`);
  // COMP/EQ на миксера пуска и спира компресора и еквалайзера на CH1.
  const gate = () => n !== 1 || store.get('switches.ch1_compeq') !== false;
  const compActive = () => !!store.get(`${ch}.comp.on`) && gate();
  const eqActive = () => !!store.get(`${ch}.eq.on`) && gate();
  const sel = () => ctx.ui.selected[ch];
  const select_ = (key) => { if (ctx.ui.selected[ch] !== key) { ctx.ui.selected[ch] = key; ctx.update(); } };
  const boxTip = t('eq.boxTip');

  // ---- заглавие и бутоните на миксера (1-TOUCH)
  const hw = (n === 1 ? [['ch1_compeq', 'COMP/EQ'], ['ch1_fx', 'EFFECT']] : [['ch2_ampsim', 'AMP SIM'], ['ch2_fx', 'EFFECT']])
    .map(([name, label]) => C.add(hwToggle({
      label, title: t('hw.tip', { label }), get: () => store.get(`switches.${name}`), set: (v) => act.setSwitch(name, v),
    })).el);
  const head = h('div', { class: 'ch__head' },
    h('h2', { class: 'ch__title', id: `${ch}-title` }, chTitle),
    h('span', { class: 'lab ch__sub' }, t(`${ch}.sub`)),
    hw,
    h('span', { class: 'ch__onmixer' }, t('ch.onMixer')));

  // ---- нивомери
  const mIn = meter({ label: 'IN', ariaLabel: t('meter.in', { ch: chTitle }), ticks: TICKS, showText: false, className: 'meter--ch' });
  const mOut = meter({ label: 'OUT', ariaLabel: t('meter.out', { ch: chTitle }), ticks: TICKS, showText: false, className: 'meter--ch' });
  const mGr = meter({ label: 'GR', ariaLabel: t('comp.grTip'), kind: 'gr', range: 24, className: 'meter--gr' });
  mGr.el.title = t('comp.grTip');

  // ---- компресор
  // Ефективното усилване под прага: от сървъра (graph.chN.comp.makeup_db); докато прагът,
  // съотношението или усилването още се пращат – приблизително, изчислено тук.
  const makeup = () => {
    const c = store.get(`${ch}.comp`);
    if (!c) return 0;
    const srv = store.get(`graph.${ch}.comp.makeup_db`);
    const busy = COMP_KEYS.some((k) => store.busy(`${ch}.comp.${k}`));
    return srv !== undefined && !busy ? srv : compMakeupDb(c.threshold, c.ratio, c.gain, tables.ratios);
  };
  const cg = C.add(compGraph({ ch, store, scales, makeup, active: compActive }));
  const compRows = [
    ['threshold', 'comp.threshold', scales.threshold],
    ['ratio', 'comp.ratio', scales.ratio],
    ['attack', 'comp.attack', scales.attack],
    ['release', 'comp.release', scales.release],
    ['gain', 'comp.gain', scales.compGain],
  ].map(([key, label, scale]) => C.add(sliderRow({
    label: t(label), ariaLabel: `${chTitle} ${t(label)}`, scale, className: 'srow--comp', title: boxTip,
    ...bind(store, `${ch}.comp.${key}`),
  })).el);
  const comp = h('section', { class: `dsp dsp--comp dsp--${ch}`, 'aria-label': `${chTitle} ${t('comp.title')}` },
    h('div', { class: 'dsp__head' },
      h('span', { class: 'cap cap--big' }, t('comp.title')),
      powerToggle(C, { ariaLabel: `${chTitle} ${t('comp.title')}`, ...bind(store, `${ch}.comp.on`) }).el),
    h('div', { class: 'comp__row' }, cg.el, mGr.el, h('div', { class: 'comp__rows' }, compRows)));

  // ---- HPF + еквалайзер
  const eg = C.add(eqGraph({ ch, store, scales, fs: tables.fs || 48000, eqActive, selected: sel, select: select_ }));
  const cols = ['H', ...BANDS].map((key) => {
    const isH = key === 'H';
    const bp = (f) => `${ch}.eq.bands.${key}.${f}`;
    const name = t(`eq.band.${key}`);
    const head = h('button', { type: 'button', class: 'bh', 'aria-label': t('eq.selectBand', { name }) }, name);
    head.style.borderBottomColor = BAND_COLORS[key];
    head.addEventListener('click', () => select_(key));
    C.add({ update: () => { const on = sel() === key; head.classList.toggle('is-on', on); head.setAttribute('aria-pressed', String(on)); } });

    // Тип: падащ списък за Low и High (peak / shelf), иначе само надпис
    let type;
    const srvTypes = tables.band_types[key] || [];
    if (!isH && srvTypes.length > 1) {
      // „Peak“ / „Shelf“: заглавието на колоната казва коя е лентата (low/high shelf)
      const opts = srvTypes.map((x) => ({ value: x.value, label: x.value === 'peak' ? t('eq.type.peak') : t('eq.type.shelf') }));
      type = C.add(select({
        label: t('eq.typeOf', { name }), options: opts, className: 'ps',
        get: () => store.get(bp('type')), set: (v) => store.edit(bp('type'), v, true),
      })).el;
      type.title = srvTypes.map((x) => x.label).join(' / ');
    } else {
      type = h('span', { class: 'vb ro' }, isH ? t('eq.type.hpf') : t('eq.type.peak'));
    }
    const freq = C.add(valueField({
      scale: isH ? scales.hpfFreq : scales.freq, label: t('eq.freqOf', { name }), title: boxTip,
      ...(isH ? bind(store, `${ch}.hpf.freq`) : bind(store, bp('freq'))),
    })).el;
    const gain = C.add(valueField({
      scale: scales.eqGain, label: t('eq.gainOf', { name }), title: isH ? null : boxTip,
      ...(isH ? { get: () => undefined, set: () => {} } : bind(store, bp('gain'))),
      disabled: () => isH,
    })).el;
    const isPeak = () => !isH && store.get(bp('type')) === 'peak';
    const q = C.add(valueField({
      scale: scales.q, label: t('eq.qOf', { name }), title: boxTip,
      get: () => (isPeak() ? store.get(bp('q')) : undefined),
      set: (v, final) => store.edit(bp('q'), v, final),
      disabled: () => !isPeak(),
    })).el;
    for (const el of [freq, gain, q, type]) el.addEventListener('focus', () => select_(key));
    return { head, type, freq, gain, q };
  });
  const table = h('div', { class: 'bands', role: 'group', 'aria-label': t('eq.tableLabel', { ch: chTitle }) },
    h('span'), cols.map((c) => c.head),
    h('span', { class: 'cap cap--row' }, t('eq.colType')), cols.map((c) => c.type),
    h('span', { class: 'cap cap--row' }, t('eq.colFreq')), cols.map((c) => c.freq),
    h('span', { class: 'cap cap--row' }, t('eq.colGain')), cols.map((c) => c.gain),
    h('span', { class: 'cap cap--row' }, t('eq.colQ')), cols.map((c) => c.q));
  const eq = h('section', { class: `dsp dsp--eq dsp--${ch}`, 'aria-label': `${chTitle} ${t('eq.title')}` },
    h('div', { class: 'dsp__head' },
      h('span', { class: 'cap cap--big' }, 'HPF'),
      powerToggle(C, { ariaLabel: `${chTitle} HPF`, ...bind(store, `${ch}.hpf.on`) }).el,
      h('span', { class: 'cap cap--big cap--gap' }, t('eq.title')),
      powerToggle(C, { ariaLabel: `${chTitle} ${t('eq.title')}`, ...bind(store, `${ch}.eq.on`) }).el,
      h('span', { class: 'dsp__spacer' }),
      h('span', { class: 'dsp__hint' }, t('eq.hint'))),
    eg.el, table);

  // ---- смесване
  const level = C.add(sliderRow({
    label: t('mix.level'), ariaLabel: `${chTitle} ${t('mix.level')}`, scale: scales.fader, vertical: true, className: 'srow--fader', title: boxTip,
    ...bind(store, `${ch}.out_level`),
  }));
  const send = C.add(sliderRow({
    label: t('mix.send'), ariaLabel: `${chTitle} ${t('mix.send')}`, scale: scales.fader, vertical: true, className: 'srow--fader', title: boxTip,
    ...bind(store, `${ch}.fx_send`),
  }));
  const pan = C.add(sliderRow({
    label: t('mix.pan'), ariaLabel: `${chTitle} ${t('mix.pan')}`, scale: scales.pan, className: 'srow--pan', title: boxTip,
    detent: 0,      // задържане в центъра
    ...bind(store, `${ch}.pan`),
  }));
  const mix = h('section', { class: 'mix', 'aria-label': `${chTitle} ${t('mix.title')}` },
    h('span', { class: 'lab mix__title' }, t('mix.title')),
    h('div', { class: 'mix__faders' }, level.el, send.el),
    pan.el);

  // ---- живи нива
  loop.add((now) => {
    const st = ctx.live.status;
    if (!st) return;
    const m = st.meters;
    mIn.set(m[`${ch}_in`], now);
    mOut.set(m[`${ch}_out`], now);
    const g = st.compGain[n];
    const gr = compActive() && g !== null && Number.isFinite(g) ? Math.max(0, makeup() - g) : 0;
    mGr.set(gr, now);
    cg.setLive(m[`${ch}_in`] ?? -Infinity);
  });
  ctx.resetMeters.push(() => { mIn.reset(); mOut.reset(); mGr.reset(); cg.setLive(-Infinity); });

  return h('article', { class: `ch ch--${n}`, 'aria-labelledby': `${ch}-title` },
    head,
    h('div', { class: 'ch__body' },
      h('div', { class: 'ch__meter' }, mIn.el), comp, eq, mix, h('div', { class: 'ch__meter' }, mOut.el)));
}

// ---------------------------------------------------------------------------
// Усилвател (AMP SIM, CH2) – видът от макета v8
// ---------------------------------------------------------------------------
// Звуците, които сървърът дава (tables.amp_types), и техните кратки имена в макета.
const VOICE_KEYS = {
  'E. Guitar – Clean': 'clean', 'E. Guitar – Crunch': 'crunch', 'E. Guitar – Distortion': 'drive', factory: 'factory',
};

export function ampPanel(ctx) {
  const { store, tables, C, act } = ctx;
  const voiceKey = (id) => VOICE_KEYS[id];
  const voiceLabel = (a) => (voiceKey(a.id) ? t(`amp.voice.${voiceKey(a.id)}`) : a.label);
  const voiceDesc = (id) => {
    if (voiceKey(id)) return t(`amp.desc.${voiceKey(id)}`);
    const a = tables.amp_types.find((x) => x.id === id);
    return a ? a.label : tables.custom_type?.label || '';
  };

  const desc = h('span', { class: 'amp__desc' });
  C.add(textUpdater(desc, () => voiceDesc(store.get('amp.type'))));

  const voices = tables.amp_types.map((a) => C.add(hwToggle({
    label: voiceLabel(a), title: voiceDesc(a.id),
    get: () => store.get('amp.type') === a.id,
    set: () => act.ampType(a.id),
  })));
  for (const v of voices) v.el.classList.add('hw--voice');

  // HIGH/LOW: чувствителността на входа (amp.high); при null не свети нито един
  const sens = [[true, 'amp.high'], [false, 'amp.low']].map(([val, key]) => {
    const c = C.add(hwToggle({
      label: t(key), title: `${t('amp.sens')}: ${t(key)}`,
      get: () => (val ? sensState(store.get('amp.high')).high : sensState(store.get('amp.high')).low),
      set: () => store.edit('amp.high', val, true),
    }));
    c.el.classList.add('hw--voice', 'hw--sens');
    return c.el;
  });

  // Копчетата за тон (0–10 през 0,1): през сървъра като всички стойности (и в демото).
  // Сървърът закръгля до стъпките на миксера (101, за OUTPUT – 128) и връща точната стойност;
  // null (непозната стъпка) се показва като „—“. Двойно щракване – 5,0.
  const knobScale = new RangeScale(0, 10, 0.1, { kind: 'num', format: (v) => F.num(v, 1, 1), bigStep: 10 });
  // Колелцето и стрелките: стъпка, която не засяда при по-едрите стъпки на миксера (PRESENCE);
  // стъпките на едно копче се изпълняват една след друга.
  const chains = {};
  const stepKnob = (k) => (dir, big) => {
    const path = knobPath(k);
    chains[k] = (chains[k] || Promise.resolve()).then(() => stepUntilChanged(
      (v, d, b) => knobScale.step(v, d, b), knobStart(store.get(path)), dir, big, (v) => store.editNow(path, v)));
  };
  const knobs = ampKnobs(tables).map((k) => C.add(knob({
    label: t(`amp.knob.${k}`), variant: 'amp', scale: knobScale, dragPx: 100, finePx: 400,
    className: `knob--amp knob--${k}`, title: t('amp.knobTip'),
    ...bind(store, knobPath(k)), def: KNOB_DEFAULT, onStep: stepKnob(k),
  })));

  // POWER = бутонът AMP SIM (switches.ch2_ampsim)
  const ring = h('span', { class: 'power__ring' });
  const cap = h('span', { class: 'power__cap' }, icon('power', 18));
  const power = h('button', { type: 'button', class: 'power', 'aria-label': t('amp.switch'), title: t('amp.switch') }, ring, cap);
  power.addEventListener('click', () => act.setSwitch('ch2_ampsim', !store.get('switches.ch2_ampsim')));
  const state = h('span', { class: 'power__state' });
  C.add({
    update: () => {
      const on = !!store.get('switches.ch2_ampsim');
      power.classList.toggle('is-on', on);
      setAttr(power, 'aria-pressed', on);
      state.classList.toggle('is-on', on);
      setText(state, on ? t('amp.on') : t('amp.off'));
    },
  });

  const rings = s('svg', { class: 'amp__rings', 'aria-hidden': 'true' },
    [70, 110, 160, 220, 290, 370].map((r) => s('circle', { cx: 584, cy: 96, r })));

  return h('section', { class: 'amp', 'aria-label': t('amp.aria') },
    h('div', { class: 'amp__face' },
      rings, ampKnobDefs(),
      h('div', { class: 'amp__top' },
        h('span', { class: 'amp__title' }, t('amp.title')), h('span', { class: 'spc' }, 'CH2/2G'),
        h('span', { class: 'amp__spacer' }), desc),
      h('div', { class: 'amp__row' },
        h('div', { class: 'amp__voice' },
          h('span', { class: 'spc' }, t('amp.voice')),
          h('div', { class: 'amp__voices', role: 'group', 'aria-label': t('amp.voice') }, voices.map((v) => v.el)),
          h('div', { class: 'amp__sens', role: 'group', 'aria-label': t('amp.sens') }, sens)),
        h('div', { class: 'amp__sep' }),
        h('div', { class: 'amp__knobs' }, knobs.map((k) => k.el)),
        h('div', { class: 'amp__sep' }),
        h('div', { class: 'amp__power' }, h('span', { class: 'spc' }, t('amp.power')), power, state))));
}

// ---------------------------------------------------------------------------
// Ефект (реверберация)
// ---------------------------------------------------------------------------
const REV_PARAMS = [
  ['Diffusion', (v) => F.num(v, 1)], ['Density', (v) => F.num(v, 1)], ['HPF', F.fHz], ['LPF', F.fHz],
  ['InitialDelay', F.fMs], ['RevDelay', F.fMs], ['ERBalance', (v) => `${F.num(v, 1)}\u00a0%`],
  ['HighDamp', (v) => F.num(v, 1)], ['FBLevel', (v) => F.num(v, 1)], ['RevTime', F.fSec],
];

/** Кратък надпис на тип реверберация (макетът) или този от сървъра. */
function revLabel(tables, id) {
  const k = `fx.rev.${id}`;
  const v = t(k);
  if (v !== k) return v;
  return tables.rev_types.find((x) => x.id === id)?.label ?? tables.custom_type?.label ?? id;
}

/** Затихването на реверберацията: 290×120, 0…4 s. */
function decayDisplay() {
  const T_MAX = 4;
  const DX = (sec) => 24 + (sec / T_MAX) * 258;
  const grid = s('path', { class: 'decay__grid', d: `${[1, 2, 3, 4].map((x) => `M${DX(x).toFixed(1)},12 V100`).join(' ')} M24,100 H282` });
  const tail = s('path', { class: 'decay__tail' });
  const early = s('path', { class: 'decay__early' });
  const rtLine = s('path', { class: 'decay__rt' });
  const rtText = s('text', { class: 'decay__rt-text', y: 22 });
  const title = s('text', { class: 'decay__title', x: 282, y: 22, 'text-anchor': 'end' });
  const svg = s('svg', { class: 'decay', width: 290, height: 120, viewBox: '0 0 290 120', role: 'img' },
    grid, tail, early, s('path', { class: 'decay__direct', d: 'M24,12 V100' }), rtLine, rtText, title,
    s('g', { class: 'decay__axis', 'text-anchor': 'middle' },
      s('text', { x: 24, y: 114 }, '0'), s('text', { x: DX(1), y: 114 }, '1 s'), s('text', { x: DX(2), y: 114 }, '2 s'),
      s('text', { x: DX(3), y: 114 }, '3 s'), s('text', { x: DX(4) - 8, y: 114 }, '4 s')));
  let last = '';
  return {
    el: svg,
    /** rt – време в s (null – неизвестно), preDelayMs, name – надписът на типа. */
    set(rt, preDelayMs, name) {
      const key = `${rt}|${preDelayMs}|${name}`;
      if (key === last) return;
      last = key;
      const known = rt !== null && rt !== undefined;
      const r = known ? rt : 2;
      const pd = (preDelayMs ?? 20) / 1000;
      const t0 = pd + 0.03;
      let d = `M${DX(t0).toFixed(1)},100`;
      for (let k = 0; k <= 60; k++) {
        const x = t0 + ((T_MAX - t0) * k) / 60;
        const a = 0.62 * 10 ** ((-3 * (x - t0)) / r);
        d += ` L${DX(x).toFixed(1)},${(100 - a * 86).toFixed(1)}`;
      }
      setAttr(tail, 'd', `${d} L${DX(T_MAX).toFixed(1)},100 Z`);
      let e = '';
      for (let k = 0; k < 6; k++) e += `M${DX(pd + k * 0.006).toFixed(1)},100 V${(100 - 0.78 * 0.86 ** k * 86).toFixed(1)} `;
      setAttr(early, 'd', e);
      svg.classList.toggle('is-unknown', !known);
      const rx = DX(Math.min(T_MAX, t0 + r));
      setAttr(rtLine, 'd', known ? `M${rx.toFixed(1)},26 V100` : null);
      setAttr(rtText, 'x', rx.toFixed(1));
      setAttr(rtText, 'text-anchor', rx > 200 ? 'end' : 'middle');
      setText(rtText, known ? `RT60 ${F.fSec(r)}` : '');
      setText(title, name.toUpperCase());
      setAttr(svg, 'aria-label', t('fx.dispAria', { type: name, rt: known ? F.fSec(r) : '—' }));
    },
  };
}

export function effectPanel(ctx) {
  const { store, scales, tables, C, act, loop } = ctx;
  const types = tables.rev_types;
  const known = (id) => types.some((x) => x.id === id);
  const typeBtns = types.map((x) => {
    const b = h('button', { type: 'button', class: 'seg', title: x.label }, revLabel(tables, x.id));
    b.addEventListener('click', () => act.reverbType(x.id));
    C.add({ update: () => { const on = store.get('reverb.type') === x.id; b.classList.toggle('is-on', on); setAttr(b, 'aria-pressed', on); } });
    return b;
  });
  const custom = h('p', { class: 'fx__custom' });
  C.add({ update: () => { custom.hidden = known(store.get('reverb.type')); setText(custom, tables.custom_type?.label || ''); } });

  const isDefault = () => store.get('reverb.type') === 'Default';
  const revTime = () => store.get('reverb.time') ?? tables.reverb_params?.[store.get('reverb.type')]?.RevTime ?? undefined;
  const boxTip = t('eq.boxTip');
  const rows = [
    C.add(sliderRow({
      label: t('fx.time'), scale: scales.revTime, className: 'srow--fx', title: boxTip,
      get: revTime, set: (v, final) => act.reverbTime(v, final), def: defaultFor('reverb.time'), disabled: () => !isDefault(),
    })).el,
    C.add(sliderRow({ label: t('fx.level'), scale: scales.fader, className: 'srow--fx', title: boxTip, ...bind(store, 'reverb.out_level') })).el,
    C.add(sliderRow({ label: t('fx.dryWet'), scale: scales.fader, className: 'srow--fx', title: boxTip, ...bind(store, 'reverb.dry_wet') })).el,
  ];

  const disp = decayDisplay();
  C.add({
    update: () => {
      const ty = store.get('reverb.type');
      const p = tables.reverb_params?.[ty];
      disp.set(p ? revTime() ?? p.RevTime : null, p?.InitialDelay, revLabel(tables, ty));
    },
  });
  const mL = meter({ label: 'L', ariaLabel: t('fx.meterL'), showText: false, className: 'meter--pair' });
  const mR = meter({ label: 'R', ariaLabel: t('fx.meterR'), ticks: TICKS_SHORT, showText: false, className: 'meter--pair' });
  loop.add((now) => {
    const st = ctx.live.status;
    if (!st) return;
    mL.set(st.meters.fx_l, now);
    mR.set(st.meters.fx_r, now);
  });
  ctx.resetMeters.push(() => { mL.reset(); mR.reset(); });

  const params = h('div', { class: 'fx__params' });
  const note = h('span', { class: 'note' });
  let paramsKey = '';
  C.add({
    update: () => {
      const ty = store.get('reverb.type');
      const p = tables.reverb_params?.[ty];
      const tm = revTime();
      const key = `${ty}|${tm}`;
      if (key !== paramsKey) {
        paramsKey = key;
        params.replaceChildren(...(p ? REV_PARAMS.map(([k, fmt]) => h('div', { class: 'fx__param' },
          h('span', { class: 'fx__param-name' }, t(`rev.${k}`)),
          h('span', { class: 'fx__param-value' }, fmt(k === 'RevTime' ? tm ?? p[k] : p[k])))) : []));
      }
      setText(note, !known(ty) ? t('fx.noteCustom') : !p ? t('fx.noteFactory') : isDefault() ? t('fx.noteDefault') : t('fx.noteFixed'));
    },
  });

  return h('section', { class: 'side side--fx', 'aria-labelledby': 'fx-title' },
    h('div', { class: 'side__head' }, h('h2', { class: 'side__title', id: 'fx-title' }, t('fx.title')), h('span', { class: 'lab lab--dim' }, t('fx.sub'))),
    h('div', { class: 'fx__types', role: 'group', 'aria-label': t('fx.type') }, typeBtns),
    custom,
    h('div', { class: 'fx__display' }, disp.el, h('div', { class: 'fx__meters' }, mL.el, mR.el)),
    h('div', { class: 'fx__rows' }, rows),
    h('div', { class: 'fx__details' }, h('span', { class: 'lab lab--dim' }, t('fx.details')), params, note));
}

// ---------------------------------------------------------------------------
// Изходи
// ---------------------------------------------------------------------------
export function outputsPanel(ctx) {
  const { store, scales, tables, C, act, loop } = ctx;

  // TO PC и MONITOR MUTE: само показват положението на механичните превключватели
  const names = Object.entries(tables.to_pc_names).map(([v, l]) => [Number(v), l]);
  const knobEl = h('div', { class: 'topc__knob' });
  const track = h('div', { class: 'topc', role: 'img' }, knobEl);
  const labels = names.map(([, l]) => h('span', { class: 'topc__label' }, l));
  C.add({
    update: () => {
      const v = store.get('panel.to_pc');
      const i = Math.max(0, names.findIndex(([n]) => n === v));
      knobEl.style.left = `${[0.5, 33.4, 66.2][i] ?? 0.5}%`;
      labels.forEach((el, k) => el.classList.toggle('is-on', k === i));
      setAttr(track, 'aria-label', t('out.toPcAria', { pos: names[i]?.[1] ?? '' }));
    },
  });
  const monText = h('span', {});
  const mon = h('span', { class: 'mon-pill', role: 'status' }, h('span', { class: 'led' }), monText);
  C.add({
    update: () => {
      const m = !!store.get('panel.monitor_mute');
      mon.classList.toggle('is-on', m);
      setText(monText, m ? t('out.monMuted') : t('out.monOff'));
      setAttr(mon, 'aria-label', `MONITOR MUTE: ${m ? t('out.monMuted') : t('out.monOff')}`);
    },
  });

  const mL = meter({ ariaLabel: t('out.meterL'), showText: false, className: 'meter--pair' });
  const mR = meter({ ariaLabel: t('out.meterR'), ticks: TICKS_SHORT, showText: false, className: 'meter--pair' });

  // Звукът на компютъра (PipeWire)
  const pIn = meter({ ariaLabel: t('pc.meterSink'), orientation: 'horizontal', showText: false, className: 'meter--pc' });
  const pOut = meter({ ariaLabel: t('pc.meterSource'), orientation: 'horizontal', showText: false, className: 'meter--pc' });
  const pcRow = (kind, label, m) => {
    const dev = () => ctx.pc[kind];
    const row = C.add(sliderRow({
      label, scale: scales.pcVolume, className: 'srow--pc', title: t('eq.boxTip'),
      detent: 100,    // задържане на номиналните 100 %
      get: () => (dev().available ? dev().percent : undefined),
      set: (v, final) => act.pcVolume(kind, v, final),
      def: defaultFor(`pc.${kind}`),
      disabled: () => !dev().available,
    }));
    const mute = h('button', { type: 'button', class: 'sq sq--mute' });
    mute.addEventListener('click', () => act.pcMute(kind, !dev().muted));
    let lastMuted = null;
    C.add({
      update: () => {
        const muted = !!dev().muted;
        mute.disabled = !dev().available;
        setAttr(mute, 'aria-pressed', muted);
        const lbl = muted ? t('pc.unmute', { what: label }) : t('pc.mute', { what: label });
        setAttr(mute, 'aria-label', lbl);
        mute.title = lbl;
        mute.classList.toggle('is-on', muted);
        if (muted !== lastMuted) {
          lastMuted = muted;
          mute.replaceChildren(icon(muted ? 'speakerOff' : 'speakerOn', 16));
        }
        m.el.hidden = !ctx.pc.meters;
      },
    });
    return h('div', { class: 'pc-row' }, row.el, mute, m.el);
  };
  const pcSwitch = C.add(switchControl({ label: t('pc.meters'), get: () => ctx.pc.meters, set: (v) => act.pcMetersSet(v) }));
  // Бележката: AG03 липсва в PipeWire, индикаторите се четат, или общото обяснение
  const pcNote = h('span', { class: 'note' });
  C.add({
    update: () => {
      const missing = !ctx.pc.sink.available && !ctx.pc.source.available;
      setText(pcNote, missing ? t('pc.missing') : ctx.pc.meters ? t('pc.noteOn') : t('pc.noteOff'));
    },
  });

  loop.add((now) => {
    const st = ctx.live.status;
    if (st) {
      mL.set(st.meters.master_l, now);
      mR.set(st.meters.master_r, now);
    }
    const pl = ctx.live.pcLevels;
    if (pl && ctx.pc.meters) {
      pIn.set(pl.sink ? Math.max(pl.sink[0], pl.sink[1]) : -Infinity, now);
      pOut.set(pl.source ? Math.max(pl.source[0], pl.source[1]) : -Infinity, now);
    }
  });
  ctx.resetMeters.push(() => { mL.reset(); mR.reset(); pIn.reset(); pOut.reset(); });

  return h('section', { class: 'side side--out', 'aria-labelledby': 'out-title' },
    h('h2', { class: 'side__title', id: 'out-title' }, t('out.title')),
    h('div', { class: 'out__top' },
      h('div', { class: 'out__left' },
        h('span', { class: 'lab' }, 'TO PC ', h('span', { class: 'lab__sub' }, `· ${t('out.switchPos')}`)),
        track,
        h('div', { class: 'topc__labels' }, labels),
        h('div', { class: 'out__mon' }, h('span', { class: 'lab' }, 'MONITOR MUTE'), mon),
        h('span', { class: 'note' }, t('out.mechanical'))),
      h('div', { class: 'out__master' },
        h('span', { class: 'lab' }, t('out.master')),
        h('div', { class: 'out__meters' }, mL.el, mR.el))),
    h('div', { class: 'hsep' }),
    h('span', { class: 'lab' }, t('pc.title')),
    pcRow('sink', t('pc.sink'), pIn),
    pcRow('source', t('pc.source'), pOut),
    h('div', { class: 'out__pcm' }, h('span', {}, t('pc.meters')), pcSwitch.el),
    pcNote);
}
