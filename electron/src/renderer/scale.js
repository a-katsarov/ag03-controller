// Скали на стойностите: как една стойност се показва, въвежда и стъпва.
//
// Плъзгачът, полето за стойност, стъпалата (−/+), колелцето и стрелките работят с
// „позиции“: при списък (честоти, Q, съотношения) позицията е индексът, при диапазон е
// самата стойност. Така стъпка винаги е една позиция.

import * as F from './format.js';

const clamp = (v, a, b) => Math.min(b, Math.max(a, v));

/** Индексът на най-близката стойност; при log – по отношение (за честоти и Q). */
export function nearestIndex(values, v, log = false) {
  if (v === Infinity) return values.lastIndexOf(Infinity) >= 0 ? values.lastIndexOf(Infinity) : values.length - 1;
  if (v === -Infinity) return 0;
  let best = 0;
  let d = Infinity;
  for (let i = 0; i < values.length; i++) {
    const x = values[i];
    if (!Number.isFinite(x)) continue;
    const e = log && x > 0 && v > 0 ? Math.abs(Math.log(x / v)) : Math.abs(x - v);
    if (e < d) { d = e; best = i; }
  }
  return best;
}

class Scale {
  constructor({ kind, format, bigStep = 10 }) {
    this.kind = kind;
    this.formatFn = format;
    this.bigStep = bigStep;
  }

  format(v) { return this.formatFn(v); }

  /** Въведен текст -> стойност в скалата (прихваната) или NaN. */
  parse(text) {
    const v = F.parseValue(text, this.kind);
    return Number.isNaN(v) ? NaN : this.snap(v);
  }

  /** Една стъпка нагоре (dir = 1) или надолу (−1); big – десет стъпки. */
  step(v, dir, big = false) {
    const pos = clamp(this.toPos(v) + dir * this.posStep * (big ? this.bigStep : 1), this.posMin, this.posMax);
    return this.fromPos(pos);
  }
}

/** Стойности от таблица: честоти, Q, съотношения, времена. */
export class ListScale extends Scale {
  constructor(values, opts) {
    super(opts);
    this.values = values;
    this.log = !!opts.log;
    this.posMin = 0;
    this.posMax = values.length - 1;
    this.posStep = 1;
  }

  toPos(v) { return nearestIndex(this.values, v, this.log); }
  fromPos(p) { return this.values[clamp(Math.round(p), 0, this.values.length - 1)]; }
  snap(v) { return this.fromPos(this.toPos(v)); }
}

/** Непрекъснат диапазон със стъпка: праг, атака, баланс, усилване, проценти. */
export class RangeScale extends Scale {
  constructor(min, max, step, opts) {
    super(opts);
    this.min = min;
    this.max = max;
    this.posMin = min;
    this.posMax = max;
    this.posStep = step;
    this.decimals = Math.max(0, -Math.floor(Math.log10(step) + 1e-9));
  }

  toPos(v) { return clamp(v, this.min, this.max); }
  fromPos(p) { return this.snap(p); }
  snap(v) {
    const s = Math.round((clamp(v, this.min, this.max) - this.min) / this.posStep) * this.posStep + this.min;
    return Number(clamp(s, this.min, this.max).toFixed(this.decimals));
  }
}

/**
 * Фейдър в dB: −60…0 dB през `step`, а най-лявата позиция е −∞. По-ниски стойности
 * (напр. −70 dB от пресет) се показват точно в полето, а плъзгачът стои вляво.
 */
export class FaderScale extends Scale {
  constructor({ min = -60, max = 0, step = 0.5, floor = -138 } = {}) {
    super({ kind: 'db', format: F.fDb });
    this.min = min;
    this.max = max;
    this.floor = floor;
    this.posStep = step;
    this.posMin = min - step;       // позицията на −∞
    this.posMax = max;
  }

  toPos(v) { return v === -Infinity || v < this.min ? this.posMin : Math.min(v, this.max); }
  fromPos(p) {
    if (p <= this.posMin + this.posStep / 2) return -Infinity;
    return Number((Math.round(p / this.posStep) * this.posStep).toFixed(2));
  }

  /** Въведената стойност се пази точно (миксерът я прихваща), само се ограничава. */
  snap(v) {
    if (v === -Infinity || v < this.floor) return -Infinity;
    return Math.min(v, this.max);
  }

  step(v, dir, big = false) {
    if (v === -Infinity) return dir > 0 ? this.min : -Infinity;
    if (v < this.min) return dir > 0 ? this.min : -Infinity;
    const n = Math.round(v / this.posStep) * this.posStep + dir * this.posStep * (big ? this.bigStep : 1);
    return n < this.min ? -Infinity : Number(Math.min(n, this.max).toFixed(2));
  }
}

/** Скалите на всички параметри от таблиците, които дава Python частта (hello.tables). */
export function makeScales(t) {
  const thr = t.threshold;
  const atk = t.attack;
  const cg = t.comp_gain;
  const pan = t.pan;
  const eqg = t.eq_gain;
  return {
    hpfFreq: new ListScale(t.hpf_freqs, { kind: 'hz', log: true, format: F.fHz, bigStep: 12 }),
    freq: new ListScale(t.freqs, { kind: 'hz', log: true, format: F.fHz, bigStep: 12 }),
    q: new ListScale(t.qs, { kind: 'q', log: true, format: F.fQ, bigStep: 5 }),
    eqGain: new RangeScale(eqg.min, eqg.max, eqg.step, { kind: 'db', format: F.fDb, bigStep: 6 }),
    threshold: new RangeScale(thr.min, thr.max, thr.step, { kind: 'db', format: (v) => `${F.num(v, 1, 1)}\u00a0dB` }),
    ratio: new ListScale(t.ratios, { kind: 'ratio', format: F.fRatio, bigStep: 3 }),
    attack: new RangeScale(atk.min, atk.max, atk.step, { kind: 'ms', format: (v) => `${F.fInt(v)}\u00a0ms` }),
    release: new ListScale(t.releases, { kind: 'ms', format: F.fMs }),
    // DSP-то приема от −74,7 dB, но копчето (както в GTK интерфейса) е −30…+18 dB.
    compGain: new RangeScale(Math.max(cg.min, -30), cg.max, cg.step, { kind: 'db', format: F.fDb }),
    fader: new FaderScale({ floor: Number.isFinite(t.faders?.[1]) ? t.faders[1] : -138 }),
    pan: new RangeScale(pan.min, pan.max, pan.step, { kind: 'pan', format: F.fPan }),
    revTime: new ListScale(t.rev_times, { kind: 's', format: F.fSec, bigStep: 3 }),
    pcVolume: new RangeScale(t.pc_volume?.min ?? 0, t.pc_volume?.max ?? 150, t.pc_volume?.step ?? 1, { kind: 'pct', format: F.fPct }),
  };
}
