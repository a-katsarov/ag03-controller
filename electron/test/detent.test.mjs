// Задържането на неутралната точка (100 % и център на баланса).
import test from 'node:test';
import assert from 'node:assert/strict';
import { setLocale } from '../src/renderer/i18n.js';
import { RangeScale } from '../src/renderer/scale.js';
import * as F from '../src/renderer/format.js';
import { ZONE_PX, snapPos, stepWithDetent, zonePos } from '../src/renderer/detent.js';

setLocale('en', {});
const pct = new RangeScale(0, 150, 1, { kind: 'pct', format: F.fPct });
const pan = new RangeScale(-63, 63, 1, { kind: 'pan', format: F.fPan });
const step = (scale) => (v, d, b) => scale.step(v, d, b);

test('зоната е ±8 px по изминаваната писта, в позиции на плъзгача', () => {
  assert.equal(ZONE_PX, 8);
  // писта 128 px, копче 18 px -> 110 px за 150 позиции
  assert.ok(Math.abs(zonePos(128, 18, 150) - (8 / 110) * 150) < 1e-12);
});

test('влачене: 101 % и L 3 залепват, извън зоната – не', () => {
  const zPct = zonePos(128, 18, 150);   // ≈ 10,9 %
  assert.equal(snapPos(101, 100, zPct), 100);
  assert.equal(snapPos(90, 100, zPct), 100);
  assert.equal(snapPos(110, 100, zPct), 100);
  assert.equal(snapPos(112, 100, zPct), 112);
  assert.equal(snapPos(85, 100, zPct), 85);
  const zPan = zonePos(142, 18, 126);    // ≈ 8,1 позиции
  assert.equal(snapPos(-3, 0, zPan), 0);
  assert.equal(snapPos(8, 0, zPan), 0);
  assert.equal(snapPos(-9, 0, zPan), -9);
});

test('стрелки и колелце: спират на точката, следващата стъпка продължава', () => {
  const s = step(pct);
  assert.equal(stepWithDetent(s, 99, 1, false, 100), 100);
  assert.equal(stepWithDetent(s, 100, 1, false, 100), 101);
  assert.equal(stepWithDetent(s, 101, -1, false, 100), 100);
  assert.equal(stepWithDetent(s, 100, -1, false, 100), 99);
  assert.equal(stepWithDetent(s, 95, 1, true, 100), 100);   // голяма стъпка не прескача
  assert.equal(stepWithDetent(s, 105, -1, true, 100), 100);
  assert.equal(stepWithDetent(s, 50, 1, false, 100), 51);   // далеч от точката – нормално
  const p = step(pan);
  assert.equal(stepWithDetent(p, -3, 1, true, 0), 0);
  assert.equal(stepWithDetent(p, 1, -1, false, 0), 0);
  assert.equal(stepWithDetent(p, 0, -1, false, 0), -1);
  assert.equal(stepWithDetent(p, 0, 1, false, undefined), 1);
});

test('въведена стойност не се прихваща (разборът не знае за точката)', () => {
  assert.equal(pct.parse('101'), 101);
  assert.equal(pan.parse('L 3'), -3);
});
