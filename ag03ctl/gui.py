"""Графичен интерфейс (GTK 4 + libadwaita)."""

from __future__ import annotations

import cmath
import math
import os
import threading
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import dsp, i18n, model, pcaudio, service  # noqa: E402

APP_ID = "io.github.ag03ctl"

NEG_INF = -math.inf
FADER_VALUES = [NEG_INF] + list(dsp.FADER_TABLE[1:])
HPF_FREQS = list(dsp.FREQS[:dsp.HPF_MAX_INDEX + 1])
BAND_LABELS = {"Low": "Ниски", "MidLow": "Ниско-средни", "MidHigh": "Високо-средни", "High": "Високи"}


# ---------------------------------------------------------------------------
# Форматиране
# ---------------------------------------------------------------------------
def f_db(v: float) -> str:
    if v == NEG_INF or v < -1e300:
        return "−∞ dB"
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return ("+" if v > 0 else "") + s.replace("-", "−") + " dB"


def f_gain(v: float) -> str:
    return ("+" if v > 0 else "") + f"{v:.1f}".replace("-", "−") + " dB"


def f_hz(v: float) -> str:
    return f"{v / 1000:g} kHz" if v >= 1000 else f"{v:g} Hz"


def f_ratio(v: float) -> str:
    return "∞ : 1" if math.isinf(v) else f"{v:g} : 1"


def f_ms(v: float) -> str:
    return f"{v / 1000:g} s" if v >= 1000 else f"{v:g} ms"


def f_pan(v: float) -> str:
    v = int(v)
    return "център" if v == 0 else (f"L {-v}" if v < 0 else f"R {v}")


def nearest_index(values, v) -> int:
    if v == NEG_INF:
        return 0
    if v == math.inf and math.inf in values:
        return values.index(math.inf)
    best, bi = math.inf, 0
    for i, x in enumerate(values):
        if math.isinf(x):
            continue
        d = abs(x - v)
        if d < best:
            best, bi = d, i
    return bi


# ---------------------------------------------------------------------------
# Връзка с услугата: service.Service притежава устройството и състоянието в своя нишка,
# а Worker пренася събитията ѝ в главната нишка на GTK.
# ---------------------------------------------------------------------------
def svc_path(path: tuple) -> str:
    """Път на елемент -> път на model.set_path: ("ch1", "eq", "bands", "Low", "freq") -> ch1.eq.Low.freq."""
    if path[0] == "switches":
        return f"switch.{path[1]}"
    return ".".join(p for p in path if p != "bands")


class Worker(service.Listener):
    def __init__(self, win: "MainWindow"):
        self.win = win
        self._stop_ev = threading.Event()
        self.svc = service.Service(self)

    def start(self) -> None:
        self.svc.start()

    def refresh(self) -> None:
        self.svc.refresh()

    def stop(self) -> None:
        self._stop_ev.set()
        self.svc.stop(wait=False)

    def join(self, timeout: float | None = None) -> None:
        self.svc.join(timeout)

    def _post(self, fn, *args) -> None:
        """Към главната нишка. Спрян работник (напр. след „Пусни демо режим“) вече не пипа прозореца."""
        GLib.idle_add(self._deliver, fn, args)

    def _deliver(self, fn, args):
        if not self._stop_ev.is_set():
            fn(*args)
        return False

    # ---- събития на услугата (от нейната нишка) --------------------------
    def on_connected(self, name, firmware, state) -> None:
        self._post(self.win.on_connected, name, firmware, state)

    def on_disconnected(self, message, _code) -> None:
        self._post(self.win.on_disconnected, message)

    def on_state(self, state, cause) -> None:
        # промените от самия прозорец вече са в него; другите (бутоните на миксера, пресет,
        # реверберация, четене наново) се прилагат с най-новото състояние в момента на доставката
        if cause not in ("set", "switch"):
            self._post(self._fresh_state)

    def _fresh_state(self) -> None:
        st = self.svc.snapshot()
        if st is not None:
            self.win.on_state(st)

    def on_status(self, st) -> None:
        log = os.environ.get("AG03CTL_STATUSLOG")
        if log:   # за изследване: записва всяка промяна на байтовете за състояние
            key = (st.byte1, st.tail)
            if key != getattr(self, "_last_tail", None):
                self._last_tail = key
                with open(log, "a") as f:
                    f.write(f"{time.strftime('%H:%M:%S')} byte1={st.byte1:02x} tail={st.tail.hex(' ')} "
                            f"bits={st.raw_bits:08b}\n")
        self._post(self.win.on_status, st)

    def on_toast(self, text, _code) -> None:
        self._post(self.win.toast, text)

    def on_first_backup(self, name) -> None:
        self._post(self.win.on_first_backup, name)


# ---------------------------------------------------------------------------
# Елементи
# ---------------------------------------------------------------------------
class ParamRow(Adw.ActionRow):
    """Ред с плъзгач и стойност. values = дискретен списък или (lo, hi, step)."""

    def __init__(self, title, on_change, fmt, values=None, lo=0.0, hi=1.0, step=1.0, subtitle=None):
        super().__init__(title=title)
        if subtitle:
            self.set_subtitle(subtitle)
        self.values = list(values) if values is not None else None
        self.step = step
        self.fmt = fmt
        self.on_change = on_change
        if self.values is not None:
            self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, len(self.values) - 1, 1)
        else:
            self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lo, hi, step)
        self.scale.set_draw_value(False)
        self.scale.set_size_request(300, -1)
        self.scale.set_valign(Gtk.Align.CENTER)
        self.label = Gtk.Label(width_chars=10, xalign=1.0)
        self.label.add_css_class("numeric")
        self.add_suffix(self.scale)
        self.add_suffix(self.label)
        self._block = False
        self.scale.connect("value-changed", self._changed)
        sc = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.VERTICAL)
        sc.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        sc.connect("scroll", self._on_scroll)
        self.scale.add_controller(sc)

    def _on_scroll(self, ctl, _dx, dy):
        # колелото на мишката превърта страницата, а не плъзгача
        sw = self.get_ancestor(Gtk.ScrolledWindow)
        if sw:
            factor = 1.0 if ctl.get_unit() == Gdk.ScrollUnit.SURFACE else 50.0
            adj = sw.get_vadjustment()
            adj.set_value(adj.get_value() + dy * factor)
        return True

    def value(self):
        v = self.scale.get_value()
        if self.values is not None:
            return self.values[int(round(v))]
        return round(round(v / self.step) * self.step, 2)

    def set(self, value) -> None:
        self._block = True
        try:
            if self.values is not None:
                self.scale.set_value(nearest_index(self.values, value))
            else:
                self.scale.set_value(value)
        finally:
            self._block = False
        self.label.set_label(self.fmt(self.value()))

    def _changed(self, *_):
        val = self.value()
        self.label.set_label(self.fmt(val))
        if not self._block:
            self.on_change(val)


class PcVolumeRow(Adw.ActionRow):
    """Сила на звука на устройство в PipeWire (изход към AG03 или вход от него)."""

    def __init__(self, title: str, subtitle: str, kind: str):
        super().__init__(title=title, subtitle=subtitle)
        self.kind = kind
        self.node = None
        self._block = False
        self._pending = 0
        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 150, 1)
        self.scale.set_draw_value(False)
        self.scale.set_size_request(260, -1)
        self.scale.set_valign(Gtk.Align.CENTER)
        self.scale.add_mark(100, Gtk.PositionType.BOTTOM, None)
        self.label = Gtk.Label(width_chars=6, xalign=1.0)
        self.label.add_css_class("numeric")
        self.mute = Gtk.ToggleButton(icon_name="audio-volume-muted-symbolic", valign=Gtk.Align.CENTER,
                                     tooltip_text="Заглуши")
        self.mute.add_css_class("flat")
        self.add_suffix(self.scale)
        self.add_suffix(self.label)
        self.add_suffix(self.mute)
        self.scale.connect("value-changed", self._on_scale)
        self.mute.connect("toggled", self._on_mute)

    def refresh(self, node: str | None) -> None:
        self.node = node
        self.set_sensitive(node is not None)
        if node is None or self._pending:
            return
        vm = pcaudio.get_volume(self.kind, node)
        if vm is None:
            return
        self._block = True
        self.scale.set_value(vm[0])
        self.mute.set_active(vm[1])
        self._block = False
        self.label.set_label(f"{vm[0]}%")

    def _on_scale(self, *_):
        v = int(self.scale.get_value())
        self.label.set_label(f"{v}%")
        if self._block or not self.node:
            return
        if self._pending:
            GLib.source_remove(self._pending)
        self._pending = GLib.timeout_add(80, self._apply)

    def _apply(self):
        self._pending = 0
        if self.node:
            pcaudio.set_volume(self.kind, self.node, int(self.scale.get_value()))
        return False

    def _on_mute(self, *_):
        if not self._block and self.node:
            pcaudio.set_mute(self.kind, self.node, self.mute.get_active())


class EqGraph(Gtk.DrawingArea):
    """Честотна характеристика на HPF + 4-те ленти на EQ."""

    def __init__(self):
        super().__init__()
        self.set_content_height(170)
        self.set_hexpand(True)
        self.set_margin_top(6)
        self.set_margin_bottom(6)
        self.ch = None
        self.set_draw_func(self._draw)

    def update(self, ch_state) -> None:
        self.ch = ch_state
        self.queue_draw()

    def _filters(self):
        out = []
        c = self.ch
        if not c:
            return out
        if c["hpf"]["on"]:
            out.append(dsp.design(dsp.HPF2, c["hpf"]["freq"], 0.0, dsp.HPF_Q))
        if c["eq"]["on"]:
            for band, b in c["eq"]["bands"].items():
                q = b["q"] if b["type"] == dsp.PEAK else dsp.HPF_Q
                out.append(dsp.design(b["type"], b["freq"], b["gain"], q))
        return out

    def _draw(self, _area, cr, w, h):
        fg = self.get_color()
        try:
            acc = Adw.StyleManager.get_default().get_accent_color_rgba()
        except AttributeError:
            acc = Gdk.RGBA()
            acc.parse("#3584e4")
        lo, hi = math.log10(20), math.log10(20000)
        dbr = 18.0

        def x_of(f):
            return (math.log10(f) - lo) / (hi - lo) * w

        def y_of(db):
            return h / 2 - db / dbr * (h / 2 - 8)

        cr.set_line_width(1)
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.12)
        for f in (50, 100, 200, 500, 1000, 2000, 5000, 10000):
            cr.move_to(x_of(f) + 0.5, 0)
            cr.line_to(x_of(f) + 0.5, h)
        for db in (-12, -6, 6, 12):
            cr.move_to(0, y_of(db) + 0.5)
            cr.line_to(w, y_of(db) + 0.5)
        cr.stroke()
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.3)
        cr.move_to(0, y_of(0) + 0.5)
        cr.line_to(w, y_of(0) + 0.5)
        cr.stroke()
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.55)
        cr.set_font_size(10)
        for f, t in ((100, "100"), (1000, "1k"), (10000, "10k")):
            cr.move_to(x_of(f) + 3, h - 4)
            cr.show_text(t)
        for db in (-12, 12):
            cr.move_to(3, y_of(db) - 3)
            cr.show_text(f"{db:+d}")

        filters = self._filters()
        pts = []
        n = max(2, int(w / 2))
        for i in range(n + 1):
            f = 10 ** (lo + (hi - lo) * i / n)
            z1 = cmath.exp(-1j * 2 * math.pi * f / dsp.FS)
            z2 = z1 * z1
            mag = 1.0
            for bq in filters:
                num = bq.b0 + bq.b1 * z1 + bq.b2 * z2
                den = 1 - bq.a1 * z1 - bq.a2 * z2
                mag *= abs(num / den) if den != 0 else 1.0
            db = 20 * math.log10(max(mag, 1e-6))
            pts.append((x_of(f), y_of(max(-dbr - 4, min(dbr + 4, db)))))
        cr.set_source_rgba(acc.red, acc.green, acc.blue, 0.18)
        cr.move_to(pts[0][0], y_of(0))
        for x, y in pts:
            cr.line_to(x, y)
        cr.line_to(pts[-1][0], y_of(0))
        cr.close_path()
        cr.fill()
        cr.set_source_rgba(acc.red, acc.green, acc.blue, 1.0)
        cr.set_line_width(2)
        cr.move_to(*pts[0])
        for x, y in pts[1:]:
            cr.line_to(x, y)
        cr.stroke()


class CompGraph(Gtk.DrawingArea):
    """Характеристика на компресора + живо входно ниво и намаляване на усилването (GR).

    Точката е измерена: входното ниво на канала и текущото усилване на компресора,
    което миксерът изпраща в потока с нивата.
    """
    IN_MIN, IN_MAX = -60.0, 0.0
    OUT_MIN, OUT_MAX = -60.0, 12.0
    GR_MAX = 20.0

    def __init__(self):
        super().__init__()
        self.set_content_height(230)
        self.set_hexpand(True)
        self.params = None
        self.active = True
        self.makeup = 0.0
        self.in_db = NEG_INF
        self.gain_db = None
        self.gr = 0.0
        self.gr_peak = (0.0, 0.0)
        self.set_draw_func(self._draw)

    def set_params(self, comp: dict, active: bool) -> None:
        self.params = dict(comp)
        self.active = active
        self.makeup = dsp.comp_makeup_db(comp["threshold"], comp["ratio"], comp["gain"])
        self.queue_draw()

    def live(self, in_db: float, gain_db: float | None) -> None:
        in_db = self.IN_MIN - 1 if in_db == NEG_INF else in_db
        old = self.in_db if self.in_db != NEG_INF else self.IN_MIN - 1
        self.in_db = in_db if in_db > old else max(in_db, old - 2.0)
        self.gain_db = gain_db
        gr = 0.0
        if gain_db is not None and gain_db != NEG_INF and self.active:
            gr = max(0.0, min(self.GR_MAX, self.makeup - gain_db))
        self.gr = gr if gr > self.gr else max(gr, self.gr - 0.5)
        now = time.monotonic()
        if self.gr >= self.gr_peak[0] or now - self.gr_peak[1] > 1.5:
            self.gr_peak = (self.gr, now)
        self.queue_draw()

    def _draw(self, _area, cr, w, h):
        if not self.params:
            return
        fg = self.get_color()
        try:
            acc = Adw.StyleManager.get_default().get_accent_color_rgba()
        except AttributeError:
            acc = Gdk.RGBA()
            acc.parse("#3584e4")
        x0, y0 = 34.0, 8.0
        pw = max(50.0, w - x0 - 78.0)
        ph = max(50.0, h - y0 - 22.0)

        def X(db):
            return x0 + (db - self.IN_MIN) / (self.IN_MAX - self.IN_MIN) * pw

        def Y(db):
            db = max(self.OUT_MIN, min(self.OUT_MAX, db))
            return y0 + (self.OUT_MAX - db) / (self.OUT_MAX - self.OUT_MIN) * ph

        thr = float(self.params["threshold"])
        ratio = self.params["ratio"]
        dim = 1.0 if self.active else 0.35

        # мрежа и надписи
        cr.set_line_width(1)
        cr.set_font_size(10)
        for db in range(-60, 1, 12):
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.12)
            cr.move_to(X(db) + 0.5, y0)
            cr.line_to(X(db) + 0.5, y0 + ph)
            cr.stroke()
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.55)
            cr.move_to(X(db) - 8, y0 + ph + 13)
            cr.show_text(f"{db}")
        for db in range(-48, 13, 12):
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.12 if db else 0.3)
            cr.move_to(x0, Y(db) + 0.5)
            cr.line_to(x0 + pw, Y(db) + 0.5)
            cr.stroke()
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.55)
            cr.move_to(2, Y(db) + 4)
            cr.show_text(f"{db:+d}" if db else "0")
        cr.move_to(x0 + pw - 52, y0 + ph - 6)
        cr.show_text("вход, dB")
        cr.move_to(x0 + 4, y0 + 10)
        cr.show_text("изход, dB")

        # линия 1:1 (без обработка)
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.35)
        cr.set_dash([4, 4])
        cr.move_to(X(self.IN_MIN), Y(self.IN_MIN))
        cr.line_to(X(self.IN_MAX), Y(self.IN_MAX))
        cr.stroke()
        # праг
        if self.IN_MIN < thr < self.IN_MAX:
            cr.set_source_rgba(acc.red, acc.green, acc.blue, 0.5 * dim)
            cr.move_to(X(thr) + 0.5, y0)
            cr.line_to(X(thr) + 0.5, y0 + ph)
            cr.stroke()
        cr.set_dash([])
        if self.IN_MIN < thr < self.IN_MAX:
            cr.set_source_rgba(acc.red, acc.green, acc.blue, 0.9 * dim)
            cr.move_to(min(X(thr) + 4, x0 + pw - 60), y0 + ph - 20)
            cr.show_text(f"праг {thr:g}".replace("-", "−"))

        # зона на компресия
        cr.set_source_rgba(acc.red, acc.green, acc.blue, 0.10 * dim)
        cr.move_to(X(thr), Y(dsp.comp_curve(thr, thr, ratio, self.makeup)))
        cr.line_to(X(self.IN_MAX), Y(dsp.comp_curve(self.IN_MAX, thr, ratio, self.makeup)))
        cr.line_to(X(self.IN_MAX), Y(self.IN_MAX + self.makeup))
        cr.close_path()
        cr.fill()

        # характеристика
        cr.set_source_rgba(acc.red, acc.green, acc.blue, dim)
        cr.set_line_width(2.5)
        steps = 120
        for i in range(steps + 1):
            x_db = self.IN_MIN + (self.IN_MAX - self.IN_MIN) * i / steps
            y = Y(dsp.comp_curve(x_db, thr, ratio, self.makeup))
            if i == 0:
                cr.move_to(X(x_db), y)
            else:
                cr.line_to(X(x_db), y)
        cr.stroke()

        # жива точка
        if self.active and self.gain_db is not None and self.in_db > self.IN_MIN:
            px, py = X(min(self.in_db, self.IN_MAX)), Y(self.in_db + self.gain_db)
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.9)
            cr.arc(px, py, 6.5, 0, 2 * math.pi)
            cr.fill()
            cr.set_source_rgba(acc.red, acc.green, acc.blue, 1.0)
            cr.arc(px, py, 4.5, 0, 2 * math.pi)
            cr.fill()

        # лента за намаляване на усилването (GR)
        bx, bw = x0 + pw + 30, 16.0
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.1)
        cr.rectangle(bx, y0, bw, ph)
        cr.fill()
        if self.active and self.gr > 0.05:
            cr.set_source_rgb(1.0, 0.47, 0.0)
            cr.rectangle(bx, y0, bw, self.gr / self.GR_MAX * ph)
            cr.fill()
        if self.active and self.gr_peak[0] > 0.05:
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.8)
            cr.rectangle(bx, y0 + self.gr_peak[0] / self.GR_MAX * ph - 1, bw, 2)
            cr.fill()
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.55)
        for db in (0, 5, 10, 15, 20):
            yy = y0 + db / self.GR_MAX * ph
            cr.move_to(bx - 16, yy + 4)
            cr.show_text(f"{db}")
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.8)
        cr.move_to(bx - 2, y0 + ph + 13)
        cr.show_text("GR")
        txt = "изкл." if not self.active else (f"−{self.gr:.1f}" if self.gr >= 0.05 else "0.0")
        cr.move_to(bx + bw + 4, y0 + 10)
        cr.show_text(txt)


class Meters(Gtk.DrawingArea):
    ROWS = (("Микрофон", ("ch1_in",)), ("Микр. обработен", ("ch1_out",)),
            ("Китара", ("ch2_in",)), ("Китара обработена", ("ch2_out",)),
            ("Ефект L/R", ("fx_l", "fx_r")), ("DSP микс L/R", ("master_l", "master_r")))
    FLOOR = -60.0

    def __init__(self, rows=None):
        super().__init__()
        if rows is not None:
            self.ROWS = rows
        self.set_content_height(len(self.ROWS) * 16 + 8)
        self.set_hexpand(True)
        self.vals: dict[str, float] = {}
        self.peaks: dict[str, tuple[float, float]] = {}
        self.set_draw_func(self._draw)

    def update(self, meters: dict) -> None:
        now = time.monotonic()
        for k, v in meters.items():
            v = self.FLOOR if v == NEG_INF else max(self.FLOOR, v)
            old = self.vals.get(k, self.FLOOR)
            self.vals[k] = v if v > old else max(v, old - 1.5)
            p, t = self.peaks.get(k, (self.FLOOR, 0.0))
            if v >= p or now - t > 1.5:
                self.peaks[k] = (v, now)
        self.queue_draw()

    def clear(self) -> None:
        self.vals.clear()
        self.peaks.clear()
        self.queue_draw()

    def _draw(self, _area, cr, w, h):
        fg = self.get_color()
        label_w = 120
        bar_w = w - label_w - 8
        cr.set_font_size(11)
        for i, (label, keys) in enumerate(self.ROWS):
            y = 4 + i * 16
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.8)
            cr.move_to(0, y + 11)
            cr.show_text(label)
            sub_h = 12 / len(keys)
            for j, k in enumerate(keys):
                yy = y + j * sub_h
                cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.1)
                cr.rectangle(label_w, yy, bar_w, sub_h - (1 if len(keys) > 1 else 0))
                cr.fill()
                v = self.vals.get(k, self.FLOOR)
                frac = (v - self.FLOOR) / -self.FLOOR
                for seg_end, rgb in ((-18.0, (0.18, 0.76, 0.49)), (-6.0, (0.96, 0.83, 0.18)), (0.0, (0.88, 0.11, 0.14))):
                    seg_start = {-18.0: self.FLOOR, -6.0: -18.0, 0.0: -6.0}[seg_end]
                    a = (seg_start - self.FLOOR) / -self.FLOOR
                    b = min(frac, (seg_end - self.FLOOR) / -self.FLOOR)
                    if b > a:
                        cr.set_source_rgb(*rgb)
                        cr.rectangle(label_w + a * bar_w, yy, (b - a) * bar_w, sub_h - (1 if len(keys) > 1 else 0))
                        cr.fill()
                p = self.peaks.get(k, (self.FLOOR, 0))[0]
                if p > self.FLOOR:
                    px = label_w + (p - self.FLOOR) / -self.FLOOR * bar_w
                    cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.8)
                    cr.rectangle(px - 1, yy, 2, sub_h - (1 if len(keys) > 1 else 0))
                    cr.fill()


# ---------------------------------------------------------------------------
# Главен прозорец
# ---------------------------------------------------------------------------
class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app, demo: bool = False):
        super().__init__(application=app, title="AG03 контролер")
        self.set_default_size(900, 920)
        self.demo = False                # симулиран миксер (sim.SimDevice) вместо истинския
        self.state: dict | None = None
        self.model_name = ""
        self.setters: list = []          # (път, функция за задаване) – за обновяване от състоянието
        self.switch_rows: dict = {}
        self.graphs: dict[int, EqGraph] = {}
        self.comp_graphs: dict[int, CompGraph] = {}
        self.band_rows: dict = {}

        self.toasts = Adw.ToastOverlay()
        tv = Adw.ToolbarView()
        header = Adw.HeaderBar()
        self.view = Adw.ViewStack()
        switcher = Adw.ViewSwitcher(stack=self.view, policy=Adw.ViewSwitcherPolicy.WIDE)
        header.set_title_widget(switcher)
        refresh = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Прочети отново от миксера")
        refresh.connect("clicked", lambda *_: self.worker.refresh())
        header.pack_end(refresh)
        self.demo_badge = Gtk.Label(label="ДЕМО", visible=False,
                                    tooltip_text="Демо режим: симулиран миксер. Нищо не се праща към AG03.")
        self.demo_badge.add_css_class("heading")
        self.demo_badge.add_css_class("warning")
        header.pack_start(self.demo_badge)
        tv.add_top_bar(header)

        self.main_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.status_page = Adw.StatusPage(icon_name="audio-card-symbolic", title="Търся AG03…",
                                          description="Свържете миксера по USB.")
        self.demo_button = Gtk.Button(label="Пусни демо режим", halign=Gtk.Align.CENTER,
                                      tooltip_text="Симулиран миксер до затварянето на прозореца")
        self.demo_button.add_css_class("pill")
        self.demo_button.connect("clicked", self._on_demo_clicked)
        self.status_page.set_child(self.demo_button)
        self.main_stack.add_named(self.status_page, "wait")

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.view.set_vexpand(True)
        content.append(self.view)
        meter_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        meter_box.add_css_class("toolbar")
        meter_box.set_margin_start(12)
        meter_box.set_margin_end(12)
        meter_box.set_margin_top(4)
        meter_box.set_margin_bottom(6)
        top = Gtk.Box(spacing=6)
        t = Gtk.Label(label="Нива в DSP-то", xalign=0.0)
        t.add_css_class("heading")
        top.append(t)
        note = Gtk.Label(label="звукът от компютъра не минава през DSP-то и не се показва",
                         xalign=0.0, hexpand=True)
        note.add_css_class("dim-label")
        note.add_css_class("caption")
        top.append(note)
        self.dev_label = Gtk.Label(xalign=1.0)
        self.dev_label.add_css_class("dim-label")
        self.dev_label.add_css_class("caption")
        top.append(self.dev_label)
        meter_box.append(top)
        self.meters = Meters()
        meter_box.append(self.meters)
        content.append(Gtk.Separator())
        content.append(meter_box)
        self.main_stack.add_named(content, "main")

        self.view.add_titled_with_icon(self._channel_page(1), "ch1", "Микрофон",
                                       "audio-input-microphone-symbolic")
        self.view.add_titled_with_icon(self._channel_page(2), "ch2", "Китара", "audio-card-symbolic")
        self.view.add_titled_with_icon(self._effect_page(), "fx", "Ефект", "weather-fog-symbolic")
        self.view.add_titled_with_icon(self._outputs_page(), "out", "Изходи", "audio-speakers-symbolic")
        self.view.add_titled_with_icon(self._preset_page(), "presets", "Пресети", "document-save-symbolic")

        tv.set_content(self.main_stack)
        self.toasts.set_child(tv)
        self.set_content(self.toasts)
        self.main_stack.set_visible_child_name("wait")

        if demo:
            self._set_demo()
        self.worker = Worker(self)
        self.worker.start()
        self.connect("close-request", self._on_close)

    # ---- помощни ---------------------------------------------------------
    def toast(self, text: str) -> None:
        self.toasts.add_toast(Adw.Toast.new(text))

    def _title(self) -> str:
        return f"{self.model_name or 'AG03'} контролер" + (" (демо)" if self.demo else "")

    def _set_demo(self) -> None:
        self.demo = True
        self.demo_badge.set_visible(True)
        self.demo_button.set_visible(False)
        self.set_title(self._title())

    def _on_demo_clicked(self, *_) -> None:
        """Превключва прозореца към симулирания миксер до затварянето му."""
        model.set_demo(True)
        self._set_demo()
        self.status_page.set_description("Пускам симулирания миксер…")
        self.worker.stop()
        self.worker = Worker(self)
        self.worker.start()

    def _get(self, path):
        d = self.state
        for p in path:
            d = d[p]
        return d

    def _put(self, path, value) -> None:
        d = self.state
        for p in path[:-1]:
            d = d[p]
        d[path[-1]] = value

    def _changed(self, path, _key, value) -> None:
        """Промяна от елемент. Ключът за запис (_key) вече се извежда от пътя в услугата."""
        if self.state is None:
            return
        try:
            value = self.worker.svc.set(svc_path(path), value)   # закръглената стойност
        except service.ServiceError as e:
            self.toast(str(e))
            self._sync_widgets(path)
            return
        self._put(path, value)
        if path[0] in ("ch1", "ch2"):
            ch = int(path[0][2:])
            self.graphs[ch].update(self.state[path[0]])
            self._update_band_subtitles(ch)
        self._update_comp_graphs()
        self._sync_widgets(path)

    def _sync_widgets(self, path) -> None:
        # един и същ параметър може да има няколко елемента (напр. изпращане към ефекта)
        for p, setter, widget in self.setters:
            if p == tuple(path):
                setter(self._get(p))

    def _bind_scale(self, group, title, path, key, fmt, subtitle=None, **kw) -> ParamRow:
        row = ParamRow(title, lambda v: self._changed(path, key, v), fmt, subtitle=subtitle, **kw)
        group.add(row)
        self.setters.append((tuple(path), row.set, row))
        return row

    def _bind_switch(self, group, title, path, key, subtitle=None) -> Adw.SwitchRow:
        row = Adw.SwitchRow(title=title)
        if subtitle:
            row.set_subtitle(subtitle)
        row._block = False

        def on_active(r, _p):
            if not r._block:
                self._changed(path, key, r.get_active())

        def setter(v):
            row._block = True
            row.set_active(bool(v))
            row._block = False

        row.connect("notify::active", on_active)
        group.add(row)
        self.setters.append((tuple(path), setter, row))
        return row

    def _group_with_switch(self, title, path, key, description=None) -> Adw.PreferencesGroup:
        """Група с превключвател „включен“ в заглавието."""
        g = Adw.PreferencesGroup(title=title)
        if description:
            g.set_description(description)
        sw = Gtk.Switch(valign=Gtk.Align.CENTER, tooltip_text="Включен/изключен")
        sw._block = False

        def on_active(w, _p):
            if not w._block:
                self._changed(path, key, w.get_active())

        def setter(v):
            sw._block = True
            sw.set_active(bool(v))
            sw._block = False

        sw.connect("notify::active", on_active)
        g.set_header_suffix(sw)
        self.setters.append((tuple(path), setter, sw))
        return g

    def _hw_switch(self, group, title, name, subtitle) -> Adw.SwitchRow:
        row = self._bind_switch(group, title, ("switches", name), f"switch.{name}", subtitle)
        self.switch_rows[name] = row
        return row

    # ---- страници --------------------------------------------------------
    def _page(self) -> Adw.PreferencesPage:
        return Adw.PreferencesPage()

    def _channel_page(self, ch: int) -> Adw.PreferencesPage:
        page = self._page()
        c = f"ch{ch}"

        g = Adw.PreferencesGroup(title="1-TOUCH DSP",
                                 description="Същите бутони като на панела на миксера." if ch == 1 else
                                 "Китарният вход CH2G (превключвателят GUITAR/LINE трябва да е включен).")
        if ch == 1:
            self._hw_switch(g, "COMP/EQ", "ch1_compeq", "Включва компресора и еквалайзера на канала")
            self._hw_switch(g, "EFFECT", "ch1_fx", "Реверберация за микрофона")
        else:
            self._hw_switch(g, "EFFECT", "ch2_fx", "Реверберация за канал 2")
            self._hw_switch(g, "AMP SIM", "ch2_ampsim",
                            "Симулатор на китарен усилвател. На AG03 се включва само оттук.")
            self.amp_names = list(model.AMP_TYPES) + [model.CUSTOM]     # id; показват се надписите
            self.amp_type = Adw.ComboRow(title="Тип усилвател",
                                         model=Gtk.StringList.new([model.type_label(n, "amp")
                                                                   for n in self.amp_names]),
                                         subtitle="Точните настройки на пресетите на Yamaha")
            self.amp_type._block = False
            self.amp_type.connect("notify::selected", self._on_amp_type)
            g.add(self.amp_type)
        page.add(g)

        g = self._group_with_switch("Филтър за ниски честоти (HPF)", (c, "hpf", "on"), f"{c}.hpf.on",
                                    "Реже бумтене, вибрации и шум от стойката.")
        self._bind_scale(g, "Честота", (c, "hpf", "freq"), f"{c}.hpf.freq", f_hz, values=HPF_FREQS)
        page.add(g)

        g = self._group_with_switch("Компресор", (c, "comp", "on"), f"{c}.comp.on",
                                    "Изравнява силата на гласа. Точката показва живото входно ниво, "
                                    "лентата GR – колко намалява усилването в момента.")
        cg = CompGraph()
        self.comp_graphs[ch] = cg
        frame = Gtk.Frame()
        frame.add_css_class("card")
        frame.set_child(cg)
        g.add(frame)
        page.add(g)
        g = Adw.PreferencesGroup()
        k = f"{c}.comp"
        self._bind_scale(g, "Праг", (c, "comp", "threshold"), k, f_gain, lo=-90, hi=0, step=1)
        self._bind_scale(g, "Съотношение", (c, "comp", "ratio"), k, f_ratio, values=dsp.RATIOS)
        self._bind_scale(g, "Атака", (c, "comp", "attack"), k, f_ms, lo=0, hi=100, step=1)
        self._bind_scale(g, "Освобождаване", (c, "comp", "release"), k, f_ms, values=dsp.RELEASES)
        self._bind_scale(g, "Усилване", (c, "comp", "gain"), k, f_gain, lo=-30, hi=18, step=0.1,
                         subtitle="Миксерът го прилага през 1 dB")
        page.add(g)

        g = self._group_with_switch("Еквалайзер", (c, "eq", "on"), f"{c}.eq.on",
                                    "Кривата включва и HPF филтъра.")
        graph = EqGraph()
        self.graphs[ch] = graph
        frame = Gtk.Frame()
        frame.add_css_class("card")
        frame.set_child(graph)
        g.add(frame)
        page.add(g)
        g = Adw.PreferencesGroup()
        for band in dsp.BANDS:
            exp = Adw.ExpanderRow(title=BAND_LABELS[band])
            self.band_rows[(ch, band)] = exp
            bp = (c, "eq", "bands", band)
            bk = f"{c}.eq.{band}"
            if len(dsp.BAND_TYPES[band]) > 1:
                shelf = dsp.BAND_TYPES[band][1]
                combo = Adw.ComboRow(title="Тип", model=Gtk.StringList.new(
                    ["Peak (камбана)", "Shelf (рафт)"]))
                combo._block = False

                def on_sel(r, _p, bp=bp, bk=bk, shelf=shelf, ch=ch, band=band):
                    if r._block:
                        return
                    self._changed(bp + ("type",), bk, dsp.PEAK if r.get_selected() == 0 else shelf)
                    self._update_q_sensitivity(ch, band)

                def set_type(v, combo=combo):
                    combo._block = True
                    combo.set_selected(0 if v == dsp.PEAK else 1)
                    combo._block = False

                combo.connect("notify::selected", on_sel)
                exp.add_row(combo)
                self.setters.append((bp + ("type",), set_type, combo))
            for title, field, fmt, kw in (
                    ("Честота", "freq", f_hz, {"values": dsp.FREQS}),
                    ("Усилване", "gain", f_gain, {"lo": -18, "hi": 18, "step": 0.5}),
                    ("Q (ширина)", "q", lambda v: f"{v:g}", {"values": dsp.QS})):
                row = ParamRow(title, lambda v, p=bp + (field,), k=bk: self._changed(p, k, v), fmt, **kw)
                exp.add_row(row)
                self.setters.append((bp + (field,), row.set, row))
                if field == "q":
                    self.band_rows[(ch, band, "q")] = row
            g.add(exp)
        page.add(g)

        g = Adw.PreferencesGroup(title="Ниво и баланс")
        self._bind_scale(g, "Баланс", (c, "pan"), f"{c}.pan", f_pan, lo=-63, hi=63, step=1)
        self._bind_scale(g, "Изходно ниво", (c, "out_level"), f"{c}.out_level", f_db, values=FADER_VALUES)
        self._bind_scale(g, "Към ефекта", (c, "fx_send"), f"{c}.fx_send", f_db, values=FADER_VALUES,
                         subtitle="Колко от сигнала отива в реверберацията")
        page.add(g)
        return page

    def _effect_page(self) -> Adw.PreferencesPage:
        page = self._page()
        g = Adw.PreferencesGroup(title="Реверберация (SPX)",
                                 description="Типовете и времето използват точните стойности, които "
                                             "записва официалният софтуер на Yamaha.")
        self.rev_type_names = list(model.REV_TYPES) + [model.CUSTOM]   # id; показват се надписите
        self.rev_type = Adw.ComboRow(title="Тип", model=Gtk.StringList.new(
            [model.type_label(n) for n in self.rev_type_names]))
        self.rev_type._block = False
        self.rev_type.connect("notify::selected", self._on_rev_type)
        g.add(self.rev_type)
        self.rev_time = ParamRow("Време", self._on_rev_time, lambda v: f"{v:g} s", values=model.REV_TIMES,
                                 subtitle="Засега само за тип Default")
        g.add(self.rev_time)
        self._bind_scale(g, "Ниво на ефекта", ("reverb", "out_level"), "reverb.out_level", f_db,
                         values=FADER_VALUES)
        self._bind_scale(g, "Dry/Wet", ("reverb", "dry_wet"), "reverb.dry_wet", f_db, values=FADER_VALUES)
        page.add(g)
        g = Adw.PreferencesGroup(title="Изпращане към ефекта")
        self._bind_scale(g, "Микрофон (CH1)", ("ch1", "fx_send"), "ch1.fx_send", f_db, values=FADER_VALUES)
        self._bind_scale(g, "Китара (CH2)", ("ch2", "fx_send"), "ch2.fx_send", f_db, values=FADER_VALUES)
        page.add(g)
        g = Adw.PreferencesGroup(title="Включване")
        row = Adw.ActionRow(title="Бутоните EFFECT", subtitle="Включват се от страниците на каналите "
                                                             "или от панела на миксера.")
        g.add(row)
        page.add(g)
        return page

    def _outputs_page(self) -> Adw.PreferencesPage:
        page = self._page()
        g = Adw.PreferencesGroup(title="Микс в миксера",
                                 description="С какво ниво и баланс каналите влизат в общия микс "
                                             "(същите контроли като на страниците на каналите).")
        self._bind_scale(g, "Микрофон – ниво", ("ch1", "out_level"), "ch1.out_level", f_db, values=FADER_VALUES)
        self._bind_scale(g, "Микрофон – баланс", ("ch1", "pan"), "ch1.pan", f_pan, lo=-63, hi=63, step=1)
        self._bind_scale(g, "Китара – ниво", ("ch2", "out_level"), "ch2.out_level", f_db, values=FADER_VALUES)
        self._bind_scale(g, "Китара – баланс", ("ch2", "pan"), "ch2.pan", f_pan, lo=-63, hi=63, step=1)
        self._bind_scale(g, "Реверберация – ниво", ("reverb", "out_level"), "reverb.out_level", f_db,
                         values=FADER_VALUES)
        page.add(g)

        g = Adw.PreferencesGroup(title="Компютър (USB)",
                                 description="AG03 няма хардуерна сила на звука за USB – прилага я PipeWire.")
        self.pc_play = PcVolumeRow("Звук от компютъра", "Колко силно компютърът подава звук към AG03", "sink")
        self.pc_rec = PcVolumeRow("Запис от AG03", "Нивото, с което компютърът записва от AG03", "source")
        g.add(self.pc_play)
        g.add(self.pc_rec)
        self.pc_meter_switch = Adw.SwitchRow(
            title="Индикатори за звука на компютъра",
            subtitle="Измерва звука от и към компютъра. Нищо не се записва, но системата може да покаже, "
                     "че се ползва микрофон.")
        self.pc_meter_switch.set_active(bool(model.load_settings().get("pc_meters", False)))
        self.pc_meter_switch.connect("notify::active", self._on_pc_meter_switch)
        g.add(self.pc_meter_switch)
        self.pc_meters = Meters((("От компютъра", ("pc_out_l", "pc_out_r")),
                                 ("Към компютъра", ("pc_in_l", "pc_in_r"))))
        self.pc_meters.set_margin_top(8)
        g.add(self.pc_meters)
        page.add(g)

        g = Adw.PreferencesGroup(title="Превключватели на панела",
                                 description="Показват текущото положение. На AG03 са механични и не "
                                             "могат да се управляват от софтуер.")
        self.to_pc_rows = {}
        for code, title, sub in (
                (1, "TO PC – DRY CH 1-2G", "Към компютъра отиват CH1 и CH2G поотделно, без нивата от панела – за запис."),
                (2, "TO PC – INPUT MIX", "Към компютъра отива микса на миксера, без звука от компютъра."),
                (3, "TO PC – LOOPBACK", "Микса плюс звука от компютъра – за стрийминг. При запис в DAW води до ехо.")):
            row = Adw.ActionRow(title=title, subtitle=sub)
            icon = Gtk.Image.new_from_icon_name("object-select-symbolic")
            icon.set_visible(False)
            row.add_prefix(icon)
            row._icon = icon
            g.add(row)
            self.to_pc_rows[code] = row
        self.mm_row = Adw.ActionRow(title="MONITOR MUTE",
                                    subtitle="Спира директното слушане на CH1 и CH2G в мониторите и слушалките.")
        self.mm_label = Gtk.Label()
        self.mm_label.add_css_class("heading")
        self.mm_row.add_suffix(self.mm_label)
        g.add(self.mm_row)
        g.add(Adw.ActionRow(title="Слушалки и монитори",
                            subtitle="Силата им се регулира само с копчетата на панела."))
        page.add(g)
        self._pc_level_meters: list = []
        self._pc_nodes = (None, None)
        self._refresh_pc()
        GLib.timeout_add_seconds(2, self._refresh_pc)
        return page

    def _refresh_pc(self):
        nodes = pcaudio.find_nodes()
        changed = nodes != self._pc_nodes
        self._pc_nodes = nodes
        self.pc_play.refresh(nodes[0])
        self.pc_rec.refresh(nodes[1])
        if changed:
            self._restart_pc_meters()
        return True

    def _on_pc_meter_switch(self, row, _p):
        st = model.load_settings()
        st["pc_meters"] = row.get_active()
        model.save_settings(st)
        self._restart_pc_meters()

    def _restart_pc_meters(self) -> None:
        for m in self._pc_level_meters:
            m.stop()
        self._pc_level_meters = []
        self.pc_meters.clear()
        self.pc_meters.set_visible(self.pc_meter_switch.get_active())
        if not self.pc_meter_switch.get_active():
            return
        sink, source = self._pc_nodes

        def cb(prefix):
            def f(peaks):
                l = peaks[0]
                r = peaks[1] if len(peaks) > 1 else l
                self.pc_meters.update({f"{prefix}_l": l, f"{prefix}_r": r})
                return False
            return f

        try:
            if sink:
                self._pc_level_meters.append(pcaudio.LevelMeter(sink + ".monitor", cb("pc_out")))
            if source:
                self._pc_level_meters.append(pcaudio.LevelMeter(source, cb("pc_in")))
            for m in self._pc_level_meters:
                m.start()
        except (GLib.Error, ImportError, ValueError) as e:   # и липсващ GStreamer
            self.toast(f"Индикаторите за компютъра не тръгнаха: {getattr(e, 'message', None) or e}")

    def _rev_summary(self, name: str) -> str:
        p = model.recorded()["reverb_params"].get(name)
        if not p:
            return ("Стойностите, които са в миксера в момента" if name == model.CUSTOM
                    else "Реверберацията, с която AG03 идва от фабриката")
        return (f"Време {p['RevTime']:g} s · закъснение {p['InitialDelay']:g} ms · HPF {p['HPF']:g} Hz · "
                f"LPF {p['LPF'] / 1000:g} kHz · Diffusion {p['Diffusion']}")

    def _on_rev_type(self, row, _p):
        if row._block or not self.state:
            return
        name = self.rev_type_names[row.get_selected()]
        if name == model.CUSTOM:
            return
        try:
            self.worker.svc.reverb_type(name)    # новото състояние идва с on_state
        except service.ServiceError as e:
            self.toast(str(e))

    def _on_rev_time(self, t):
        if not self.state:
            return
        try:
            self.worker.svc.reverb_time(t)
        except service.ServiceError as e:
            self.toast(str(e))

    def _on_amp_type(self, row, _p):
        if row._block or not self.state:
            return
        name = self.amp_names[row.get_selected()]
        if name == model.CUSTOM:
            return
        try:
            self.worker.svc.amp_type(name)       # включва и AMP SIM; състоянието идва с on_state
        except service.ServiceError as e:
            self.toast(str(e))

    def _update_rev_widgets(self) -> None:
        r = self.state["reverb"]
        name = r.get("type") or model.CUSTOM
        idx = self.rev_type_names.index(name) if name in self.rev_type_names else len(self.rev_type_names) - 1
        self.rev_type._block = True
        self.rev_type.set_selected(idx)
        self.rev_type._block = False
        self.rev_type.set_subtitle(self._rev_summary(self.rev_type_names[idx]))
        self.rev_time.set_sensitive(name == "Default")
        if r.get("time"):
            self.rev_time.set(r["time"])

    def _update_amp_widget(self) -> None:
        name = self.state.get("amp", {}).get("type", model.CUSTOM)
        idx = self.amp_names.index(name) if name in self.amp_names else len(self.amp_names) - 1
        self.amp_type._block = True
        self.amp_type.set_selected(idx)
        self.amp_type._block = False

    def _update_panel(self, to_pc: int, mm: bool) -> None:
        for code, row in self.to_pc_rows.items():
            row._icon.set_visible(code == to_pc)
            if code == to_pc:
                row.add_css_class("accent")
            else:
                row.remove_css_class("accent")
        self.mm_label.set_label("вкл." if mm else "изкл.")

    def _preset_page(self) -> Adw.PreferencesPage:
        page = self._page()
        g = Adw.PreferencesGroup(title="Запазване",
                                 description="Пресетите се пазят в ~/.config/ag03ctl/presets.")
        self.preset_entry = Adw.EntryRow(title="Име на нов пресет", show_apply_button=True)
        self.preset_entry.connect("apply", self._on_save_preset)
        g.add(self.preset_entry)
        page.add(g)
        self.preset_group = Adw.PreferencesGroup(title="Запазени пресети")
        page.add(self.preset_group)
        self._preset_rows: list = []
        self._reload_presets()
        return page

    def _reload_presets(self) -> None:
        for r in self._preset_rows:
            self.preset_group.remove(r)
        self._preset_rows = []
        names = service.Service.presets()     # оригиналните настройки са първи
        if not names:
            r = Adw.ActionRow(title="Няма запазени пресети")
            r.add_css_class("dim-label")
            self.preset_group.add(r)
            self._preset_rows.append(r)
        for n in names:
            r = Adw.ActionRow(title=model.preset_label(n))
            load = Gtk.Button(label="Зареди", valign=Gtk.Align.CENTER)
            load.add_css_class("suggested-action")
            load.connect("clicked", lambda _b, n=n: self._load_preset(n))
            r.add_suffix(load)
            if not model.is_original_preset(n):
                rm = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER,
                                tooltip_text="Изтрий")
                rm.add_css_class("flat")
                rm.connect("clicked", lambda _b, n=n: self._delete_preset(n))
                r.add_suffix(rm)
            self.preset_group.add(r)
            self._preset_rows.append(r)

    def _on_save_preset(self, entry) -> None:
        if not self.state:
            return
        name = entry.get_text().strip()
        try:
            self.worker.svc.preset_save(name)
        except service.ServiceError as e:
            self.toast(str(e))
            return
        entry.set_text("")
        self._reload_presets()
        self.toast(f"Запазен пресет „{name}“")

    def _load_preset(self, name: str) -> None:
        if not self.state:
            return
        try:
            self.worker.svc.preset_load(name)    # новото състояние идва с on_state
        except service.ServiceError as e:
            self.toast(str(e))
            return
        self.toast(f"Зареден пресет „{model.preset_label(name)}“")

    def _delete_preset(self, name: str) -> None:
        try:
            self.worker.svc.preset_delete(name)
        except service.ServiceError as e:
            self.toast(str(e))
            return
        self._reload_presets()
        self.toast(f"Изтрит пресет „{name}“")

    # ---- обновяване ------------------------------------------------------
    def _update_band_subtitles(self, ch: int) -> None:
        for band in dsp.BANDS:
            b = self.state[f"ch{ch}"]["eq"]["bands"][band]
            t = "Shelf" if b["type"] != dsp.PEAK else f"Q {b['q']:g}"
            self.band_rows[(ch, band)].set_subtitle(f"{f_hz(b['freq'])} · {f_gain(b['gain'])} · {t}")

    def _update_comp_graphs(self) -> None:
        if not self.state:
            return
        for ch, g in self.comp_graphs.items():
            c = self.state[f"ch{ch}"]["comp"]
            active = bool(c["on"])
            if ch == 1:
                active = active and bool(self.state["switches"].get("ch1_compeq", True))
            g.set_params(c, active)

    def _update_q_sensitivity(self, ch: int, band: str) -> None:
        b = self.state[f"ch{ch}"]["eq"]["bands"][band]
        self.band_rows[(ch, band, "q")].set_sensitive(b["type"] == dsp.PEAK)

    def _apply_state_to_widgets(self) -> None:
        for path, setter, _w in self.setters:
            try:
                setter(self._get(path))
            except (KeyError, TypeError):
                pass
        self._update_comp_graphs()
        if "raw" in self.state:
            self._update_rev_widgets()
            self._update_amp_widget()
        if "panel" in self.state:
            self._update_panel(self.state["panel"]["to_pc"], self.state["panel"]["monitor_mute"])
        for ch in (1, 2):
            self.graphs[ch].update(self.state[f"ch{ch}"])
            self._update_band_subtitles(ch)
            for band in dsp.BANDS:
                self._update_q_sensitivity(ch, band)

    # ---- събития от работната нишка -------------------------------------
    def on_connected(self, name: str, fw: str, state: dict):
        self.model_name = name
        self.set_title(self._title())
        self.dev_label.set_label(f"{name} · {fw}")
        self.on_state(state)
        self.main_stack.set_visible_child_name("main")
        return False

    def on_first_backup(self, _name: str):
        self._reload_presets()
        self.toast("Оригиналните настройки на миксера са запазени като пресет")
        return False

    def on_state(self, state: dict):
        self.state = state
        self._apply_state_to_widgets()
        return False

    def on_disconnected(self, msg: str):
        self.state = None
        self.meters.clear()
        self.dev_label.set_label("")
        self.status_page.set_description(f"{msg}\nНов опит след 2 секунди…")
        self.main_stack.set_visible_child_name("wait")
        return False

    def on_status(self, st):
        # бутоните и панелът от миксера идват като ново състояние (on_state), с предпазителя
        # на услугата срещу остарели кадри; тук са само нивата
        self.meters.update(st.meters)
        if self.state is None:
            return False
        for ch, g in self.comp_graphs.items():
            g.live(st.meters.get(f"ch{ch}_in", NEG_INF), st.comp_gain.get(ch))
        return False

    def _on_close(self, *_):
        for m in getattr(self, "_pc_level_meters", []):
            m.stop()
        self.worker.stop()          # услугата записва last.json и затваря устройството
        self.worker.join(timeout=1.5)
        return False


class App(Adw.Application):
    def __init__(self, demo: bool = False):
        # Снимките и демото са отделен процес: иначе вече отворен прозорец поглъща стартирането.
        unique = not (demo or os.environ.get("AG03CTL_SHOT"))
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS if unique
                         else Gio.ApplicationFlags.NON_UNIQUE)
        self.demo = demo
        self.win = None

    def do_activate(self):
        if not self.win:
            self.win = MainWindow(self, demo=self.demo)
        self.win.present()
        shot = os.environ.get("AG03CTL_SHOT")
        if shot:   # за разработка: снимки на страниците в PNG и изход
            pages = os.environ.get("AG03CTL_PAGES", "ch1").split(",")
            GLib.timeout_add(2500, self._shots, shot, pages)

    def _shots(self, base: str, pages: list):
        if not pages:
            self.quit()
            return False
        page = pages.pop(0)
        name, _, expand = page.partition(":")
        name, _, scroll = name.partition("@")
        self.win.view.set_visible_child_name(name)
        if scroll:
            sw = None
            w = self.win.view.get_visible_child()
            stack = [w]
            while stack and sw is None:   # намира вътрешния ScrolledWindow на страницата
                x = stack.pop()
                if isinstance(x, Gtk.ScrolledWindow):
                    sw = x
                    break
                c = x.get_first_child()
                while c is not None:
                    stack.append(c)
                    c = c.get_next_sibling()
            if sw:
                GLib.timeout_add(400, lambda: sw.get_vadjustment().set_value(float(scroll)) or False)
        if expand:
            for (ch, band, *rest), row in self.win.band_rows.items():
                if not rest and f"ch{ch}" == name and band == expand:
                    row.set_expanded(True)
        GLib.timeout_add(900, self._shot_one, base, page.replace(":", "-").replace("@", "-"), pages)
        return False

    def _shot_one(self, base: str, page: str, pages: list):
        w, h = self.win.get_width(), self.win.get_height()
        node = None
        for target in (self.win, self.win.get_content()):
            snap = Gtk.Snapshot()
            Gtk.WidgetPaintable.new(target).snapshot(snap, w, h)
            node = snap.to_node()
            if node is not None:
                break
        if node is None:   # прозорецът още не е изрисуван – нов опит
            self._retries = getattr(self, "_retries", 0) + 1
            if self._retries < 20:
                GLib.timeout_add(300, self._shot_one, base, page, pages)
                return False
        else:
            self.win.get_renderer().render_texture(node, None).save_to_png(f"{base}-{page}.png")
        self._retries = 0
        GLib.timeout_add(100, self._shots, base, pages)
        return False


def run(demo: bool = False) -> int:
    """demo=True (или AG03CTL_DEMO=1): симулиран миксер вместо истинския."""
    if demo:
        model.set_demo(True)
    i18n.set_lang("bg")     # интерфейсът е на български: и съобщенията от услугата
    GLib.set_application_name("AG03 контролер")
    return App(model.demo_enabled()).run(None)
