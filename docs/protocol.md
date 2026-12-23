# Протокол на `ag03ctl serve`

Това е договорът между графичния интерфейс на Electron и Python услугата, която говори с
миксера. Интерфейсът не повтаря нищо от протокола на миксера и от DSP таблиците: всичко идва
наготово от `hello` и от събитията.

```sh
python3 -m ag03ctl serve            # истинският миксер
python3 -m ag03ctl serve --demo     # симулиран AG03, без хардуер
```

Версия на протокола: **1** (`hello.protocol`).

## Пренос

Протоколът е JSON Lines (по един JSON обект на ред, кодиран в UTF-8 и завършващ с `\n`).

- **stdin** — заявките на интерфейса.
- **stdout** — само отговори и събития. Друго там не се пише: всичко, което Python или
  библиотеките отпечатат, отива в stderr.
- **stderr** — дневник за хора. Не е за разбор и може да се промени.

JSON е строг: сървърът никога не пише `NaN`, `Infinity` или `-Infinity`. Безкрайностите са
`null` (вж. „Стойности и единици“). Заявка с `NaN` или `Infinity` се отказва с `bad_json`.

## Жизнен цикъл

1. Electron пуска процеса. Задайте `AG03CTL_LANG=en` или `AG03CTL_LANG=bg` в средата му, за да
   са на правилния език и съобщенията, които идват преди `hello`!
2. Сървърът веднага започва да търси миксера. Събитията `connected`, `disconnected` и `toast`
   може да дойдат по всяко време, включително преди отговора на `hello`.
3. Изпратете `hello` (с `lang`)! Отговорът носи таблиците за контролите и дали вече има връзка.
4. Състоянието идва със събитието `connected`. Ако `hello.connected` е `true`, а `connected` още
   не сте видели, поискайте го с `get_state`.
5. След всяка промяна идва `state` с цялото състояние, а нивата идват със `status`.
6. Без миксер идва `disconnected` и сървърът опитва отново на всеки 2 секунди, докато не го
   намери. Тогава идва ново `connected`.
7. Изход: затворете stdin (EOF) или изпратете `shutdown`. SIGTERM и SIGINT действат по същия
   начин. Сървърът записва чакащите промени в миксера и в `last.json`, спира нивомерите,
   освобождава MIDI порта и излиза с код 0, обикновено за под половин секунда. Ако процесът е
   още жив след 3 секунди, спрете го с SIGKILL!

Заявките се обработват една по една, в реда на пристигане. Всяка заявка получава точно един
отговор, а отговорите идват в реда на заявките.

## Език

Езиците са `en` (по подразбиране) и `bg`. Езикът засяга само текстовете за човек: `error`,
`toast.text`, `disconnected.message`, надписите (`label`) в таблиците, `label` на пресетите
и на `first_backup`. Ключовете на данните не зависят от езика.

Изборът става така, а първото налично печели:

1. `hello` с `lang` или `set_lang` — настройката в приложението;
2. `AG03CTL_LANG` в средата на процеса;
3. `LC_ALL`, `LC_MESSAGES`, `LANG` в този ред, като се взема първата непразна. Стойност,
   започваща с `bg` (например `bg_BG.UTF-8`), значи български, а всяка друга — английски.

Препоръката е интерфейсът да решава сам: настройката на потребителя, иначе езика на
системата. Пращайте го с `hello`, а при смяна — със `set_lang`! Отговорът на `set_lang` носи
наново `tables` с новите надписи. Вече изпратените съобщения не се превеждат отново.

Грешките, съобщенията `toast` и `disconnected` носят и `code`: стабилен ключ на английски,
който не зависи от езика. Реагирайте по `code`, а `error` и `text` само показвайте!

## Стойности и единици

| Величина | Единица | Бележка |
|---|---|---|
| честоти | Hz | |
| нива, усилване, праг | dB | |
| атака, освобождаване | ms | |
| време на реверберацията | s | |
| нивомери | dBFS | 0 е максимумът |
| сила на звука на компютъра | % | 100 е номиналната |

`null` замества безкрайност:

- в нивата в dB (`out_level`, `fx_send`, `reverb.out_level`, `reverb.dry_wet`, `tables.faders`)
  `null` е −∞, тоест изключено;
- в `comp.ratio` и `tables.ratios` `null` е ∞:1 (лимитер);
- в нивомерите (`status.meters`, `pc_levels`) `null` е тишина (−∞ dBFS);
- в `status.comp_gain` `null` е −∞ (на практика не се среща).

В заявките е същото: `set` с `"value": null` задава −∞ за ниво и ∞:1 за съотношението.

## Състоянието

Състоянието е един JSON обект. То идва в `connected`, в `state` и в отговора на `get_state`.
Пример (фабричните настройки на AG03 в демо режим; коефициентите тук са закръглени, сървърът
ги дава с пълна точност):

```json
{
  "exact": true,
  "ch1": {
    "hpf": {"freq": 80.0, "on": true},
    "comp": {"threshold": -21, "ratio": 2.5, "gain": 1.7, "attack": 27, "release": 315.0, "on": true},
    "eq": {
      "on": true,
      "bands": {
        "Low": {"type": "peak", "freq": 190.0, "gain": -0.5, "q": 0.11},
        "MidLow": {"type": "peak", "freq": 1000.0, "gain": 0.0, "q": 4.5},
        "MidHigh": {"type": "peak", "freq": 2000.0, "gain": 2.0, "q": 0.56},
        "High": {"type": "peak", "freq": 6700.0, "gain": 3.5, "q": 0.11}
      }
    },
    "pan": 0,
    "out_level": 0.0,
    "fx_send": 0.0
  },
  "ch2": {
    "hpf": {"freq": 125.0, "on": false},
    "comp": {"threshold": -25, "ratio": 4.0, "gain": 3.8, "attack": 27, "release": 117.0, "on": false},
    "eq": {
      "on": false,
      "bands": {
        "Low": {"type": "peak", "freq": 106.0, "gain": -4.0, "q": 4.0},
        "MidLow": {"type": "peak", "freq": 710.0, "gain": -1.0, "q": 7.0},
        "MidHigh": {"type": "peak", "freq": 2500.0, "gain": 1.5, "q": 0.63},
        "High": {"type": "peak", "freq": 4500.0, "gain": 0.0, "q": 0.7}
      }
    },
    "pan": 0,
    "out_level": 0.0,
    "fx_send": null
  },
  "reverb": {"out_level": 0.0, "dry_wet": 0.0, "type": "factory", "time": null},
  "switches": {"ch1_fx": false, "ch2_fx": true, "ch1_compeq": true, "ch2_ampsim": false},
  "panel": {"to_pc": 3, "monitor_mute": false},
  "amp": {"type": "factory", "high": true, "gain": 10.0, "bass": 6.6, "middle": 8.0, "treble": 3.0,
          "presence": 3.7, "master": 4.9, "output": 3.3},
  "graph": {
    "ch1": {
      "eq": [
        {"name": "hpf", "on": true, "b0": 0.992623, "b1": -1.985245, "b2": 0.992623, "a1": 1.985191, "a2": -0.9853},
        {"name": "Low", "on": true, "b0": 0.994018, "b1": -1.785583, "b2": 0.792117, "a1": 1.785583, "a2": -0.786135},
        {"name": "MidLow", "on": true, "b0": 1.0, "b1": -1.954543, "b2": 0.971409, "a1": 1.954543, "a2": -0.971409},
        {"name": "MidHigh", "on": true, "b0": 1.048603, "b1": -1.569222, "b2": 0.575976, "a1": 1.569222, "a2": -0.624579},
        {"name": "High", "on": true, "b0": 1.385832, "b1": -0.284528, "b2": -0.940867, "a1": 0.284528, "a2": 0.555035}
      ],
      "comp": {"makeup_db": 2.0, "active": true}
    },
    "ch2": {
      "eq": [
        {"name": "hpf", "on": false, "b0": 0.988497, "b1": -1.976993, "b2": 0.988497, "a1": 1.976861, "a2": -0.977126},
        {"name": "Low", "on": false, "b0": 0.998988, "b1": -1.994326, "b2": 0.995529, "a1": 1.994326, "a2": -0.994518},
        {"name": "MidLow", "on": false, "b0": 0.999197, "b1": -1.976667, "b2": 0.986037, "a1": 1.976667, "a2": -0.985234},
        {"name": "MidHigh", "on": false, "b0": 1.038314, "b1": -1.508919, "b2": 0.55517, "a1": 1.508919, "a2": -0.593485},
        {"name": "High", "on": false, "b0": 1.0, "b1": -1.190504, "b2": 0.431807, "a1": 1.190504, "a2": -0.431807}
      ],
      "comp": {"makeup_db": 4.0, "active": false}
    }
  }
}
```

### Полетата

Колоната „Път за `set`“ показва как се променя полето. `ch1` е микрофонът (CH1), `ch2` е
вторият канал на DSP-то (на AG03 китарният вход CH2G). Двата канала имат едни и същи полета.

| Поле | Тип и обхват | Път за `set` |
|---|---|---|
| `chN.hpf.on` | bool — филтърът за ниски честоти | `chN.hpf.on` |
| `chN.hpf.freq` | Hz, от `tables.hpf_freqs` (20–600) | `chN.hpf.freq` |
| `chN.comp.on` | bool — компресорът | `chN.comp.on` |
| `chN.comp.threshold` | цяло число, dB, −90…0 | `chN.comp.threshold` |
| `chN.comp.ratio` | от `tables.ratios`; `null` е ∞:1 | `chN.comp.ratio` |
| `chN.comp.attack` | цяло число, ms, 0…100 | `chN.comp.attack` |
| `chN.comp.release` | ms, от `tables.releases` | `chN.comp.release` |
| `chN.comp.gain` | dB, −74.7…18 през 0.1 | `chN.comp.gain` |
| `chN.eq.on` | bool — еквалайзерът | `chN.eq.on` |
| `chN.eq.bands.<лента>.type` | `"peak"` или `"shelf"`; `shelf` само за `Low` и `High` | `chN.eq.<лента>.type` |
| `chN.eq.bands.<лента>.freq` | Hz, от `tables.freqs` (20–20 000) | `chN.eq.<лента>.freq` |
| `chN.eq.bands.<лента>.gain` | dB, от `tables.gains` (−18…18 през 0.5) | `chN.eq.<лента>.gain` |
| `chN.eq.bands.<лента>.q` | от `tables.qs`; важи само за `peak` | `chN.eq.<лента>.q` |
| `chN.pan` | цяло число, −63 (ляво)…63 (дясно), 0 е център | `chN.pan` |
| `chN.out_level` | dB, от `tables.faders` (до 0); `null` е −∞ | `chN.out_level` |
| `chN.fx_send` | dB, от `tables.faders` — колко отива към ефекта | `chN.fx_send` |
| `reverb.out_level` | dB, от `tables.faders` — нивото на ефекта | `reverb.out_level` |
| `reverb.dry_wet` | dB, от `tables.faders` | `reverb.dry_wet` |
| `reverb.type` | id от `tables.rev_types` или `custom` | команда `reverb_type` |
| `reverb.time` | s или `null`, ако типът няма известно време | команда `reverb_time` |
| `switches.<бутон>` | bool — бутоните 1-TOUCH DSP (`tables.switches`) | `switch.<бутон>` или команда `switch` |
| `panel.to_pc` | 1, 2 или 3 (`tables.to_pc_names`) — превключвателят TO PC | само за четене |
| `panel.monitor_mute` | bool — превключвателят MONITOR MUTE | само за четене |
| `amp.type` | id от `tables.amp_types` или `custom` | команда `amp_type` |
| `amp.<копче>` | 0–10 през 0,1 или `null` (вж. по-долу) — `gain`, `bass`, `middle`, `treble`, `presence`, `master`, `output` | `amp.<копче>` |
| `amp.high` | bool или `null` — HIGH (`true`) или LOW (`false`), чувствителността на входа | `amp.high` |
| `exact` | bool; `false` значи, че някои стойности са приблизителни | само за четене |
| `graph` | данните за графиките (вж. по-долу) | само за четене |

`<лента>` е `Low`, `MidLow`, `MidHigh` или `High` (`tables.bands`). Пълният списък на пътищата
е в `tables.paths`.

Бутоните: `ch1_fx` и `ch2_fx` са EFFECT за двата канала, `ch1_compeq` е COMP/EQ на CH1, а
`ch2_ampsim` е AMP SIM (на AG03 се включва само от софтуера). `panel` отразява механичните
превключватели на миксера и не може да се управлява — освен в демо режим със `sim_panel`.

Копчетата на AMP SIM са от 0 до 10 през 0,1, както в интерфейса. Миксерът има по 101 стъпки за
всяко копче, за `presence` — 79, а за `output` — 128; сървърът закръгля до най-близката. Думите за всяка стъпка са
записани от официалния софтуер (`ag03ctl/amp.py`), затова стойностите са точни. `null` значи, че
блоковете в паметта не съвпадат с никоя записана стъпка. `bass` и `middle` си делят блоковете на
тон стека: при промяна на едното другото се записва с текущата си стойност (или 5, ако е `null`).
Смяната на звук (`amp_type`) задава и всички копчета; промяна на копче прави `amp.type` = `custom`,
освен ако стойностите съвпаднат точно с някой звук.

`reverb.type` и `amp.type` са id: `Default`, `Hall`, `Room`, `Stage`, `factory` (фабричната
настройка на AG03) и `custom` (стойностите в миксера не съвпадат с никой известен тип).
Надписите за тях са в `tables`. Времето на реверберацията се задава само за тип `Default`:
командата `reverb_time` превключва типа на `Default`.

Компресорът: миксерът прилага усилването (`comp.gain`) през 1 dB, затова ефективното усилване
под прага е `graph.chN.comp.makeup_db`. При съотношение 1:1 миксерът не прилага усилване.

### `graph`: кривата на еквалайзера

Коефициентите на DSP-то се различават малко от учебните (RBJ), затова сървърът дава точните
биквадни филтри — същите, по които рисува кривата и GTK интерфейсът. `graph.chN.eq` е списък от
пет филтъра: `hpf` и четирите ленти. Всеки има `name`, `on` и нормализираните коефициенти
`b0`, `b1`, `b2`, `a1`, `a2`.

Предавателната функция на филтъра е

    H(z) = (b0 + b1·z⁻¹ + b2·z⁻²) / (1 − a1·z⁻¹ − a2·z⁻²)

Обърнете внимание на знаците минус в знаменателя: `a1` и `a2` се пазят с обърнат знак.
Честотната характеристика е произведението на `|H|` на филтрите с `"on": true`, при
`z⁻¹ = e^(−jω)` и `ω = 2π·f / fs`, където `fs` е `tables.fs` (48 000):

```js
function eqDb(filters, f, fs) {
  const w = 2 * Math.PI * f / fs;
  const c1 = Math.cos(w), s1 = Math.sin(w), c2 = Math.cos(2 * w), s2 = Math.sin(2 * w);
  let mag = 1;
  for (const q of filters) {
    if (!q.on) continue;
    const nr = q.b0 + q.b1 * c1 + q.b2 * c2, ni = -(q.b1 * s1 + q.b2 * s2);
    const dr = 1 - q.a1 * c1 - q.a2 * c2, di = q.a1 * s1 + q.a2 * s2;
    mag *= Math.hypot(nr, ni) / Math.hypot(dr, di);
  }
  return 20 * Math.log10(Math.max(mag, 1e-6));
}
```

`on` на `hpf` е `chN.hpf.on`, а на лентите — `chN.eq.on`. GTK интерфейсът рисува от 20 Hz до
20 kHz в логаритмичен мащаб и от −18 до +18 dB. За фабричния CH1 по-горе кривата дава около
−17.5 dB при 30 Hz, −3.4 dB при 80 Hz и +5.0 dB при 2 kHz.

### `graph`: компресорът

`graph.chN.comp` има `makeup_db` (ефективното усилване под прага, в dB) и `active`
(компресорът работи: `comp.on`, а за CH1 и бутонът `ch1_compeq`).

Статичната характеристика (твърдо коляно) за входно ниво `in` в dB е:

- `in ≤ threshold`: изход `= in + makeup_db`;
- `in > threshold`: изход `= threshold + (in − threshold) / ratio + makeup_db`;
- при `ratio` `null` (∞:1) над прага изходът е `threshold + makeup_db`.

Живата точка е входното ниво `status.meters.chN_in` и изходът `chN_in + status.comp_gain.chN`.
Намаляването на усилването е `GR = max(0, makeup_db − comp_gain)`, ако `active` е `true`.
GTK интерфейсът показва GR до 20 dB.

## Заявки и отговори

Заявката е обект с `id`, `cmd` и параметрите на командата:

```json
{"id": 3, "cmd": "set", "path": "ch1.eq.MidHigh.freq", "value": 1234}
```

`id` е произволна JSON стойност и се връща непроменена — най-удобни са растящи цели числа.

Успешният отговор има `"ok": true` и полетата на командата:

```json
{"id": 3, "ok": true, "path": "ch1.eq.MidHigh.freq", "value": 1250.0}
```

Неуспешният има `"ok": false`, текст на езика на сесията и стабилен код:

```json
{"id": 12, "ok": false, "error": "Unknown parameter: ch3.pan", "code": "unknown_path"}
```

Ред, който не е валиден JSON обект, получава отговор с `"id": null` и код `bad_json`.

Командите, които променят състоянието, изпращат и събитие `state`. В тази версия то идва
преди отговора, но не разчитайте на реда — разчитайте на `seq`!

### `hello`

Първата заявка. Незадължителният `lang` (`"en"` или `"bg"`) задава езика на сесията.

```json
{"id": 1, "cmd": "hello", "lang": "bg"}
```

```json
{"id": 1, "ok": true, "protocol": 1, "app": "ag03ctl", "version": "0.3.0", "demo": true,
 "lang": "bg", "langs": ["en", "bg"], "connected": false, "device": null,
 "settings": {"pc_meters": false}, "tables": {"fs": 48000, "bands": ["Low", "MidLow", "MidHigh", "High"]}}
```

`tables` е съкратено тук, пълното съдържание е в „Таблиците“ по-долу. `device` е
`{"model": "AG03", "firmware": "V1.10"}`, когато има връзка. `settings.pc_meters` казва дали
индикаторите за звука на компютъра работят. Грешка: `invalid_lang`.

### `set_lang`

```json
{"id": 13, "cmd": "set_lang", "lang": "en"}
```

```json
{"id": 13, "ok": true, "lang": "en", "tables": {"fs": 48000}}
```

Отговорът носи пълните `tables` с надписите на новия език (тук са съкратени). Грешки:
`invalid_lang`, `missing_param`, `invalid_param`.

### `get_state`

```json
{"id": 2, "cmd": "get_state"}
```

```json
{"id": 2, "ok": true, "connected": true, "seq": 1, "state": {"exact": true, "ch1": {"pan": 0}}}
```

`state` е цялото състояние (тук е съкратено), а без връзка е `null` при `"connected": false`.

### `set`

Задава стойност по път. Отговорът връща стойността, която миксерът наистина ползва:
сървърът я закръгля до най-близката от таблицата и я ограничава в обхвата.

```json
{"id": 3, "cmd": "set", "path": "ch1.eq.MidHigh.freq", "value": 1234}
```

```json
{"id": 3, "ok": true, "path": "ch1.eq.MidHigh.freq", "value": 1250.0}
```

Стойностите: числа, `true` и `false` за `on` и за бутоните, `"peak"` и `"shelf"` за типа на
лентата, `null` за −∞ и ∞:1. Състоянието се сменя само при успех и след него идва `state` с
`"cause": "set"` (за `switch.<бутон>` — `"cause": "switch"`). Грешки: `unknown_path`,
`invalid_value`, `not_connected`, `missing_param`.

Пример за закръгляне: `ch1.comp.gain` 1.73 → 1.7, `reverb.dry_wet` −6.37 → −6.35,
`ch1.comp.ratio` 25 → `null` (∞:1), `ch1.hpf.freq` 1000 → 600, `ch1.pan` 70 → 63,
`amp.output` 6.75 → 6.8 (128 стъпки), `amp.gain` 12 → 10.

### `switch`

Бутон 1-TOUCH DSP. `on` е задължително bool.

```json
{"id": 4, "cmd": "switch", "name": "ch1_fx", "on": true}
```

```json
{"id": 4, "ok": true, "name": "ch1_fx", "on": true}
```

Следва `state` с `"cause": "switch"`. Около 0.8 s след натискане сървърът не приема
стойността на този бутон от кадрите на миксера, за да не го върне остарял кадър. Грешки:
`unknown_switch`, `invalid_param`, `not_connected`.

### `reverb_type`

`name` е id от `tables.rev_types`. Сървърът записва точните блокове на официалния софтуер.

```json
{"id": 5, "cmd": "reverb_type", "name": "Hall"}
```

```json
{"id": 5, "ok": true, "name": "Hall"}
```

Следва `state` с `"cause": "reverb"`, `reverb.type` и `reverb.time` от
`tables.reverb_params`. Грешки: `unknown_reverb_type`, `not_connected`.

### `reverb_time`

Време в секунди. Сървърът взема най-близкото от `tables.rev_times` и превключва типа на
`Default`, защото времето е записано само за него.

```json
{"id": 6, "cmd": "reverb_time", "seconds": 2.3}
```

```json
{"id": 6, "ok": true, "seconds": 2.5}
```

Следва `state` с `"cause": "reverb"`. Грешки: `invalid_value`, `invalid_param`, `not_connected`.

### `amp_type`

`name` е id от `tables.amp_types`. Ако AMP SIM е изключен, сървърът го включва.

```json
{"id": 7, "cmd": "amp_type", "name": "E. Guitar – Crunch"}
```

```json
{"id": 7, "ok": true, "name": "E. Guitar – Crunch"}
```

Следва `state` с `"cause": "amp"`. Грешки: `unknown_amp_type`, `not_connected`.

### `refresh`

Чете наново всичко от миксера.

```json
{"id": 16, "cmd": "refresh"}
```

```json
{"id": 16, "ok": true}
```

Отговорът идва веднага, а новото състояние — после, със `state` и `"cause": "refresh"`.

### `preset_list`

```json
{"id": 9, "cmd": "preset_list"}
```

```json
{"id": 9, "ok": true, "presets": [
  {"name": "original", "label": "Оригинални настройки", "original": true},
  {"name": "Подкаст", "label": "Подкаст", "original": false}]}
```

`name` е ключът за `preset_load` и `preset_delete`, а `label` е за показване. Оригиналните
настройки (`"original": true`) са първи, а другите са подредени по име (по кодовете на
знаците: латиница преди кирилица). Вижте и „Пресетите“!

### `preset_save`

Запазва текущото състояние като пресет. Пресет със същото име се презаписва.

```json
{"id": 8, "cmd": "preset_save", "name": "Подкаст"}
```

```json
{"id": 8, "ok": true, "name": "Подкаст", "presets": [{"name": "Подкаст", "label": "Подкаст", "original": false}]}
```

Грешки: `invalid_name` (позволени са букви, цифри, интервал и `. , - ( )`),
`preset_protected` (името е запазено за оригиналните настройки), `io_error`, `not_connected`.

### `preset_load`

Зарежда каналите, ефекта, бутоните и AMP SIM от пресета и ги записва в миксера.

```json
{"id": 10, "cmd": "preset_load", "name": "Подкаст"}
```

```json
{"id": 10, "ok": true, "name": "Подкаст"}
```

Следва `state` с `"cause": "preset"`. Грешки: `preset_not_found`, `preset_corrupt`,
`invalid_name`, `io_error`, `not_connected`.

### `preset_delete`

```json
{"id": 14, "cmd": "preset_delete", "name": "Подкаст"}
```

```json
{"id": 14, "ok": true, "presets": []}
```

Несъществуващ пресет не е грешка. Грешки: `preset_protected` (оригиналните настройки не се
изтриват), `invalid_name`, `io_error`.

### `meters`

Спира и пуска събитията `status` и `pc_levels`, например докато прозорецът е скрит. По
подразбиране са пуснати. Връзката с миксера, бутоните и панелът продължават да се следят и
промените им идват като `state`.

```json
{"id": 15, "cmd": "meters", "on": false}
```

```json
{"id": 15, "ok": true, "on": false}
```

### `sim_panel`

Само в демо режим: задава механичните превключватели на симулирания миксер. И двата
параметъра са незадължителни: `to_pc` е 1, 2 или 3, а `monitor_mute` е bool.

```json
{"id": 11, "cmd": "sim_panel", "to_pc": 1, "monitor_mute": true}
```

```json
{"id": 11, "ok": true}
```

Промяната се вижда в следващото `status` и в `state` с `"cause": "device"`. Грешки:
`demo_only` (истинският миксер), `invalid_value`, `invalid_param`, `not_connected`.

### `pc_get`

Силата на звука на USB звука на AG03 в PipeWire. `sink` е звукът от компютъра към AG03, а
`source` — записът от AG03 към компютъра. Всеки е `null`, ако системата не вижда AG03.

```json
{"id": 17, "cmd": "pc_get"}
```

```json
{"id": 17, "ok": true, "sink": {"node": "alsa_output.usb-Yamaha_Corporation_Yamaha_AG06_AG03-00.analog-stereo", "percent": 100, "mute": false},
 "source": null, "meters": false}
```

Името в `node` е примерно. `meters` казва дали индикаторите работят. Първото `pc_get` (или
`pc_meters` с `true`) пуска и проверка на всеки 2 секунди: при промяна идва събитие `pc`.
Грешка: `pactl_missing`.

### `pc_set_volume`

`kind` е `"sink"` или `"source"`, а `percent` е от 0 до 150.

```json
{"id": 19, "cmd": "pc_set_volume", "kind": "sink", "percent": 80}
```

```json
{"id": 19, "ok": true, "kind": "sink", "percent": 80}
```

Грешки: `pactl_missing`, `pc_not_found`, `invalid_value`, `invalid_param`.

### `pc_set_mute`

```json
{"id": 20, "cmd": "pc_set_mute", "kind": "source", "on": true}
```

```json
{"id": 20, "ok": true, "kind": "source", "on": true}
```

`on: true` заглушава. Грешки: `pactl_missing`, `pc_not_found`, `invalid_value`, `invalid_param`.

### `pc_meters`

Включва или спира индикаторите за звука на компютъра (събитията `pc_levels`). Настройката се
пази и при следващото пускане сървърът ги включва сам. Звукът само се измерва и никъде не се
записва, но системата може да покаже, че се ползва микрофон — кажете го на потребителя до
превключвателя!

```json
{"id": 21, "cmd": "pc_meters", "on": true}
```

```json
{"id": 21, "ok": true, "on": true}
```

При грешка настройката не се променя. Грешки: `pactl_missing`, `pc_meters_failed` (липсва
GStreamer или PyGObject, или PipeWire отказа).

### `shutdown`

```json
{"id": 18, "cmd": "shutdown"}
```

```json
{"id": 18, "ok": true}
```

След отговора сървърът излиза чисто, както при затворен stdin.

## Събития

Събитията нямат `id`, а имат `event`.

### `connected`

Миксерът е намерен и прочетен.

```json
{"event": "connected", "model": "AG03", "firmware": "V1.10", "demo": true, "seq": 1, "state": {"exact": true, "ch1": {"pan": 0}}}
```

`state` е цялото състояние (тук е съкратено).

### `disconnected`

Няма връзка. Сървърът опитва отново след `retry_in` секунди.

```json
{"event": "disconnected", "message": "No Yamaha AG mixer found (is it connected via USB?)", "code": "not_found", "retry_in": 2.0}
```

Кодовете са в „Кодовете“. Докато няма връзка, командите, които искат миксера, връщат
`not_connected`.

### `state`

Новото състояние след всяка промяна — от интерфейса, от бутоните на самия миксер, от
пресет или от `refresh`. Състоянието е цяло, не е разлика.

```json
{"event": "state", "cause": "set", "seq": 2, "state": {"exact": true, "ch1": {"pan": 0}}}
```

`cause` е едно от: `set`, `switch`, `reverb`, `amp`, `preset`, `refresh`, `device` (бутон или
превключвател на миксера). `seq` расте с всяка промяна и е общ за `connected`, `state` и
`get_state`. Ако получите състояние с по-малък `seq` от последното, което сте приложили, го
пренебрегнете! Не прилагайте `state` върху плъзгач, който потребителят тегли в момента.

### `status`

Нивата и бутоните, най-много 30 пъти в секунда. Между две събития нивата са пикът, а
`comp_gain` е най-силното намаляване.

```json
{"event": "status", "meters": {"ch1_in": -68.73, "ch2_in": -72.25, "ch1_out": -68.73, "ch2_out": -72.25,
 "fx_l": null, "fx_r": null, "master_l": -66.79, "master_r": -66.79},
 "comp_gain": {"ch1": 0.24, "ch2": 0.0}, "switches": {"ch1_fx": false, "ch2_fx": true, "ch1_compeq": true,
 "ch2_ampsim": false}, "to_pc": 3, "monitor_mute": false}
```

- `meters` — dBFS с два знака след точката, `null` е тишина. Ключовете са `tables.meter_names`:
  входът и изходът на двата канала, ефектът (L и R) и миксът на DSP-то (L и R). Звукът от
  компютъра не минава през DSP-то и не е тук.
- `comp_gain` — текущото усилване на компресора в dB, заедно с `makeup_db` (вж. графиката).
- `switches` — бутоните, вече с предпазителя срещу остарели кадри.
- `to_pc`, `monitor_mute` — превключвателите на панела.

### `pc`

Силата на звука на компютъра се е променила (от системата или от `pc_set_volume`). Същите
полета като в отговора на `pc_get`.

```json
{"event": "pc", "sink": {"node": "alsa_output.usb-Yamaha_Corporation_Yamaha_AG06_AG03-00.analog-stereo", "percent": 80, "mute": false}, "source": null}
```

### `pc_levels`

Нивата на звука на компютъра, когато `pc_meters` е включено, най-много 30 пъти в секунда.
`sink` е звукът от компютъра към AG03, а `source` — от AG03 към компютъра. Всеки е `[L, R]` в
dBFS, пикът от предишното събитие (при моно двете са равни). Посока без нови данни повтаря
последната си стойност, а `null` значи, че за нея няма нивомер (системата не вижда AG03 в тази
посока) или още няма данни. Отделно `null` вътре в `[L, R]` е тишина (−∞ dBFS).

```json
{"event": "pc_levels", "sink": [-23.4, -24.1], "source": null}
```

### `toast`

Кратко съобщение за потребителя.

```json
{"event": "toast", "text": "Write refused: 0x290: gain above +3 dB", "code": "write_refused"}
```

### `first_backup`

При първото свързване с истински миксер сървърът запазва настройките му като пресет
„Оригинални настройки“. В демо режим не се случва.

```json
{"event": "first_backup", "name": "original", "label": "Original settings"}
```

## Пресетите

Пресетите са файлове `~/.config/ag03ctl/presets/<name>.json` и са общи за демо режима и за
истинския миксер. `name` е името на файла, а `label` е за показване.

Оригиналните настройки се пазят сами при първото свързване. Новите инсталации ги пазят под
име `original`, а до версия 0.1.0 името беше `Оригинални настройки`. Сървърът разпознава и
двете (`tables.original_preset.names`), не създава втори такъв пресет и не преименува стария
файл. В `preset_list` оригиналните настройки имат `"original": true` и преведен `label`.
Те не могат да се изтрият или презапишат (`preset_protected`).

Старите пресети и `last.json` може да съдържат типове с български имена (`AG03 фабрична`,
`AG03 фабричен`, `Своя`). Сървърът ги превежда към `factory` и `custom` при четене, така че
интерфейсът вижда само id.

## Таблиците

`hello.tables` (и `set_lang.tables`) съдържат:

| Ключ | Съдържание |
|---|---|
| `fs` | честота на дискретизация на DSP-то, 48 000 Hz |
| `bands` | `["Low", "MidLow", "MidHigh", "High"]` |
| `freqs` | 121 честоти на лентите, 20–20 000 Hz (1/12 октава) |
| `hpf_freqs` | 60 честоти на HPF, 20–600 Hz |
| `qs` | 41 стойности на Q, 0.1–10 |
| `gains` | усилване на лентите, −18…18 dB през 0.5 |
| `ratios` | 16 съотношения на компресора; последното е `null` (∞:1) |
| `releases` | 137 времена на освобождаване в ms |
| `faders` | 824 стъпки на нивата в dB; първата е `null` (−∞), последната 0 |
| `pan` | `{"min": -63, "max": 63, "step": 1}` |
| `threshold` | `{"min": -90, "max": 0, "step": 1}` — праг в dB |
| `attack` | `{"min": 0, "max": 100, "step": 1}` — атака в ms |
| `comp_gain` | `{"min": -74.7, "max": 18.0, "step": 0.1}` — усилване на компресора в dB |
| `eq_gain` | `{"min": -18.0, "max": 18.0, "step": 0.5}` |
| `pc_volume` | `{"min": 0, "max": 150, "step": 1}` — проценти |
| `band_types` | за всяка лента позволените типове: `[{"value": "peak", "label": "Peak"}, …]` |
| `rev_types` | `[{"id": "Default", "label": "Default"}, …, {"id": "factory", "label": "AG03 factory"}]` |
| `rev_times` | `[1.0, 1.5, 2.0, 2.5, 2.8, 3.0, 3.5, 4.0, 5.0, 6.0]` секунди |
| `reverb_params` | параметрите на всеки записан тип (без `factory`): `RevTime` (s), `InitialDelay` (ms), `HPF` и `LPF` (Hz), `Diffusion`, `RevDelay`, `Density`, `ERBalance`, `HighDamp`, `FBLevel` |
| `amp_types` | `[{"id": "E. Guitar – Clean", "label": "E. Guitar – Clean"}, …, {"id": "factory", "label": "AG03 factory"}]` |
| `custom_type` | `{"id": "custom", "label": "Custom (from the mixer)"}` — надписът за `custom` |
| `original_preset` | `{"id": "original", "names": ["original", "Оригинални настройки"], "label": "Original settings"}` |
| `switches` | `["ch1_fx", "ch2_fx", "ch1_compeq", "ch2_ampsim"]` |
| `to_pc_names` | `{"1": "DRY CH1-2G", "2": "INPUT MIX", "3": "LOOPBACK"}` |
| `meter_names` | ключовете на `status.meters` |
| `paths` | всички пътища, които `set` приема |

GTK интерфейсът показва усилването на компресора от −30 до +18 dB, а DSP-то приема от −74.7.
Типът `shelf` при лентата `Low` е low shelf, а при `High` — high shelf (вижте `band_types`).

## Кодовете

Отговори с грешка:

| Код | Кога |
|---|---|
| `bad_json` | редът не е валиден JSON обект или съдържа `NaN` или `Infinity` |
| `unknown_command` | непозната `cmd` |
| `missing_param` | липсва задължителен параметър |
| `invalid_param` | параметърът е от грешен тип |
| `invalid_request` | друга неправилна заявка |
| `invalid_lang` | езикът не е `en` или `bg` |
| `not_connected` | няма връзка с миксера |
| `unknown_path` | непознат път в `set` |
| `invalid_value` | стойността не става (например `shelf` за `MidLow` или текст вместо число) |
| `unknown_switch` | непознат бутон |
| `unknown_reverb_type` | непознат тип реверберация |
| `unknown_amp_type` | непознат тип усилвател |
| `demo_only` | `sim_panel` извън демо режим |
| `invalid_name` | недопустимо име на пресет |
| `preset_not_found` | няма такъв пресет |
| `preset_corrupt` | пресетът е повреден |
| `preset_protected` | оригиналните настройки не се изтриват и презаписват |
| `io_error` | грешка при четене или запис на файл |
| `pactl_missing` | липсва `pactl` (пакетът pulseaudio-utils) |
| `pc_not_found` | системата не вижда AG03 като звуково устройство |
| `pc_meters_failed` | индикаторите за компютъра не тръгнаха |
| `internal` | неочаквана грешка в сървъра (подробности има в stderr) |

Съобщения `toast`:

| Код | Кога |
|---|---|
| `write_refused` | защитата отказа запис в миксера (`dsp.SafetyError`) |
| `save_failed` | `last.json` не може да се запише |
| `backup_failed` | оригиналните настройки не можаха да се запазят |
| `settings_save_failed` | настройката `pc_meters` не може да се запише |
| `pc_meters_failed` | индикаторите за компютъра не тръгнаха при пускане |
| `pactl_missing`, `pc_not_found` | същите като в отговорите, при пускане |

`disconnected`:

| Код | Кога |
|---|---|
| `not_found` | няма свързан миксер |
| `busy` | MIDI портът е зает от друга програма (например отворен GTK интерфейс) |
| `open_failed` | портът не може да се отвори (например липсват права: групата `audio`) |
| `io` | връзката прекъсна |
| `timeout` | миксерът не отговори |
| `refused` | миксерът отказа команда |
| `read_failed` | паметта на DSP-то не може да се прочете |
| `closed` | демо миксерът е затворен |
| `error` | неочаквана грешка |

## Демо режим

С `--demo` (или `AG03CTL_DEMO=1`) сървърът ползва симулиран AG03 със същите команди и
същата защита на записите. `hello.demo` и `connected.demo` са `true`. Последното състояние и
настройките в демо режим се пазят отделно, в `~/.config/ag03ctl/demo/`, а пресетите са общи.
Само в демо режим работи `sim_panel`, а `first_backup` не идва.

## Пример за сесия

`>` е ред от интерфейса, `<` е ред от сървъра (събитията `status` са пропуснати).

```text
> {"id":1,"cmd":"hello","lang":"en"}
< {"id":1,"ok":true,"protocol":1,"app":"ag03ctl","version":"0.3.0","demo":true,"lang":"en","langs":["en","bg"],"connected":false,"device":null,"settings":{"pc_meters":false},"tables":{…}}
< {"event":"connected","model":"AG03","firmware":"V1.10","demo":true,"seq":1,"state":{…}}
> {"id":2,"cmd":"set","path":"ch1.eq.MidHigh.freq","value":1234}
< {"event":"state","cause":"set","seq":2,"state":{…}}
< {"id":2,"ok":true,"path":"ch1.eq.MidHigh.freq","value":1250.0}
> {"id":3,"cmd":"set","path":"ch3.pan","value":0}
< {"id":3,"ok":false,"error":"Unknown parameter: ch3.pan","code":"unknown_path"}
> {"id":4,"cmd":"shutdown"}
< {"id":4,"ok":true}
```
