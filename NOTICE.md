# Notices

AG03 Controller is free software: you can redistribute it and/or modify it under the terms of the GNU General
Public License as published by the Free Software Foundation, either version 3 of the License, or (at your option)
any later version ([LICENSE](LICENSE); SPDX: `GPL-3.0-or-later`).

Copyright (c) 2026 Anton Katsarov and the AG03 Controller contributors.

## Code from linux-agctl (MIT)

The SysEx framing in `ag03ctl/protocol.py` and the DSP maths in `ag03ctl/dsp.py` (biquad filters, compressor,
levels and pan) are ported from [linux-agctl](https://github.com/PijusRan/linux-agctl), which is published under
the MIT License. Those portions remain available under the MIT License below; the project as a whole is under the
GNU GPL.

```
MIT License

Copyright (c) 2026 Pijus Ranonis

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Electron

The AppImage contains Electron (MIT) and Chromium (BSD-3-Clause and others). Their licence texts ship inside the
AppImage (`LICENSE.electron.txt`, `LICENSES.chromium.html`).

## Trademarks

Yamaha, AG03 and AG06 are trademarks of Yamaha Corporation. This project is not affiliated with, endorsed by or
supported by Yamaha; the names are used only to say which mixers it works with.
