"""Звукът от и към компютъра през PipeWire/PulseAudio: сила на звука и нива.

AG03 няма хардуерна сила на звука за USB: PipeWire я прилага софтуерно, затова тя се
управлява оттук (както от настройките на системата). Нивата се мерят с GStreamer
(pulsesrc + level). Звукът само се измерва, никъде не се записва.

GStreamer (PyGObject) се зарежда едва за нивомерите: силата на звука (pactl) работи и без него.
"""

from __future__ import annotations

import re
import subprocess

from .i18n import _

_MATCH = re.compile(r"Yamaha.*AG06_AG03|AG06_AG03|AG03MK2|AG06MK2", re.I)


def _pactl(*args: str) -> str:
    try:
        return subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def find_nodes() -> tuple[str | None, str | None]:
    """(изход към AG03, вход от AG03) като имена на PipeWire/Pulse устройства."""
    sink = source = None
    for line in _pactl("list", "short", "sinks").splitlines():
        parts = line.split("\t")
        if len(parts) > 1 and _MATCH.search(parts[1]):
            sink = parts[1]
            break
    for line in _pactl("list", "short", "sources").splitlines():
        parts = line.split("\t")
        if len(parts) > 1 and _MATCH.search(parts[1]) and not parts[1].endswith(".monitor"):
            source = parts[1]
            break
    return sink, source


def get_volume(kind: str, name: str) -> tuple[int, bool] | None:
    """kind = 'sink' или 'source'. Връща (процент, заглушено)."""
    vol = _pactl(f"get-{kind}-volume", name)
    mute = _pactl(f"get-{kind}-mute", name)
    m = re.search(r"(\d+)%", vol)
    if not m:
        return None
    return int(m.group(1)), "yes" in mute.lower() or "да" in mute.lower()


def set_volume(kind: str, name: str, percent: int) -> None:
    _pactl(f"set-{kind}-volume", name, f"{int(percent)}%")


def set_mute(kind: str, name: str, mute: bool) -> None:
    _pactl(f"set-{kind}-mute", name, "1" if mute else "0")


class LevelMeter:
    """Мери пиковото ниво (dBFS по канали) на устройство; callback(list[float]) в главната нишка."""

    def __init__(self, device: str, callback, interval_ms: int = 50):
        import gi
        gi.require_version("Gst", "1.0")
        from gi.repository import Gst
        Gst.init(None)
        self._Gst = Gst
        self.callback = callback
        client = _("AG03 controller (levels)").replace('"', "")
        desc = (f'pulsesrc device="{device}" client-name="{client}" '
                f"! audioconvert ! audio/x-raw,format=F32LE "
                f"! level interval={interval_ms * 1_000_000} post-messages=true ! fakesink sync=false")
        self.pipe = Gst.parse_launch(desc)
        bus = self.pipe.get_bus()
        bus.add_signal_watch()
        self._sig = bus.connect("message::element", self._on_msg)

    def start(self) -> None:
        self.pipe.set_state(self._Gst.State.PLAYING)

    def stop(self) -> None:
        self.pipe.set_state(self._Gst.State.NULL)
        bus = self.pipe.get_bus()
        bus.disconnect(self._sig)
        bus.remove_signal_watch()

    def _on_msg(self, _bus, msg) -> None:
        s = msg.get_structure()
        if not s or s.get_name() != "level":
            return
        peaks = None
        try:
            peaks = list(s.get_value("peak"))
        except (TypeError, ValueError):
            m = re.search(r"peak=\(double\)\{([^}]*)\}", s.to_string())
            if m:
                peaks = [float(x) for x in m.group(1).split(",")]
        if peaks:
            from gi.repository import GLib
            GLib.idle_add(self.callback, peaks)
