"""Модел на миксера: състояние (речник) <-> операции към устройството."""

from __future__ import annotations

import copy
import json
import math
import os
import re
from pathlib import Path

from . import amp, decode, dsp
from .device import Device, SWITCHES
from .i18n import _, pgettext

_RECORDED = None

# Типовете на реверберацията и AMP SIM се пазят с неутрални id (в състоянието, last.json и
# пресетите), а интерфейсът показва преведен надпис (type_label). Старите български стойности
# се превеждат към id при четене (migrate_state).
FACTORY = "factory"           # фабричната настройка на AG03 (както е в миксера от завода)
CUSTOM = "custom"             # стойностите в миксера не съвпадат с никой известен тип
LEGACY_TYPE_IDS = {"AG03 фабрична": FACTORY, "AG03 фабричен": FACTORY, "Своя": CUSTOM}


def recorded() -> dict:
    """Точните DSP блокове, записани от официалния софтуер (типове реверберация, усилвател)."""
    global _RECORDED
    if _RECORDED is None:
        data = json.loads((Path(__file__).parent / "data" / "recorded.json").read_text())
        for k in ("reverb_types", "reverb_params", "amp_presets"):   # ключовете като id
            data[k] = {LEGACY_TYPE_IDS.get(n, n): v for n, v in data[k].items()}
        _RECORDED = data
    return _RECORDED


REV_TYPES = ("Default", "Hall", "Room", "Stage", FACTORY)
REV_TIMES = (1.0, 1.5, 2.0, 2.5, 2.8, 3.0, 3.5, 4.0, 5.0, 6.0)
AMP_TYPES = ("E. Guitar – Clean", "E. Guitar – Crunch", "E. Guitar – Distortion", FACTORY)


def type_label(type_id: str, kind: str = "reverb") -> str:
    """Надписът на тип реверберация (kind="reverb") или усилвател ("amp") на текущия език."""
    if type_id == FACTORY:
        return pgettext("amp", "AG03 factory") if kind == "amp" else pgettext("reverb", "AG03 factory")
    if type_id == CUSTOM:
        return _("Custom (from the mixer)")
    return type_id


def migrate_state(state: dict) -> dict:
    """Старите български id на типовете (до 0.1.0) -> неутралните; променя и връща state."""
    for k in ("reverb", "amp"):
        d = state.get(k)
        if isinstance(d, dict) and d.get("type") in LEGACY_TYPE_IDS:
            d["type"] = LEGACY_TYPE_IDS[d["type"]]
    return state


def _hex(a: int) -> str:
    return f"0x{a:03x}"


def detect_reverb(raw: dict) -> tuple[str, float | None]:
    """Кой записан тип (и време при Default) отговаря на блоковете от миксера."""
    rec = recorded()
    for name, blocks in rec["reverb_types"].items():
        if all(raw.get(k) == v for k, v in blocks.items() if k not in ("0x279", "0x281")):
            if name == "Default":
                for t, tb in rec["reverb_time_default"].items():
                    if raw.get("0x279") == tb["0x279"] and raw.get("0x281") == tb["0x281"]:
                        return name, float(t)
            if raw.get("0x279") == blocks["0x279"] and raw.get("0x281") == blocks["0x281"]:
                return name, rec["reverb_params"].get(name, {}).get("RevTime")
    return CUSTOM, None


def detect_amp(raw: dict) -> str:
    for name, p in recorded()["amp_presets"].items():
        if all(raw.get(k) == v for k, v in p["blocks"].items()):
            return name
    return CUSTOM


def set_reverb_type(state: dict, name: str) -> None:
    rec = recorded()
    state["raw"].update({k: list(v) for k, v in rec["reverb_types"][name].items()})
    state["reverb"]["type"] = name
    state["reverb"]["time"] = rec["reverb_params"].get(name, {}).get("RevTime")


def set_reverb_time(state: dict, t: float) -> None:
    """Време на реверберацията – засега само за тип Default (записани 10 стъпки)."""
    tb = recorded()["reverb_time_default"][str(float(t))]
    if state["reverb"].get("type") != "Default":
        set_reverb_type(state, "Default")
    state["raw"].update({k: list(v) for k, v in tb.items()})
    state["reverb"]["time"] = float(t)


def amp_state(raw: dict, name: str | None = None) -> dict:
    """state["amp"]: типът (звукът) и стойностите на копчетата, разпознати от блоковете в паметта."""
    return {"type": name if name is not None else detect_amp(raw), **amp.decode(raw)}


def set_amp_type(state: dict, name: str) -> None:
    p = recorded()["amp_presets"][name]
    state["raw"].update({k: list(v) for k, v in p["blocks"].items()})
    state["amp"] = amp_state(state["raw"], name)

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "ag03ctl"
PRESET_DIR = CONFIG_DIR / "presets"
BACKUP_DIR = CONFIG_DIR / "backups"
DEMO_DIR = CONFIG_DIR / "demo"   # last.json, settings.json и паметта на симулирания миксер

# ---- демо режим ------------------------------------------------------------
_demo: bool | None = None


def set_demo(on: bool | None = True) -> None:
    """Включва или изключва демо режима; None – отново според AG03CTL_DEMO."""
    global _demo
    _demo = None if on is None else bool(on)


def demo_enabled() -> bool:
    """Демо режим: флагът --demo (set_demo) или AG03CTL_DEMO=1."""
    if _demo is not None:
        return _demo
    return os.environ.get("AG03CTL_DEMO", "") not in ("", "0")


def state_dir() -> Path:
    """Папката за last.json и settings.json. В демо режим е отделна, за да не се смесва
    състоянието на симулацията с истинското (last.json се сверява с паметта на миксера)."""
    return DEMO_DIR if demo_enabled() else CONFIG_DIR

# Операция: ("dsp", DspWrite) или ("switch", име, вкл.)
Op = tuple


def read_state(dev: Device, stored: dict | None = None) -> dict:
    """Чете цялата DSP памет и бутоните и връща състоянието като речник.

    Ако е дадено запазено състояние (stored), групите, чиито думи съвпадат
    побитово с паметта, се показват със запазените стойности (някои стойности
    дават еднакви думи, напр. усилването на компресора е през 1 dB).
    """
    mem = dev.read_all()
    state = decode.decode_all(mem)
    st = dev.read_status()
    state["switches"] = dict(st.switches)
    state["panel"] = {"to_pc": st.to_pc, "monitor_mute": st.monitor_mute}
    state["raw"] = {_hex(a): [mem[a + i] for i in range(n)]
                    for a, n in {**dsp.REV_BLOCKS, **dsp.AMP_BLOCKS}.items()}
    rtype, rtime = detect_reverb(state["raw"])
    state["reverb"]["type"], state["reverb"]["time"] = rtype, rtime
    state["amp"] = amp_state(state["raw"])
    if stored:
        reconcile(state, mem, stored)
    return state


def reconcile(state: dict, mem: dict[int, int], stored: dict) -> None:
    for key in all_keys(state):
        if key.startswith("switch."):
            continue
        try:
            ops = ops_for(stored, key)
        except (KeyError, TypeError, ValueError):
            continue
        if all(op[0] == "dsp" and all(mem.get(op[1].address + i) == w for i, w in enumerate(op[1].words))
               for op in ops):
            _copy_group(state, stored, key)


def _copy_group(dst: dict, src: dict, key: str) -> None:
    p = key.split(".")
    if p[0] == "reverb":
        dst["reverb"][p[1]] = src["reverb"][p[1]]
        return
    c, s = dst[p[0]], src[p[0]]
    if p[1] in ("pan", "out_level", "fx_send"):
        c[p[1]] = s[p[1]]
    elif p[1] == "hpf":
        c["hpf"][p[2]] = s["hpf"][p[2]]
    elif p[1] == "comp":
        if len(p) > 2:
            c["comp"]["on"] = s["comp"]["on"]
        else:
            for k in ("threshold", "ratio", "gain", "attack", "release"):
                c["comp"][k] = s["comp"][k]
    elif p[1] == "eq":
        if p[2] == "on":
            c["eq"]["on"] = s["eq"]["on"]
        else:
            c["eq"]["bands"][p[2]] = dict(s["eq"]["bands"][p[2]])


def _ch(state: dict, ch: int) -> dict:
    return state[f"ch{ch}"]


def ops_for(state: dict, key: str) -> list[Op]:
    """Операциите, нужни, за да се запише една група параметри.

    Ключове: chN.hpf.on, chN.hpf.freq, chN.comp.on, chN.comp, chN.eq.on, chN.eq.<лента>,
    chN.pan, chN.out_level, chN.fx_send, reverb.out_level, reverb.dry_wet, switch.<име>
    """
    parts = key.split(".")
    if parts[0] == "switch":
        return [("switch", parts[1], bool(state["switches"][parts[1]]))]
    if parts[0] == "raw":
        blocks = dsp.REV_BLOCKS if parts[1] == "rev" else dsp.AMP_BLOCKS
        return [("dsp", dsp.DspWrite(a, tuple(state["raw"][_hex(a)]))) for a in blocks if _hex(a) in state.get("raw", {})]
    if parts[0] == "reverb":
        name = {"out_level": "Rev.OutputLevel", "dry_wet": "Rev.Dry/Wet"}[parts[1]]
        return [("dsp", dsp.DspWrite(dsp.LEVEL_ADDR[name], dsp.level_words(name, state["reverb"][parts[1]])))]
    ch = int(parts[0][2:])
    c = _ch(state, ch)
    what = parts[1]
    if what == "hpf":
        if parts[2] == "on":
            return [_switch_block("HPF", ch, c["hpf"]["on"])]
        return [("dsp", dsp.hpf_write(ch, c["hpf"]["freq"]))]
    if what == "comp":
        if len(parts) > 2 and parts[2] == "on":
            return [_switch_block("Comp", ch, c["comp"]["on"])]
        p = c["comp"]
        return [("dsp", w) for w in dsp.comp_writes(ch, p["threshold"], p["ratio"], p["gain"],
                                                     p["attack"], p["release"])]
    if what == "eq":
        if parts[2] == "on":
            return [_switch_block("EQ", ch, c["eq"]["on"])]
        band = parts[2]
        b = c["eq"]["bands"][band]
        return [("dsp", dsp.eq_band_write(ch, band, b["type"], b["freq"], b["gain"], b["q"]))]
    if what == "pan":
        return [("dsp", dsp.DspWrite(dsp.LEVEL_ADDR[f"Pan{ch}"], dsp.pan_words(c["pan"])))]
    if what == "out_level":
        n = f"CH{ch}.OutputLevel"
        return [("dsp", dsp.DspWrite(dsp.LEVEL_ADDR[n], dsp.level_words(n, c["out_level"])))]
    if what == "fx_send":
        n = f"FXSend{ch}"
        return [("dsp", dsp.DspWrite(dsp.LEVEL_ADDR[n], dsp.level_words(n, c["fx_send"])))]
    raise KeyError(key)


def _switch_block(kind: str, ch: int, on: bool) -> Op:
    return ("dsp", dsp.DspWrite(dsp.SWITCH_ADDR[(kind, ch)], dsp.SW_ON if on else dsp.SW_OFF))


def all_keys(state: dict) -> list[str]:
    keys = []
    for ch in (1, 2):
        p = f"ch{ch}"
        keys += [f"{p}.hpf.freq", f"{p}.hpf.on", f"{p}.comp", f"{p}.comp.on"]
        keys += [f"{p}.eq.{b}" for b in dsp.BANDS] + [f"{p}.eq.on"]
        keys += [f"{p}.pan", f"{p}.out_level", f"{p}.fx_send"]
    keys += ["reverb.out_level", "reverb.dry_wet"]
    if state.get("raw"):
        keys += ["raw.rev", "raw.amp"]
    keys += [f"switch.{s}" for s in SWITCHES if s in state.get("switches", {})]
    return keys


def run_ops(dev: Device, ops: list[Op]) -> None:
    for op in ops:
        if op[0] == "dsp":
            dev.write_dsp(op[1])
        elif op[0] == "switch":
            dev.set_switch(op[1], op[2])


def apply_state(dev: Device, state: dict) -> None:
    for k in all_keys(state):
        run_ops(dev, ops_for(state, k))


# ---- задаване на стойност по път (за CLI и service) ----------------------
HPF_FREQS = dsp.FREQS[:dsp.HPF_MAX_INDEX + 1]
COMP_FIELDS = ("threshold", "ratio", "attack", "release", "gain")
BAND_FIELDS = ("type", "freq", "gain", "q")


def all_paths() -> list[str]:
    """Всички пътища, които set_path приема."""
    out = []
    for ch in ("ch1", "ch2"):
        out += [f"{ch}.hpf.on", f"{ch}.hpf.freq", f"{ch}.comp.on"]
        out += [f"{ch}.comp.{f}" for f in COMP_FIELDS]
        out.append(f"{ch}.eq.on")
        out += [f"{ch}.eq.{b}.{f}" for b in dsp.BANDS for f in BAND_FIELDS]
        out += [f"{ch}.pan", f"{ch}.out_level", f"{ch}.fx_send"]
    out += ["reverb.out_level", "reverb.dry_wet"]
    out += [f"amp.{k}" for k in amp.KNOBS] + ["amp.high"]
    out += [f"switch.{s}" for s in SWITCHES]
    return out


def set_path(state: dict, path: str, value) -> str:
    """Записва стойност в състоянието по път като ch1.comp.threshold; връща ключа за ops_for.

    Стойността се закръгля до тази, която миксерът реално ползва (таблиците и обхватите в dsp),
    така че в състоянието стои точно записаното. Непознат път дава KeyError, а невалидна
    стойност – ValueError; и в двата случая състоянието не се променя.
    """
    parts = path.split(".")
    n = len(parts)
    if parts[0] == "switch" and n == 2 and parts[1] in SWITCHES:
        state["switches"][parts[1]] = _bool(value)
        return path
    if parts[0] == "reverb" and n == 2 and parts[1] in ("out_level", "dry_wet"):
        state["reverb"][parts[1]] = _level(value)
        return path
    if parts[0] == "amp" and n == 2 and (parts[1] in amp.KNOBS or parts[1] == "high"):
        return _set_amp(state, parts[1], value)
    if parts[0] not in ("ch1", "ch2") or n < 2:
        raise KeyError(path)
    c = state[parts[0]]
    what = parts[1]
    if n == 2 and what == "pan":
        c["pan"] = max(-63, min(63, int(round(_num(value)))))
        return path
    if n == 2 and what in ("out_level", "fx_send"):
        c[what] = _level(value)
        return path
    if n == 3 and what == "hpf" and parts[2] in ("on", "freq"):
        if parts[2] == "on":
            c["hpf"]["on"] = _bool(value)
        else:
            c["hpf"]["freq"] = dsp.snap(_num(value), HPF_FREQS)[0]
        return path
    if n == 3 and what == "comp" and parts[2] == "on":
        c["comp"]["on"] = _bool(value)
        return path
    if n == 3 and what == "comp" and parts[2] in COMP_FIELDS:
        c["comp"][parts[2]] = _comp_value(parts[2], value)
        return f"{parts[0]}.comp"
    if n == 3 and what == "eq" and parts[2] == "on":
        c["eq"]["on"] = _bool(value)
        return path
    if n == 4 and what == "eq" and parts[2] in dsp.BANDS and parts[3] in BAND_FIELDS:
        band, field = parts[2], parts[3]
        b = c["eq"]["bands"][band]
        if field == "type":
            b["type"] = _band_type(band, value)
        else:
            table = {"freq": dsp.FREQS, "gain": dsp.GAINS, "q": dsp.QS}[field]
            b[field] = dsp.snap(_num(value), table)[0]
        return f"{parts[0]}.eq.{band}"
    raise KeyError(path)


def _set_amp(state: dict, knob: str, value) -> str:
    """Копче на AMP SIM (0–10) или HIGH/LOW: думите идват от таблиците в amp.py."""
    a = state.setdefault("amp", {"type": CUSTOM})
    new = {"high": _bool(value)} if knob == "high" else {knob: amp.snap(knob, _num(value))}
    if knob in ("bass", "middle"):              # двете си делят блоковете на тон стека
        other = "middle" if knob == "bass" else "bass"
        new[other] = a.get(other) if a.get(other) is not None else 5.0
    raw = state.setdefault("raw", {})
    amp.apply(raw, new)
    a.update(new)
    a["type"] = detect_amp(raw)
    return "raw.amp"


def get_path(state: dict, path: str):
    """Стойността по път, както я приема set_path (ch1.eq.Low.freq, switch.ch1_fx …)."""
    parts = path.split(".")
    if parts[0] == "switch":
        return state["switches"][parts[1]]
    if len(parts) == 4 and parts[1] == "eq":
        parts = parts[:2] + ["bands"] + parts[2:]
    d = state
    for p in parts:
        d = d[p]
    return d


def _comp_value(field: str, value):
    if field == "threshold":
        return max(dsp.THR_RANGE[0], min(dsp.THR_RANGE[1], int(round(_num(value)))))
    if field == "attack":
        return max(dsp.ATK_RANGE[0], min(dsp.ATK_RANGE[1], int(round(_num(value)))))
    if field == "ratio":
        r = math.inf if str(value).strip().lower() in ("inf", "∞") else _num(value, allow_inf=True)
        return math.inf if r > dsp.RATIOS[-2] else dsp.snap(r, dsp.RATIOS[:-1])[0]
    if field == "release":
        return dsp.snap(_num(value), dsp.RELEASES)[0]
    # усилване: през 0.1 dB в обхвата на миксера (както в dsp.comp_words)
    return round(dsp._snap_step(_num(value), dsp.GAIN_RANGE, 0.1), 2)


def _band_type(band: str, value) -> int:
    if isinstance(value, int) and not isinstance(value, bool):
        t = value
    else:
        shelf = dsp.LOW_SHELF if band == "Low" else dsp.HIGH_SHELF
        t = {"peak": dsp.PEAK, "shelf": shelf}.get(str(value).strip().lower())
        if t is None:
            raise ValueError(_("the band type is peak or shelf, not {value}", value=repr(value)))
    if t not in dsp.BAND_TYPES[band]:
        raise ValueError(_("band {band} does not support this type", band=band))
    return t


def _num(v, allow_inf: bool = False) -> float:
    if isinstance(v, bool):
        raise ValueError(_("expected a number, got {value}", value=repr(v)))
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError(_("expected a number, got {value}", value=repr(v))) from None
    if math.isnan(x) or (math.isinf(x) and not allow_inf):
        raise ValueError(_("expected a finite number, got {value}", value=repr(v)))
    return x


def _bool(v) -> bool:
    if isinstance(v, bool):
        return v
    s = str(v).lower()
    if s in ("1", "on", "true", "вкл", "yes", "да"):
        return True
    if s in ("0", "off", "false", "изкл", "no", "не"):
        return False
    raise ValueError(_("expected on/off, got {value}", value=repr(v)))


def _level(v) -> float:
    """Ниво в dB, закръглено до стъпка от таблицата на фейдъра; −∞ е изключено."""
    if str(v).strip().lower() in ("-inf", "off", "-∞", "−∞"):
        return -math.inf
    x = _num(v, allow_inf=True)
    if x == -math.inf:
        return x
    x = dsp.snap_db(min(0.0, x))
    return -math.inf if x <= dsp.FADER_TABLE[0] else x


# ---- пресети и бекъпи ----------------------------------------------------
def _safe_name(name: str) -> str:
    name = name.strip()
    if not name or not re.fullmatch(r"[\w .,\-()]+", name):
        raise ValueError(_("The name may contain letters, digits, spaces and . , - ( )"))
    return name


def preset_path(name: str) -> Path:
    """Файлът на пресета по име (само в PRESET_DIR, без пътища)."""
    return PRESET_DIR / f"{_safe_name(name)}.json"


def save_preset(name: str, state: dict) -> Path:
    PRESET_DIR.mkdir(parents=True, exist_ok=True)
    p = preset_path(name)
    data = copy.deepcopy(state)
    data.pop("exact", None)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False))
    tmp.replace(p)
    return p


def load_preset(name_or_path: str) -> dict:
    p = Path(name_or_path)
    if not p.exists():
        p = PRESET_DIR / f"{_safe_name(name_or_path)}.json"
    return migrate_state(json.loads(p.read_text()))


def list_presets() -> list[str]:
    if not PRESET_DIR.exists():
        return []
    return sorted(p.stem for p in PRESET_DIR.glob("*.json"))


def delete_preset(name: str) -> None:
    preset_path(name).unlink(missing_ok=True)


# Оригиналните настройки на миксера (пазят се сами при първото свързване). Новите инсталации
# ги пазят като „original“, а до 0.1.0 името беше на български – и двете се разпознават, а
# старият файл не се преименува, за да не се загуби или удвои.
ORIGINAL_PRESET = "original"
LEGACY_ORIGINAL_PRESET = "Оригинални настройки"
ORIGINAL_NAMES = (ORIGINAL_PRESET, LEGACY_ORIGINAL_PRESET)


def is_original_preset(name: str) -> bool:
    return name in ORIGINAL_NAMES


def preset_label(name: str) -> str:
    """Името за показване: оригиналните настройки – преведено, другите – както са."""
    return _("Original settings") if is_original_preset(name) else name


def ensure_first_backup(state: dict) -> Path | None:
    """При първо свързване пази оригиналните настройки на миксера като пресет.

    В демо режим не прави нищо: пресетите са общи, а това не са настройките на истинския миксер.
    """
    if demo_enabled() or any((PRESET_DIR / f"{n}.json").exists() for n in ORIGINAL_NAMES):
        return None
    return save_preset(ORIGINAL_PRESET, state)


def load_last() -> dict | None:
    try:
        return migrate_state(json.loads((state_dir() / "last.json").read_text()))
    except (OSError, ValueError, AttributeError):
        return None


def save_last(state: dict) -> None:
    d = state_dir()
    d.mkdir(parents=True, exist_ok=True)
    p = d / "last.json"
    tmp = p.with_suffix(".tmp")
    data = copy.deepcopy(state)
    data.pop("exact", None)
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False))
    tmp.replace(p)


def load_settings() -> dict:
    try:
        return json.loads((state_dir() / "settings.json").read_text())
    except (OSError, ValueError):
        return {}


def save_settings(st: dict) -> None:
    d = state_dir()
    d.mkdir(parents=True, exist_ok=True)
    p = d / "settings.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=1, ensure_ascii=False))
    tmp.replace(p)
