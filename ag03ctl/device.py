"""Връзка с AG03/AG06 през ALSA raw MIDI устройството му (/dev/snd/midiCxD0)."""

from __future__ import annotations

import glob
import math
import os
import select
import time
from dataclasses import dataclass, field

from . import protocol as P
from .i18n import _

USB_IDS = {"0499:170d": "AG06/AG03", "0499:1757": "AG06MK2", "0499:1758": "AG03MK2"}

# Хардуерни бутони (команда 0x1030): индекс и бит в байта на състоянието
SWITCHES = {"ch1_fx": 0, "ch2_fx": 1, "ch1_compeq": 2, "ch2_ampsim": 3}

TO_PC_NAMES = {1: "DRY CH1-2G", 2: "INPUT MIX", 3: "LOOPBACK"}

# Ред на нивомерите в потока (0x6041)
METER_NAMES = ("ch1_in", "ch2_in", "ch1_comp", "ch2_comp", "ch1_out", "ch2_out",
               "fx_l", "fx_r", "master_l", "master_r")


class DeviceError(RuntimeError):
    """Грешка на връзката. code е стабилен ключ за интерфейса (текстът е преведен)."""

    def __init__(self, message: str, code: str = "device_error"):
        super().__init__(message)
        self.code = code


def find_rawmidi() -> tuple[str, str]:
    """Връща (/dev/snd/midiCxD0, usb id) на първия свързан Yamaha AG миксер."""
    for usbid_path in sorted(glob.glob("/proc/asound/card*/usbid")):
        try:
            with open(usbid_path) as f:
                usbid = f.read().strip().lower()
        except OSError:
            continue
        if usbid in USB_IDS:
            card = os.path.basename(os.path.dirname(usbid_path))[4:]
            dev = f"/dev/snd/midiC{card}D0"
            if os.path.exists(dev):
                return dev, usbid
    raise DeviceError(_("No Yamaha AG mixer found (is it connected via USB?)"), "not_found")


@dataclass
class Status:
    meters: dict[str, float] = field(default_factory=dict)   # dBFS
    switches: dict[str, bool] = field(default_factory=dict)
    comp_gain: dict[int, float] = field(default_factory=dict)  # текущо усилване на компресора, dB
    raw_bits: int = 0
    tail: bytes = b""          # суровите байтове след нивата (за изследване)
    byte1: int = 0
    to_pc: int = 0             # превключвател TO PC: 1 DRY CH1-2G, 2 INPUT MIX, 3 LOOPBACK
    monitor_mute: bool = False


def level_to_db(word: int) -> float:
    if word <= 0:
        return -math.inf
    if word >= 0x8000:
        return 0.0
    return 20.0 * math.log10(word / 32767.0)


def parse_status(data: bytes) -> Status | None:
    if len(data) < 2:
        return None
    count = data[0]
    if len(data) < 2 + 2 * count + 2:
        return None
    words = [int.from_bytes(data[2 + 2 * i:4 + 2 * i], "little") for i in range(count)]
    tail = data[2 + 2 * count:]
    bits = tail[1]
    # Бит 7 е вдигнат, когато мониторът звучи, и е 0, когато MONITOR MUTE е натиснат
    # (проверено на AG03 MK1, фърмуер V1.10).
    st = Status(raw_bits=bits, tail=bytes(tail), byte1=data[1],
                to_pc=(bits >> 5) & 3, monitor_mute=not bits >> 7 & 1)
    for name, w in zip(METER_NAMES, words):
        if name.endswith("_comp"):
            # линейно усилване на компресора, 4096 (Q3.12) = 0 dB; включва и „make-up“ усилването
            st.comp_gain[int(name[2])] = 20.0 * math.log10(w / 4096.0) if w > 0 else -math.inf
        else:
            st.meters[name] = level_to_db(w)
    for name, bit in SWITCHES.items():
        st.switches[name] = bool(bits >> bit & 1)
    return st


class Device:
    CMD_DSP_READ = 0x2000
    READ_CHUNK = 8   # повече от ~10 думи наведнъж връща грешка 0xFF

    def __init__(self, path: str | None = None):
        if path is None:
            path, self.usbid = find_rawmidi()
        else:
            self.usbid = "?"
        self.path = path
        try:
            self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        except OSError as e:
            if e.errno == 16:
                raise DeviceError(_("{path} is in use by another program (close ag03ctl/the controller)",
                                    path=path), "busy") from e
            raise DeviceError(_("Cannot open {path}: {error}", path=path, error=e.strerror), "open_failed") from e
        self._buf = bytearray()
        self._seq = 1
        self.model = None
        self.on_status = None   # callback(Status) за кадрите с нива/бутони
        self._drain(0.05)

    def close(self) -> None:
        if self.fd is not None:
            try:
                os.close(self.fd)
            finally:
                self.fd = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def fileno(self) -> int:
        return self.fd

    # ---- ниско ниво ------------------------------------------------------
    def send_raw(self, data: bytes) -> None:
        view = memoryview(data)
        while view:
            try:
                n = os.write(self.fd, view)
                view = view[n:]
            except BlockingIOError:
                select.select([], [self.fd], [], 0.1)
            except OSError as e:
                raise DeviceError(_("Error writing to the mixer: {error}", error=e.strerror), "io") from e

    def _drain(self, t: float) -> None:
        end = time.monotonic() + t
        while time.monotonic() < end:
            if not self.read_frames(0.01):
                break
        self._buf.clear()

    def read_frames(self, timeout: float = 0.0) -> list[bytes]:
        """Чете наличното (чака до timeout) и връща завършените SysEx кадри."""
        frames: list[bytes] = []
        deadline = time.monotonic() + timeout
        while True:
            remaining = max(0.0, deadline - time.monotonic())
            r, _w, _x = select.select([self.fd], [], [], remaining)
            if r:
                try:
                    chunk = os.read(self.fd, 4096)
                except BlockingIOError:
                    chunk = b""
                except OSError as e:
                    raise DeviceError(_("The connection to the mixer was lost: {error}", error=e.strerror),
                                      "io") from e
                self._buf += chunk
            frames += self._extract()
            if frames or not r or time.monotonic() >= deadline:
                return frames

    def _extract(self) -> list[bytes]:
        frames = []
        while True:
            start = self._buf.find(0xF0)
            if start < 0:
                self._buf.clear()   # изхвърля самотни real-time байтове
                return frames
            end = self._buf.find(0xF7, start)
            if end < 0:
                del self._buf[:start]
                return frames
            frames.append(bytes(self._buf[start:end + 1]))
            del self._buf[:end + 1]

    def dispatch(self, raw: bytes) -> None:
        """Обработва непоискан кадър (нива и бутони)."""
        fr = P.parse(raw)
        if fr and fr.cmd == P.EVT_STATUS and self.on_status:
            st = parse_status(fr.data)
            if st:
                self.on_status(st)

    def poll(self, timeout: float = 0.05) -> None:
        for raw in self.read_frames(timeout):
            self.dispatch(raw)

    # ---- заявка / отговор ------------------------------------------------
    def request(self, cmd: int, payload: bytes = b"", timeout: float = 1.0, retries: int = 1) -> P.Frame:
        for _attempt in range(retries + 1):
            seq = self._seq
            self._seq = (self._seq % 0x1FFF) + 1
            self.send_raw(P.build(cmd, payload, seq))
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                for raw in self.read_frames(deadline - time.monotonic()):
                    fr = P.parse(raw)
                    if fr and fr.cmd == (cmd | P.REPLY_BIT) and fr.seq == seq:
                        return fr
                    self.dispatch(raw)
        raise DeviceError(_("The mixer did not answer command {cmd}", cmd=f"0x{cmd:04X}"), "timeout")

    def command(self, cmd: int, payload: bytes = b"", timeout: float = 1.0) -> None:
        """Команда за промяна; проверява потвърждението (първи байт 0 = OK)."""
        fr = self.request(cmd, payload, timeout)
        if fr.data[:1] not in (b"", b"\0"):
            raise DeviceError(_("The mixer refused {cmd}: {data}", cmd=f"0x{cmd:04X}", data=fr.data.hex(" ")),
                              "refused")

    # ---- информация ------------------------------------------------------
    def info(self, info_id: int) -> bytes:
        return self.request(P.CMD_INFO, P.info_payload(info_id)).data

    def _info_text(self, info_id: int) -> str:
        return self.info(info_id)[2:].split(b"\0", 1)[0].decode("ascii", "replace")

    def model_name(self) -> str:
        self.model = self._info_text(0x0010)
        return self.model

    def firmware(self) -> str:
        return self._info_text(0x0011)

    # ---- нива и бутони ---------------------------------------------------
    def meters(self, on: bool) -> None:
        self.command(P.CMD_METERS, b"\x01" if on else b"\x00")

    def set_switch(self, name: str, on: bool) -> None:
        self.command(P.CMD_SWITCH, bytes((SWITCHES[name], 1 if on else 0)))

    def read_status(self, timeout: float = 0.5) -> Status:
        """Еднократно: включва потока, взима един кадър и го спира."""
        got: list[Status] = []
        prev = self.on_status
        self.on_status = got.append
        try:
            self.meters(True)
            end = time.monotonic() + timeout
            while not got and time.monotonic() < end:
                self.poll(0.05)
            self.meters(False)
            self._drain(0.05)
        finally:
            self.on_status = prev
        if not got:
            raise DeviceError(_("The button state was not received"), "timeout")
        return got[-1]

    # ---- DSP памет -------------------------------------------------------
    def read_dsp(self, addr: int, count: int) -> list[int]:
        out: list[int] = []
        while count > 0:
            n = min(count, self.READ_CHUNK)
            fr = self.request(self.CMD_DSP_READ,
                              addr.to_bytes(2, "little") + (n - 1).to_bytes(2, "little"))
            if fr.data[:2] != b"\0\0" or len(fr.data) < 4 + 2 * n:
                raise DeviceError(_("Failed to read DSP address {address}: {data}",
                                    address=f"{addr:#05x}", data=fr.data[:8].hex(" ")), "read_failed")
            out += [int.from_bytes(fr.data[4 + 2 * i:6 + 2 * i], "little") for i in range(n)]
            addr += n
            count -= n
        return out

    def read_all(self, end: int = 0x2A0) -> dict[int, int]:
        return dict(enumerate(self.read_dsp(0, end)))

    def write_dsp(self, write) -> None:
        from . import dsp
        dsp.check(write)
        self.command(P.CMD_DSP_WRITE, P.dsp_write_payload(write.address, list(write.words)))
