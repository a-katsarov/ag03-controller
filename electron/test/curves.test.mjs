// Точките на EQ стоят върху общата крива: y на точката = характеристиката при нейната честота.
import test from 'node:test';
import assert from 'node:assert/strict';
import { channelFilters, response, responseAt } from '../src/renderer/curves.js';

const FS = 48000;
const band = (type, freq, gain, q) => ({ type, freq, gain, q });
const chan = (over = {}) => ({
  hpf: { on: true, freq: 80 },
  eq: {
    on: true,
    bands: {
      Low: band('peak', 190, 4, 0.7), MidLow: band('peak', 750, 0, 4.5),
      MidHigh: band('peak', 2000, 2, 0.56), High: band('peak', 6700, 3.5, 0.11), ...over,
    },
  },
});
const filtersOf = (c) => channelFilters(c, null, { eqActive: true });
const handleFreqs = (c) => [c.hpf.freq, ...Object.values(c.eq.bands).map((b) => b.freq)];

test('честотите на точките са върхове на линията със стойността на общата крива', () => {
  const c = chan();
  const f = filtersOf(c);
  const line = new Map(response(f, FS, handleFreqs(c)));
  for (const hf of handleFreqs(c)) {
    assert.ok(line.has(hf), `${hf} Hz липсва в линията`);
    assert.equal(line.get(hf), responseAt(f, FS, hf));
  }
});

test('случаят от снимката: LO-MID 750 Hz / 0 dB при LOW +4 dB, Q 0,7 не е на 0 dB', () => {
  const c = chan();
  const y = responseAt(filtersOf(c), FS, 750);
  assert.ok(y > 1, `общата крива при 750 Hz е ${y.toFixed(2)} dB`);
  // HPF точката: характеристиката при честотата на HPF (не фиксирано −3 dB)
  const yH = responseAt(filtersOf(c), FS, 80);
  assert.ok(Math.abs(yH - -3) > 0.3, `при 80 Hz е ${yH.toFixed(2)} dB`);
});

test('peak лента: при центъра си общата крива се мени точно колкото усилването', () => {
  const a = responseAt(filtersOf(chan()), FS, 750);
  const b = responseAt(filtersOf(chan({ MidLow: band('peak', 750, 5.5, 4.5) })), FS, 750);
  assert.ok(Math.abs((b - a) - 5.5) < 1e-9, `разлика ${(b - a).toFixed(12)} dB`);
});

test('изключените филтри не влизат в общата крива', () => {
  const c = chan();
  const off = channelFilters(c, null, { eqActive: false }).map((q) => (q.name === 'hpf' ? { ...q, on: false } : q));
  assert.equal(responseAt(off, FS, 750), 0);
});
