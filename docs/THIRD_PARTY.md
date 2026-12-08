# Bundled third-party components

Kitsune source is distributed under the MIT license. The separate executables, libraries and artwork in the Windows installer retain their respective licenses. The installer places the notices in `_internal/licenses` and the executable-specific notices in `_internal/core`.

| Component | Version | License and corresponding source |
| --- | --- | --- |
| sing-box | 1.14.8 | GPL-3.0-or-later. [Tagged source](https://github.com/SagerNet/sing-box/tree/v1.14.8) · [Bundled release](https://github.com/SagerNet/sing-box/releases/tag/v1.14.8) |
| Cronet DLL | From sing-box 1.14.8 | Chromium BSD-style notice and third-party notices. [Windows library and upstream build references](https://github.com/SagerNet/cronet-go/tree/2767273ce7ab/lib/windows_amd64) · [Cronet integration](https://github.com/SagerNet/cronet-go/tree/ccefd17767e7) |
| Xray-core | 26.11.9 | MPL-2.0. [Tagged source](https://github.com/XTLS/Xray-core/tree/v26.11.9) |
| AmneziaWG for Windows | 2.0.1 | MIT for the Windows client. [Tagged source and build references](https://github.com/amnezia-vpn/amneziawg-windows-client/tree/2.0.1) |
| Wintun | 0.14.1 | Prebuilt Binaries License. The packaged AMD64 DLL matches the official archive. [Official archive](https://www.wintun.net/builds/wintun-0.14.1.zip) · [Source](https://git.zx2c4.com/wintun/tag/?h=0.14.1) |
| Mieru | 3.40.0 | GPL-3.0. [Tagged source](https://github.com/enfein/mieru/tree/v3.40.0) |
| Juicity | 0.5.0 | AGPL-3.0. [Tagged source](https://github.com/juicity/juicity/tree/v0.5.0) |
| Qt, PySide6 and Shiboken6 | 6.11.0 | LGPL-3.0 for the redistributed libraries under that option. They are dynamically loaded from the installation directory and may be replaced with compatible modified builds. [Qt source](https://download.qt.io/official_releases/qt/6.11/6.11.0/single/) · [PySide6 and Shiboken6 source](https://code.qt.io/cgit/pyside/pyside-setup.git/tag/?h=v6.11.0) |
| PyInstaller runtime | 6.20.0 | GPL-2.0-or-later with the PyInstaller bootloader exception. [Tagged source](https://github.com/pyinstaller/pyinstaller/tree/v6.20.0) |
| PyYAML | 6.0.3 | MIT. [Tagged source](https://github.com/yaml/pyyaml/tree/6.0.3) |
| Segno | 1.6.6 | BSD-3-Clause. [Published package and source](https://pypi.org/project/segno/1.6.6/) |
| flag-icons | SVG artwork | MIT. [Artwork and license](https://github.com/lipis/flag-icons) |

The tagged releases link to upstream source archives and build instructions. The Kitsune build pins each downloaded executable archive by SHA-256 in `core/fetch_core.py`.
