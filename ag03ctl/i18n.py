"""Езикът на съобщенията: английски (по подразбиране) или български.

Изходните низове (msgid) са английските текстове; CATALOG["bg"] дава българския превод.
Езикът се избира с set_lang() (настройката в приложението), иначе по средата: първо
AG03CTL_LANG, после LC_ALL / LC_MESSAGES / LANG – bg* е български, всичко друго английски.

Езикът е общ за процеса: сървърът има една сесия, графичният интерфейс е само на български.
"""

from __future__ import annotations

import os

LANGS = ("en", "bg")
DEFAULT = "en"

_lang: str | None = None


def detect() -> str:
    """Езикът по средата: AG03CTL_LANG, после първата непразна от LC_ALL, LC_MESSAGES, LANG."""
    for var in ("AG03CTL_LANG", "LC_ALL", "LC_MESSAGES", "LANG"):
        v = os.environ.get(var, "").strip()
        if v:
            return "bg" if v.lower().startswith("bg") else "en"
    return DEFAULT


def set_lang(code: str | None) -> None:
    """Задава езика ("en" или "bg"); None връща избора по средата (detect)."""
    global _lang
    if code is not None and code not in LANGS:
        raise ValueError(code)
    _lang = code


def current() -> str:
    return _lang if _lang is not None else detect()


def _(msgid: str, **kw) -> str:
    """Преводът на msgid на текущия език; kw се попълват със str.format."""
    text = msgid if current() == "en" else CATALOG[current()].get(msgid, msgid)
    return text.format(**kw) if kw else text


def pgettext(context: str, msgid: str, **kw) -> str:
    """Като _(), но с контекст: един английски текст с различни преводи (род, число).

    В каталога ключът е "контекст|msgid".
    """
    text = msgid if current() == "en" else CATALOG[current()].get(f"{context}|{msgid}", msgid)
    return text.format(**kw) if kw else text


CATALOG: dict[str, dict[str, str]] = {"bg": {
    # ---- миксерът и връзката (device, sim) ----
    "No Yamaha AG mixer found (is it connected via USB?)": "Не е намерен Yamaha AG миксер (свързан ли е по USB?)",
    "{path} is in use by another program (close ag03ctl/the controller)":
        "{path} е зает от друга програма (затворете ag03ctl/контролера)",
    "Cannot open {path}: {error}": "Не може да се отвори {path}: {error}",
    "Error writing to the mixer: {error}": "Грешка при запис към миксера: {error}",
    "The connection to the mixer was lost: {error}": "Връзката с миксера прекъсна: {error}",
    "The mixer did not answer command {cmd}": "Миксерът не отговори на команда {cmd}",
    "The mixer refused {cmd}: {data}": "Миксерът отказа {cmd}: {data}",
    "The button state was not received": "Не беше получено състоянието на бутоните",
    "Failed to read DSP address {address}: {data}": "Неуспешно четене на DSP адрес {address}: {data}",
    "demo": "демо",
    "TO PC must be 1, 2 or 3, not {value}": "TO PC трябва да е 1, 2 или 3, а е {value}",
    "The channel must be 1 or 2, not {value}": "Каналът трябва да е 1 или 2, а е {value}",
    "The demo mixer is closed": "Демо миксерът е затворен",
    "the demo mixer memory cannot be saved: {error}": "паметта на демо миксера не може да се запише: {error}",
    # ---- защитата на записите (dsp) ----
    "Address {address} is not on the allow list": "Адрес {address} не е в списъка с разрешени",
    "{address}: expected {expected} words, got {count}": "{address}: очакват се {expected} думи, а са {count}",
    "{address}: invalid word {word}": "{address}: невалидна дума {word}",
    "{address}: gain above +3 dB": "{address}: усилване над +3 dB",
    # ---- стойности, типове и пресети (model) ----
    "reverb|AG03 factory": "AG03 фабрична",
    "amp|AG03 factory": "AG03 фабричен",
    "Custom (from the mixer)": "Своя (от миксера)",
    "Original settings": "Оригинални настройки",
    "the band type is peak or shelf, not {value}": "типът на лентата е peak или shelf, а е {value}",
    "band {band} does not support this type": "лентата {band} не поддържа този тип",
    "expected a number, got {value}": "очаква се число, а е {value}",
    "expected a finite number, got {value}": "очаква се крайно число, а е {value}",
    "expected on/off, got {value}": "очаква се on/off, а е {value}",
    "The name may contain letters, digits, spaces and . , - ( )":
        "Името може да съдържа букви, цифри, интервал и . , - ( )",
    "Peak": "Peak (камбана)",
    "Low shelf": "Low shelf (рафт)",
    "High shelf": "High shelf (рафт)",
    # ---- услугата (service) ----
    "Not connected to the mixer": "Няма връзка с миксера",
    "Unknown parameter: {path}": "Непознат параметър: {path}",
    "Invalid value for {path}: {error}": "Невалидна стойност за {path}: {error}",
    "Unknown switch: {name}": "Непознат бутон: {name}",
    "Unknown reverb type: {name}": "Непознат тип реверберация: {name}",
    "Invalid reverb time: {error}": "Невалидно време на реверберацията: {error}",
    "Unknown amp type: {name}": "Непознат тип усилвател: {name}",
    "TO PC and MONITOR MUTE are mechanical: they can be set only in demo mode":
        "TO PC и MONITOR MUTE са механични: задават се само в демо режим",
    "This name is reserved for the original settings": "Това име е запазено за оригиналните настройки",
    "The preset cannot be saved: {error}": "Пресетът не може да се запише: {error}",
    "The preset cannot be read: {error}": "Пресетът не може да се прочете: {error}",
    "No preset named “{name}”": "Няма пресет „{name}“",
    "The preset “{name}” is damaged: {error}": "Пресетът „{name}“ е повреден: {error}",
    "The original settings cannot be deleted": "Оригиналните настройки не се изтриват",
    "The preset cannot be deleted: {error}": "Пресетът не може да се изтрие: {error}",
    "The state cannot be saved: {error}": "Не може да се запише състоянието: {error}",
    "The original settings could not be saved: {error}": "Оригиналните настройки не можаха да се запазят: {error}",
    "Write refused: {error}": "Отказан запис: {error}",
    "Error: {error}": "Грешка: {error}",
    "pactl is missing (package pulseaudio-utils): the volume cannot be controlled":
        "Липсва pactl (пакетът pulseaudio-utils): силата на звука не може да се управлява",
    "kind is sink or source, not {value}": "kind е sink или source, а е {value}",
    "The AG03 is not among the system's sound devices": "AG03 не е сред звуковите устройства на системата",
    "PyGObject (python3-gi) is missing: {error}": "Липсва PyGObject (python3-gi): {error}",
    "The computer sound meters did not start: {error}": "Индикаторите за компютъра не тръгнаха: {error}",
    "level meter: {error}": "нивомер: {error}",
    "AG03 controller (levels)": "AG03 контролер (нива)",
    # ---- сървърът (server) ----
    "{name} is not allowed in JSON": "{name} не е позволено в JSON",
    "the request must be a JSON object": "заявката трябва да е JSON обект",
    "Invalid JSON: {error}": "Невалиден JSON: {error}",
    "Unknown command: {cmd}": "Непозната команда: {cmd}",
    "Invalid request: {error}": "Невалидна заявка: {error}",
    "Internal error: {error}": "Вътрешна грешка: {error}",
    "Missing parameter “{name}”": "Липсва параметър „{name}“",
    "Invalid parameter “{name}”: {value}": "Невалиден параметър „{name}“: {value}",
    "Unknown language: {lang} (en or bg)": "Непознат език: {lang} (en или bg)",
    "null is allowed only for levels (−∞) and the ratio (∞:1), not for {path}":
        "null е позволено само за нивата (−∞) и съотношението (∞:1), не за {path}",
    "The setting cannot be saved: {error}": "Настройката не може да се запише: {error}",
    "connected: {model} {firmware}": "свързан: {model} {firmware}",
    "not connected: {message}": "няма връзка: {message}",
    "start, protocol {n}": "старт, протокол {n}",
    "demo mode": "демо режим",
    "computer sound meters: {error}": "нивомерите на компютъра: {error}",
    "exit": "изход",
    # ---- команден ред (cli) ----
    "on": "вкл.",
    "off": "изкл.",
    "center": "център",
    "AMP SIM (guitar)": "AMP SIM (китара)",
    "Channel {n}": "Канал {n}",
    "Compressor": "Компресор",
    "{on}, threshold {threshold} dB, {ratio}, attack {attack} ms, release {release} ms, gain {gain} dB":
        "{on}, праг {threshold} dB, {ratio}, атака {attack} ms, освобождаване {release} ms, усилване {gain} dB",
    "Pan": "Баланс",
    "Output": "Изход",
    "To effect": "Към ефекта",
    ", time {seconds} s": ", време {seconds} s",
    "Reverb: type {type}{time}, output {out}, dry/wet {dry_wet}":
        "Реверберация: тип {type}{time}, изход {out}, dry/wet {dry_wet}",
    "AMP SIM: type {type}": "AMP SIM: тип {type}",
    "Panel: TO PC {to_pc}, MONITOR MUTE {mute}": "Панел: TO PC {to_pc}, MONITOR MUTE {mute}",
    "(Some values are approximate – the memory does not exactly match a known setting.)":
        "(Някои стойности са приблизителни – паметта не съвпада точно с известна настройка.)",
    "Model": "Модел",
    "Firmware": "Фърмуер",
    "set expects PATH VALUE pairs": "set очаква двойки ПЪТ СТОЙНОСТ",
    "Done.": "Готово.",
    "Preset loaded.": "Пресетът е зареден.",
    "Wrote {count} words to {file}": "Записани {count} думи в {file}",
    "A preset name is needed": "Нужно е име на пресет",
    "demo mode: a simulated mixer, no hardware (same as AG03CTL_DEMO=1)":
        "демо режим: симулиран миксер, без хардуер (същото като AG03CTL_DEMO=1)",
    "Controller for the Yamaha AG03/AG06 on Linux": "Контролер за Yamaha AG03/AG06 под Linux",
    "graphical interface (default)": "графичен интерфейс (по подразбиране)",
    "model and firmware": "модел и фърмуер",
    "the current settings": "текущите настройки",
    "change, e.g. ch1.comp.threshold -18 ch1.eq.High.gain 2":
        "промяна, напр. ch1.comp.threshold -18 ch1.eq.High.gain 2",
    "a 1-TOUCH DSP button": "1-TOUCH DSP бутон",
    "level meters in the terminal (Ctrl+C to quit)": "нивомери в терминала (Ctrl+C за изход)",
    "presets": "пресети",
    "a raw copy of the DSP memory as JSON": "сурово копие на DSP паметта в JSON",
    "server for the Electron interface: JSON Lines over stdin/stdout (docs/protocol.md)":
        "сървър за интерфейса на Electron: JSON Lines през stdin/stdout (docs/protocol.md)",
}}
