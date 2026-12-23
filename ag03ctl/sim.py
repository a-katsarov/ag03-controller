"""Демо режим: симулиран AG03, за да се разглежда програмата без миксер.

SimDevice наследява device.Device и подменя само връзката: вместо в USB-MIDI порта
SysEx заявките отиват в симулация, която отговаря от DSP памет в речник. Затова
четенето на паметта, dsp.check() при запис, бутоните и разборът на кадрите с нивата
(device.parse_status) минават през същия код като с истинския миксер.

Паметта започва от data/demo-dump.json (фабричните настройки на AG03 MK1, FW V1.10).
Нивата са правдоподобни, а не модел на DSP-то: микрофонът „говори“, китарата се дрънка
на всеки 2–3 s, а компресорът, нивата, балансът и ефектът следват настройките в паметта.
"""

from __future__ import annotations

import json
import math
import os
import random
import sys
import threading
import time
from collections import deque
from pathlib import Path

from . import decode, dsp, model
from . import protocol as P
from .device import SWITCHES, TO_PC_NAMES, Device, DeviceError
from .i18n import _

DEMO_DUMP = Path(__file__).parent / "data" / "demo-dump.json"
STORE_NAME = "memory.json"        # паметта на симулацията между стартиранията (в model.DEMO_DIR)

# Хардуерните бутони (1-TOUCH DSP) миксерът отразява в DSP паметта като блокове
# [bypass, effect]: вкл. = (0, 0x4000), изкл. = (0x4000, 0) – както dsp.SW_ON/SW_OFF.
HW_SWITCH_ADDR = {"ch1_compeq": 0x205, "ch2_ampsim": 0x207, "ch1_fx": 0x20B, "ch2_fx": 0x20D}

FRAME_RATE = 50.0                 # кадри с нива в секунда
FRAME_DT = 1.0 / FRAME_RATE
MAX_READ = 10                     # при повече думи наведнъж истинският миксер връща грешка 0xFF
STATUS_BYTE1 = 0x00
STATUS_TAIL0 = 0x08               # байтът преди байта на състоянието, както го праща AG03
DECODE_EVERY = 0.1                # след запис параметрите се декодират отново най-много 10 пъти/s
SAVE_EVERY = 1.0                  # паметта се записва във файла най-много веднъж в секунда
FX_WET_DB = -6.0                  # опашката на ефекта е по-тиха от изпратения сигнал
DEFAULT_REV_TIME = 2.0            # s, когато типът реверберация няма известно време


def open_device() -> Device:
    """Истинският миксер или симулацията в демо режим (--demo или AG03CTL_DEMO=1)."""
    if model.demo_enabled():
        return SimDevice(store=model.DEMO_DIR / STORE_NAME)
    return Device()


# ---------------------------------------------------------------------------
# Помощни
# ---------------------------------------------------------------------------
def _lin(db: float) -> float:
    return 0.0 if db == -math.inf else 10.0 ** (db / 20.0)


def _meter_word(lin: float) -> int:
    """Линейно ниво (1.0 = 0 dBFS) -> дума на нивомера (32767 = 0 dBFS)."""
    return max(0, min(32767, int(round(32767.0 * lin))))


def _gain_word(db: float) -> int:
    """Усилване на компресора, dB -> дума в потока (4096 = 0 dB)."""
    return max(1, min(0xFFFF, int(round(4096.0 * _lin(db)))))


def _u16(data: bytes, off: int) -> int:
    return int.from_bytes(data[off:off + 2], "little")


# ---------------------------------------------------------------------------
# Входни сигнали
# ---------------------------------------------------------------------------
class _Speech:
    """Реч: фрази от срички с пик −20…−6 dBFS, между фразите пауза около −70 dBFS."""
    FLOOR = -70.0

    def __init__(self, rng: random.Random, start: float = 0.2):
        self.rng = rng
        self.syl: deque = deque()     # (начало, край, пик dB)
        self.until = start            # докъде са планирани сричките
        self.left = 0                 # оставащи срички във фразата
        self.loud = -12.0             # сила на текущата фраза

    def _plan(self, t: float) -> None:
        r = self.rng
        while self.until < t + 0.5:
            if self.left <= 0:
                self.until += r.uniform(0.4, 1.6)        # пауза между фразите
                self.left = r.randint(3, 12)
                self.loud = r.uniform(-15.0, -9.0)
            start = self.until + r.uniform(0.03, 0.12)   # кратка пауза между сричките
            dur = r.uniform(0.12, 0.32)
            peak = max(-20.0, min(-6.0, self.loud + r.uniform(-5.0, 4.0)))
            self.syl.append((start, start + dur, peak))
            self.until = start + dur
            self.left -= 1

    def level(self, t: float) -> float:
        self._plan(t)
        while self.syl and self.syl[0][1] <= t:
            self.syl.popleft()
        db = self.FLOOR + self.rng.uniform(-2.0, 2.0)
        if self.syl and self.syl[0][0] <= t:
            s, e, peak = self.syl[0]
            env = math.sin(math.pi * (t - s) / (e - s)) ** 0.6
            if env > 0:
                db = max(db, peak + 20.0 * math.log10(env))
        return db


class _Guitar:
    """Китара: акорд на всеки 2–3 s от около −10 dBFS, после експоненциално затихване."""
    FLOOR = -72.0
    DECAY = 14.0                      # dB/s (експоненциално затихване = права линия в dB)

    def __init__(self, rng: random.Random, start: float = 0.5):
        self.rng = rng
        self.next = start
        self.hit = -math.inf
        self.peak = -10.0

    def level(self, t: float) -> float:
        r = self.rng
        if t >= self.next:
            self.hit = t
            self.peak = r.uniform(-12.0, -8.0)
            self.next = t + r.uniform(2.0, 3.0)
        db = self.peak - self.DECAY * (t - self.hit) + r.uniform(-0.5, 0.5)
        return max(db, self.FLOOR + r.uniform(-1.0, 1.0))


# ---------------------------------------------------------------------------
# Симулиран миксер
# ---------------------------------------------------------------------------
class SimDevice(Device):
    """Симулиран AG03 със същите методи като Device и още set_panel() и force_input().

    store: JSON файл, в който паметта се пази между стартиранията (както миксерът пази
    настройките си). None – винаги започва от фабричната памет.
    Методите на Device се викат от една нишка, както при истинския миксер;
    set_panel() и force_input() могат да се викат от всяка нишка.
    """

    def __init__(self, store: str | os.PathLike | None = None):
        # Device.__init__ не се вика: той отваря MIDI порта.
        dump = json.loads(DEMO_DUMP.read_text())
        self._model_text = dump.get("model", "AG03")
        self._fw_text = dump.get("fw", "V1.10")
        self.usbid = "0499:170d"
        self.path = _("demo")
        self.fd = None
        self._buf = bytearray()
        self._seq = 1
        self.model = None
        self.on_status = None
        self.mem: dict[int, int] = {int(k, 16): int(v) for k, v in dump["words"].items()}
        self._store = Path(store) if store is not None else None
        self._load_store()

        self._lock = threading.RLock()
        self._out: list[bytes] = []        # отговори, които чакат да бъдат прочетени
        self._closed = False
        self._streaming = False
        self._next_frame = 0.0
        self._to_pc = 3
        self._monitor_mute = False
        self._latched_bits: int | None = None   # байтът с бутоните от последното пускане на потока
        self._forced: dict[int, float | None] = {1: None, 2: None}
        self._params: dict | None = None
        self._params_dirty = True
        self._decoded_at = -math.inf
        self._store_dirty = False
        self._saved_at = time.monotonic()

        self._rng = random.Random()
        self._t = 0.0                      # време на симулацията: +FRAME_DT за всеки кадър
        self._speech = _Speech(self._rng)
        self._guitar = _Guitar(self._rng)
        self._comp_db = {1: 0.0, 2: 0.0}
        self._fx_env = [0.0, 0.0]

    # ---- допълнително спрямо Device -----------------------------------------
    def set_panel(self, to_pc: int | None = None, monitor_mute: bool | None = None) -> None:
        """Симулира механичните превключватели на панела (на истинския миксер са само за четене).

        to_pc: 1 DRY CH1-2G, 2 INPUT MIX, 3 LOOPBACK. None оставя стойността както е.
        """
        if to_pc is not None and to_pc not in TO_PC_NAMES:
            raise ValueError(_("TO PC must be 1, 2 or 3, not {value}", value=repr(to_pc)))
        with self._lock:
            if to_pc is not None:
                self._to_pc = int(to_pc)
            if monitor_mute is not None:
                self._monitor_mute = bool(monitor_mute)

    def force_input(self, ch: int, db: float | None) -> None:
        """За тестове: постоянно входно ниво на канала в dBFS; None връща симулирания сигнал."""
        if ch not in (1, 2):
            raise ValueError(_("The channel must be 1 or 2, not {value}", value=repr(ch)))
        with self._lock:
            self._forced[ch] = None if db is None else float(db)

    # ---- връзка (замества USB-MIDI порта) -----------------------------------
    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._streaming = False
            if self._store_dirty:
                self._save_store()

    def _check_open(self) -> None:
        if self._closed:
            raise DeviceError(_("The demo mixer is closed"), "closed")

    def send_raw(self, data: bytes) -> None:
        with self._lock:
            self._check_open()
            fr = P.parse(bytes(data))
            if fr is None or fr.is_reply:
                return
            reply = self._handle(fr.cmd, fr.data)
            if reply is not None:
                self._out.append(P.build(fr.cmd | P.REPLY_BIT, reply, fr.seq))

    def read_frames(self, timeout: float = 0.0) -> list[bytes]:
        """Чака до timeout и връща готовите кадри: отговорите и кадъра с нивата (50 пъти/s)."""
        deadline = time.monotonic() + timeout
        while True:
            with self._lock:
                self._check_open()
                now = time.monotonic()
                frames: list[bytes] = []
                if self._streaming and now >= self._next_frame:
                    frames.append(self._status_frame())
                    self._next_frame += FRAME_DT
                    if self._next_frame <= now:   # закъснял читател – кадрите не се трупат
                        self._next_frame = now + FRAME_DT
                frames += self._out
                self._out = []
                if self._store_dirty and now - self._saved_at >= SAVE_EVERY:
                    self._save_store()
                wake = min(deadline, self._next_frame) if self._streaming else deadline
            if frames:
                return frames
            now = time.monotonic()
            if now >= deadline:
                return []
            time.sleep(max(0.0, wake - now))

    def _handle(self, cmd: int, data: bytes) -> bytes | None:
        """Данните на отговора; None – непозната команда, миксерът не отговаря."""
        if cmd == P.CMD_INFO:
            text = {0x0010: self._model_text, 0x0011: self._fw_text}.get(_u16(data, 0))
            return b"\xff" if text is None else b"\0\0" + text.encode("ascii") + b"\0"
        if cmd == self.CMD_DSP_READ:
            addr, n = _u16(data, 0), _u16(data, 2) + 1
            if n > MAX_READ or any(a not in self.mem for a in range(addr, addr + n)):
                return b"\xff\0"
            return b"\0\0" + data[2:4] + b"".join(self.mem[a].to_bytes(2, "little")
                                                  for a in range(addr, addr + n))
        if cmd == P.CMD_DSP_WRITE:
            addr, n = _u16(data, 0), _u16(data, 2) + 1
            if len(data) < 4 + 2 * n or any(a not in self.mem for a in range(addr, addr + n)):
                return b"\x01"
            for i in range(n):
                self.mem[addr + i] = _u16(data, 4 + 2 * i)
            self._params_dirty = True
            self._store_dirty = True
            return b"\0"
        if cmd == P.CMD_SWITCH:
            name = {bit: n for n, bit in SWITCHES.items()}.get(data[0]) if len(data) >= 2 else None
            if name is None:
                return b"\x01"
            a = HW_SWITCH_ADDR[name]
            self.mem[a], self.mem[a + 1] = dsp.SW_ON if data[1] else dsp.SW_OFF
            self._store_dirty = True
            return b"\0"
        if cmd == P.CMD_METERS:
            on = data[:1] == b"\x01"
            if on and not self._streaming:
                self._next_frame = time.monotonic()
                # Като истинския AG03 MK1: бутоните се прочитат само при пускане на потока, после
                # кадрите носят същия байт, докато потокът не се спре и пусне отново.
                self._latched_bits = self._live_bits()
            self._streaming = on
            return b"\0"
        return None

    # ---- памет между стартиранията ------------------------------------------
    def _load_store(self) -> None:
        if self._store is None:
            return
        try:
            words = {int(k, 16): int(v) for k, v in json.loads(self._store.read_text())["words"].items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return   # няма запазена памет или е повредена – остава фабричната
        for a, w in words.items():
            if a in self.mem and 0 <= w <= 0xFFFF:
                self.mem[a] = w

    def _save_store(self) -> None:
        self._store_dirty = False
        self._saved_at = time.monotonic()
        if self._store is None:
            return
        data = {"model": self._model_text, "fw": self._fw_text,
                "words": {f"0x{a:03x}": w for a, w in sorted(self.mem.items())}}
        try:
            self._store.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._store.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=0))
            tmp.replace(self._store)
        except OSError as e:
            print("ag03ctl: " + _("the demo mixer memory cannot be saved: {error}", error=e), file=sys.stderr)

    # ---- симулация ------------------------------------------------------------
    def _switch_on(self, name: str) -> bool:
        a = HW_SWITCH_ADDR[name]
        return (self.mem[a], self.mem[a + 1]) == dsp.SW_ON

    def _get_params(self) -> dict:
        if self._params is None or (self._params_dirty and self._t - self._decoded_at >= DECODE_EVERY):
            self._params = self._decode()
            self._params_dirty = False
            self._decoded_at = self._t
        return self._params

    def _decode(self) -> dict:
        st = decode.decode_all(self.mem)
        chs = {}
        for ch in (1, 2):
            c = st[f"ch{ch}"]
            cp = c["comp"]
            chs[ch] = {"comp_on": bool(cp["on"]), "thr": cp["threshold"], "ratio": cp["ratio"],
                       "makeup": dsp.comp_makeup_db(cp["threshold"], cp["ratio"], cp["gain"]),
                       "attack": cp["attack"] / 1000.0, "release": cp["release"] / 1000.0,
                       "out": c["out_level"], "send": c["fx_send"], "pan": c["pan"]}
        raw = {f"0x{a:03x}": [self.mem[a + i] for i in range(n)] for a, n in dsp.REV_BLOCKS.items()}
        _name, rev_time = model.detect_reverb(raw)
        return {"ch": chs, "rev_out": st["reverb"]["out_level"], "rev_time": rev_time or DEFAULT_REV_TIME}

    def _input(self, ch: int, t: float) -> float:
        db = self._speech.level(t) if ch == 1 else self._guitar.level(t)
        forced = self._forced[ch]
        return db if forced is None else forced

    def _comp(self, ch: int, c: dict, in_db: float, active: bool) -> float:
        """Текущото усилване на компресора в dB (с make-up), изгладено с атаката и освобождаването."""
        if not active:
            self._comp_db[ch] = 0.0
            return 0.0
        if in_db == -math.inf:
            target = c["makeup"]
        else:
            target = dsp.comp_curve(in_db, c["thr"], c["ratio"], c["makeup"]) - in_db
        cur = self._comp_db[ch]
        tau = c["attack"] if target < cur else c["release"]
        cur = target if tau <= 0 else cur + (target - cur) * (1.0 - math.exp(-FRAME_DT / tau))
        self._comp_db[ch] = cur
        return cur

    def _step(self) -> list[int]:
        """Придвижва симулацията с един кадър; връща 10-те думи в реда на device.METER_NAMES."""
        self._t += FRAME_DT
        p = self._get_params()
        ins, gains, pre, out = {}, {}, {}, {}
        for ch in (1, 2):
            c = p["ch"][ch]
            ins[ch] = self._input(ch, self._t)
            active = c["comp_on"] and (ch != 1 or self._switch_on("ch1_compeq"))
            gains[ch] = self._comp(ch, c, ins[ch], active)
            pre[ch] = ins[ch] + gains[ch]          # след компресора, преди изходното ниво
            out[ch] = pre[ch] + c["out"]           # −∞, когато нивото е −∞

        # ефект: изпратеното от каналите с включен EFFECT, размазано с времето на реверберацията
        send = sum(_lin(pre[ch] + p["ch"][ch]["send"]) ** 2
                   for ch, sw in ((1, "ch1_fx"), (2, "ch2_fx")) if self._switch_on(sw))
        wet = math.sqrt(send) * _lin(p["rev_out"] + FX_WET_DB)
        decay = 10.0 ** (-60.0 / p["rev_time"] * FRAME_DT / 20.0)
        fx = []
        for i in (0, 1):
            env = self._fx_env[i]
            env = env + (wet - env) * 0.5 if wet > env else env * decay
            self._fx_env[i] = env if env > 1e-6 else 0.0
            fx.append(self._fx_env[i] * _lin(self._rng.uniform(-1.0, 1.0)))

        # общ микс: изходите на каналите по баланса плюс ефекта (некорелирани – сумира се мощност)
        ml2, mr2 = fx[0] ** 2, fx[1] ** 2
        for ch in (1, 2):
            a = _lin(out[ch])
            pan = p["ch"][ch]["pan"]
            ml2 += (a * dsp.pan_left_gain(pan)) ** 2
            mr2 += (a * dsp.pan_left_gain(-pan)) ** 2

        return [_meter_word(_lin(ins[1])), _meter_word(_lin(ins[2])),
                _gain_word(gains[1]), _gain_word(gains[2]),
                _meter_word(_lin(out[1])), _meter_word(_lin(out[2])),
                _meter_word(fx[0]), _meter_word(fx[1]),
                _meter_word(math.sqrt(ml2)), _meter_word(math.sqrt(mr2))]

    def _live_bits(self) -> int:
        bits = 0
        for name, bit in SWITCHES.items():
            if self._switch_on(name):
                bits |= 1 << bit
        bits |= (self._to_pc & 3) << 5
        if not self._monitor_mute:   # като на миксера: бит 7 = мониторът звучи
            bits |= 0x80
        return bits

    def _status_frame(self) -> bytes:
        """SysEx кадър 0x6041 със същия строеж като на миксера: брой, байт, думи, 2 байта."""
        words = self._step()
        bits = self._latched_bits if self._latched_bits is not None else self._live_bits()
        data = (bytes((len(words), STATUS_BYTE1)) + b"".join(w.to_bytes(2, "little") for w in words)
                + bytes((STATUS_TAIL0, bits)))
        return P.build(P.EVT_STATUS, data)
