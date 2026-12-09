# Third-party notices

Whereisit's own code uses the Python standard library only. The packaged executable
nevertheless contains components that Python and the build tool bundle with every frozen
application. This file records them and their licences, so a distributed build can be
accompanied by the notices their licences require.

## Bundled in the executable

| Component | Licence | Notes |
|---|---|---|
| **Tabler Icons** — `assets/fonts/tabler-icons.ttf` | MIT | The icon font shipped with the application (see licence text below) |
| **Python runtime** — `python313.dll`, `*.pyd`, `base_library.zip` | PSF License Agreement | Copyright © 2001-2026 Python Software Foundation |
| **Tcl/Tk** — `tcl86t.dll`, `tk86t.dll`, `tcl8/`, `_tk_data/` | BSD-style (Tcl/Tk licence) | The user-interface toolkit Python bundles |
| **SQLite** — `sqlite3.dll`, `_sqlite3.pyd` | Public domain | The local index engine |
| **OpenSSL** — `_ssl.pyd`, `libssl-3.dll`, `libcrypto-3.dll` | Apache License 2.0 | Bundled with Python; not used by Whereisit (no network code) |
| **Microsoft Visual C++ runtime** — `VCRUNTIME140.dll`, `VCRUNTIME140_1.dll`, `ucrtbase.dll` | Microsoft redistributable | Redistribution permitted with applications built using MSVC |
| **PyInstaller** (build-time only) | GPL-2.0-or-later **with bootloader exception** | Used to produce the executable; its bootloader is explicitly exempted from the GPL so packaged applications may be distributed under any licence |

Whereisit is distributed under the MIT licence. See [LICENSE](../LICENSE).

---

## Tabler Icons — MIT Licence

Bundled as `assets/fonts/tabler-icons.ttf`.

```
MIT License

Copyright (c) 2020-2026 Paweł Kuna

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

---

## Updating this file

Regenerate the component list whenever the bundled assets change:

```bat
:: what is actually inside the built executable
pyinstxtractor dist\Whereisit.exe
dir /s Whereisit.exe_extracted
```

If a component is added or upgraded, add its name, licence and the required notice text
here before the release is distributed. This file supplements the source manifest and release
notes.