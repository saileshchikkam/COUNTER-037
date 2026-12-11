# COUNTER-037 Windows release-candidate notices

The private package contains dynamically linked Qt libraries. Their applicable open-source licenses permit replacing these libraries and reverse engineering the application as needed to debug such replacements. Retain all copyright and license notices. Obtain compatible binaries and the corresponding source, including Qt WebEngine's Chromium-based components and their third-party notices, from the matching releases below. The Qt DLLs sit alongside the application executable.

- PySide6, Shiboken and Qt 6.12.1 use applicable LGPLv3, GPL and third-party terms. See the included wheel notices, [Qt for Python distribution](https://download.qt.io/official_releases/QtForPython/) and [Qt 6.12 source releases](https://download.qt.io/official_releases/qt/6.12/). Qt lists [Qt WebEngine third-party licenses](https://doc.qt.io/qt-6/qtwebengine-3rdparty-licenses.html).
- CPython 3.14.11 is distributed under the Python Software Foundation license. See the included notice and [Python 3.14.11 source release](https://www.python.org/downloads/release/python-31411/).
- PyInstaller includes a bootloader covered by its GPL distribution exception. See the [PyInstaller 6.22.3 license](https://github.com/pyinstaller/pyinstaller/blob/v6.22.3/COPYING.txt).
- XlsxWriter 3.2.9 uses BSD-2-Clause. See its included notice and [upstream source](https://pypi.org/project/XlsxWriter/3.2.9/).
- React 18.3.1 uses MIT. Material Web 2.5.0 uses Apache-2.0 and includes Lit dependencies under BSD-3-Clause. See their notices and the [React](https://github.com/facebook/react/tree/v18.3.1), [Material Web](https://github.com/material-components/material-web) and [Lit](https://github.com/lit/lit) repositories.
- Google Sans Flex is distributed under the SIL Open Font License and has separate trademark terms. DejaVu Sans is distributed under the included DejaVu license. Windows-provided Arial and Segoe UI fonts are used only if available locally.
- Setup uses Inno Setup 6.5.3. See the [Inno Setup license and source](https://github.com/jrsoftware/issrc/tree/is-6_5_3).
- The standard receipt-and-C mark in `web/counter-mark.svg` is original geometry created for COUNTER-037. The project may package and redistribute the mark with the product. The private development mark is excluded from the standard installer.

Before wider redistribution, review the exact collected binaries, their full corresponding-source obligations and applicable asset permissions for the intended recipients.
