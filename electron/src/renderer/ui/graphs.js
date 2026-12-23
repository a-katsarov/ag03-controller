// Графиките: АЧХ на HPF + еквалайзера и характеристиката на компресора (макет v8).
//
// SVG с размера на макета в пиксели (без разтягане), надписите на осите са SVG текст,
// а точките за влачене са HTML бутони, позиционирани в пиксели: фокусират се и имат
// aria-label. Кривата е по точните филтри от сървъра (../curves.js).
//
// EQ: всяка точка зависи само от своята лента, затова не мърда, когато се влачи друга;
//     зелената линия е общата крива, а тънките в цвета на лентите – собствените им криви.
//     Peak и HPF: точката е върху собствената крива (при Peak това е и самото усилване).
//     Shelf: точката е на своята честота и на нивото на усилването (платото), а пунктир я
//     свързва с платото; така влаченето е 1:1 и точката не се плъзга настрани.
//     Влачене ↔ честота, ↕ усилване (HPF – само честота): прилага се изминатото от
//     показалеца (dB и логаритмична честота), затова точката не „скача“ при хващане.
//     Колелцето над точка сменя Q; клавиши: ←/→ честота, ↑/↓ усилване, PageUp/PageDown – Q.
// Компресор: влачене ↔ праг; колелцето над точката сменя съотношението;
//     клавиши: ←/→ праг, ↑/↓ съотношение. Живата точка е винаги върху кривата.

import { h, s, setAttr } from '../dom.js';
import { t } from '../i18n.js';
import { compCurve } from '../dsp.js';
import { FREQ_POINTS, channelFilters, filterDb, response } from '../curves.js';
import { wheelStepper } from './controls.js';
import { MINUS } from '../format.js';

const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const px = (v) => `${v.toFixed(1)}px`;

/** Цветовете на точките и на колоните в таблицата: HPF, Low, MidLow, MidHigh, High. */
export const BAND_COLORS = { H: '#c9c9c9', Low: '#f0a23c', MidLow: '#e6d33a', MidHigh: '#5fd38a', High: '#4fb6f0' };

function axisText(items, anchor, size) {
  return s('g', { class: 'graph__axis', 'font-size': size, 'text-anchor': anchor },
    items.map(([x, y, txt]) => s('text', { x, y }, txt)));
}

/**
 * Влачене с прихващане на показалеца в контейнера; onStart и onMove получават пикселите
 * спрямо контейнера.
 */
function dragHandler(box, { onStart = () => {}, onMove, onEnd }) {
  let active = null;
  box.addEventListener('pointermove', (e) => {
    if (!active || e.pointerId !== active.id) return;
    const r = box.getBoundingClientRect();
    onMove(active.key, e.clientX - r.left, e.clientY - r.top);
  });
  const end = (e) => {
    if (!active || e.pointerId !== active.id) return;
    const key = active.key;
    active = null;
    onEnd(key);
  };
  box.addEventListener('pointerup', end);
  box.addEventListener('pointercancel', end);
  box.addEventListener('lostpointercapture', end);
  return (e, key) => {
    if (e.button !== 0) return;
    e.preventDefault();
    e.currentTarget.focus();
    box.setPointerCapture(e.pointerId);
    active = { id: e.pointerId, key };
    const r = box.getBoundingClientRect();
    onStart(key, e.clientX - r.left, e.clientY - r.top);
  };
}

// ---------------------------------------------------------------------------
// EQ: 434×118, графиката е x 28…430, y 6…106 (±20 dB)
// ---------------------------------------------------------------------------
const EQ_W = 434;
const EQ_H = 118;
const EX = (f) => 28 + (Math.log10(f / 20) / 3) * 402;
const EY = (db) => 56 - (db * 50) / 20;
const EQ_DB = 20;
const BANDS = ['Low', 'MidLow', 'MidHigh', 'High'];
const PX_PER_DECADE = 402 / 3;
const PX_PER_DB = 50 / 20;
/** Под толкова dB собствената крива на лента се смята за равна и не се рисува. */
const FLAT_DB = 0.1;
/** Една и съща граница за кривата и за точките върху нея. */
const curveDb = (db) => clamp(db, -EQ_DB - 1, EQ_DB + 1);

/**
 * ch – 'ch1' | 'ch2'; store; scales; fs – tables.fs;
 * eqActive() – еквалайзерът звучи ли (вкл. и COMP/EQ на CH1);
 * selected() / select(key) – 'H' | 'Low' | 'MidLow' | 'MidHigh' | 'High'.
 */
export function eqGraph({ ch, store, scales, fs, eqActive, selected, select }) {
  const grid = [50, 100, 200, 500, 1000, 2000, 5000, 10000].map((f) => `M${EX(f).toFixed(1)},6 V106`)
    .concat([10, -10].map((d) => `M28,${EY(d).toFixed(1)} H430`)).join(' ');
  const fill = s('path', { class: 'eq__fill' });
  const curve = s('path', { class: 'eq__curve' });
  // Собствената крива на всяка лента (и на HPF): точката на лентата стои върху нея.
  const ownCurves = Object.fromEntries(['H', ...BANDS].map((key) => [key,
    s('path', { class: 'eq__band-curve', stroke: BAND_COLORS[key], 'data-band': key })]));
  // Пунктир от точката на shelf лента до платото ѝ (краят на графиката откъм платото).
  const guides = Object.fromEntries(['Low', 'High'].map((key) => [key,
    s('path', { class: 'eq__shelf-guide', stroke: BAND_COLORS[key], 'data-band': key })]));
  const svg = s('svg', { class: 'graph__svg', width: EQ_W, height: EQ_H, viewBox: `0 0 ${EQ_W} ${EQ_H}`, 'aria-hidden': 'true' },
    s('rect', { class: 'graph__plot', x: 28, y: 6, width: 402, height: 100 }),
    s('path', { class: 'graph__grid', d: grid }),
    fill,
    s('path', { class: 'graph__zero', d: 'M28,56 H430' }),
    ...Object.values(ownCurves), ...Object.values(guides), curve,
    axisText([[24, 10, '+20'], [24, 59, '0'], [24, 109, `${MINUS}20`]], 'end', 10),
    axisText([[32, 117, '20'], [120, 117, '100'], [161, 117, '200'], [214, 117, '500'], [254, 117, '1k'], [295, 117, '2k'], [348, 117, '5k'], [389, 117, '10k'], [424, 117, '20k']], 'middle', 10));

  const keys = ['H', ...BANDS];
  const nodes = {};
  const box = h('div', { class: 'graph graph--eq' }, svg);
  const band = (key) => store.get(`${ch}.eq.bands.${key}`);
  // Пътища в състоянието; към протокола ги превежда proto.js (eq.bands.Low -> eq.Low).
  const edit = (key, field, value, final) => {
    const statePath = key === 'H' ? `${ch}.hpf.${field}` : `${ch}.eq.bands.${key}.${field}`;
    if (!final && Object.is(store.get(statePath), value)) return;
    store.edit(statePath, value, final);
  };

  // Влачене с отместване: при хващане се запомнят показалецът и честотата/усилването на
  // лентата, а при движение се прилага изминатото (log честота и dB).
  let grab = null;
  const start = dragHandler(box, {
    onStart(key, x, y) {
      const b = key === 'H' ? null : band(key);
      const f0 = key === 'H' ? store.get(`${ch}.hpf.freq`) : b.freq;
      grab = { x, y, logF: Math.log10(f0), gain: b ? b.gain : 0 };
    },
    onMove(key, x, y) {
      if (!grab) return;
      const f = 10 ** (grab.logF + (x - grab.x) / PX_PER_DECADE);
      if (key === 'H') {
        edit(key, 'freq', scales.hpfFreq.snap(f), false);
        return;
      }
      const g = grab.gain + (grab.y - y) / PX_PER_DB;
      edit(key, 'freq', scales.freq.snap(f), false);
      edit(key, 'gain', scales.eqGain.snap(g), false);
    },
    onEnd(key) {
      if (key === 'H') {
        edit(key, 'freq', store.get(`${ch}.hpf.freq`), true);
      } else {
        const b = band(key);
        edit(key, 'freq', b.freq, true);
        edit(key, 'gain', b.gain, true);
      }
    },
  });

  const qStep = (key, dir, big) => {
    const b = band(key);
    if (!b || b.type !== 'peak') return;
    edit(key, 'q', scales.q.step(b.q, dir, big), true);
  };

  keys.forEach((key, i) => {
    const node = h('button', { type: 'button', class: 'graph-node', dataset: { band: key } }, key === 'H' ? 'H' : String(i));
    node.style.borderColor = BAND_COLORS[key];
    const wheel = wheelStepper();
    node.addEventListener('pointerdown', (e) => { select(key); start(e, key); });
    node.addEventListener('wheel', (e) => {
      e.preventDefault();
      const dir = wheel(e);
      if (dir && key !== 'H') { select(key); qStep(key, dir, e.shiftKey); }
    }, { passive: false });
    node.addEventListener('focus', () => select(key));
    node.addEventListener('keydown', (e) => {
      const big = e.shiftKey;
      const k = e.key;
      if (k === 'ArrowLeft' || k === 'ArrowRight') {
        const dir = k === 'ArrowRight' ? 1 : -1;
        if (key === 'H') edit(key, 'freq', scales.hpfFreq.step(store.get(`${ch}.hpf.freq`), dir, big), true);
        else edit(key, 'freq', scales.freq.step(band(key).freq, dir, big), true);
      } else if ((k === 'ArrowUp' || k === 'ArrowDown') && key !== 'H') {
        edit(key, 'gain', scales.eqGain.step(band(key).gain, k === 'ArrowUp' ? 1 : -1, big), true);
      } else if ((k === 'PageUp' || k === 'PageDown') && key !== 'H') {
        qStep(key, k === 'PageUp' ? 1 : -1, big);
      } else {
        return;
      }
      e.preventDefault();
    });
    nodes[key] = node;
    box.append(node);
  });

  let lastKey = '';
  return {
    el: box,
    update() {
      const c = store.get(ch);
      if (!c) return;
      const active = !!eqActive();
      const sel = selected();
      const graphEq = store.get(`graph.${ch}.eq`);
      const busyOf = (name) => {
        const base = name === 'hpf' ? `${ch}.hpf` : `${ch}.eq.bands.${name}`;
        return ['freq', 'gain', 'q', 'type'].some((f) => store.busy(`${base}.${f}`));
      };
      const k = JSON.stringify([c.hpf, c.eq, active, sel, graphEq]);
      if (k === lastKey) return;
      lastKey = k;

      const filters = channelFilters(c, graphEq, { eqActive: active, busy: busyOf });
      const handleFreq = (key) => clamp(key === 'H' ? c.hpf.freq : c.eq.bands[key].freq, 20, 20000);
      const ownFilter = (key) => filters.find((q) => q.name === (key === 'H' ? 'hpf' : key));
      const toD = (pts) => `M${pts.map(([f, db]) => `${EX(f).toFixed(1)},${EY(curveDb(db)).toFixed(1)}`).join(' L')}`;
      // Собствената крива само там, където лентата променя нещо (плюс по една точка от двете
      // страни, за да стига до нулата): равните ѝ части не оцветяват линията за 0 dB.
      const ownD = (pts) => {
        const bent = (i) => i >= 0 && i < pts.length && Math.abs(pts[i][1]) >= FLAT_DB;
        const parts = [];
        let cur = null;
        pts.forEach((pt, i) => {
          if (bent(i - 1) || bent(i) || bent(i + 1)) (cur ||= []).push(pt);
          else if (cur) { parts.push(cur); cur = null; }
        });
        if (cur) parts.push(cur);
        return parts.filter((part) => part.length > 1).map(toD).join(' ') || null;
      };
      const d = toD(response(filters, fs));
      setAttr(curve, 'd', d);
      setAttr(fill, 'd', `${d} L430,56 L28,56 Z`);
      box.classList.toggle('is-off', !c.hpf.on && !active);

      for (const key of keys) {
        const node = nodes[key];
        let on; let aria;
        const f = handleFreq(key);
        if (key === 'H') {
          on = c.hpf.on;
          aria = t('eq.nodeHpf', { freq: scales.hpfFreq.format(c.hpf.freq) });
        } else {
          const b = c.eq.bands[key];
          on = active;
          aria = t('eq.nodeBand', {
            name: t(`eq.band.${key}`), freq: scales.freq.format(b.freq), gain: scales.eqGain.format(b.gain),
            q: b.type === 'peak' ? scales.q.format(b.q) : '—',
          });
        }
        // Собствената крива с честотата на точката като връх, за да лежи точката точно върху нея
        const q = ownFilter(key);
        const freqs = [...new Set([...FREQ_POINTS, f])].sort((a, b) => a - b);
        const own = ownCurves[key];
        setAttr(own, 'd', ownD(freqs.map((x) => [x, filterDb(q, x, fs)])));
        own.classList.toggle('is-off', !on);
        own.classList.toggle('is-selected', sel === key);
        const shelf = key !== 'H' && c.eq.bands[key].type !== 'peak';
        const y = EY(curveDb(shelf ? c.eq.bands[key].gain : filterDb(q, f, fs)));
        const guide = guides[key];
        if (guide) {
          const x = EX(f);
          setAttr(guide, 'd', shelf ? (key === 'Low' ? `M28,${y.toFixed(1)} L${x.toFixed(1)},${y.toFixed(1)}`
            : `M${x.toFixed(1)},${y.toFixed(1)} L430,${y.toFixed(1)}`) : null);
          guide.classList.toggle('is-off', !on);
          guide.classList.toggle('is-selected', sel === key);
        }
        node.style.left = px(EX(f));
        node.style.top = px(y);
        node.classList.toggle('is-off', !on);
        node.classList.toggle('is-selected', sel === key);
        setAttr(node, 'aria-label', aria);
        setAttr(node, 'aria-pressed', sel === key);
      }
    },
  };
}

// ---------------------------------------------------------------------------
// Компресор: 176×176, графиката е x 28…172, y 6…148, вход и изход −60…+18 dB
// ---------------------------------------------------------------------------
const C_W = 176;
const C_H = 176;
const C_MIN = -60;
const C_MAX = 18;
const CX = (d) => 28 + ((clamp(d, C_MIN, C_MAX) + 60) / 78) * 144;
const CY = (d) => 148 - ((clamp(d, C_MIN, C_MAX) + 60) / 78) * 142;

/**
 * ch, store, scales; makeup() – ефективното усилване под прага (dB);
 * active() – компресорът звучи ли (вкл. и COMP/EQ на CH1).
 */
export function compGraph({ ch, store, scales, makeup, active }) {
  const grid = [-40, -20, 0].map((d) => `M${CX(d).toFixed(1)},6 V148 M28,${CY(d).toFixed(1)} H172`).join(' ')
    + ` M${CX(-60)},${CY(-60)} L${CX(18)},${CY(18)}`;
  const fill = s('path', { class: 'comp__fill' });
  const curve = s('path', { class: 'comp__curve' });
  const live = s('circle', { class: 'comp__live', r: 4, cx: -10, cy: -10 });
  const svg = s('svg', { class: 'graph__svg', width: C_W, height: C_H, viewBox: `0 0 ${C_W} ${C_H}`, 'aria-hidden': 'true' },
    s('rect', { class: 'graph__plot', x: 28, y: 6, width: 144, height: 142 }),
    s('path', { class: 'graph__grid', d: grid }),
    fill, curve, live,
    axisText([[24, 10, '+18'], [24, 42, '0'], [24, 79, `${MINUS}20`], [24, 115, `${MINUS}40`], [24, 151, `${MINUS}60`]], 'end', 11),
    axisText([[32, 164, `${MINUS}60`], [65, 164, `${MINUS}40`], [102, 164, `${MINUS}20`], [139, 164, '0'], [166, 164, '+18']], 'middle', 11),
    s('text', { class: 'graph__caption', x: 100, y: 175, 'text-anchor': 'middle', 'font-size': 10 }, t('comp.inOut')));
  const node = h('button', { type: 'button', class: 'graph-node graph-node--thr', title: t('comp.dragThr') });
  const box = h('div', { class: 'graph graph--comp' }, svg, node);

  const thrPath = `${ch}.comp.threshold`;
  const ratioPath = `${ch}.comp.ratio`;
  const start = dragHandler(box, {
    onMove(_k, x) {
      const db = Math.round(((x - 28) / 144) * 78 - 60);
      const v = scales.threshold.snap(clamp(db, C_MIN, scales.threshold.max));
      if (v !== store.get(thrPath)) store.edit(thrPath, v, false);
    },
    onEnd() { store.edit(thrPath, store.get(thrPath), true); },
  });
  node.addEventListener('pointerdown', (e) => start(e, 'thr'));
  const wheel = wheelStepper();
  node.addEventListener('wheel', (e) => {
    e.preventDefault();
    const dir = wheel(e);
    if (dir) store.edit(ratioPath, scales.ratio.step(store.get(ratioPath), dir, e.shiftKey), true);
  }, { passive: false });
  node.addEventListener('keydown', (e) => {
    const k = e.key;
    if (k === 'ArrowLeft' || k === 'ArrowRight') {
      store.edit(thrPath, scales.threshold.step(store.get(thrPath), k === 'ArrowRight' ? 1 : -1, e.shiftKey), true);
    } else if (k === 'ArrowUp' || k === 'ArrowDown') {
      store.edit(ratioPath, scales.ratio.step(store.get(ratioPath), k === 'ArrowUp' ? 1 : -1, e.shiftKey), true);
    } else {
      return;
    }
    e.preventDefault();
  });

  let lastKey = '';
  let liveShown = '';
  return {
    el: box,
    update() {
      const c = store.get(`${ch}.comp`);
      if (!c) return;
      const on = !!active();
      const mk = makeup();
      const k = JSON.stringify([c.threshold, c.ratio === Infinity ? 'inf' : c.ratio, mk, on]);
      if (k === lastKey) return;
      lastKey = k;
      const pts = [];
      for (let x = C_MIN; x <= C_MAX; x += 1) pts.push(`${CX(x).toFixed(1)},${CY(compCurve(x, c.threshold, c.ratio, mk)).toFixed(1)}`);
      const d = `M${pts.join(' L')}`;
      setAttr(curve, 'd', d);
      setAttr(fill, 'd', `${d} L${CX(18).toFixed(1)},148 L${CX(-60).toFixed(1)},148 Z`);
      box.classList.toggle('is-off', !on);
      node.style.left = px(CX(c.threshold));
      node.style.top = px(CY(c.threshold + mk));
      setAttr(node, 'aria-label', t('comp.nodeAria', {
        thr: scales.threshold.format(c.threshold), ratio: scales.ratio.format(c.ratio),
      }));
    },
    /**
     * Живата точка: x е входното ниво, y – статичната характеристика при него (същата
     * функция като кривата), затова точката е винаги върху линията. Под −60 dB се скрива.
     * Измереното намаляване на усилването показва лентата GR, не точката.
     */
    setLive(inDb) {
      const c = store.get(`${ch}.comp`);
      const visible = !!c && Number.isFinite(inDb) && inDb > C_MIN;
      let key = 'off';
      let y = 0;
      if (visible) {
        y = CY(compCurve(inDb, c.threshold, c.ratio, makeup()));
        key = `${CX(inDb).toFixed(1)}|${y.toFixed(1)}`;
      }
      if (key === liveShown) return;
      liveShown = key;
      setAttr(live, 'cx', visible ? CX(inDb).toFixed(1) : -10);
      setAttr(live, 'cy', visible ? y.toFixed(1) : -10);
    },
  };
}
