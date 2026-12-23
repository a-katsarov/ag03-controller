// Усилвателят: копчетата и HIGH/LOW вървят през състоянието и `set` като всички стойности.
import test from 'node:test';
import assert from 'node:assert/strict';
import { AMP_KNOBS, ampKnobs, knobPath, knobStart, sensState, stepUntilChanged } from '../src/renderer/amp.js';
import { RangeScale } from '../src/renderer/scale.js';
import * as proto from '../src/renderer/proto.js';
import { Store } from '../src/renderer/store.js';

test('копчетата: подредбата на макета, OUTPUT след MASTER, само приетите от сървъра', () => {
  assert.deepEqual(AMP_KNOBS, ['gain', 'bass', 'middle', 'treble', 'presence', 'master', 'output']);
  const paths = ['ch1.pan', 'amp.output', 'amp.gain', 'amp.bass', 'amp.middle', 'amp.treble', 'amp.presence', 'amp.master', 'amp.high'];
  assert.deepEqual(ampKnobs({ paths }), AMP_KNOBS);
  assert.deepEqual(ampKnobs({ paths: ['amp.gain', 'amp.output'] }), ['gain', 'output']);
  assert.deepEqual(ampKnobs({}), AMP_KNOBS);
  assert.equal(knobPath('output'), 'amp.output');
});

test('null (непозната стъпка) остава null и влаченето тръгва от 5,0', () => {
  const st = proto.normState({ amp: { type: 'factory', high: null, gain: 10, bass: null, middle: null } });
  assert.equal(st.amp.bass, null);
  assert.equal(st.amp.high, null);
  assert.equal(proto.normValue('amp.gain', null), null);
  assert.equal(proto.normValue('amp.output', 6.8), 6.8);
  assert.equal(proto.protoPath('amp.output'), 'amp.output');
  assert.equal(knobStart(null), 5);
  assert.equal(knobStart(7.2), 7.2);
});

test('HIGH/LOW: свети точно единият, при null – нито един', () => {
  assert.deepEqual(sensState(true), { high: true, low: false });
  assert.deepEqual(sensState(false), { high: false, low: true });
  assert.deepEqual(sensState(null), { high: false, low: false });
});

test('копче през хранилището: път amp.<копче>, ограничено пращане, прихванатата стойност', async () => {
  const sent = [];
  let reply;
  const store = new Store({ send: (p, v) => new Promise((r) => { sent.push([p, v]); reply = r; }) });
  store.state = { amp: { type: 'factory', output: 3.3, high: true } };
  store.edit('amp.output', 6.75, true);
  assert.deepEqual(sent.at(-1), ['amp.output', 6.75]);
  assert.equal(store.get('amp.output'), 6.75);   // веднага, оптимистично
  reply(6.8);                                      // 128 стъпки на миксера
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(store.get('amp.output'), 6.8);
  store.edit('amp.high', false, true);
  assert.deepEqual(sent.at(-1), ['amp.high', false]);
});

test('стъпката не засяда при по-едрите стъпки на PRESENCE (79), нормалните копчета – една заявка', async () => {
  const scale = new RangeScale(0, 10, 0.1, { kind: 'num', format: String });
  const step = (v, d, b) => scale.step(v, d, b);
  // мрежата на миксера за PRESENCE: k·10/78; сървърът взема най-близката стъпка и я
  // връща закръглена до 0,1
  const grid = Array.from({ length: 79 }, (_, k) => (k * 10) / 78);
  const near = (v) => Math.round(grid.reduce((a, b) => (Math.abs(b - v) < Math.abs(a - v) ? b : a)) * 10) / 10;
  const sent = [];
  const presence = async (v) => { sent.push(v); return near(v); };
  assert.equal(near(2.0), 2.1);                                     // 2,0 -> 2,1
  assert.equal(await stepUntilChanged(step, 2.1, -1, false, presence), 1.9);
  assert.deepEqual(sent, [2.0, 1.9]);
  sent.length = 0;
  assert.equal(await stepUntilChanged(step, 0.6, 1, false, presence), 0.8);   // 0,7 -> 0,6
  assert.deepEqual(sent, [0.7, 0.8]);
  sent.length = 0;
  assert.equal(await stepUntilChanged(step, 10, 1, false, presence), undefined);  // краят
  assert.deepEqual(sent, []);
  const fine = async (v) => { sent.push(v); return Math.round(v * 10) / 10; };     // 101 стъпки
  assert.equal(await stepUntilChanged(step, 5, 1, false, fine), 5.1);
  assert.deepEqual(sent, [5.1]);
});

test('editNow: праща веднага и връща прихванатата стойност, която се показва', async () => {
  const store = new Store({ send: async (p, v) => (p === 'amp.presence' && v === 2 ? 2.1 : v) });
  store.state = { amp: { presence: 1.9 } };
  const got = await store.editNow('amp.presence', 2.0);
  assert.equal(got, 2.1);
  assert.equal(store.get('amp.presence'), 2.1);
});
