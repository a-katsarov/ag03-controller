// Стойностите, към които двойното щракване връща копче или плъзгач.
// Усилванията и нивата – 0 dB, балансът – център, Q – 0,7; останалото – фабричните
// настройки на AG03 (docs/protocol.md, примерът с демо режима).

const FACTORY = {
  ch1: {
    'hpf.freq': 80,
    'comp.threshold': -21, 'comp.ratio': 2.5, 'comp.attack': 27, 'comp.release': 315, 'comp.gain': 1.7,
    'eq.bands.Low.freq': 190, 'eq.bands.MidLow.freq': 1000, 'eq.bands.MidHigh.freq': 2000, 'eq.bands.High.freq': 6700,
  },
  ch2: {
    'hpf.freq': 125,
    'comp.threshold': -25, 'comp.ratio': 4, 'comp.attack': 27, 'comp.release': 117, 'comp.gain': 3.8,
    'eq.bands.Low.freq': 106, 'eq.bands.MidLow.freq': 710, 'eq.bands.MidHigh.freq': 2500, 'eq.bands.High.freq': 4500,
  },
};

const BY_LEAF = {
  out_level: 0, fx_send: 0, dry_wet: 0, pan: 0, gain: 0, q: 0.7,
};

/** Стойността по подразбиране за път в състоянието (или undefined). */
export function defaultFor(path) {
  if (path === 'reverb.out_level' || path === 'reverb.dry_wet') return 0;
  if (path === 'reverb.time') return 2.8;
  if (path.startsWith('pc.')) return 100;
  if (path.startsWith('amp.')) return 5;          // копчетата на усилвателя: 5,0
  const [ch, ...rest] = path.split('.');
  const key = rest.join('.');
  if (FACTORY[ch] && key in FACTORY[ch]) return FACTORY[ch][key];
  const leaf = rest[rest.length - 1];
  if (key.startsWith('eq.bands.') && leaf in BY_LEAF) return BY_LEAF[leaf];
  if (rest.length === 1 && leaf in BY_LEAF) return BY_LEAF[leaf];
  return undefined;
}
