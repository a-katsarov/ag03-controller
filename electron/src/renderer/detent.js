// Задържане („детент“) на неутралната точка на плъзгач: 100 % за звука на компютъра,
// център за баланса. Чисти функции – ползват ги ui/controls.js и тестовете.
//
//   • при влачене стойността „залепва“ за точката в зона от ±ZONE_PX пиксела по пистата;
//     за да се излезе, показалецът трябва да подмине зоната;
//   • стрелките и колелцето спират на точката, преди да я прескочат; следващата стъпка
//     продължава нататък;
//   • въведена в полето стойност не се прихваща.

export const ZONE_PX = 8;

/**
 * Половината ширина на зоната в позиции на плъзгача.
 * trackPx – ширината на плъзгача, thumbPx – на плъзгащото се копче (то не изминава краищата).
 */
export function zonePos(trackPx, thumbPx, posSpan, zonePx = ZONE_PX) {
  const travel = Math.max(1, trackPx - thumbPx);
  return (zonePx / travel) * posSpan;
}

/** Позицията при влачене: в зоната около точката става точно точката. */
export function snapPos(pos, detentPos, zone) {
  return Math.abs(pos - detentPos) <= zone + 1e-9 ? detentPos : pos;
}

/**
 * Стъпка със спиране на точката: ако стъпката от v би я прескочила (или стигнала),
 * резултатът е самата точка; от самата точка стъпката продължава нормално.
 * step(v, dir, big) е стъпката на скалата (scale.step).
 */
export function stepWithDetent(step, v, dir, big, detent) {
  const n = step(v, dir, big);
  if (detent === undefined || detent === null || v === detent) return n;
  const before = Math.sign(v - detent);
  const after = Math.sign(n - detent);
  return before !== 0 && after !== before ? detent : n;
}
