"""Команден ред за ag03ctl."""

from __future__ import annotations

import argparse
import json
import math
import sys
import time

from . import dsp, model, sim
from .device import Device, DeviceError, METER_NAMES, SWITCHES
from .i18n import _


def switch_label(name: str) -> str:
    return {"ch1_fx": "EFFECT CH1", "ch2_fx": "EFFECT CH2", "ch1_compeq": "COMP/EQ CH1",
            "ch2_ampsim": _("AMP SIM (guitar)")}[name]


def _row(label: str, text: str, width: int = 12) -> str:
    return f"  {label + ':':<{width}}{text}"


def fmt_db(v: float) -> str:
    return "-∞ dB" if v == -math.inf else f"{v:+.2f} dB".replace("+0.00", "0.00")


def fmt_ratio(r: float) -> str:
    return "∞:1" if math.isinf(r) else f"{r:g}:1"


def fmt_onoff(v) -> str:
    return _("on") if v else _("off")


def fmt_pan(p: int) -> str:
    return _("center") if p == 0 else (f"L{-p}" if p < 0 else f"R{p}")


def print_state(s: dict) -> None:
    sw = s.get("switches", {})
    print("1-TOUCH DSP: " + ", ".join(f"{switch_label(k)} {fmt_onoff(v)}" for k, v in sw.items()))
    for ch in (1, 2):
        c = s[f"ch{ch}"]
        print("\n" + _("Channel {n}", n=ch))
        print(_row("HPF", f"{fmt_onoff(c['hpf']['on'])}, {c['hpf']['freq']:g} Hz"))
        p = c["comp"]
        print(_row(_("Compressor"), _(
            "{on}, threshold {threshold} dB, {ratio}, attack {attack} ms, release {release} ms, gain {gain} dB",
            on=fmt_onoff(p["on"]), threshold=p["threshold"], ratio=fmt_ratio(p["ratio"]), attack=p["attack"],
            release=f"{p['release']:g}", gain=f"{p['gain']:+.1f}")))
        print(_row("EQ", fmt_onoff(c["eq"]["on"])))
        for band, b in c["eq"]["bands"].items():
            t = dsp.TYPE_NAMES.get(b["type"], "?")
            q = f", Q {b['q']:g}" if b["type"] == dsp.PEAK else ""
            print(f"    {band:8s} {t:10s} {b['freq']:g} Hz, {b['gain']:+.1f} dB{q}")
        print(_row(_("Pan"), fmt_pan(c["pan"])))
        print(_row(_("Output"), fmt_db(c["out_level"])))
        print(_row(_("To effect"), fmt_db(c["fx_send"])))
    r = s["reverb"]
    t = _(", time {seconds} s", seconds=f"{r['time']:g}") if r.get("time") else ""
    print("\n" + _("Reverb: type {type}{time}, output {out}, dry/wet {dry_wet}",
                   type=model.type_label(r.get("type", "?")), time=t, out=fmt_db(r["out_level"]),
                   dry_wet=fmt_db(r["dry_wet"])))
    if "amp" in s:
        a = s["amp"]
        print(_("AMP SIM: type {type}", type=model.type_label(a["type"], "amp")))
        hl = {True: "HIGH", False: "LOW"}.get(a.get("high"), "—")
        knobs = "  ".join(f"{k.upper()} {a[k]:.1f}" if a.get(k) is not None else f"{k.upper()} —"
                          for k in ("gain", "bass", "middle", "treble", "presence", "master", "output"))
        print(f"  {hl}  {knobs}")
    if "panel" in s:
        from .device import TO_PC_NAMES
        p = s["panel"]
        print(_("Panel: TO PC {to_pc}, MONITOR MUTE {mute}", to_pc=TO_PC_NAMES.get(p["to_pc"], "?"),
                mute=fmt_onoff(p["monitor_mute"])))
    if not s.get("exact", True):
        print("\n" + _("(Some values are approximate – the memory does not exactly match a known setting.)"))


def cmd_info(dev: Device, _a) -> None:
    for label, value in ((_("Model"), dev.model_name()), (_("Firmware"), dev.firmware()),
                         ("USB", dev.usbid), ("MIDI", dev.path)):
        print(f"{label + ':':<10}{value}")


def cmd_show(dev: Device, a) -> None:
    dev.model_name()
    s = model.read_state(dev, model.load_last())
    if a.json:
        print(json.dumps(s, indent=1, ensure_ascii=False))
    else:
        print_state(s)


def cmd_set(dev: Device, a) -> None:
    if len(a.pairs) % 2:
        raise SystemExit(_("set expects PATH VALUE pairs"))
    dev.model_name()
    s = model.read_state(dev, model.load_last())
    keys = []
    for path, value in zip(a.pairs[::2], a.pairs[1::2]):
        try:
            keys.append(model.set_path(s, path, value))
        except KeyError:
            raise ValueError(_("Unknown parameter: {path}", path=path)) from None
    for k in dict.fromkeys(keys):
        model.run_ops(dev, model.ops_for(s, k))
    model.save_last(s)
    print(_("Done."))


def cmd_switch(dev: Device, a) -> None:
    dev.model_name()
    dev.set_switch(a.name, model._bool(a.state))
    print(f"{switch_label(a.name)}: {fmt_onoff(a.state == 'on')}")


def cmd_meters(dev: Device, _a) -> None:
    dev.model_name()
    names = ("ch1_in", "ch1_out", "ch2_in", "ch2_out", "fx_l", "master_l", "master_r")

    def show(st):
        cells = []
        for n in names:
            db = st.meters.get(n, -math.inf)
            bar = int(max(0, min(20, (db + 60) / 3))) if db != -math.inf else 0
            cells.append(f"{n}:{'█' * bar:<20s}")
        sys.stdout.write("\r" + " ".join(cells[:4]) + " ")
        sys.stdout.flush()

    dev.on_status = show
    dev.meters(True)
    try:
        last = time.monotonic()
        while True:
            dev.poll(0.1)
            if time.monotonic() - last > 3:
                dev.meters(True)
                last = time.monotonic()
    except KeyboardInterrupt:
        pass
    finally:
        dev.meters(False)
        print()


def cmd_preset(dev_factory, a) -> None:
    if a.action == "list":
        for n in model.list_presets():
            print(f"{n}  ({model.preset_label(n)})" if model.is_original_preset(n) else n)
        return
    if a.action == "delete":
        model.delete_preset(a.name)
        return
    with dev_factory() as dev:
        dev.model_name()
        if a.action == "save":
            print(model.save_preset(a.name, model.read_state(dev, model.load_last())))
        elif a.action == "load":
            st = model.load_preset(a.name)
            model.apply_state(dev, st)
            model.save_last(st)
            print(_("Preset loaded."))


def cmd_dump(dev: Device, a) -> None:
    dev.model_name()
    mem = dev.read_all()
    data = {"model": dev.model, "fw": dev.firmware(), "usb": dev.usbid,
            "words": {f"0x{k:03x}": v for k, v in mem.items()}}
    with open(a.file, "w") as f:
        json.dump(data, f, indent=0)
    print(_("Wrote {count} words to {file}", count=len(mem), file=a.file))


def main(argv=None) -> int:
    demo_help = _("demo mode: a simulated mixer, no hardware (same as AG03CTL_DEMO=1)")
    ap = argparse.ArgumentParser(prog="ag03ctl", description=_("Controller for the Yamaha AG03/AG06 on Linux"))
    ap.add_argument("--demo", action="store_true", help=demo_help)
    # --demo се приема и след командата (ag03ctl show --demo)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--demo", action="store_true", default=argparse.SUPPRESS, help=demo_help)
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("gui", parents=[common], help=_("graphical interface (default)"))
    sub.add_parser("info", parents=[common], help=_("model and firmware"))
    p = sub.add_parser("show", parents=[common], help=_("the current settings"))
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("set", parents=[common], help=_("change, e.g. ch1.comp.threshold -18 ch1.eq.High.gain 2"))
    p.add_argument("pairs", nargs="+")
    p = sub.add_parser("switch", parents=[common], help=_("a 1-TOUCH DSP button"))
    p.add_argument("name", choices=list(SWITCHES))
    p.add_argument("state", choices=["on", "off"])
    sub.add_parser("meters", parents=[common], help=_("level meters in the terminal (Ctrl+C to quit)"))
    p = sub.add_parser("preset", parents=[common], help=_("presets"))
    p.add_argument("action", choices=["list", "save", "load", "delete"])
    p.add_argument("name", nargs="?")
    p = sub.add_parser("dump", parents=[common], help=_("a raw copy of the DSP memory as JSON"))
    p.add_argument("file")
    sub.add_parser("serve", parents=[common],
                   help=_("server for the Electron interface: JSON Lines over stdin/stdout (docs/protocol.md)"))
    a = ap.parse_args(argv)

    if a.demo:
        model.set_demo(True)
    if a.cmd in (None, "gui"):
        from .gui import run
        return run(demo=model.demo_enabled())
    if a.cmd == "serve":
        from .server import serve
        return serve(demo=model.demo_enabled())
    try:
        if a.cmd == "preset":
            if a.action != "list" and not a.name:
                raise SystemExit(_("A preset name is needed"))
            cmd_preset(sim.open_device, a)
            return 0
        with sim.open_device() as dev:
            {"info": cmd_info, "show": cmd_show, "set": cmd_set, "switch": cmd_switch,
             "meters": cmd_meters, "dump": cmd_dump}[a.cmd](dev, a)
    except (DeviceError, dsp.SafetyError, ValueError, KeyError) as e:
        print(_("Error: {error}", error=e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
