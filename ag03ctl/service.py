"""Услуга без графична библиотека: притежава миксера и състоянието му.

Service държи устройството (истинското или sim.SimDevice в демо режим), чете настройките
му, пази последното състояние (last.json) и записва промените. Работи в своя нишка и
докладва чрез методите на Listener, без GLib, така че я ползват и графичният интерфейс
(gui.Worker я пренася в главната нишка на GTK), и сървърът за Electron (server.py).

PcAudio е звукът от и към компютъра (PipeWire): сила на звука и нивомери.

Нишки: методите на Service могат да се викат от всяка нишка. Listener се вика от работната
нишка или от нишката, която е извикала метода, винаги под ключалката на услугата, така че
събитията за състоянието идват в реда на промените. Listener не бива да блокира дълго.
"""

from __future__ import annotations

import copy
import dataclasses
import shutil
import sys
import threading
import time
from collections import OrderedDict

from . import dsp, model, pcaudio, sim
from .device import SWITCHES, DeviceError, Status
from .i18n import _

SAVE_DELAY = 0.8        # s: last.json се записва след толкова тишина
SWITCH_GUARD = 0.8      # s: остарял кадър не обръща бутон, току-що зададен отвън
RETRY = 2.0             # s между опитите за свързване
KEEPALIVE = 1.0         # s: потокът с нивата се рестартира (спира и пуска): иначе миксерът го спира,
                        # а байтът с бутоните (TO PC, MONITOR MUTE, 1-TOUCH) той опреснява само
                        # при пускане на потока – проверено на AG03 MK1 на 23.12.2026
POLL = 0.03             # s: колко чака работната нишка за кадри от миксера


class ServiceError(Exception):
    """Грешка за потребителя: текстът е на текущия език, code е стабилен ключ за интерфейса."""

    def __init__(self, message: str, code: str = "error"):
        super().__init__(message)
        self.code = code


def _not_connected() -> ServiceError:
    return ServiceError(_("Not connected to the mixer"), "not_connected")


class Listener:
    """Събитията на услугата. Подкласът замества само нужните методи."""

    def on_connected(self, name: str, firmware: str, state: dict) -> None:
        pass

    def on_disconnected(self, message: str, code: str) -> None:
        """code: както DeviceError.code (not_found, busy …) или "error" при непредвидена грешка."""

    def on_state(self, state: dict, cause: str) -> None:
        """Ново състояние. cause: set, switch, reverb, amp, preset, refresh, device."""

    def on_status(self, status: Status) -> None:
        """Кадър с нивата (около 50 в секунда). status.switches е вече с предпазителя."""

    def on_toast(self, text: str, code: str) -> None:
        """Съобщение за потребителя; code: write_refused, save_failed, backup_failed …"""

    def on_first_backup(self, name: str) -> None:
        pass


class Service:
    def __init__(self, listener: Listener | None = None):
        self.listener = listener or Listener()
        self.demo = model.demo_enabled()
        self._lock = threading.RLock()
        self._pending: OrderedDict[str, list] = OrderedDict()
        self._stop = threading.Event()
        self._refresh = threading.Event()
        self._thread: threading.Thread | None = None
        self._dev = None
        self._state: dict | None = None
        # бутон, зададен от програмата: (кога, номер на рестарта на потока при записа). Докато не
        # мине SWITCH_GUARD и потокът не се рестартира след записа, кадрите не го обръщат обратно.
        self._guard: dict[str, tuple[float, int]] = {}
        self._epoch = 0         # брой рестарти на потока с нивата (вж. KEEPALIVE)
        self._save_at: float | None = None
        self.model_name = ""
        self.firmware = ""
        self.seq = 0            # расте с всяка промяна на състоянието (за отсяване на остарели копия)

    # ---- живот -----------------------------------------------------------
    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="ag03ctl-device", daemon=True)
        self._thread.start()

    def stop(self, wait: bool = True, timeout: float = 3.0) -> None:
        """Спира нишката: записва чакащото състояние, спира нивата и затваря устройството."""
        self._stop.set()
        if wait:
            self.join(timeout)

    def join(self, timeout: float | None = None) -> None:
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout)

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    # ---- заявки ------------------------------------------------------------
    @property
    def connected(self) -> bool:
        with self._lock:
            return self._state is not None

    def snapshot(self) -> dict | None:
        """Копие на текущото състояние; None, ако няма връзка."""
        with self._lock:
            return copy.deepcopy(self._state) if self._state is not None else None

    def versioned(self) -> tuple[int, dict | None]:
        """(seq, копие на състоянието), взети заедно."""
        with self._lock:
            return self.seq, self.snapshot()

    def set(self, path: str, value):
        """Задава стойност по път (model.set_path) и връща закръглената, която ще се запише."""
        with self._lock:
            new = self._copy()
            try:
                key = model.set_path(new, path, value)
                ops = model.ops_for(new, key)
            except KeyError:
                raise ServiceError(_("Unknown parameter: {path}", path=path), "unknown_path") from None
            except ValueError as e:
                raise ServiceError(_("Invalid value for {path}: {error}", path=path, error=e),
                                   "invalid_value") from None
            self._state = new
            if key.startswith("switch."):
                self._guard[key.split(".", 1)[1]] = (time.monotonic(), self._epoch)
            self._submit(key, ops)
            self._changed("switch" if key.startswith("switch.") else "set")
            return model.get_path(new, path)

    def switch(self, name: str, on) -> bool:
        if name not in SWITCHES:
            raise ServiceError(_("Unknown switch: {name}", name=name), "unknown_switch")
        return self.set(f"switch.{name}", on)

    def reverb_type(self, name: str) -> None:
        if name not in model.REV_TYPES:
            raise ServiceError(_("Unknown reverb type: {name}", name=name), "unknown_reverb_type")
        with self._lock:
            new = self._copy()
            model.set_reverb_type(new, name)
            self._state = new
            self._submit("raw.rev", model.ops_for(new, "raw.rev"))
            self._changed("reverb")

    def reverb_time(self, seconds) -> float:
        """Време на реверберацията (най-близкото от model.REV_TIMES); типът става Default."""
        try:
            t = dsp.snap(model._num(seconds), model.REV_TIMES)[0]
        except ValueError as e:
            raise ServiceError(_("Invalid reverb time: {error}", error=e), "invalid_value") from None
        with self._lock:
            new = self._copy()
            model.set_reverb_time(new, t)
            self._state = new
            self._submit("raw.rev", model.ops_for(new, "raw.rev"))
            self._changed("reverb")
        return t

    def amp_type(self, name: str) -> None:
        """Тип на AMP SIM; включва и бутона AMP SIM, ако е изключен (както в интерфейса)."""
        if name not in model.AMP_TYPES:
            raise ServiceError(_("Unknown amp type: {name}", name=name), "unknown_amp_type")
        with self._lock:
            new = self._copy()
            model.set_amp_type(new, name)
            self._state = new
            self._submit("raw.amp", model.ops_for(new, "raw.amp"))
            if not new["switches"].get("ch2_ampsim"):
                new["switches"]["ch2_ampsim"] = True
                self._guard["ch2_ampsim"] = (time.monotonic(), self._epoch)
                self._submit("switch.ch2_ampsim", model.ops_for(new, "switch.ch2_ampsim"))
            self._changed("amp")

    def refresh(self) -> None:
        """Чете наново всичко от миксера; след това идва on_state с cause="refresh"."""
        self._refresh.set()

    def sim_panel(self, to_pc: int | None = None, monitor_mute: bool | None = None) -> None:
        """Превключвателите на панела в демо режим (на истинския миксер са само за четене)."""
        if not self.demo:
            raise ServiceError(_("TO PC and MONITOR MUTE are mechanical: they can be set only in demo mode"),
                               "demo_only")
        with self._lock:
            dev = self._dev
        if not isinstance(dev, sim.SimDevice):
            raise _not_connected()
        try:
            dev.set_panel(to_pc=to_pc, monitor_mute=None if monitor_mute is None else model._bool(monitor_mute))
        except ValueError as e:
            raise ServiceError(str(e), "invalid_value") from None

    # ---- пресети -----------------------------------------------------------
    @staticmethod
    def presets() -> list[str]:
        """Имената на пресетите; оригиналните настройки (model.is_original_preset) са първи."""
        names = model.list_presets()
        return [n for n in names if model.is_original_preset(n)] + \
               [n for n in names if not model.is_original_preset(n)]

    def preset_save(self, name: str) -> str:
        if model.is_original_preset(name.strip()):
            raise ServiceError(_("This name is reserved for the original settings"), "preset_protected")
        with self._lock:
            if self._state is None:
                raise _not_connected()
            try:
                p = model.save_preset(name, self._state)
            except ValueError as e:
                raise ServiceError(str(e), "invalid_name") from None
            except OSError as e:
                raise ServiceError(_("The preset cannot be saved: {error}", error=e), "io_error") from None
        return p.stem

    def preset_load(self, name: str) -> None:
        """Като бутона „Зареди“: настройките на каналите, ефекта, бутоните и AMP SIM."""
        try:
            p = model.preset_path(name)
        except ValueError as e:
            raise ServiceError(str(e), "invalid_name") from None
        if not p.exists():
            raise ServiceError(_("No preset named “{name}”", name=name), "preset_not_found")
        try:
            st = model.load_preset(str(p))
            if not isinstance(st, dict):
                raise ValueError(type(st).__name__)
        except OSError as e:
            raise ServiceError(_("The preset cannot be read: {error}", error=e), "io_error") from None
        except (ValueError, AttributeError) as e:     # невалиден JSON или не е обект
            raise ServiceError(_("The preset “{name}” is damaged: {error}", name=name, error=e),
                               "preset_corrupt") from None
        with self._lock:
            new = self._copy()
            try:
                st["switches"] = {k: v for k, v in st.get("switches", {}).items() if k in new["switches"]}
                for k in ("ch1", "ch2", "reverb", "switches", "raw", "amp"):
                    if k in st:
                        new[k] = st[k]
                ops = []
                for key in model.all_keys(new):
                    ops += model.ops_for(new, key)
            except (KeyError, TypeError, ValueError, AttributeError) as e:
                raise ServiceError(_("The preset “{name}” is damaged: {error}", name=name, error=e),
                                   "preset_corrupt") from None
            self._state = new
            self._submit("preset", ops)
            now = time.monotonic()
            for n in new["switches"]:
                self._guard[n] = (now, self._epoch)
            self._changed("preset")

    @staticmethod
    def preset_delete(name: str) -> None:
        if model.is_original_preset(name):
            raise ServiceError(_("The original settings cannot be deleted"), "preset_protected")
        try:
            model.delete_preset(name)
        except ValueError as e:
            raise ServiceError(str(e), "invalid_name") from None
        except OSError as e:
            raise ServiceError(_("The preset cannot be deleted: {error}", error=e), "io_error") from None

    # ---- вътрешни ------------------------------------------------------------
    def _copy(self) -> dict:
        if self._state is None:
            raise _not_connected()
        return copy.deepcopy(self._state)

    def _submit(self, key: str, ops: list) -> None:
        """Промените по един ключ се сливат: записва се само последната."""
        self._pending.pop(key, None)
        self._pending[key] = ops

    def _take(self) -> list:
        with self._lock:
            items = list(self._pending.items())
            self._pending.clear()
        return items

    def _changed(self, cause: str) -> None:
        """Под ключалката: известява за новото състояние и насрочва записа на last.json."""
        self._save_at = time.monotonic() + SAVE_DELAY
        self.seq += 1
        self.listener.on_state(copy.deepcopy(self._state), cause)

    def _save(self, force: bool = False) -> None:
        with self._lock:
            if self._save_at is None or self._state is None or (not force and time.monotonic() < self._save_at):
                return
            self._save_at = None
            data = copy.deepcopy(self._state)
        try:
            model.save_last(data)
        except OSError as e:
            self.listener.on_toast(_("The state cannot be saved: {error}", error=e), "save_failed")

    def _on_status(self, st: Status) -> None:
        """От работната нишка: бутоните и панела от миксера влизат в състоянието."""
        now = time.monotonic()
        with self._lock:
            s = self._state
            if s is None:
                return
            changed = False
            panel = s.setdefault("panel", {})
            if panel.get("to_pc") != st.to_pc or panel.get("monitor_mute") != st.monitor_mute:
                panel["to_pc"], panel["monitor_mute"] = st.to_pc, st.monitor_mute
                changed = True
            for name, on in st.switches.items():
                if name not in s["switches"]:
                    continue
                g = self._guard.get(name)
                if g is not None:
                    if now - g[0] < SWITCH_GUARD or self._epoch <= g[1]:
                        continue        # кадърът може да е отпреди записа
                    del self._guard[name]
                if s["switches"][name] != on:
                    s["switches"][name] = on
                    changed = True
            if changed:
                self._changed("device")
            st = dataclasses.replace(st, switches=dict(s["switches"]))
        self.listener.on_status(st)

    def _read_state(self, dev, stored: dict | None) -> dict:
        dev.on_status = None
        try:
            return model.read_state(dev, stored)
        finally:
            dev.on_status = self._on_status

    def _run(self) -> None:
        while not self._stop.is_set():
            dev = None
            error = None
            code = "error"
            try:
                dev = sim.open_device()
                name = dev.model_name()
                fw = dev.firmware()
                state = self._read_state(dev, model.load_last())
                self._refresh.clear()      # току-що е прочетено всичко
                with self._lock:
                    self._dev, self._state = dev, state
                    self._pending.clear()
                    self._guard.clear()
                    self.model_name, self.firmware = name, fw
                    self._save_at = time.monotonic() + SAVE_DELAY
                    self.seq += 1
                    self.listener.on_connected(name, fw, copy.deepcopy(state))
                try:
                    if model.ensure_first_backup(state):
                        self.listener.on_first_backup(model.ORIGINAL_PRESET)
                except (OSError, ValueError) as e:
                    self.listener.on_toast(_("The original settings could not be saved: {error}", error=e),
                                           "backup_failed")
                dev.on_status = self._on_status
                dev.meters(True)
                keep = time.monotonic()
                while True:
                    for key, ops in self._take():
                        try:
                            model.run_ops(dev, ops)
                        except dsp.SafetyError as e:
                            self.listener.on_toast(_("Write refused: {error}", error=e), "write_refused")
                        if key.startswith("switch.") or key == "preset":
                            with self._lock:    # записът е сега: нужен е рестарт след него
                                for n, (t, _e) in self._guard.items():
                                    self._guard[n] = (t, self._epoch)
                    if self._stop.is_set():
                        break           # чакащите промени са записани – миксерът и last.json си съвпадат
                    if self._refresh.is_set():
                        self._do_refresh(dev)
                        keep = time.monotonic()
                    dev.poll(POLL)
                    if time.monotonic() - keep > KEEPALIVE:
                        dev.meters(False)       # без спиране бутоните остават каквито са били при пускането
                        dev.meters(True)
                        with self._lock:
                            self._epoch += 1    # кадрите оттук нататък са с прясно прочетени бутони
                        keep = time.monotonic()
                    self._save()
            except DeviceError as e:
                error, code = str(e), e.code
            except Exception as e:  # непредвидена грешка – не спира нишката
                error = _("Error: {error}", error=e)
                print(f"ag03ctl: {type(e).__name__}: {e}", file=sys.stderr)
            finally:
                self._save(force=True)
                with self._lock:
                    self._dev = self._state = None
                    self._pending.clear()
                if dev is not None:
                    if error is None:
                        try:
                            dev.meters(False)
                        except Exception:
                            pass
                    dev.close()
            if error is not None and not self._stop.is_set():
                self.listener.on_disconnected(error, code)
                self._stop.wait(RETRY)

    def _do_refresh(self, dev) -> None:
        self._refresh.clear()
        with self._lock:
            stored = copy.deepcopy(self._state)
        try:
            new = self._read_state(dev, stored)
        finally:
            dev.meters(True)
        with self._lock:
            if self._pending:
                # докато се четеше, дойдоха промени: чете се отново, след като се запишат
                self._refresh.set()
                return
            self._state = new
            self._changed("refresh")


# ---------------------------------------------------------------------------
# Звукът на компютъра (PipeWire/PulseAudio)
# ---------------------------------------------------------------------------
KINDS = ("sink", "source")    # sink: от компютъра към AG03; source: от AG03 към компютъра
PC_POLL = 2.0                 # s между проверките на силата на звука
PC_LEVEL_RATE = 30.0          # най-много толкова събития с нивата в секунда


class PcAudioError(ServiceError):
    """Грешка за потребителя при звука на компютъра (както ServiceError: текст и code)."""


class PcAudio:
    """Сила на звука и нивомери за USB звука на AG03 в PipeWire, без графична библиотека.

    Силата на звука минава през pactl. Нивомерите (pcaudio.LevelMeter, GStreamer) искат
    GLib цикъл: PcAudio пуска свой в отделна нишка, затова е за процес без GTK (сървъра).
    on_change(info) идва при промяна на устройствата или силата им, on_levels(sink, source)
    – с пиковете в dBFS ([L, R] или None), on_toast(text, code) – при грешка във фонов режим.
    """

    def __init__(self, on_change=None, on_levels=None, on_toast=None):
        self.on_change = on_change or (lambda info: None)
        self.on_levels = on_levels or (lambda sink, source: None)
        self.on_toast = on_toast or (lambda text, code: None)
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._poller: threading.Thread | None = None
        self._nodes: tuple[str | None, str | None] = (None, None)
        self._info: dict | None = None
        self._meters_on = False
        self._meters: list = []
        self._gen = 0
        self._loop = None
        self._loop_thread: threading.Thread | None = None
        self._peaks: dict[str, list | None] = {k: None for k in KINDS}   # пикът от последното изпращане
        self._last: dict[str, list | None] = {k: None for k in KINDS}    # последно изпратените
        self._sent_at = 0.0

    @staticmethod
    def _need_pactl() -> None:
        if shutil.which("pactl") is None:
            raise PcAudioError(_("pactl is missing (package pulseaudio-utils): the volume cannot be controlled"),
                               "pactl_missing")

    def _read(self) -> dict:
        nodes = pcaudio.find_nodes()
        info = {}
        for kind, node in zip(KINDS, nodes):
            vm = pcaudio.get_volume(kind, node) if node else None
            info[kind] = None if vm is None else {"node": node, "percent": vm[0], "mute": vm[1]}
        return {"nodes": nodes, "info": info}

    def get(self) -> dict:
        """{"sink": {...} | None, "source": {...} | None}; пуска и следенето за промени."""
        self._need_pactl()
        r = self._read()
        with self._lock:
            restart = r["nodes"] != self._nodes
            self._nodes, self._info = r["nodes"], r["info"]
            if self._poller is None and not self._stop.is_set():
                self._poller = threading.Thread(target=self._poll, name="ag03ctl-pc", daemon=True)
                self._poller.start()
        if restart and self._meters_on:
            self._restart_meters()
        return dict(r["info"])

    def _node(self, kind: str) -> str:
        if kind not in KINDS:
            raise PcAudioError(_("kind is sink or source, not {value}", value=repr(kind)), "invalid_value")
        self._need_pactl()
        with self._lock:
            node = self._nodes[KINDS.index(kind)]
        if node is None:
            node = pcaudio.find_nodes()[KINDS.index(kind)]
        if node is None:
            raise PcAudioError(_("The AG03 is not among the system's sound devices"), "pc_not_found")
        return node

    def set_volume(self, kind: str, percent) -> int:
        node = self._node(kind)
        try:
            p = max(0, min(150, int(round(model._num(percent)))))
        except ValueError as e:
            raise PcAudioError(str(e), "invalid_value") from None
        pcaudio.set_volume(kind, node, p)
        self._update_info(kind, percent=p)
        return p

    def set_mute(self, kind: str, on) -> bool:
        node = self._node(kind)
        try:
            m = model._bool(on)
        except ValueError as e:
            raise PcAudioError(str(e), "invalid_value") from None
        pcaudio.set_mute(kind, node, m)
        self._update_info(kind, mute=m)
        return m

    def _update_info(self, kind: str, **kw) -> None:
        with self._lock:
            if self._info and self._info.get(kind):
                self._info[kind].update(kw)

    def _poll(self) -> None:
        while not self._stop.wait(PC_POLL):
            try:
                r = self._read()
            except Exception as e:  # pactl е външна програма – грешката не спира следенето
                print(f"ag03ctl: pactl: {e}", file=sys.stderr)
                continue
            with self._lock:
                if self._stop.is_set():
                    return
                restart = r["nodes"] != self._nodes
                changed = r["info"] != self._info
                self._nodes, self._info = r["nodes"], r["info"]
            if changed:
                self.on_change(dict(r["info"]))
            if restart and self._meters_on:
                self._restart_meters()

    # ---- нивомери ------------------------------------------------------------
    @property
    def meters_on(self) -> bool:
        return self._meters_on

    def meters(self, on: bool) -> None:
        """Включва или спира нивомерите. Системата може да покаже, че се ползва микрофон."""
        if not on:
            with self._lock:
                self._meters_on = False
                self._stop_meters()
            return
        self.get()          # устройствата и следенето им
        with self._lock:
            self._meters_on = True
        try:
            self._restart_meters(raise_errors=True)
        except PcAudioError:
            with self._lock:
                self._meters_on = False
            raise

    def _ensure_loop(self) -> None:
        if self._loop is not None:
            return
        try:
            from gi.repository import GLib
        except (ImportError, ValueError) as e:
            raise PcAudioError(_("PyGObject (python3-gi) is missing: {error}", error=e), "pc_meters_failed") from None
        self._loop = GLib.MainLoop()
        self._loop_thread = threading.Thread(target=self._loop.run, name="ag03ctl-glib", daemon=True)
        self._loop_thread.start()

    def _stop_meters(self) -> None:
        self._gen += 1
        for m in self._meters:
            try:
                m.stop()
            except Exception as e:
                print("ag03ctl: " + _("level meter: {error}", error=e), file=sys.stderr)
        self._meters = []
        self._peaks = {k: None for k in KINDS}
        self._last = {k: None for k in KINDS}

    def _restart_meters(self, raise_errors: bool = False) -> None:
        with self._lock:
            self._stop_meters()
            if not self._meters_on:
                return
            gen = self._gen
            sink, source = self._nodes
            try:
                self._ensure_loop()
                if sink:
                    self._meters.append(pcaudio.LevelMeter(sink + ".monitor", self._level_cb("sink", gen)))
                if source:
                    self._meters.append(pcaudio.LevelMeter(source, self._level_cb("source", gen)))
                for m in self._meters:
                    m.start()
            except PcAudioError as e:
                self._stop_meters()
                if raise_errors:
                    raise
                self.on_toast(str(e), e.code)
            except Exception as e:   # липсващ GStreamer, pulsesrc и т.н.
                self._stop_meters()
                text = _("The computer sound meters did not start: {error}",
                         error=getattr(e, "message", None) or e)
                if raise_errors:
                    raise PcAudioError(text, "pc_meters_failed") from None
                self.on_toast(text, "pc_meters_failed")

    def _level_cb(self, kind: str, gen: int):
        def cb(peaks):
            with self._lock:
                if gen != self._gen:
                    return False
                l = peaks[0]
                r = peaks[1] if len(peaks) > 1 else l
                old = self._peaks[kind]
                self._peaks[kind] = [l, r] if old is None else [max(l, old[0]), max(r, old[1])]
                now = time.monotonic()
                if now - self._sent_at < 1.0 / PC_LEVEL_RATE:
                    return False
                self._sent_at = now
                # посоката без нови данни от последното изпращане повтаря последната си стойност
                out = {k: self._peaks[k] if self._peaks[k] is not None else self._last[k] for k in KINDS}
                self._last = dict(out)
                self._peaks = {k: None for k in KINDS}
            self.on_levels(out["sink"], out["source"])
            return False
        return cb

    def close(self) -> None:
        self._stop.set()
        with self._lock:
            self._meters_on = False
            self._stop_meters()
        if self._loop is not None:
            self._loop.quit()
            if self._loop_thread is not None:
                self._loop_thread.join(1.0)
        if self._poller is not None:
            self._poller.join(1.0)

