<p align="center">
  <img src="docs/images/ag03-controller-icon.png" width="128" height="128" alt="The AG03 Controller icon: a small mixer with an equalizer screen, a knob and a fader">
</p>

<h1 align="center">AG03 Controller</h1>

<p align="center">DSP controller for the Yamaha AG03 and AG06 mixers (1st generation) on Linux:<br>
  compressor, equalizer, high-pass filter, levels, reverb and AMP SIM, with no Wine and no drivers.</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-GPL--3.0--or--later-informational?style=flat" alt="License: GPL-3.0-or-later"></a>
  <a href="#install"><img src="https://img.shields.io/badge/platform-Linux-informational?style=flat" alt="Platform: Linux"></a>
  <a href="electron/"><img src="https://img.shields.io/badge/desktop-Electron-informational?style=flat" alt="Desktop: Electron"></a>
</p>

<p align="center">
  <a href="https://github.com/a-katsarov/ag03-controller/releases/latest"><b>Download</b></a> ·
  <a href="#install">Install</a> ·
  <a href="#features">Features</a> ·
  <a href="README.bg.md">Български</a>
</p>

The 1st-generation AG03 and AG06 (USB `0499:170d`) keep their compressor, EQ and effect settings in the mixer's
DSP, and Yamaha's own controller software runs on Windows and macOS only. AG03 Controller talks to the mixer
directly over its USB-MIDI port, which Linux recognises on its own, and always shows the settings the mixer really
has.

![The main window: CH1 and CH2 with their compressors, equalizers and mix controls, the AMP SIM panel, the effect and the outputs](docs/images/app-main.webp)

## Features

- **Compressor** on both channels: threshold, ratio, attack, release and make-up gain, with the transfer curve, the
  live input level on it and a gain-reduction meter. The threshold can be dragged on the curve.
- **High-pass filter and 4-band equalizer**: type, frequency, gain and Q of each band. The curve is computed from
  the exact coefficients written to the mixer; the bands are handles on it (drag to move, wheel for Q), with a
  table beside it for exact values.
- **Mix**: level, effect send and pan of each channel; the pan stops at the centre.
- **Effect**: reverb type (Default, Hall, Room, Stage and the factory reverb), reverb time for Default, return
  level and dry/wet, with the decay curve.
- **AMP SIM** on CH2, the guitar input: on/off, the voice (Clean, Crunch, Drive and the factory voice), HIGH/LOW
  input sensitivity and all seven knobs: gain, bass, middle, treble, presence, master and output.
- **1-TOUCH DSP** buttons (COMP/EQ on CH1, EFFECT on both channels), the same as on the mixer's panel, and the
  positions of the mechanical TO PC and MONITOR MUTE switches, shown live.
- **Level meters**: inputs, outputs, effect and master.
- **Computer audio** through PipeWire: playback and recording volume and mute of the AG03, with a stop at 100 %.
- **Presets**: save, load and delete. On the first connection the mixer's own settings are saved as
  *Original settings*, which can't be overwritten or deleted.
- **Demo mode**: a simulated mixer, to try everything without the hardware.
- **Command line** for scripts: `info`, `show`, `set`, `switch`, `meters`, `preset` and `dump`.
- Every write is checked against a list of the known DSP addresses and sizes, so nothing is written outside the
  known parameters.
- In English and Bulgarian.

<table>
  <tr>
    <td width="50%"><img src="docs/images/app-main-bg.webp" alt="The main window in Bulgarian, with the Crunch voice selected in AMP SIM"></td>
    <td width="50%"><img src="docs/images/app-waiting.webp" alt="The waiting screen: looking for the mixer, with a button to start demo mode"></td>
  </tr>
  <tr>
    <td>The window in Bulgarian</td>
    <td>Waiting for the mixer, with demo mode one click away</td>
  </tr>
</table>

The pictures are of the app in demo mode.

## Install

The package is on the [latest release](https://github.com/a-katsarov/ag03-controller/releases/latest).

| System | Package |
|---|---|
| Linux (x86_64) | `AG03_Controller-X.Y.Z-x86_64.AppImage` |

- The AppImage is one file: `chmod +x AG03_Controller-X.Y.Z-x86_64.AppImage`, then run it. It contains the window
  (Electron) and the Python part, and uses the system's `python3` (3.10 or newer, which Debian 13, Ubuntu 24.04 and
  Fedora 40 have). [Gear Lever](https://github.com/mijorus/gearlever) adds it to the menu, with a *Demo mode*
  action.
- The mixer's MIDI device (`/dev/snd/midiC*D0`) has to be readable and writable by you. On a desktop the logged-in
  user usually has that; otherwise add yourself to the `audio` group.
- It has been tested with an AG03 (1st generation, firmware V1.10). The AG06 (1st generation) has the same DSP and
  should work. The AG03MK2 and AG06MK2 are recognised and speak the same protocol, but have not been tried; for
  them see also [linux-agctl](https://github.com/PijusRan/linux-agctl).

## Command line

The commands work through the AppImage too: it passes them to the Python part without opening the window.

```bash
ag03ctl info                                  # model and firmware
ag03ctl show                                  # all current settings
ag03ctl set ch1.comp.threshold -18 ch1.comp.ratio 4
ag03ctl set ch1.eq.High.gain 2 ch1.eq.High.freq 8000 ch1.eq.Low.type shelf
ag03ctl set ch1.hpf.freq 100 ch1.pan 0 ch1.out_level -3 ch1.fx_send -12
ag03ctl switch ch1_fx on                      # ch1_fx, ch2_fx, ch1_compeq, ch2_ampsim
ag03ctl preset save "Podcast"
ag03ctl preset load original                  # the mixer's original settings
ag03ctl meters                                # level meters in the terminal
ag03ctl --demo show                           # any command with the simulated mixer
```

Paths for `set`: `chN.hpf.on|freq`, `chN.comp.on|threshold|ratio|attack|release|gain`, `chN.eq.on`,
`chN.eq.<Low|MidLow|MidHigh|High>.<freq|gain|q|type>`, `chN.pan`, `chN.out_level`, `chN.fx_send`,
`reverb.out_level`, `reverb.dry_wet`. While the window is open it holds the mixer's MIDI port, and the command line
waits for it.

## The repository

| | |
|---|---|
| `ag03ctl/` | the Python part: the SysEx protocol, the DSP maths, the service that holds the mixer, the JSON Lines server for the window, the command line and the simulated mixer |
| `electron/` | the window (Electron); it starts `python3 -m ag03ctl serve` and talks to it |
| `docs/protocol.md` | the contract between the window and the server (in Bulgarian) |
| `tests/` | the Python tests; the window's tests are in `electron/test/` |

```bash
python3 -m ag03ctl --demo show                # the command line, from this folder
cd electron && npm ci && npm start            # the window (npm run demo for the simulated mixer)
python3 -m unittest discover -s tests         # the Python tests
cd electron && npm test                       # the window's tests
./build-electron.sh                           # -> dist/AG03_Controller-X.Y.Z-x86_64.AppImage
```

## How it works

The mixer takes Yamaha SysEx messages, `F0 43 .. 3E 1C 78 00 …`, with the data packed into 7-bit bytes:

| Command | What it does |
|---|---|
| `0x2F00` | information: model, firmware |
| `0x2000` | reads the DSP memory, up to 8 words at a time |
| `0x1000` | writes the DSP memory |
| `0x1030` | the 1-TOUCH DSP buttons |
| `0x1040` | the stream of levels, buttons and the compressor's current gain |

The settings are coefficients in the DSP memory: biquad filters, the compressor's coefficients and levels in
Q2.14. AG03 Controller computes them the same way as the official software, and the tests check them bit for bit
against a dump of a real mixer. The reverb types and the amp voices are the exact parameter sets the official
software writes, recorded from the mixer's USB traffic. So are the AMP SIM knobs: the DSP words for every step of
every knob, and for every pair of bass and middle values, which share the tone stack.

## Limitations

- The reverb's other parameters (density, pre-delay, diffusion and the rest) are shown but not set, and the reverb
  time can be changed for the Default type only.
- The CH2 LOW/HIGH and LINE/GUITAR switches are analogue: the mixer doesn't report them, so the app can't show them.

## Languages

The window and the command line are in English by default. Bulgarian is picked automatically when the operating
system's language is Bulgarian, or it can be chosen in the ☰ menu (`AG03CTL_LANG=bg` for the command line).

## License

This project is licensed under the GNU General Public License, version 3 or (at your option) any later version
([LICENSE](LICENSE); SPDX: `GPL-3.0-or-later`). The SysEx framing and the maths for the equalizer, the compressor
and the levels are ported from [linux-agctl](https://github.com/PijusRan/linux-agctl) by Pijus Ranonis, which is
published under the MIT License; those portions remain available under it ([NOTICE.md](NOTICE.md)). The AppImage
also contains Electron (MIT) and Chromium (BSD-3-Clause and others), with their licence texts.

Yamaha, AG03 and AG06 are trademarks of Yamaha Corporation. This project is not affiliated with, endorsed by or
supported by Yamaha; the names are used only to say which mixers it works with.
