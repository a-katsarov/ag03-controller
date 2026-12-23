// Математиката за графиките: АЧХ на филтрите и статичната характеристика на компресора.
//
// Точните коефициенти и make-up усилването идват от сървъра (state.graph, вж. curves.js).
// Тук е пренесено ag03ctl/dsp.py (design, comp_makeup_db, comp_curve) без квантуването на
// коефициентите – само за мигновен отклик, докато потребителят влачи и новото състояние
// още не е дошло. Разликата от точните е под 0,1 dB.

export const FS = 48000;
export const PEAK = 15;
export const LOW_SHELF = 16;
export const HIGH_SHELF = 17;
export const HPF2 = 12;
const HPF_Q = Math.SQRT1_2;

/** Коефициенти [b0, b1, b2, a1, a2], a1/a2 с обърнат знак (както в dsp.py). */
export function design(type, f, gainDb, q) {
  const K = Math.tan(f * 2 * Math.PI / FS * 0.5);
  const K2 = K * K;
  const V = 10 ** (Math.abs(gainDb) * 0.05);
  if (type === PEAK) {
    if (gainDb >= 0) {
      const kq = K / q, norm = kq + 1 + K2, vkq = V * K / q;
      const b1 = ((1 - K2) * -2) / norm;
      return [(vkq + 1 + K2) / norm, b1, ((1 - vkq) + K2) / norm, -b1, -((1 - kq) + K2) / norm];
    }
    const vkq = V * K / q, norm = vkq + 1 + K2;
    const b1 = ((1 - K2) * -2) / norm;
    return [(K / q + 1 + K2) / norm, b1, ((1 - K / q) + K2) / norm, -b1, -((1 - vkq) + K2) / norm];
  }
  if (type === LOW_SHELF) {
    const ks = K / (Math.sqrt(V) * q), kq = K / q, k2v = K2 / V;
    if (gainDb < 0) {
      const norm = kq + 1 + K2;
      return [(ks + 1 + k2v) / norm, ((1 - k2v) * -2) / norm, (k2v + (1 - ks)) / norm,
        ((1 - K2) * 2) / norm, -((1 - kq) + K2) / norm];
    }
    const norm = ks + 1 + k2v;
    return [(kq + 1 + K2) / norm, ((1 - K2) * -2) / norm, (K2 + (1 - kq)) / norm,
      ((1 - k2v) * 2) / norm, -((1 - ks) + k2v) / norm];
  }
  if (type === HIGH_SHELF) {
    const iv = 1 / V, ks = K / (Math.sqrt(V) * q), kq = K / q;
    if (gainDb >= 0) {
      const norm = iv + ks + K2;
      return [(kq + 1 + K2) / norm, ((1 - K2) * -2) / norm, (K2 + (1 - kq)) / norm,
        ((iv - K2) * 2) / norm, -((iv - ks) + K2) / norm];
    }
    const norm = kq + 1 + K2;
    return [(iv + ks + K2) / norm, ((iv - K2) * -2) / norm, (K2 + (iv - ks)) / norm,
      ((1 - K2) * 2) / norm, -((1 - kq) + K2) / norm];
  }
  if (type === HPF2) {
    const norm = K / q + 1 + K2;
    const g = 10 ** (gainDb / 20);
    const b0 = g / norm;
    return [b0, b0 * -2, b0, ((1 - K2) * 2) / norm, -((1 - K / q) + K2) / norm];
  }
  throw new Error(`непознат тип филтър ${type}`);
}

/** |H(f)| в dB за коефициенти с конвенцията на dsp.py: y = b0x + b1x1 + b2x2 + a1y1 + a2y2. */
export function magDb(c, f) {
  const w = 2 * Math.PI * f / FS;
  const c1 = Math.cos(w), s1 = Math.sin(w), c2 = Math.cos(2 * w), s2 = Math.sin(2 * w);
  const nr = c[0] + c[1] * c1 + c[2] * c2;
  const ni = -(c[1] * s1 + c[2] * s2);
  const dr = 1 - c[3] * c1 - c[4] * c2;
  const di = c[3] * s1 + c[4] * s2;
  return 10 * Math.log10((nr * nr + ni * ni) / (dr * dr + di * di));
}

/** Коефициентите на лента от състоянието (type 'peak' | 'shelf'; Q важи само за peak). */
export function bandCoeffs(band, b) {
  if (b.type === 'peak') return design(PEAK, b.freq, b.gain, b.q);
  return design(band === 'Low' ? LOW_SHELF : HIGH_SHELF, b.freq, b.gain, HPF_Q);
}

export function hpfCoeffs(freq) {
  return design(HPF2, freq, 0, HPF_Q);
}

// ---------------------------------------------------------------------------
// Компресор
// ---------------------------------------------------------------------------
const trunc = Math.trunc;
const halfAway = (x) => trunc(x + (x >= 0 ? 0.5 : -0.5));

function fix16e(x) {
  const v = Math.floor(x * 32768 + 0.5);
  if (v === 0) return 0;
  if (v === 32768) return 0x7fff;
  if (v < -32768 || v > 32768) return 0;
  return v & 0xffff;
}

function snapStep(v, lo, hi, step) {
  if (v < lo || v > hi) return v < lo ? lo : hi;
  const i = halfAway(v * 100);
  const s = halfAway(step * 100);
  if ((i >= 0 ? i : -i) % s === 0) return v;
  const a = Math.abs(i);
  const r = (a % s) - (s >> 1) >= 0 ? s : 0;
  const b = (r - (a % s)) + a;
  return (i >= 0 ? b : -b) / 100;
}

/**
 * Усилването под прага, което миксерът наистина прилага (през 1 dB): dsp.comp_makeup_db.
 * ratios – таблицата на съотношенията (последното е ∞).
 */
export function compMakeupDb(threshold, ratio, gain, ratios) {
  const thr = trunc(snapStep(halfAway(threshold), -90, 0, 1));
  const finite = ratios.filter(Number.isFinite);
  let r0;
  if (ratio > 20) r0 = 1.7976931348623157e308;
  else r0 = finite.reduce((a, b) => (Math.abs(b - ratio) < Math.abs(a - ratio) ? b : a), finite[0]);
  let g = snapStep(gain, -74.7, 18, 0.1);
  if (g !== 0 && r0 === 1) g = 0;
  const r = trunc((1 / r0) * 10000) / 10000;
  g = trunc(g * 100) / 100;
  const d13 = trunc((r - 1) * thr);
  const w0 = fix16e(10 ** (d13 / -20));
  const d11 = trunc((r - 1) * thr - g);
  const w1 = fix16e(10 ** (d11 / -20));
  if (!w0 || !w1) return 0;
  return 20 * Math.log10(w1 / w0);
}

/** Статична характеристика с твърдо коляно: изходно ниво за входно, dB (dsp.comp_curve). */
export function compCurve(inDb, threshold, ratio, makeup) {
  if (inDb <= threshold) return inDb + makeup;
  const r = ratio === Infinity ? 0 : 1 / ratio;
  return threshold + (inDb - threshold) * r + makeup;
}
