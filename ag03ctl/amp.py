"""Копчетата на AMP SIM (CH2, китарният вход): стойност -> DSP думи и обратно.

Формулите на усилвателя не са известни, затова тук са точните думи, които официалният
AG Controller 1.0.4 записва за всяка стъпка на всяко копче (data/amp-knobs.json), а за BASS и
MIDDLE, които си делят блоковете на тон стека, за всяка двойка стойности (data/amp-bass-middle.u16).
Записани са на AG03 MK1 (FW V1.10) на 23.12.2026 и са сверени с трите пресета за китара.

Стойностите на копчетата са от 0 до 10 през 0,1, както в интерфейса. Таблиците на миксера са
със 101 стъпки (0–100), PRESENCE – със 79 (0–78, толкова има и плъзгачът на AG Controller),
а OUTPUT – със 128 (0–127); стойността се закръгля до най-близката стъпка.

Блокове: 0x089 HIGH/LOW, 0x08c GAIN, 0x0a8 MASTER, 0x0c5 OUTPUT, 0x0ae + 0x0e0 PRESENCE,
0x097 и думи 0, 1, 4, 5, 6 на 0x09f – BASS и MIDDLE, думи 7–8 на 0x09f – TREBLE.
"""
from __future__ import annotations

import json
import struct
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).parent / "data"
KNOBS = ("gain", "bass", "middle", "treble", "presence", "master", "output")
_BM_WORDS_09F = (0, 1, 4, 5, 6)          # думите на 0x09f, които зависят от BASS и MIDDLE


@lru_cache(maxsize=1)
def tables() -> dict:
    return json.loads((DATA / "amp-knobs.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _grid() -> list[list[tuple[int, ...]]] | None:
    """[middle][bass] -> 13 думи: 0x097 (8), после думи 0, 1, 4, 5, 6 на 0x09f; None без файла."""
    t = tables()["bass_middle"]
    try:
        raw = (DATA / t["file"]).read_bytes()
    except OSError:
        return None
    nm, nb, nw = t["shape"]
    if len(raw) != nm * nb * nw * 2:
        raise ValueError(f"amp-bass-middle.u16: {len(raw)} байта, очакват се {nm * nb * nw * 2}")
    flat = struct.unpack(f"<{nm * nb * nw}H", raw)
    return [[flat[(m * nb + b) * nw:(m * nb + b + 1) * nw] for b in range(nb)] for m in range(nm)]


@lru_cache(maxsize=1)
def _reverse() -> dict:
    """Обратни таблици: думи -> стъпка (за разпознаване на текущите стойности от паметта)."""
    t = tables()
    rev = {k: {tuple(w): i for i, w in reversed(list(enumerate(t[k]["values"])))}
           for k in ("gain", "master", "treble", "output")}
    p = t["presence"]["blocks"]
    rev["presence"] = {(tuple(a), tuple(b)): i
                       for i, (a, b) in reversed(list(enumerate(zip(p["0x0ae"], p["0x0e0"]))))}
    rev["bass_middle"] = {w: (m, b) for m, row in enumerate(_grid() or []) for b, w in enumerate(row)}
    return rev


def steps(knob: str) -> int:
    """Броят стъпки на копчето в миксера (101; PRESENCE 79; OUTPUT 128)."""
    t = tables()
    if knob in ("bass", "middle"):
        return t["bass_middle"]["shape"][0 if knob == "middle" else 1]
    if knob == "presence":
        return len(t["presence"]["blocks"]["0x0ae"])
    return len(t[knob]["values"])


def to_step(knob: str, value: float) -> int:
    n = steps(knob)
    v = max(0.0, min(10.0, float(value)))
    return int(round(v * (n - 1) / 10.0))


def to_value(knob: str, step: int) -> float:
    return round(step * 10.0 / (steps(knob) - 1), 1)


def snap(knob: str, value: float) -> float:
    """Стойността, която миксерът реално ще ползва (най-близката стъпка)."""
    return to_value(knob, to_step(knob, value))


def decode(raw: dict) -> dict:
    """Стойностите на копчетата и HIGH/LOW от блоковете в паметта; None, ако блокът не е познат."""
    t, rev = tables(), _reverse()
    out: dict = {}
    hl = raw.get("0x089")
    out["high"] = True if hl == t["high_low"]["high"] else False if hl == t["high_low"]["low"] else None
    for k, addr, sl in (("gain", "0x08c", None), ("master", "0x0a8", None), ("output", "0x0c5", None),
                        ("treble", "0x09f", slice(7, 9))):
        w = raw.get(addr)
        i = rev[k].get(tuple(w if sl is None else w[sl])) if w else None
        out[k] = None if i is None else to_value(k, i)
    a, b = raw.get("0x0ae"), raw.get("0x0e0")
    i = rev["presence"].get((tuple(a), tuple(b))) if a and b else None
    out["presence"] = None if i is None else to_value("presence", i)
    w97, w9f = raw.get("0x097"), raw.get("0x09f")
    mb = rev["bass_middle"].get(tuple(w97) + tuple(w9f[i] for i in _BM_WORDS_09F)) if w97 and w9f else None
    out["middle"] = None if mb is None else to_value("middle", mb[0])
    out["bass"] = None if mb is None else to_value("bass", mb[1])
    return out


def apply(raw: dict, knobs: dict) -> None:
    """Записва в raw (блоковете на усилвателя) думите за дадените копчета и HIGH/LOW.

    Липсващо или None копче не променя своите думи. BASS и MIDDLE се задават само заедно.
    """
    t = tables()
    if knobs.get("high") is not None:
        raw["0x089"] = list(t["high_low"]["high" if knobs["high"] else "low"])
    for k, addr in (("gain", "0x08c"), ("master", "0x0a8"), ("output", "0x0c5")):
        if knobs.get(k) is not None:
            raw[addr] = list(t[k]["values"][to_step(k, knobs[k])])
    if knobs.get("presence") is not None:
        i = to_step("presence", knobs["presence"])
        p = t["presence"]["blocks"]
        raw["0x0ae"], raw["0x0e0"] = list(p["0x0ae"][i]), list(p["0x0e0"][i])
    w9f = list(raw.get("0x09f") or [0] * 9)
    for pos, word in t["bass_middle"]["0x09f_fixed"].items():
        w9f[int(pos)] = word
    if knobs.get("treble") is not None:
        w9f[7:9] = t["treble"]["values"][to_step("treble", knobs["treble"])]
    if knobs.get("bass") is not None and knobs.get("middle") is not None and _grid() is not None:
        w = _grid()[to_step("middle", knobs["middle"])][to_step("bass", knobs["bass"])]
        raw["0x097"] = list(w[:8])
        for pos, word in zip(_BM_WORDS_09F, w[8:]):
            w9f[pos] = word
    raw["0x09f"] = w9f
