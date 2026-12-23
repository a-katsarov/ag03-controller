"""Изчисляване на DSP думите за AG03/AG06 (команда 0x1000 – запис в DSP паметта).

Математиката (биквадни филтри, компресор, нива и баланс) е пренесена от
linux-agctl (https://github.com/PijusRan/linux-agctl, MIT, © 2026 Pijus Ranonis),
където е сверена побитово с официалния Yamaha AG Controller за MK2.
Тук е проверена отново срещу паметта на AG03 MK1 (USB 0499:170d, FW V1.10):
картата на адресите и форматите съвпадат.

Конвенция на коефициентите: y = b0 x + b1 x1 + b2 x2 + a1 y1 + a2 y2
(a1/a2 се пазят с обърнат знак).
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass

from .i18n import _

FS = 48000


@dataclass(frozen=True)
class DspWrite:
    address: int
    words: tuple[int, ...]


# ---------------------------------------------------------------------------
# Адреси
# ---------------------------------------------------------------------------
BANDS = ("Low", "MidLow", "MidHigh", "High")
EQ_ADDR = {1: (0x4B, 0x55, 0x5A, 0x5F), 2: (0x66, 0x70, 0x75, 0x7A)}
HPF_ADDR = {1: 0x15, 2: 0x21}
PRECISION_28 = {"Low": True, "MidLow": False, "MidHigh": False, "High": False}
COMP_BASE = {1: 0x2D, 2: 0x3C}

# Блокове вкл./изкл.: [bypass gain, effect gain] в Q2.14
SWITCH_ADDR = {("HPF", 1): 0x1F, ("Comp", 1): 0x39, ("EQ", 1): 0x64,
               ("HPF", 2): 0x2B, ("Comp", 2): 0x48, ("EQ", 2): 0x7F}
SW_ON, SW_OFF = (0x0000, 0x4000), (0x4000, 0x0000)

LEVEL_ADDR = {
    "Pan1": 0x28E, "Pan2": 0x291,
    "CH1.OutputLevel": 0x290, "CH2.OutputLevel": 0x293,
    "FXSend1": 0x209, "FXSend2": 0x20A,
    "Rev.OutputLevel": 0x294, "Rev.Dry/Wet": 0x28C,
}

# ---------------------------------------------------------------------------
# EQ / HPF
# ---------------------------------------------------------------------------
SCALE = 0.5
P15 = 32768.0
P27 = 134217728.0

# ISO 1/12-октавни честоти 20 Hz .. 20 kHz (121 стойности)
FREQS = (
    20, 21.2, 22.4, 23.6, 25, 26.5, 28, 30, 31.5, 33.5, 35.5, 37.5, 40, 42.5, 45, 47.5, 50, 53, 56, 60,
    63, 67, 71, 75, 80, 85, 90, 95, 100, 106, 112, 118, 125, 132, 140, 150, 160, 170, 180, 190,
    200, 212, 224, 236, 250, 265, 280, 300, 315, 335, 355, 375, 400, 425, 450, 475, 500, 530, 560, 600,
    630, 670, 710, 750, 800, 850, 900, 950, 1000, 1060, 1120, 1180, 1250, 1320, 1400, 1500, 1600, 1700,
    1800, 1900, 2000, 2120, 2240, 2360, 2500, 2650, 2800, 3000, 3150, 3350, 3550, 3750, 4000, 4250,
    4500, 4750, 5000, 5300, 5600, 6000, 6300, 6700, 7100, 7500, 8000, 8500, 9000, 9500, 10000, 10600,
    11200, 11800, 12500, 13200, 14000, 15000, 16000, 17000, 18000, 19000, 20000,
)
QS = (
    0.1, 0.11, 0.12, 0.14, 0.16, 0.18, 0.2, 0.22, 0.25, 0.28, 0.32, 0.35, 0.4, 0.45, 0.5, 0.56, 0.63,
    0.7, 0.8, 0.9, 1.0, 1.1, 1.2, 1.4, 1.6, 1.8, 2.0, 2.2, 2.5, 2.8, 3.2, 3.5, 4.0, 4.5, 5.0, 5.6, 6.3,
    7.0, 8.0, 9.0, 10.0,
)
GAINS = tuple(-18.0 + 0.5 * i for i in range(73))
HPF_MAX_INDEX = 59               # 600 Hz
HPF_Q = 1.0 / math.sqrt(2.0)     # Бътъруърт; ползва се и за shelf филтрите

PEAK, LOW_SHELF, HIGH_SHELF, HPF2 = 0x0F, 0x10, 0x11, 0x0C
TYPE_NAMES = {PEAK: "Peak", LOW_SHELF: "Low shelf", HIGH_SHELF: "High shelf"}
# Позволени типове по ленти (Low може да е и low shelf, High – и high shelf)
BAND_TYPES = {"Low": (PEAK, LOW_SHELF), "MidLow": (PEAK,), "MidHigh": (PEAK,), "High": (PEAK, HIGH_SHELF)}


def snap(value: float, table) -> tuple[float, int]:
    """Най-близката стойност от таблицата (при равенство – по-горната)."""
    n = len(table)
    if value <= table[0]:
        return float(table[0]), 0
    i = 0
    while i < n and table[i] < value:
        i += 1
    if i == n:
        return float(table[-1]), n - 1
    if table[i] == value:
        return float(table[i]), i
    lo, hi = value - table[i - 1], table[i] - value
    return (float(table[i - 1]), i - 1) if lo < hi else (float(table[i]), i)


@dataclass
class Biquad:
    b0: float
    b1: float
    b2: float
    a1: float  # с обърнат знак
    a2: float


def design(ftype: int, f: float, gain_db: float, q: float) -> Biquad:
    K = math.tan(f * 6.283185307179586 * (1.0 / FS) * 0.5)
    K2 = K * K
    V = 10.0 ** (abs(gain_db) * 0.05)
    if ftype == PEAK:
        if gain_db >= 0.0:
            kq = K / q
            norm = kq + 1.0 + K2
            vkq = (V * K) / q
            b0 = (vkq + 1.0 + K2) / norm
            b1 = ((1.0 - K2) * -2.0) / norm
            b2 = ((1.0 - vkq) + K2) / norm
            a2 = -((1.0 - kq) + K2) / norm
        else:
            vkq = (V * K) / q
            norm = vkq + 1.0 + K2
            b0 = (K / q + 1.0 + K2) / norm
            b1 = ((1.0 - K2) * -2.0) / norm
            b2 = ((1.0 - K / q) + K2) / norm
            a2 = -((1.0 - vkq) + K2) / norm
        return Biquad(b0, b1, b2, -b1, a2)
    if ftype == LOW_SHELF:
        if gain_db < 0.0:
            kq = K / q
            norm = kq + 1.0 + K2
            ks = K / (math.sqrt(V) * q)
            k2v = K2 / V
            b0 = (ks + 1.0 + k2v) / norm
            b1 = ((1.0 - k2v) * -2.0) / norm
            b2 = (k2v + (1.0 - ks)) / norm
            a1 = ((1.0 - K2) * 2.0) / norm
            a2 = -((1.0 - kq) + K2) / norm
        else:
            ks = K / (math.sqrt(V) * q)
            kq = K / q
            k2v = K2 / V
            norm = ks + 1.0 + k2v
            b0 = (kq + 1.0 + K2) / norm
            b1 = ((1.0 - K2) * -2.0) / norm
            b2 = (K2 + (1.0 - kq)) / norm
            a1 = ((1.0 - k2v) * 2.0) / norm
            a2 = -((1.0 - ks) + k2v) / norm
        return Biquad(b0, b1, b2, a1, a2)
    if ftype == HIGH_SHELF:
        if gain_db >= 0.0:
            iv = 1.0 / V
            ks = K / (math.sqrt(V) * q)
            norm = iv + ks + K2
            b0 = (K / q + 1.0 + K2) / norm
            b1 = ((1.0 - K2) * -2.0) / norm
            b2 = (K2 + (1.0 - K / q)) / norm
            a1 = ((iv - K2) * 2.0) / norm
            a2 = -((iv - ks) + K2) / norm
        else:
            kq = K / q
            norm = kq + 1.0 + K2
            iv = 1.0 / V
            ks = K / (math.sqrt(V) * q)
            b0 = (iv + ks + K2) / norm
            b1 = ((iv - K2) * -2.0) / norm
            b2 = (K2 + (iv - ks)) / norm
            a1 = ((1.0 - K2) * 2.0) / norm
            a2 = -((1.0 - kq) + K2) / norm
        return Biquad(b0, b1, b2, a1, a2)
    if ftype == HPF2:
        norm = K / q + 1.0 + K2
        g = 10.0 ** (gain_db / 20.0)
        b0 = g / norm
        a1 = ((1.0 - K2) + (1.0 - K2)) / norm
        a2 = -((1.0 - K / q) + K2) / norm
        return Biquad(b0, b0 * -2.0, b0, a1, a2)
    raise ValueError(f"unsupported filter type {ftype:#x}")


def _q16(c: float) -> float:
    return (float(math.floor(c * P15 * SCALE + 0.5)) / P15) / SCALE


def _compensate(ftype: int, bq: Biquad) -> Biquad:
    """16-битов режим: квантуване и корекция на b1, за да е точно DC усилването."""
    b0, b1, b2, a1, a2 = (_q16(x) for x in (bq.b0, bq.b1, bq.b2, bq.a1, bq.a2))
    if ftype in (PEAK, HIGH_SHELF):
        target_one = True
        rest = b0 + a1 + b2 + a2
    elif ftype == HPF2:
        target_one = False
        rest = b0 + b2
    else:
        return Biquad(b0, b1, b2, a1, a2)
    off = -1.0 if target_one else 0.0
    best, best_sum = b1, b1 + rest
    k = int(math.floor(P15 * b1 * SCALE))
    for i in range(1, 10):
        for cand_i in (k + i, k - i):
            c = (float(cand_i) / P15) / SCALE
            if -P15 <= c < P15 and abs(rest + c + off) < abs(best_sum + off):
                best, best_sum = c, rest + c
    return Biquad(b0, best, b2, a1, a2)


def _w16(c: float) -> int:
    if c == 0.0:
        return 0
    v = math.floor(c * SCALE * P15)
    return int(v) & 0xFFFF if -P15 <= v < P15 else 0xFFFF


def _w28(c: float) -> tuple[int, int]:
    if c == 0.0:
        return 0, 0
    v = math.floor(c * SCALE * P27 + 0.5)
    if not -P27 <= v < P27:
        return 0xFFFF, 0xFFFF
    v = int(v) & 0xFFFFFFFF
    return (v >> 12) & 0xFFFF, v & 0xFFF


def biquad_words(ftype: int, bq: Biquad, precision28: bool) -> tuple[int, ...]:
    coefs = (bq.b0, bq.b1, bq.b2, bq.a1, bq.a2)
    if precision28:
        out: list[int] = []
        for c in coefs:
            out.extend(_w28(c))
        return tuple(out)
    bq = _compensate(ftype, bq)
    return tuple(_w16(c) for c in (bq.b0, bq.b1, bq.b2, bq.a1, bq.a2))


def eq_band_words(band: str, ftype: int, freq: float, gain: float, q: float) -> tuple[int, ...]:
    f, _ = snap(freq, FREQS)
    g, _ = snap(gain, GAINS)
    qq = snap(q, QS)[0] if ftype == PEAK else HPF_Q
    return biquad_words(ftype, design(ftype, f, g, qq), PRECISION_28[band])


def eq_band_write(ch: int, band: str, ftype: int, freq: float, gain: float, q: float) -> DspWrite:
    return DspWrite(EQ_ADDR[ch][BANDS.index(band)], eq_band_words(band, ftype, freq, gain, q))


def hpf_words(freq: float) -> tuple[int, ...]:
    f, i = snap(freq, FREQS)
    if i > HPF_MAX_INDEX:
        f = float(FREQS[HPF_MAX_INDEX])
    return biquad_words(HPF2, design(HPF2, f, 0.0, HPF_Q), True)


def hpf_write(ch: int, freq: float) -> DspWrite:
    return DspWrite(HPF_ADDR[ch], hpf_words(freq))


# ---------------------------------------------------------------------------
# Компресор (DRC)
# ---------------------------------------------------------------------------
RATIOS = (1.0, 1.1, 1.3, 1.5, 1.7, 2.0, 2.5, 3.0, 3.5, 4.0, 5.0, 6.0, 8.0, 10.0, 20.0, math.inf)
RELEASES = (
    0.241, 5, 11, 16, 21, 27, 32, 37, 43, 48, 53, 59, 64, 69, 75, 80, 85, 91, 96, 101, 107, 112, 117,
    123, 128, 133, 139, 144, 149, 155, 160, 165, 171, 176, 187, 197, 208, 219, 229, 240, 251, 261, 272,
    283, 293, 304, 315, 325, 336, 347, 368, 389, 411, 432, 453, 475, 496, 517, 539, 560, 581, 603, 624,
    645, 667, 688, 730, 773, 816, 858, 901, 944, 986, 1030, 1070, 1110, 1160, 1200, 1240, 1290, 1330,
    1370, 1460, 1540, 1630, 1710, 1800, 1880, 1970, 2050, 2140, 2220, 2310, 2390, 2480, 2570, 2650,
    2740, 2910, 3080, 3250, 3420, 3590, 3760, 3930, 4100, 4270, 4440, 4610, 4780, 4950, 5120, 5300,
    5470, 5810, 6150, 6490, 6830, 7170, 7510, 7850, 8200, 8540, 8880, 9220, 9560, 9900, 10200, 10600,
    10900, 11600, 12300, 13000, 13700, 14300, 15000, 15800,
)
THR_RANGE = (-90, 0)
GAIN_RANGE = (-74.7, 18.0)
ATK_RANGE = (0, 100)
_HOLD = 1
_INPUT_SHIFT = 0
_BIG = 1.7976931348623157e308


def _fix(x: float) -> float:
    return float(math.trunc(x))


def _fix16(x: float) -> int:
    v = math.floor(x * 32768.0 + 0.5)
    if v >= 32768.0:
        return 0x7FFF
    if v < -32768.0:
        return 0x8000
    return int(v) & 0xFFFF


def _fix16e(x: float) -> int:
    v = math.floor(x * 32768.0 + 0.5)
    if v == 0.0:
        return 0
    if v == 32768.0:
        return 0x7FFF
    if v < -32768.0 or v > 32768.0:
        return 0x0000
    return int(v) & 0xFFFF


def _fix28(x: float) -> int:
    v = math.floor(x * 134217728.0 + 0.5)
    if v >= 134217728.0:
        return 0x7FFFFFF
    if v < -134217728.0:
        return 0x8000000
    return int(v) & 0xFFFFFFFF


def _half_away(x: float) -> int:
    return int(x + (0.5 if x >= 0 else -0.5))


def _snap_step(v: float, rng, step: float) -> float:
    lo, hi = rng
    if v < lo or v > hi:
        return lo if v < lo else hi
    i = _half_away(v * 100.0)
    s = _half_away(step * 100.0)
    if (i % s == 0) if i >= 0 else ((-i) % s == 0):
        return v
    a = abs(i)
    r = s if (a % s) - (s >> 1) >= 0 else 0
    a = (r - a % s) + a
    return (a if i >= 0 else -a) / 100.0


def comp_words(threshold: float, ratio: float, gain: float, attack: float, release: float) -> list[int]:
    """11-те думи на компресора (индекси 0..10)."""
    thr = int(_snap_step(float(_half_away(threshold)), THR_RANGE, 1.0))
    ratio = _BIG if ratio > 20.0 else snap(ratio, RATIOS[:-1])[0]
    gain = _snap_step(gain, GAIN_RANGE, 0.1)
    atk = min(int(_snap_step(float(_half_away(attack)), ATK_RANGE, 1.0)), 100)
    release = min(snap(release, RELEASES)[0], 15800.0)
    if gain != 0.0 and ratio == 1.0:
        gain = 0.0
    r = _fix((1.0 / ratio) * 10000.0) / 10000.0
    w2 = _fix16(r * 0.5)
    gain = _fix(gain * 100.0) / 100.0
    d13 = _fix(float(_INPUT_SHIFT) * 6.02 * (1.0 - r) + (r - 1.0) * float(thr))
    w0 = _fix16e(10.0 ** (d13 / -20.0))
    if r == 1.0 and gain != 0.0:
        gain = 0.0
    d11 = _fix((1.0 - r) * float(_INPUT_SHIFT) * 6.02 + ((r - 1.0) * float(thr) - gain))
    w1 = _fix16e(10.0 ** (d11 / -20.0))
    rel = _fix(release * 1000.0) / 1000.0
    c = 65535.0 if rel == 0.241 else 15.812174479166666 / (rel * 0.001)
    w3 = int(round(c)) & 0xFFFF
    w4 = int(round((float(_HOLD) * 1000.0) / 167.0)) & 0xFFFF
    if atk == 0:
        w5, w6, w7, w8, w9, w10 = 0x4000, 0, 0, 0, 0, 0
    else:
        fc = _fix(1.0 / ((float(atk) / 1000.0) * 6.28318530717958))
        k = math.tan(fc * 6.28318530717958 * 2.0833333333333333e-05 * 0.5)
        u6 = _fix28((k / (k + 1.0)) * 0.5)
        u7 = _fix28(((1.0 - k) / (k + 1.0)) * 0.5)
        w5 = (u6 >> 12) & 0xFFFF
        w6 = u6 & 0xFFF
        w7, w8 = w5, w6
        w9 = (u7 >> 12) & 0xFFFF
        w10 = u7 & 0xFFF
    return [w0, w1, w2, w3, w4, w5, w6, w7, w8, w9, w10]


def comp_makeup_db(threshold, ratio, gain) -> float:
    """Ефективното усилване под прага (миксерът го прилага през 1 dB).

    Проверено с нивомера на компресора: +1.7 dB -> +2.0, +7.7 -> +8.0, -10 -> -10.0.
    """
    w = comp_words(threshold, ratio, gain, 1, 100)
    if not w[0] or not w[1]:
        return 0.0
    return 20.0 * math.log10(w[1] / w[0])


def comp_curve(in_db: float, threshold: float, ratio: float, makeup: float) -> float:
    """Статична характеристика (твърдо коляно): изходно ниво за дадено входно, dB."""
    if in_db <= threshold:
        return in_db + makeup
    r = 0.0 if math.isinf(ratio) else 1.0 / ratio
    return threshold + (in_db - threshold) * r + makeup


def comp_writes(ch: int, threshold, ratio, gain, attack, release) -> list[DspWrite]:
    w = comp_words(threshold, ratio, gain, attack, release)
    b = COMP_BASE[ch]
    return [DspWrite(b, tuple(w[0:3])), DspWrite(b + 5, tuple(w[5:11])), DspWrite(b + 3, (w[3],))]


# ---------------------------------------------------------------------------
# Нива и баланс (Q2.14, 0x4000 = 0 dB)
# ---------------------------------------------------------------------------
def _f32(x: float) -> float:
    return struct.unpack("<f", struct.pack("<f", x))[0]


def pan_left_gain(pan: int) -> float:
    i = int(pan) + 63
    if not 0 <= i <= 126:
        raise ValueError("pan out of range -63..63")
    return 0.0 if i == 126 else _f32(math.sqrt(2.0) * math.cos(math.pi / 2 * i / 126))


def gain_word(lin: float) -> int:
    v = int(lin * 16384.0)
    return v if 0 <= v < 0x8000 else 0xFFFF


def pan_words(pan: int) -> tuple[int, int]:
    p = int(round(pan))
    return gain_word(pan_left_gain(p)), gain_word(pan_left_gain(-p))


_SEGMENTS = ((-1.7976931348623156e306, 1, 0.0), (-13800.0, 14, 300.0), (-9600.0, 18, 100.0),
             (-7800.0, 190, 20.0), (-4000.0, 200, 10.0), (-2000.0, 401, 5.0))


def _build_table() -> tuple[float, ...]:
    out = []
    for start, count, step in _SEGMENTS:
        v = start
        for _ in range(count):
            out.append(v / 100.0)
            v += step
    return tuple(out)


FADER_TABLE = _build_table()   # 824 стойности, първата е „-inf“


def snap_db(db: float) -> float:
    return snap(db, FADER_TABLE)[0]


def level_word(db: float) -> int:
    if db <= FADER_TABLE[0] or db == -math.inf:
        return 0
    if db > 0.0:
        return 0xFFFF
    return int(10.0 ** (db / 20.0) * 16384.0)


def level_words(name: str, db: float) -> tuple[int, ...]:
    w = level_word(snap_db(min(db, 0.0)))
    return (w, w) if name == "Rev.Dry/Wet" else (w,)


# ---------------------------------------------------------------------------
# Защита: какво изобщо може да се записва
# ---------------------------------------------------------------------------
_ALLOWED: dict[int, int] = {}
for _a in (0x4B, 0x66, 0x15, 0x21):
    _ALLOWED[_a] = 10
for _a in (0x55, 0x5A, 0x5F, 0x70, 0x75, 0x7A):
    _ALLOWED[_a] = 5
for _b in COMP_BASE.values():
    _ALLOWED[_b] = 3
    _ALLOWED[_b + 3] = 1
    _ALLOWED[_b + 5] = 6
for _a in SWITCH_ADDR.values():
    _ALLOWED[_a] = 2
for _n, _a in LEVEL_ADDR.items():
    _ALLOWED[_a] = 2 if _n in ("Pan1", "Pan2", "Rev.Dry/Wet") else 1
LEVEL_ADDRS = frozenset(LEVEL_ADDR.values()) | frozenset(SWITCH_ADDR.values())

# Блокове на реверберацията и AMP SIM. Записват се само стойности, прочетени от миксера
# или записани от официалния софтуер (ag03ctl/data/recorded.json), никога изчислени.
REV_BLOCKS = {0x210: 6, 0x216: 8, 0x21e: 8, 0x226: 8, 0x22e: 6, 0x234: 6, 0x23a: 6, 0x240: 6,
              0x246: 3, 0x249: 3, 0x256: 1, 0x257: 10, 0x261: 8, 0x269: 8, 0x271: 8, 0x279: 8, 0x281: 8}
AMP_BLOCKS = {0x089: 3, 0x08c: 6, 0x097: 8, 0x09f: 9, 0x0a8: 1, 0x0ae: 4, 0x0c5: 1, 0x0e0: 1}
_ALLOWED.update(REV_BLOCKS)
_ALLOWED.update(AMP_BLOCKS)


class SafetyError(RuntimeError):
    pass


def check(write: DspWrite) -> None:
    a = f"{write.address:#05x}"
    n = _ALLOWED.get(write.address)
    if n is None:
        raise SafetyError(_("Address {address} is not on the allow list", address=a))
    if len(write.words) != n:
        raise SafetyError(_("{address}: expected {expected} words, got {count}",
                            address=a, expected=n, count=len(write.words)))
    for w in write.words:
        if not 0 <= w <= 0xFFFF:
            raise SafetyError(_("{address}: invalid word {word}", address=a, word=w))
    if write.address in LEVEL_ADDRS and any(w > 0x5A82 for w in write.words):
        raise SafetyError(_("{address}: gain above +3 dB", address=a))
