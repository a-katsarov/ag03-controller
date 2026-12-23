// Скали: стъпки, прихващане, въвеждане.
import test from 'node:test';
import assert from 'node:assert/strict';
import { setLocale } from '../src/renderer/i18n.js';
import { ListScale, RangeScale, FaderScale, nearestIndex } from '../src/renderer/scale.js';
import * as F from '../src/renderer/format.js';

setLocale('en', {});
const FREQS = [20, 50, 100, 190, 200, 1000, 20000];

test('списък: най-близката стойност по отношение', () => {
  assert.equal(nearestIndex(FREQS, 130, true), 2);
  assert.equal(nearestIndex(FREQS, 150, true), 3);
  const s = new ListScale(FREQS, { kind: 'hz', log: true, format: F.fHz });
  assert.equal(s.step(190, 1), 200);
  assert.equal(s.step(20000, 1), 20000);
  assert.equal(s.parse('1k'), 1000);
  assert.equal(s.parse('980'), 1000);
});

test('съотношение с ∞ накрая', () => {
  const s = new ListScale([1, 2, 4, 20, Infinity], { kind: 'ratio', format: F.fRatio });
  assert.equal(s.toPos(Infinity), 4);
  assert.equal(s.step(20, 1), Infinity);
  assert.equal(s.parse('inf'), Infinity);
});

test('диапазон: стъпка и граници', () => {
  const s = new RangeScale(-18, 18, 0.5, { kind: 'db', format: F.fDb });
  assert.equal(s.snap(3.3), 3.5);
  assert.equal(s.step(17.5, 1, true), 18);
  assert.equal(s.parse('-40'), -18);
});

test('фейдър: −∞ вляво, въведеното се пази', () => {
  const s = new FaderScale();
  assert.equal(s.fromPos(s.posMin), -Infinity);
  assert.equal(s.toPos(-Infinity), s.posMin);
  assert.equal(s.toPos(-70), s.posMin);
  assert.equal(s.step(-Infinity, 1), -60);
  assert.equal(s.step(-60, -1), -Infinity);
  assert.equal(s.step(-6, 1), -5.5);
  assert.equal(s.parse('-6.05'), -6.05);
  assert.equal(s.parse('+3'), 0);
  assert.equal(s.parse('-200'), -Infinity);
});
