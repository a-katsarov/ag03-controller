// Хранилището: оптимистични промени, ~30 пращания/s, сверяване с отговора.
import test from 'node:test';
import assert from 'node:assert/strict';
import { Store, SEND_INTERVAL_MS } from '../src/renderer/store.js';

function setup() {
  let now = 0;
  const sent = [];
  const replies = [];
  const store = new Store({
    now: () => now,
    send: (path, value) => new Promise((resolve) => { sent.push([path, value]); replies.push(resolve); }),
  });
  store.state = { ch1: { pan: 0, out_level: 0 } };
  return { store, sent, replies, tick: (ms) => { now += ms; } };
}

test('влачене: най-много едно пращане на интервал, крайната стойност винаги', async () => {
  const { store, sent, tick } = setup();
  store.edit('ch1.pan', 1, false);          // първото тръгва веднага
  for (let v = 2; v <= 10; v++) { tick(3); store.edit('ch1.pan', v, false); }
  assert.deepEqual(sent, [['ch1.pan', 1]]);
  assert.equal(store.get('ch1.pan'), 10);   // локално – веднага
  store.edit('ch1.pan', 11, true);          // пуснат плъзгач
  assert.deepEqual(sent.at(-1), ['ch1.pan', 11]);
  assert.equal(sent.length, 2);
});

test('таймерът праща последната стойност след интервала', async () => {
  const { store, sent, tick } = setup();
  store.edit('ch1.pan', 1, false);
  tick(1);
  store.edit('ch1.pan', 2, false);
  store.edit('ch1.pan', 3, false);
  await new Promise((r) => setTimeout(r, SEND_INTERVAL_MS + 20));
  assert.deepEqual(sent, [['ch1.pan', 1], ['ch1.pan', 3]]);
});

test('прихванатата стойност се показва само без по-нова промяна', async () => {
  const { store, replies } = setup();
  store.edit('ch1.out_level', -6.03, true);
  replies[0](-6.05);
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(store.get('ch1.out_level'), -6.05);
  store.edit('ch1.out_level', -3, true);
  store.edit('ch1.out_level', -2, true);
  replies[1](-3);                            // стар отговор
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(store.get('ch1.out_level'), -2);
});

test('ново състояние не мести стойност, която още се праща', async () => {
  const { store } = setup();
  store.edit('ch1.pan', 20, true);           // чака отговор
  store.replace({ ch1: { pan: 0, out_level: -10 } });
  assert.equal(store.get('ch1.pan'), 20);
  assert.equal(store.get('ch1.out_level'), -10);
});

test('бутоните на миксера: кадрите се пренебрегват малко след натискане', () => {
  const { store, tick } = setup();
  store.state.switches = { ch1_fx: false };
  store.guardSwitch('ch1_fx');
  store.setLocal('switches.ch1_fx', true);
  tick(100);
  assert.equal(store.applySwitches({ ch1_fx: false }), false);
  assert.equal(store.get('switches.ch1_fx'), true);
  tick(1000);
  assert.equal(store.applySwitches({ ch1_fx: false }), true);
  assert.equal(store.get('switches.ch1_fx'), false);
});
