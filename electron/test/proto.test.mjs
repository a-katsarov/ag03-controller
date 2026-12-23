// Нормализирането на протокола и кривата по точните филтри (примерът от docs/protocol.md).
import test from 'node:test';
import assert from 'node:assert/strict';
import * as proto from '../src/renderer/proto.js';
import { filterDb } from '../src/renderer/curves.js';

test('null: −∞ за нивата, ∞:1 за съотношението', () => {
  const st = proto.normState({
    ch1: { comp: { ratio: null }, out_level: 0, fx_send: null, eq: { bands: {} } },
    ch2: { comp: { ratio: 4 }, out_level: null, fx_send: -6, eq: { bands: {} } },
    reverb: { out_level: null, dry_wet: -3 },
  });
  assert.equal(st.ch1.comp.ratio, Infinity);
  assert.equal(st.ch1.fx_send, -Infinity);
  assert.equal(st.ch2.out_level, -Infinity);
  assert.equal(st.reverb.out_level, -Infinity);
  assert.equal(st.reverb.dry_wet, -3);
  assert.equal(proto.normValue('ch1.comp.ratio', null), Infinity);
  assert.equal(proto.normValue('ch1.fx_send', null), -Infinity);
  assert.equal(proto.protoPath('ch1.eq.bands.Low.gain'), 'ch1.eq.Low.gain');
});

test('таблици, кадри и пресети', () => {
  const t = proto.normTables({ ratios: [1, 2, null], faders: [null, -138, 0] });
  assert.equal(t.ratios[2], Infinity);
  assert.equal(t.faders[0], -Infinity);
  const s = proto.normStatus({ meters: { ch1_in: null, ch1_out: -12.5 }, comp_gain: { ch1: 0.24, ch2: null } });
  assert.equal(s.meters.ch1_in, -Infinity);
  assert.equal(s.compGain[1], 0.24);
  assert.equal(s.compGain[2], -Infinity);
  const pl = proto.normPcLevels({ sink: [-23.4, null], source: null });
  assert.deepEqual(pl, { sink: [-23.4, -Infinity], source: null });
  const pc = proto.normPc({ sink: { node: 'x', percent: 80, mute: true }, source: null, meters: false });
  assert.deepEqual(pc, { sink: { available: true, percent: 80, muted: true }, source: { available: false, percent: 0, muted: false }, meters: false });
});

test('кривата по коефициентите от примера дава числата от протокола', () => {
  const f = [
    // HPF с пълната точност от сървъра: закръгленият пример в протокола е чувствителен при 30 Hz
    { name: 'hpf', on: true, b0: 0.9926225427561188, b1: -1.9852450855122377, b2: 0.9926225427561188, a1: 1.985190657896261, a2: -0.9852995131282144 },
    { name: 'Low', on: true, b0: 0.994018, b1: -1.785583, b2: 0.792117, a1: 1.785583, a2: -0.786135 },
    { name: 'MidLow', on: true, b0: 1.0, b1: -1.954543, b2: 0.971409, a1: 1.954543, a2: -0.971409 },
    { name: 'MidHigh', on: true, b0: 1.048603, b1: -1.569222, b2: 0.575976, a1: 1.569222, a2: -0.624579 },
    { name: 'High', on: true, b0: 1.385832, b1: -0.284528, b2: -0.940867, a1: 0.284528, a2: 0.555035 },
  ];
  const db = (freq) => f.reduce((s, q) => s + filterDb(q, freq, 48000), 0);
  assert.ok(Math.abs(db(30) - -17.5) < 0.3, `30 Hz: ${db(30)}`);
  assert.ok(Math.abs(db(80) - -3.4) < 0.3, `80 Hz: ${db(80)}`);
  assert.ok(Math.abs(db(2000) - 5.0) < 0.3, `2 kHz: ${db(2000)}`);
});
