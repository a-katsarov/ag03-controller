// Запис и разбор на числата на двата езика.
import test from 'node:test';
import assert from 'node:assert/strict';
import { setLocale } from '../src/renderer/i18n.js';
import * as F from '../src/renderer/format.js';

const M = '\u2212';
const S = '\u00a0';

test('български: запетая, знак минус, −∞', () => {
  setLocale('bg', { 'pan.center': 'център' });
  assert.equal(F.fDb(-6), `${M}6,0${S}dB`);
  assert.equal(F.fDb(-6.05), `${M}6,05${S}dB`);
  assert.equal(F.fDb(3.5), `+3,5${S}dB`);
  assert.equal(F.fDb(0), `0,0${S}dB`);
  assert.equal(F.fDb(-Infinity), `${M}∞${S}dB`);
  assert.equal(F.fRatio(2.5), `2,5${S}:${S}1`);
  assert.equal(F.fRatio(Infinity), `∞${S}:${S}1`);
  assert.equal(F.fHz(190), `190${S}Hz`);
  assert.equal(F.fHz(21.2), `21,2${S}Hz`);
  assert.equal(F.fHz(10600), `10,6${S}kHz`);
  assert.equal(F.fMs(0.241), `0,241${S}ms`);
  assert.equal(F.fMs(1030), `1,03${S}s`);
  assert.equal(F.fPan(0), 'център');
  assert.equal(F.fPan(-12), `L${S}12`);
  assert.equal(F.fMeter(-70), `${M}∞`);
  assert.equal(F.fMeter(-12.4), `${M}12`);
});

test('английски: точка, същият знак минус', () => {
  setLocale('en', { 'pan.center': 'center' });
  assert.equal(F.fDb(-0.1), `${M}0.1${S}dB`);
  assert.equal(F.fRatio(2.5), `2.5${S}:${S}1`);
  assert.equal(F.fPan(0), 'center');
  assert.equal(F.fDb(-Infinity), `${M}∞${S}dB`);
});

test('разбор: точка и запетая, единици, безкрайности', () => {
  setLocale('bg', { 'pan.center': 'център' });
  assert.equal(F.parseValue('-6,5', 'db'), -6.5);
  assert.equal(F.parseValue(`${M}6.5 dB`, 'db'), -6.5);
  assert.equal(F.parseValue('−∞', 'db'), -Infinity);
  assert.equal(F.parseValue('off', 'db'), -Infinity);
  assert.equal(F.parseValue('1,2k', 'hz'), 1200);
  assert.equal(F.parseValue('10.6 kHz', 'hz'), 10600);
  assert.equal(F.parseValue('1,5 s', 'ms'), 1500);
  assert.equal(F.parseValue('250 ms', 's'), 0.25);
  assert.equal(F.parseValue('4:1', 'ratio'), 4);
  assert.equal(F.parseValue('∞ : 1', 'ratio'), Infinity);
  assert.equal(F.parseValue('L 12', 'pan'), -12);
  assert.equal(F.parseValue('д5', 'pan'), 5);
  assert.equal(F.parseValue('център', 'pan'), 0);
  assert.ok(Number.isNaN(F.parseValue('abc', 'db')));
  assert.ok(Number.isNaN(F.parseValue('5 Hz', 'db')));
});
