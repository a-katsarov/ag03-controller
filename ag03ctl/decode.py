"""Обратно декодиране: DSP думи от миксера -> човешки стойности.

Всеки резултат се проверява, като стойностите се кодират обратно и се сравняват
побитово с прочетените думи. Ако няма точно съвпадение, се връща най-близкото
приближение с exact=False.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from . import dsp

SWITCH_NAMES = {(0x0000, 0x4000): True, (0x4000, 0x0000): False}


def _s16(w: int) -> int:
    return w - 0x10000 if w & 0x8000 else w


def _coefs(words: tuple[int, ...], precision28: bool) -> list[float]:
    if precision28:
        out = []
        for i in range(0, 10, 2):
            v = (words[i] << 12) | (words[i + 1] & 0xFFF)
            if v & 0x8000000:
                v -= 0x10000000
            out.append(v / (dsp.P27 * dsp.SCALE))
        return out
    return [_s16(w) / (dsp.P15 * dsp.SCALE) for w in words]


def _idx_near(value: float, table) -> int:
    return dsp.snap(value, table)[1]


def _around(i: int, n: int, r: int = 2):
    return range(max(0, i - r), min(n, i + r + 1))


@dataclass
class Band:
    type: int
    freq: float
    gain: float
    q: float
    exact: bool


def _peak_estimate(c: list[float]) -> tuple[float, float, float] | None:
    b0, _b1, _b2, a1, a2 = c
    d1, d2 = -a1, -a2
    den = 1.0 - d1 + d2
    if den <= 0:
        return None
    k2 = (1.0 + d1 + d2) / den
    if k2 <= 0:
        return None
    norm = 4.0 / den
    k = math.sqrt(k2)
    kq_den = norm - 1.0 - k2
    kq_num = b0 * norm - 1.0 - k2
    if kq_den <= 0 or kq_num <= 0:
        return None
    ratio = kq_num / kq_den
    if ratio >= 1.0:
        q = k / kq_den
    else:
        q = k / kq_num
    f = math.atan(k) * dsp.FS / math.pi
    return f, 20.0 * math.log10(ratio), q


def _shelf_estimate(ftype: int, c: list[float]) -> float | None:
    b0, b1, b2, a1, a2 = c
    if ftype == dsp.LOW_SHELF:
        num, den = b0 + b1 + b2, 1.0 - a1 - a2
    else:
        num, den = b0 - b1 + b2, 1.0 + a1 - a2
    if den == 0 or num <= 0 or den < 0:
        return None
    return 20.0 * math.log10(num / den)


def decode_band(band: str, words: tuple[int, ...]) -> Band | None:
    prec = dsp.PRECISION_28[band]
    c = _coefs(words, prec)
    best: Band | None = None
    for ftype in dsp.BAND_TYPES[band]:
        if ftype == dsp.PEAK:
            est = _peak_estimate(c)
            if not est:
                continue
            f, g, q = est
            fi, gi, qi = _idx_near(f, dsp.FREQS), _idx_near(g, dsp.GAINS), _idx_near(q, dsp.QS)
            if best is None:
                best = Band(ftype, dsp.FREQS[fi], dsp.GAINS[gi], dsp.QS[qi], False)
            for a in _around(fi, len(dsp.FREQS)):
                for b in _around(gi, len(dsp.GAINS)):
                    for cq in _around(qi, len(dsp.QS)):
                        fr, ga, qq = dsp.FREQS[a], dsp.GAINS[b], dsp.QS[cq]
                        if dsp.eq_band_words(band, ftype, fr, ga, qq) == words:
                            return Band(ftype, float(fr), ga, qq, True)
        else:
            g = _shelf_estimate(ftype, c)
            if g is None:
                continue
            gi = _idx_near(g, dsp.GAINS)
            for b in _around(gi, len(dsp.GAINS), 1):
                for fr in dsp.FREQS:
                    if dsp.eq_band_words(band, ftype, fr, dsp.GAINS[b], 0.7) == words:
                        return Band(ftype, float(fr), dsp.GAINS[b], 0.7, True)
    return best


def decode_hpf(words: tuple[int, ...]) -> tuple[float, bool]:
    for f in dsp.FREQS[:dsp.HPF_MAX_INDEX + 1]:
        if dsp.hpf_words(f) == words:
            return float(f), True
    return 80.0, False


@dataclass
class Comp:
    threshold: int
    ratio: float
    gain: float
    attack: int
    release: float
    exact: bool


def decode_comp(w: list[int]) -> Comp:
    """w = 11 думи на компресора (индекси 0..10)."""
    ratio = 1.0
    for r in dsp.RATIOS:
        if dsp.comp_words(0, r, 0, 1, 100)[2] == w[2]:
            ratio = r
            break
    rr = 0.0 if math.isinf(ratio) else math.trunc((1.0 / ratio) * 10000.0) / 10000.0
    thr = 0
    if rr != 1.0 and w[0]:
        d13 = -20.0 * math.log10(w[0] / 32768.0)
        thr = int(round(d13 / (rr - 1.0)))
    gain = 0.0
    if w[1]:
        d11 = -20.0 * math.log10(w[1] / 32768.0)
        gain = round((rr - 1.0) * thr - d11, 1)
    release = 100.0
    for rel in dsp.RELEASES:
        if dsp.comp_words(0, 2.0, 0, 1, rel)[3] == w[3]:
            release = float(rel)
            break
    attack = 1
    for atk in range(0, 101):
        if dsp.comp_words(0, 2.0, 0, atk, 100)[5:11] == w[5:11]:
            attack = atk
            break
    for t in range(thr - 2, thr + 3):
        if not -90 <= t <= 0:
            continue
        for gi in range(-6, 7):
            g = round(gain + gi * 0.1, 1)
            if dsp.comp_words(t, ratio, g, attack, release) == w:
                return Comp(t, ratio, g, attack, release, True)
    return Comp(max(-90, min(0, thr)), ratio, gain, attack, release, False)


def decode_level(word: int) -> tuple[float, bool]:
    if word == 0:
        return -math.inf, True
    db = 20.0 * math.log10(word / 16384.0)
    i = dsp.snap(db, dsp.FADER_TABLE)[1]
    for j in _around(i, len(dsp.FADER_TABLE), 3):
        if dsp.level_word(dsp.FADER_TABLE[j]) == word:
            return dsp.FADER_TABLE[j], True
    return round(db, 2), False


def decode_pan(words: tuple[int, int]) -> tuple[int, bool]:
    for p in range(-63, 64):
        if dsp.pan_words(p) == tuple(words):
            return p, True
    return 0, False


def decode_switch(words: tuple[int, int]) -> bool | None:
    return SWITCH_NAMES.get(tuple(words))


def decode_all(mem: dict[int, int]) -> dict:
    """mem: адрес -> дума (поне 0x000..0x29F). Връща речник със стойности по канали."""
    def at(a: int, n: int) -> tuple[int, ...]:
        return tuple(mem[a + i] for i in range(n))

    out: dict = {"exact": True}
    for ch in (1, 2):
        chd: dict = {}
        f, ok = decode_hpf(at(dsp.HPF_ADDR[ch], 10))
        chd["hpf"] = {"freq": f, "on": decode_switch(at(dsp.SWITCH_ADDR[("HPF", ch)], 2))}
        out["exact"] &= ok
        b = dsp.COMP_BASE[ch]
        cw = list(at(b, 3)) + list(at(b + 3, 2)) + list(at(b + 5, 6))
        c = decode_comp(cw)
        out["exact"] &= c.exact
        chd["comp"] = {"threshold": c.threshold, "ratio": c.ratio, "gain": c.gain,
                       "attack": c.attack, "release": c.release,
                       "on": decode_switch(at(dsp.SWITCH_ADDR[("Comp", ch)], 2))}
        bands = {}
        for band, addr in zip(dsp.BANDS, dsp.EQ_ADDR[ch]):
            n = 10 if dsp.PRECISION_28[band] else 5
            bd = decode_band(band, at(addr, n))
            if bd is None:
                bd = Band(dsp.PEAK, 1000.0, 0.0, 1.0, False)
            out["exact"] &= bd.exact
            bands[band] = {"type": bd.type, "freq": bd.freq, "gain": bd.gain, "q": bd.q}
        chd["eq"] = {"on": decode_switch(at(dsp.SWITCH_ADDR[("EQ", ch)], 2)), "bands": bands}
        pan, ok = decode_pan(at(dsp.LEVEL_ADDR[f"Pan{ch}"], 2))
        out["exact"] &= ok
        chd["pan"] = pan
        lvl, ok = decode_level(mem[dsp.LEVEL_ADDR[f"CH{ch}.OutputLevel"]])
        out["exact"] &= ok
        chd["out_level"] = lvl
        snd, ok = decode_level(mem[dsp.LEVEL_ADDR[f"FXSend{ch}"]])
        out["exact"] &= ok
        chd["fx_send"] = snd
        out[f"ch{ch}"] = chd
    rl, ok1 = decode_level(mem[dsp.LEVEL_ADDR["Rev.OutputLevel"]])
    dw, ok2 = decode_level(mem[dsp.LEVEL_ADDR["Rev.Dry/Wet"]])
    out["exact"] &= ok1 and ok2
    out["reverb"] = {"out_level": rl, "dry_wet": dw}
    return out
