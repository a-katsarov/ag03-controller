// Самопроверка за разработка (AG03CTL_SHOT_STATE=selftest): минава през връзката с
// истинския `ag03ctl serve --demo` и отпечатва резултата в конзолата. Не влиза в AppImage.

import * as proto from './proto.js';

const wait = (ms) => new Promise((r) => setTimeout(r, ms));

async function until(fn, ms = 3000) {
  const t0 = performance.now();
  while (performance.now() - t0 < ms) {
    if (fn()) return true;
    await wait(25);
  }
  return false;
}

export async function selftest(ctx) {
  const { store, act } = ctx;
  const results = [];
  const check = (name, ok, detail = '') => results.push({ name, ok: !!ok, detail: String(detail) });

  // 1. Влачене: ~30 пращания/s и последната стойност винаги
  let sent = 0;
  const origSend = store.send;
  store.send = (p, v) => { sent += 1; return origSend(p, v); };
  for (let i = 0; i < 40; i++) { store.edit('ch1.pan', i - 20, false); await wait(5); }
  store.edit('ch1.pan', 7, true);
  await until(() => !store.busy('ch1.pan'));
  check('throttle: final value', store.get('ch1.pan') === 7, store.get('ch1.pan'));
  check('throttle: ≤ 30/s', sent <= 12, `${sent} sends for 41 edits in ~${40 * 5} ms`);
  store.send = origSend;

  // 2. Прихващане от сървъра
  store.edit('ch1.eq.bands.MidHigh.freq', 1234, true);
  await until(() => store.get('ch1.eq.bands.MidHigh.freq') === 1250);
  check('snap: 1234 Hz -> 1250 Hz', store.get('ch1.eq.bands.MidHigh.freq') === 1250, store.get('ch1.eq.bands.MidHigh.freq'));
  store.edit('ch1.comp.ratio', Infinity, true);
  await until(() => !store.busy('ch1.comp.ratio'));
  check('ratio ∞ (null)', store.get('ch1.comp.ratio') === Infinity, store.get('ch1.comp.ratio'));
  store.edit('ch1.comp.ratio', 4, true);
  store.edit('ch2.fx_send', -Infinity, true);
  await until(() => !store.busy('ch2.fx_send'));
  check('fx_send −∞ (null)', store.get('ch2.fx_send') === -Infinity, store.get('ch2.fx_send'));
  store.edit('reverb.dry_wet', -6.37, true);
  await until(() => store.get('reverb.dry_wet') === -6.35);
  check('dry/wet −6.37 -> −6.35', store.get('reverb.dry_wet') === -6.35, store.get('reverb.dry_wet'));
  store.edit('ch1.eq.bands.Low.type', 'shelf', true);
  await until(() => !store.busy('ch1.eq.bands.Low.type'));
  check('band type shelf', store.get('ch1.eq.bands.Low.type') === 'shelf', store.get('ch1.eq.bands.Low.type'));
  store.edit('ch1.eq.bands.Low.type', 'peak', true);

  // 3. Типът и времето на ефекта, усилвателят
  act.reverbType('Hall');
  await until(() => store.get('reverb.type') === 'Hall' && store.get('reverb.time') === 3.2);
  check('reverb Hall', store.get('reverb.type') === 'Hall', JSON.stringify(store.get('reverb')));
  act.reverbTime(2.3, true);
  await until(() => store.get('reverb.time') === 2.5);
  check('reverb time 2.3 -> 2.5, Default', store.get('reverb.type') === 'Default' && store.get('reverb.time') === 2.5, JSON.stringify(store.get('reverb')));
  const amp = ctx.tables.amp_types[1].id;
  act.ampType(amp);
  await wait(300);
  check('amp type', store.get('amp.type') === amp, store.get('amp.type'));

  // 4. Бутоните и симулацията на панела
  const fx = !store.get('switches.ch1_fx');
  act.setSwitch('ch1_fx', fx);
  await wait(1200);           // след предпазителя (0,8 s) идват и кадрите на миксера
  check('switch ch1_fx', store.get('switches.ch1_fx') === fx, store.get('switches.ch1_fx'));
  act.setSwitch('ch1_fx', !fx);
  act.simPanel({ toPc: 1 });
  await until(() => store.get('panel.to_pc') === 1);
  await wait(300);
  check('sim_panel to_pc 1', store.get('panel.to_pc') === 1, store.get('panel.to_pc'));
  act.simPanel({ toPc: 3 });

  // 5. Пресети
  const list = await proto.presetSave('Selftest');
  check('preset save', list?.some((p) => p.name === 'Selftest'), JSON.stringify(list));
  store.edit('ch1.pan', -30, true);
  await wait(200);
  await proto.presetLoad('Selftest');
  await until(() => store.get('ch1.pan') === 7);
  check('preset load', store.get('ch1.pan') === 7, store.get('ch1.pan'));
  const after = await proto.presetDelete('Selftest');
  check('preset delete', after && !after.some((p) => p.name === 'Selftest'), JSON.stringify(after));

  // 6. Грешки с код
  try {
    await proto.request('set', { path: 'ch3.pan', value: 0 });
    check('error code', false, 'no error');
  } catch (e) {
    check('error code unknown_path', e.code === 'unknown_path', `${e.code}: ${e.message}`);
  }

  // 7. Езикът
  const r = await proto.setLang('en');
  check('set_lang en: tables relabelled', r.ok && r.lang === 'en' && r.hello?.tables?.rev_types?.some((x) => x.label === 'AG03 factory'), JSON.stringify(r.hello?.tables?.rev_types));
  await proto.setLang('system');

  // 8. Нивата идват
  check('status frames', !!ctx.live.status && Object.keys(ctx.live.status.meters).length >= 8, JSON.stringify(ctx.live.status?.meters));

  store.edit('ch1.pan', 0, true);
  const failed = results.filter((x) => !x.ok);
  console.log(`SELFTEST ${results.length - failed.length}/${results.length} passed`);
  for (const x of results) console.log(`SELFTEST ${x.ok ? 'ok  ' : 'FAIL'} ${x.name} ${x.ok ? '' : x.detail}`);
}
