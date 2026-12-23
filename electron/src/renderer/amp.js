// Усилвателят (AMP SIM): кои копчета има и как се показват. Чисти функции – ползват ги
// panels.js и тестовете. Копчетата са в състоянието като amp.<копче> (0–10 през 0,1 или
// null, ако блоковете в DSP паметта не съвпадат с никоя записана стъпка), а amp.high е
// HIGH (true), LOW (false) или null (непознато). Вж. docs/protocol.md.

/** Подредбата в макета; OUTPUT е след MASTER. */
export const AMP_KNOBS = ['gain', 'bass', 'middle', 'treble', 'presence', 'master', 'output'];
export const KNOB_DEFAULT = 5;

/**
 * Копчетата, които сървърът приема (tables.paths: amp.gain … amp.output), в подредбата на
 * макета. Ако таблицата липсва – всички от AMP_KNOBS.
 */
export function ampKnobs(tables) {
  const paths = tables?.paths;
  if (!Array.isArray(paths)) return AMP_KNOBS.slice();
  const have = new Set(paths.filter((p) => p.startsWith('amp.')).map((p) => p.slice(4)));
  return AMP_KNOBS.filter((k) => have.has(k));
}

/** Пътят в състоянието и за `set` (еднакъв за усилвателя). */
export const knobPath = (k) => `amp.${k}`;

/** Откъде тръгва влаченето, колелцето или стрелката: при null – от стойността по подразбиране. */
export const knobStart = (v, def = KNOB_DEFAULT) => (v === null || v === undefined ? def : v);

/**
 * Стъпка на копче (колелце, стрелки), която не засяда: някои копчета имат по-едри стъпки в
 * миксера от 0,1 (PRESENCE – 79 стъпки), и 0,1 нагоре или надолу може да се върне до същата
 * стойност. Тогава се пробва следващата стъпка, докато сървърът не върне друга стойност.
 * step(v, dir, big) – стъпката на скалата; send(v) връща прихванатата стойност (Promise).
 */
export async function stepUntilChanged(step, before, dir, big, send, tries = 4) {
  let target = before;
  let got;
  for (let i = 0; i < tries; i++) {
    const next = step(target, dir, big);
    if (next === target) return got;        // край на обхвата
    target = next;
    got = await send(target);
    if (got === undefined || got !== before) return got;
  }
  return got;
}

/** HIGH/LOW: кой от двата бутона свети; при null – нито един. */
export function sensState(high) {
  return { high: high === true, low: high === false };
}
