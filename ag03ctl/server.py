"""Сървър за графичния интерфейс на Electron: JSON Lines през stdin/stdout.

    python3 -m ag03ctl serve [--demo]

Всеки ред е един JSON обект в UTF-8. На stdout излизат само съобщенията на протокола,
дневникът е на stderr. Договорът (команди, отговори, събития, състояние) е в
docs/protocol.md. Протоколът не повтаря DSP таблиците: hello ги дава наготово.
"""

from __future__ import annotations

import copy
import json
import math
import os
import signal
import sys
import threading
import time
import traceback

from . import __version__, dsp, i18n, model
from .device import METER_NAMES, SWITCHES, TO_PC_NAMES
from .i18n import _
from .service import RETRY, Listener, PcAudio, Service, ServiceError

PROTOCOL = 1
STATUS_RATE = 30.0          # най-много толкова събития status в секунда
TYPE_WIRE = {dsp.PEAK: "peak", dsp.LOW_SHELF: "shelf", dsp.HIGH_SHELF: "shelf"}
LEVEL_SUFFIXES = (".out_level", ".fx_send", ".dry_wet")


def log(msg: str) -> None:
    print(f"ag03ctl serve: {msg}", file=sys.stderr, flush=True)


def finite(x):
    """−∞/∞/NaN -> None (JSON няма безкрайности); рекурсивно за речници и списъци."""
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, dict):
        return {k: finite(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [finite(v) for v in x]
    return x


def _db(x: float | None, nd: int = 2) -> float | None:
    return round(x, nd) if x is not None and math.isfinite(x) else None


# ---------------------------------------------------------------------------
# Таблици и състояние във вида на протокола
# ---------------------------------------------------------------------------
def band_type_label(t: int) -> str:
    if t == dsp.PEAK:
        return _("Peak")
    return _("Low shelf") if t == dsp.LOW_SHELF else _("High shelf")


def tables() -> dict:
    """Всичко, от което интерфейсът строи контролите (вж. docs/protocol.md), на текущия език."""
    return finite({
        "fs": dsp.FS,
        "bands": list(dsp.BANDS),
        "freqs": [float(f) for f in dsp.FREQS],
        "hpf_freqs": [float(f) for f in model.HPF_FREQS],
        "qs": list(dsp.QS),
        "gains": list(dsp.GAINS),
        "ratios": list(dsp.RATIOS),
        "releases": [float(r) for r in dsp.RELEASES],
        "faders": [-math.inf] + list(dsp.FADER_TABLE[1:]),
        "pan": {"min": -63, "max": 63, "step": 1},
        "threshold": {"min": dsp.THR_RANGE[0], "max": dsp.THR_RANGE[1], "step": 1},
        "attack": {"min": dsp.ATK_RANGE[0], "max": dsp.ATK_RANGE[1], "step": 1},
        "comp_gain": {"min": dsp.GAIN_RANGE[0], "max": dsp.GAIN_RANGE[1], "step": 0.1},
        "eq_gain": {"min": dsp.GAINS[0], "max": dsp.GAINS[-1], "step": 0.5},
        "pc_volume": {"min": 0, "max": 150, "step": 1},
        "band_types": {b: [{"value": TYPE_WIRE[t], "label": band_type_label(t)} for t in dsp.BAND_TYPES[b]]
                       for b in dsp.BANDS},
        "rev_types": [{"id": t, "label": model.type_label(t)} for t in model.REV_TYPES],
        "rev_times": list(model.REV_TIMES),
        "reverb_params": model.recorded()["reverb_params"],
        "amp_types": [{"id": t, "label": model.type_label(t, "amp")} for t in model.AMP_TYPES],
        "custom_type": {"id": model.CUSTOM, "label": model.type_label(model.CUSTOM)},
        "original_preset": {"id": model.ORIGINAL_PRESET, "names": list(model.ORIGINAL_NAMES),
                            "label": model.preset_label(model.ORIGINAL_PRESET)},
        "switches": list(SWITCHES),
        "to_pc_names": {str(k): v for k, v in TO_PC_NAMES.items()},
        "meter_names": [n for n in METER_NAMES if not n.endswith("_comp")],
        "paths": model.all_paths(),
    })


def _biquad(name: str, on, bq: dsp.Biquad) -> dict:
    return {"name": name, "on": bool(on), "b0": bq.b0, "b1": bq.b1, "b2": bq.b2, "a1": bq.a1, "a2": bq.a2}


def graph(st: dict) -> dict:
    """Данните за графиките: биквадите на HPF и EQ (както в gui.EqGraph) и компресора."""
    out = {}
    for ch in (1, 2):
        c = st[f"ch{ch}"]
        eq = [_biquad("hpf", c["hpf"]["on"], dsp.design(dsp.HPF2, c["hpf"]["freq"], 0.0, dsp.HPF_Q))]
        for band in dsp.BANDS:
            b = c["eq"]["bands"][band]
            q = b["q"] if b["type"] == dsp.PEAK else dsp.HPF_Q
            eq.append(_biquad(band, c["eq"]["on"], dsp.design(b["type"], b["freq"], b["gain"], q)))
        p = c["comp"]
        active = bool(p["on"]) and (ch != 1 or bool(st.get("switches", {}).get("ch1_compeq", True)))
        out[f"ch{ch}"] = {"eq": eq, "comp": {
            "makeup_db": round(dsp.comp_makeup_db(p["threshold"], p["ratio"], p["gain"]), 3),
            "active": active}}
    return out


def wire_state(st: dict | None) -> dict | None:
    """Състоянието на service във вида на протокола: без суровите блокове, типовете като текст."""
    if st is None:
        return None
    out = {k: copy.deepcopy(st[k]) for k in ("exact", "ch1", "ch2", "reverb", "switches", "panel", "amp")
           if k in st}
    for ch in ("ch1", "ch2"):
        for b in out[ch]["eq"]["bands"].values():
            b["type"] = TYPE_WIRE.get(b["type"], "peak")
    out["graph"] = graph(st)
    return finite(out)


def _reject_constant(name: str):
    raise ValueError(_("{name} is not allowed in JSON", name=name))


def _error(rid, text: str, code: str) -> dict:
    return {"id": rid, "ok": False, "error": text, "code": code}


# ---------------------------------------------------------------------------
# Сървър
# ---------------------------------------------------------------------------
class Server(Listener):
    def __init__(self, inp, out):
        self._in = inp
        self._out = out
        self._wlock = threading.Lock()
        self._closed = False
        self._quit = False
        self._closing = False
        self._meters_on = True
        self._agg: dict | None = None
        self._agg_at = 0.0
        self.svc = Service(self)
        self.pc = PcAudio(on_change=self._on_pc_change, on_levels=self._on_pc_levels, on_toast=self.on_toast)

    # ---- изход ---------------------------------------------------------------
    def send(self, msg: dict) -> None:
        data = (json.dumps(finite(msg), ensure_ascii=False, allow_nan=False, separators=(",", ":"))
                + "\n").encode("utf-8")
        with self._wlock:
            if self._closed:
                return
            try:
                self._out.write(data)
                self._out.flush()
            except (OSError, ValueError):     # другата страна е затворила – чака се EOF на stdin
                self._closed = True

    def event(self, event: str, /, **kw) -> None:
        # Само позиционен: данните на събитието могат да имат поле „name“ (first_backup).
        self.send({"event": event, **kw})

    # ---- събития от услугата ---------------------------------------------------
    def on_connected(self, name, firmware, state) -> None:
        log(_("connected: {model} {firmware}", model=name, firmware=firmware)
            + (" (" + _("demo") + ")" if self.svc.demo else ""))
        self.event("connected", model=name, firmware=firmware, demo=self.svc.demo,
                   seq=self.svc.seq, state=wire_state(state))

    def on_disconnected(self, message, code) -> None:
        log(_("not connected: {message}", message=message))
        self._agg = None
        self.event("disconnected", message=message, code=code, retry_in=RETRY)

    def on_state(self, state, cause) -> None:
        self.event("state", cause=cause, seq=self.svc.seq, state=wire_state(state))

    def on_status(self, st) -> None:
        if not self._meters_on:
            return
        a = self._agg
        comp = {f"ch{k}": v for k, v in st.comp_gain.items()}
        if a is None:
            a = self._agg = {"meters": dict(st.meters), "comp_gain": comp}
        else:   # между две събития: пикът на нивата и най-силното намаляване на усилването
            for k, v in st.meters.items():
                a["meters"][k] = max(v, a["meters"].get(k, -math.inf))
            for k, v in comp.items():
                a["comp_gain"][k] = min(v, a["comp_gain"].get(k, math.inf))
        now = time.monotonic()
        if now - self._agg_at < 1.0 / STATUS_RATE:
            return
        self._agg, self._agg_at = None, now
        self.event("status",
                   meters={k: _db(v) for k, v in a["meters"].items()},
                   comp_gain={k: _db(v) for k, v in a["comp_gain"].items()},
                   switches=dict(st.switches), to_pc=st.to_pc, monitor_mute=st.monitor_mute)

    def on_toast(self, text, code) -> None:
        log(text)
        self.event("toast", text=text, code=code)

    def on_first_backup(self, name) -> None:
        self.event("first_backup", name=name, label=model.preset_label(name))

    def _on_pc_change(self, info: dict) -> None:
        self.event("pc", sink=info.get("sink"), source=info.get("source"))

    def _on_pc_levels(self, sink, source) -> None:
        if self._meters_on:
            self.event("pc_levels", sink=None if sink is None else [_db(x) for x in sink],
                       source=None if source is None else [_db(x) for x in source])

    # ---- заявки ----------------------------------------------------------------
    def handle(self, line: bytes) -> None:
        rid = None
        try:
            req = json.loads(line.decode("utf-8"), parse_constant=_reject_constant)
            if not isinstance(req, dict):
                raise ValueError(_("the request must be a JSON object"))
        except (UnicodeDecodeError, ValueError) as e:
            self.send(_error(None, _("Invalid JSON: {error}", error=e), "bad_json"))
            return
        rid = req.get("id")
        cmd = req.get("cmd")
        fn = getattr(self, f"cmd_{cmd}", None) if isinstance(cmd, str) else None
        if fn is None:
            self.send(_error(rid, _("Unknown command: {cmd}", cmd=cmd), "unknown_command"))
            return
        try:
            result = fn(req) or {}
        except ServiceError as e:
            self.send(_error(rid, str(e), e.code))
            return
        except (ValueError, TypeError, KeyError) as e:
            self.send(_error(rid, _("Invalid request: {error}", error=e), "invalid_request"))
            return
        except Exception as e:
            log(traceback.format_exc())
            self.send(_error(rid, _("Internal error: {error}", error=e), "internal"))
            return
        self.send({"id": rid, "ok": True, **result})

    @staticmethod
    def _arg(req: dict, name: str, types=None):
        if name not in req:
            raise ServiceError(_("Missing parameter “{name}”", name=name), "missing_param")
        v = req[name]
        if types is not None and not (isinstance(v, types) and (types is bool or not isinstance(v, bool))):
            raise ServiceError(_("Invalid parameter “{name}”: {value}", name=name, value=repr(v)),
                               "invalid_param")
        return v

    @staticmethod
    def _set_lang(lang) -> None:
        if lang not in i18n.LANGS:
            raise ServiceError(_("Unknown language: {lang} (en or bg)", lang=lang), "invalid_lang")
        i18n.set_lang(lang)

    def cmd_hello(self, req) -> dict:
        if req.get("lang") is not None:
            self._set_lang(req["lang"])
        return {"protocol": PROTOCOL, "app": "ag03ctl", "version": __version__, "demo": self.svc.demo,
                "lang": i18n.current(), "langs": list(i18n.LANGS),
                "connected": self.svc.connected,
                "device": ({"model": self.svc.model_name, "firmware": self.svc.firmware}
                           if self.svc.connected else None),
                "settings": {"pc_meters": self.pc.meters_on},
                "tables": tables()}

    def cmd_set_lang(self, req) -> dict:
        self._set_lang(self._arg(req, "lang", str))
        return {"lang": i18n.current(), "tables": tables()}

    def cmd_get_state(self, _req) -> dict:
        seq, st = self.svc.versioned()
        return {"connected": st is not None, "seq": seq, "state": wire_state(st)}

    def cmd_set(self, req) -> dict:
        path = self._arg(req, "path", str)
        value = self._arg(req, "value")
        if value is None:
            if path.endswith(LEVEL_SUFFIXES):
                value = "-inf"
            elif path.endswith(".comp.ratio"):
                value = "inf"
            else:
                raise ServiceError(_("null is allowed only for levels (−∞) and the ratio (∞:1), not for {path}",
                                     path=path), "invalid_value")
        elif not isinstance(value, (bool, int, float, str)):
            raise ServiceError(_("Invalid value for {path}: {error}", path=path, error=repr(value)),
                               "invalid_value")
        v = self.svc.set(path, value)
        if path.endswith(".type"):
            v = TYPE_WIRE.get(v, "peak")
        return {"path": path, "value": finite(v)}

    def cmd_switch(self, req) -> dict:
        name = self._arg(req, "name", str)
        on = self.svc.switch(name, self._arg(req, "on", bool))
        return {"name": name, "on": on}

    def cmd_reverb_type(self, req) -> dict:
        name = self._arg(req, "name", str)
        self.svc.reverb_type(name)
        return {"name": name}

    def cmd_reverb_time(self, req) -> dict:
        return {"seconds": self.svc.reverb_time(self._arg(req, "seconds", (int, float)))}

    def cmd_amp_type(self, req) -> dict:
        name = self._arg(req, "name", str)
        self.svc.amp_type(name)
        return {"name": name}

    def cmd_refresh(self, _req) -> dict:
        self.svc.refresh()
        return {}

    def _presets(self) -> list[dict]:
        return [{"name": n, "label": model.preset_label(n), "original": model.is_original_preset(n)}
                for n in self.svc.presets()]

    def cmd_preset_list(self, _req) -> dict:
        return {"presets": self._presets()}

    def cmd_preset_save(self, req) -> dict:
        name = self.svc.preset_save(self._arg(req, "name", str))
        return {"name": name, "presets": self._presets()}

    def cmd_preset_load(self, req) -> dict:
        name = self._arg(req, "name", str)
        self.svc.preset_load(name)
        return {"name": name}

    def cmd_preset_delete(self, req) -> dict:
        self.svc.preset_delete(self._arg(req, "name", str))
        return {"presets": self._presets()}

    def cmd_meters(self, req) -> dict:
        self._meters_on = self._arg(req, "on", bool)
        self._agg = None
        return {"on": self._meters_on}

    def cmd_sim_panel(self, req) -> dict:
        to_pc = req.get("to_pc")
        mm = req.get("monitor_mute")
        if to_pc is not None and (isinstance(to_pc, bool) or not isinstance(to_pc, int)):
            raise ServiceError(_("TO PC must be 1, 2 or 3, not {value}", value=repr(to_pc)), "invalid_param")
        if mm is not None and not isinstance(mm, bool):
            raise ServiceError(_("Invalid parameter “{name}”: {value}", name="monitor_mute", value=repr(mm)),
                               "invalid_param")
        self.svc.sim_panel(to_pc=to_pc, monitor_mute=mm)
        return {}

    def cmd_pc_get(self, _req) -> dict:
        info = self.pc.get()
        return {"sink": info.get("sink"), "source": info.get("source"), "meters": self.pc.meters_on}

    def cmd_pc_set_volume(self, req) -> dict:
        kind = self._arg(req, "kind", str)
        return {"kind": kind, "percent": self.pc.set_volume(kind, self._arg(req, "percent", (int, float)))}

    def cmd_pc_set_mute(self, req) -> dict:
        kind = self._arg(req, "kind", str)
        return {"kind": kind, "on": self.pc.set_mute(kind, self._arg(req, "on", bool))}

    def cmd_pc_meters(self, req) -> dict:
        on = self._arg(req, "on", bool)
        self.pc.meters(on)          # при грешка настройката не се променя
        st = model.load_settings()
        st["pc_meters"] = on
        try:
            model.save_settings(st)
        except OSError as e:
            self.on_toast(_("The setting cannot be saved: {error}", error=e), "settings_save_failed")
        return {"on": on}

    def cmd_shutdown(self, _req) -> dict:
        self._quit = True
        return {}

    # ---- цикъл -----------------------------------------------------------------
    def _autostart_pc(self) -> None:
        if not model.load_settings().get("pc_meters", False):
            return
        try:
            self.pc.meters(True)
        except ServiceError as e:
            self.on_toast(str(e), e.code)

    def run(self) -> int:
        def term(*_):
            if not self._closing:
                raise SystemExit(0)
        signal.signal(signal.SIGTERM, term)
        log(_("start, protocol {n}", n=PROTOCOL) + (", " + _("demo mode") if self.svc.demo else ""))
        try:
            self.svc.start()
            self._autostart_pc()
            while not self._quit:
                line = self._in.readline()
                if not line:
                    break           # EOF: Electron е затворил stdin или е спрял
                if line.strip():
                    self.handle(line)
        except KeyboardInterrupt:
            pass
        finally:
            self.close()
        return 0

    def close(self) -> None:
        """Спира нивомерите и услугата (тя записва last.json и освобождава MIDI порта)."""
        if self._closing:
            return
        self._closing = True
        try:
            self.pc.close()
        except Exception as e:
            log(_("computer sound meters: {error}", error=e))
        self.svc.stop(wait=True)
        with self._wlock:
            self._closed = True
            try:
                self._out.flush()
            except (OSError, ValueError):
                pass
        log(_("exit"))


def serve(demo: bool = False) -> int:
    if demo:
        model.set_demo(True)
    sys.stdout.flush()
    out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)       # всичко друго, писано в stdout (print, библиотеки), отива в stderr
    return Server(sys.stdin.buffer, out).run()
