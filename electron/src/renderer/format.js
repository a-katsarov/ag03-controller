// Запис на числата според езика: десетична точка (en) или запетая (bg), в двата езика
// знак „−“ (U+2212) и „−∞ dB“. И обратното: разбор на въведен текст („-6,5“, „−6.5 dB“,
// „1,2k“, „L 12“, „∞“) – приемат се и точка, и запетая, независимо от езика.

import { decimalSep, t } from './i18n.js';

export const MINUS = '\u2212';
const NBSP = '\u00a0';

/** Число с най-много `max` и поне `min` знака след запетаята. */
export function num(v, max = 2, min = 0) {
  if (v === Infinity) return '∞';
  if (v === -Infinity) return `${MINUS}∞`;
  if (!Number.isFinite(v)) return '—';
  let s = Math.abs(v).toFixed(max);
  if (max > min) {
    s = s.replace(/0+$/, '');
    const dot = s.indexOf('.');
    const have = dot < 0 ? 0 : s.length - dot - 1;
    if (have < min) s = (dot < 0 ? `${s}.` : s) + '0'.repeat(min - have);
    s = s.replace(/\.$/, '');
  }
  const neg = v < 0 && Number(s) !== 0;
  return (neg ? MINUS : '') + s.replace('.', decimalSep());
}

const signed = (v, max, min) => (v > 0 && Number(Math.abs(v).toFixed(max)) !== 0 ? '+' : '') + num(v, max, min);

/** Ниво/усилване: „+3,5 dB“, „0,0 dB“, „−6,05 dB“, „−∞ dB“. */
export const fDb = (v) => (v === -Infinity || v === null ? `${MINUS}∞${NBSP}dB` : `${signed(v, 2, 1)}${NBSP}dB`);
/** Цели dB (праг): „−20 dB“. */
export const fDbInt = (v) => `${num(v, 0)}${NBSP}dB`;
export const fHz = (f) => (f >= 1000 ? `${num(f / 1000, 2)}${NBSP}kHz` : `${num(f, 1)}${NBSP}Hz`);
export const fMs = (v) => (v >= 1000 ? `${num(v / 1000, 2)}${NBSP}s` : `${num(v, v < 1 ? 3 : 1)}${NBSP}ms`);
export const fSec = (v) => (v === null || v === undefined ? '—' : `${num(v, 1)}${NBSP}s`);
export const fRatio = (r) => (r === Infinity ? `∞${NBSP}:${NBSP}1` : `${num(r, 1)}${NBSP}:${NBSP}1`);
export const fPan = (p) => (p === 0 ? t('pan.center') : `${p < 0 ? 'L' : 'R'}${NBSP}${Math.abs(p)}`);
export const fPct = (p) => `${num(p, 0)}${NBSP}%`;
export const fQ = (q) => num(q, 2);
export const fInt = (v) => num(v, 0);
/** Текстът под нивомер: цели dB, „−∞“ под −60. */
export const fMeter = (d) => (d === null || d === -Infinity || d < -59.5 ? `${MINUS}∞` : num(Math.round(d), 0));

// ---------------------------------------------------------------------------
// Разбор на въведен текст
// ---------------------------------------------------------------------------
const NEG_INF = ['-∞', '-inf', '-infinity', 'off', 'изкл', 'изкл.', '−∞'];
const POS_INF = ['∞', 'inf', '+inf', 'infinity', '+∞'];

function clean(text) {
  return String(text).trim().toLowerCase()
    .replace(/[\u2212\u2013\u2012]/g, '-')
    .replace(/[\s\u00a0\u202f]+/g, '')
    .replace(',', '.');
}

function leadingNumber(s) {
  const m = /^[-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?/.exec(s);
  return m ? { n: Number(m[0]), rest: s.slice(m[0].length) } : null;
}

/**
 * Въведен текст -> число според вида на стойността.
 * Връща NaN при невалиден текст. kind: db | hz | ms | s | ratio | pan | pct | q | int | num
 */
export function parseValue(text, kind) {
  const s = clean(text);
  if (!s) return NaN;
  if (kind === 'db' && NEG_INF.includes(s.replace(/db$/, ''))) return -Infinity;
  if (kind === 'ratio') {
    const r = s.replace(/:1$/, '');
    if (POS_INF.includes(r)) return Infinity;
    const p = leadingNumber(r);
    return p && p.rest === '' ? p.n : NaN;
  }
  if (kind === 'pan') {
    if (['c', 'ц', 'център', 'center', 'centre', '0', clean(t('pan.center'))].includes(s)) return 0;
    const m = /^([lrлд])(\d+)$/.exec(s) || /^(\d+)([lrлд])$/.exec(s);
    if (m) {
      const side = /[lrлд]/.test(m[1]) ? m[1] : m[2];
      const n = Number(/\d/.test(m[1]) ? m[1] : m[2]);
      return side === 'l' || side === 'л' ? -n : n;
    }
  }
  const p = leadingNumber(s);
  if (!p) return NaN;
  let { n } = p;
  const unit = p.rest;
  switch (kind) {
    case 'hz':
      if (unit === 'k' || unit === 'khz') n *= 1000;
      else if (unit !== '' && unit !== 'hz') return NaN;
      break;
    case 'ms':
      if (unit === 's') n *= 1000;
      else if (unit !== '' && unit !== 'ms') return NaN;
      break;
    case 's':
      if (unit === 'ms') n /= 1000;
      else if (unit !== '' && unit !== 's') return NaN;
      break;
    case 'db':
      if (unit !== '' && unit !== 'db') return NaN;
      break;
    case 'pct':
      if (unit !== '' && unit !== '%') return NaN;
      break;
    default:
      if (unit !== '') return NaN;
  }
  return n;
}
