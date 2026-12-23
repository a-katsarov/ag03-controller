// Нивомери: до ~30 кадъра/s, евтино. Скалата (градиентът) стои неподвижна, а върху нея
// „капак“ в цвета на фона се свива с transform (без преоформяне и прерисуване на градиента).
// Числото под лентата се сменя най-много ~8 пъти в секунда.
//
// Всички нивомери се обновяват от един цикъл с requestAnimationFrame (MeterLoop), който
// чете последния кадър от Python частта. Цикълът спира, когато прозорецът е скрит.

import { h, setText } from '../dom.js';
import { fMeter, MINUS, num } from '../format.js';

const FALL_DB_PER_S = 24;      // колко бързо пада показаното ниво
const HOLD_MS = 1500;          // задържане на пика
const TEXT_EVERY_MS = 120;

/**
 * kind: 'level' (−60…0 dBFS) или 'gr' (потискане 0…range dB, расте отгоре надолу).
 * orientation: 'vertical' | 'horizontal'.
 */
export function meter({
  label, ariaLabel, kind = 'level', orientation = 'vertical', min = -60, max = 0, range = 20,
  showText = true, ticks = null, className = '',
}) {
  const fill = h('div', { class: 'meter__fill' });
  const cover = h('div', { class: 'meter__cover' });
  const peak = h('div', { class: 'meter__peak' });
  const track = h('div', { class: 'meter__track' }, fill, cover, peak);
  const text = showText ? h('span', { class: 'meter__value' }) : null;
  // Деления на скалата: [[текст, dB], …] – позицията е в % от височината
  const scaleEl = ticks ? h('div', { class: 'meter__scale', 'aria-hidden': 'true' },
    ticks.map(([txt, db]) => {
      const tk = h('span', { class: 'meter__tick' }, txt);
      tk.style.bottom = `${(Math.max(0, Math.min(1, (db - min) / (max - min))) * 100).toFixed(1)}%`;
      return tk;
    })) : null;
  const el = h('div', {
    class: `meter meter--${orientation} meter--${kind} ${className}`.trim(),
    role: 'img', 'aria-label': ariaLabel || label,
  }, label ? h('span', { class: 'meter__label', 'aria-hidden': 'true' }, label) : null,
  h('div', { class: 'meter__body' }, track, scaleEl), text);

  const vertical = orientation === 'vertical';
  let shown = -Infinity;
  let peakDb = -Infinity;
  let peakAt = 0;
  let lastT = 0;
  let lastText = 0;
  let lastFrac = -1;
  let lastPeak = -1;

  const frac = (db) => {
    if (kind === 'gr') return Math.max(0, Math.min(1, db / range));
    if (db === -Infinity) return 0;
    return Math.max(0, Math.min(1, (db - min) / (max - min)));
  };
  const transform = (f) => (vertical ? `scaleY(${1 - f})` : `scaleX(${1 - f})`);

  return {
    el,
    /** db: ниво в dBFS (или GR в dB при kind 'gr'); now – времето на кадъра. */
    set(db, now) {
      const dt = lastT ? Math.min(0.1, (now - lastT) / 1000) : 0;
      lastT = now;
      const v = db === null || db === undefined ? -Infinity : db;
      if (kind === 'gr') {
        shown = v >= shown ? v : Math.max(v, shown - FALL_DB_PER_S * dt);
      } else {
        const base = shown === -Infinity ? min - 1 : shown;
        shown = v >= base ? v : Math.max(v, base - FALL_DB_PER_S * dt);
        if (shown < min - 1) shown = -Infinity;
      }
      if (v >= peakDb || now - peakAt > HOLD_MS) { peakDb = v; peakAt = now; }
      const f = Math.round(frac(shown) * 400) / 400;
      if (f !== lastFrac) { cover.style.transform = transform(f); lastFrac = f; }
      const p = Math.round(frac(peakDb) * 400) / 400;
      if (p !== lastPeak) {
        peak.style.transform = vertical ? `translateY(${(1 - p) * 100}%)` : `translateX(${p * 100}%)`;
        peak.hidden = p <= 0;
        lastPeak = p;
      }
      if (text && now - lastText > TEXT_EVERY_MS) {
        lastText = now;
        if (kind === 'gr') setText(text, peakDb > 0.05 ? `${MINUS}${num(peakDb, 1, 1)}` : '0');
        else setText(text, fMeter(peakDb));
      }
    },
    reset() {
      shown = -Infinity; peakDb = -Infinity; lastT = 0;
      cover.style.transform = transform(0);
      peak.hidden = true;
      lastFrac = 0;
      if (text) setText(text, kind === 'gr' ? '0' : fMeter(-Infinity));
    },
  };
}

/** Общият цикъл: sources са функции (now) => void, които четат последния кадър. */
export class MeterLoop {
  /** alwaysRun: и при скрит прозорец, с таймер (за режима за снимки). */
  constructor({ alwaysRun = false } = {}) {
    this.sources = new Set();
    this.running = false;
    this.alwaysRun = alwaysRun;
    this.frame = this.frame.bind(this);
    document.addEventListener('visibilitychange', () => {
      if (this.alwaysRun) return;
      if (document.hidden) this.stop();
      else if (this.wanted) this.start();
    });
  }

  next() {
    if (this.alwaysRun && document.hidden) setTimeout(() => this.frame(performance.now()), 33);
    else requestAnimationFrame(this.frame);
  }

  add(fn) { this.sources.add(fn); return () => this.sources.delete(fn); }
  clear() { this.sources.clear(); }

  start() {
    this.wanted = true;
    if (this.running || (document.hidden && !this.alwaysRun)) return;
    this.running = true;
    this.next();
  }

  stop() {
    this.running = false;
  }

  halt() {
    this.wanted = false;
    this.stop();
  }

  frame(now) {
    if (!this.running) return;
    for (const fn of this.sources) fn(now);
    this.next();
  }
}
