// Кривата на HPF + еквалайзера.
//
// Източникът са точните биквадни филтри от сървъра (state.graph.chN.eq, docs/protocol.md):
// H(z) = (b0 + b1·z⁻¹ + b2·z⁻²) / (1 − a1·z⁻¹ − a2·z⁻²). Докато една лента още се праща
// (потребителят я влачи), за нея се ползват приблизителните коефициенти от dsp.js.

import { bandCoeffs, hpfCoeffs } from './dsp.js';

const N = 160;
export const FREQ_POINTS = Array.from({ length: N }, (_, k) => 20 * 10 ** (3 * k / (N - 1)));

/** |H(f)| в dB за един филтър {b0, b1, b2, a1, a2} (като eqDb от протокола). */
export function filterDb(q, f, fs) {
  const w = 2 * Math.PI * f / fs;
  const c1 = Math.cos(w), s1 = Math.sin(w), c2 = Math.cos(2 * w), s2 = Math.sin(2 * w);
  const nr = q.b0 + q.b1 * c1 + q.b2 * c2;
  const ni = -(q.b1 * s1 + q.b2 * s2);
  const dr = 1 - q.a1 * c1 - q.a2 * c2;
  const di = q.a1 * s1 + q.a2 * s2;
  return 20 * Math.log10(Math.max(Math.hypot(nr, ni) / Math.hypot(dr, di), 1e-6));
}

const asFilter = ([b0, b1, b2, a1, a2]) => ({ b0, b1, b2, a1, a2 });
const local = (name, c) => asFilter(name === 'hpf' ? hpfCoeffs(c.hpf.freq) : bandCoeffs(name, c.eq.bands[name]));

/**
 * Филтрите на канала: от сървъра, освен за лентите в busy (името им: 'hpf', 'Low' …).
 * on идва от локалното състояние, за да реагира веднага на бутоните.
 */
export function channelFilters(c, graphEq, { eqActive, busy = () => false }) {
  const names = ['hpf', ...Object.keys(c.eq.bands)];
  const byName = new Map((graphEq || []).map((q) => [q.name, q]));
  return names.map((name) => {
    const srv = byName.get(name);
    const q = srv && !busy(name) ? srv : local(name, c);
    return { name, on: name === 'hpf' ? !!c.hpf.on : !!eqActive, b0: q.b0, b1: q.b1, b2: q.b2, a1: q.a1, a2: q.a2 };
  });
}

/** Общата характеристика (сумата на включените филтри) при една честота, dB. */
export function responseAt(filters, fs, f) {
  let db = 0;
  for (const q of filters) if (q.on) db += filterDb(q, f, fs);
  return db;
}

/**
 * [[честота, dB], …] – общата характеристика. Честотите в extra (тези на точките за влачене)
 * влизат като върхове на линията, за да лежат точките точно върху нарисуваната крива.
 */
export function response(filters, fs, extra = []) {
  const freqs = extra.length
    ? [...new Set([...FREQ_POINTS, ...extra.filter((f) => f >= 20 && f <= 20000)])].sort((a, b) => a - b)
    : FREQ_POINTS;
  return freqs.map((f) => [f, responseAt(filters, fs, f)]);
}

/** Кривата само на един филтър (за избраната лента). */
export function single(q, fs) {
  return FREQ_POINTS.map((f) => [f, filterDb(q, f, fs)]);
}
