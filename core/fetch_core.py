"""Fetch verified Windows x64 cores for a development or packaging checkout."""

import argparse
import ctypes
import hashlib
import os
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from contextlib import ExitStack
from ctypes.wintypes import DWORD, UINT
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kitsune.modules import tunnel as engine


SINGBOX = {
    "tag": "v1.14.8",
    "url": "https://github.com/SagerNet/sing-box/releases/download/v1.14.8/sing-box-1.14.8-windows-amd64.zip",
    "sha256": "2d92eebbfe43cba7830eabac506309a97bf7ba6b2e8ba54543dc49baf3fb84f6",
    "size": 33_245_495,
}
AWG = {
    "tag": "2.0.1",
    "url": "https://github.com/amnezia-vpn/amneziawg-windows-client/releases/download/2.0.1/amneziawg-amd64-2.0.1.msi",
    "sha256": "a0fa81022a6e0204b67c92f0046aaebac923bf6ffc786f503c5acff483807b4a",
    "size": 3_588_096,
}
XRAY = {
    "tag": "v26.11.9",
    "url": "https://github.com/XTLS/Xray-core/releases/download/v26.11.9/Xray-windows-64.zip",
    "sha256": "1262522266337b824f07beb8e1375786b437683b3890105469088f8e17e0a69d",
    "size": 16_697_596,
}
AWG_FILES = ("amneziawg.exe", "awg.exe", "wintun.dll")
EXTERNAL_CLIENTS = {
    "mieru.exe": {
        "tag": "v3.40.0",
        "url": "https://github.com/enfein/mieru/releases/download/v3.40.0/mieru_3.40.0_windows_amd64.zip",
        "sha256": "c0dfebc250678257a61dc371e9bae9be6789ec455d4e78cacbdb3450a32cce38",
        "size": 5_502_247,
        "license": ("enfein/mieru", "mieru-LICENSE", "3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986"),
    },
    "juicity-client.exe": {
        "tag": "v0.5.0",
        "url": "https://github.com/juicity/juicity/releases/download/v0.5.0/juicity-windows-x86_64.zip",
        "sha256": "d4b7b5c6cd18ef62fe31e899dd32cdc1b64be5492e867203658c85b7095359d2",
        "size": 12_379_257,
        "license": ("juicity/juicity", "juicity-LICENSE", "20b067f86de375aae6db0f283ab2e65de24d537733b89bd58432c101259d84cf"),
    },
}


def fetch_xray(core_dir: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="fetch-xray-", dir=core_dir) as directory:
        stage = Path(directory)
        archive, candidate = stage / "xray.zip", stage / "xray.exe"
        engine._stream_download(XRAY, archive, 32 * 1024 * 1024)
        with zipfile.ZipFile(archive) as release:
            info = release.getinfo("xray.exe")
            if not 0 < info.file_size < 128 * 1024 * 1024:
                raise ValueError("Invalid Xray executable size")
            candidate.write_bytes(release.read(info))
            license_info = release.getinfo("LICENSE")
            if not 0 < license_info.file_size < 128 * 1024:
                raise ValueError("Invalid Xray license file")
            license_file = stage / "xray-LICENSE"
            license_file.write_bytes(release.read(license_info))
        version = subprocess.run([str(candidate), "version"], capture_output=True, text=True,
                                 timeout=10, check=True).stdout.split()
        if version[:2] != ["Xray", XRAY["tag"].lstrip("v")]:
            raise ValueError("Unexpected Xray executable version")
        candidate.replace(core_dir / "xray.exe")
        license_file.replace(core_dir / "xray-LICENSE")


def fetch_external_clients(core_dir: Path) -> None:
    for executable, asset in EXTERNAL_CLIENTS.items():
        with tempfile.TemporaryDirectory(prefix="fetch-vpn-", dir=core_dir) as directory:
            stage = Path(directory)
            archive, candidate = stage / "release.zip", stage / executable
            engine._stream_download(asset, archive, 32 * 1024 * 1024)
            with zipfile.ZipFile(archive) as release:
                item = release.getinfo(executable)
                if not 0 < item.file_size < 128 * 1024 * 1024:
                    raise ValueError(f"Invalid {executable} size")
                candidate.write_bytes(release.read(item))
            repo, license_name, license_hash = asset["license"]
            license_url = f"https://raw.githubusercontent.com/{repo}/{asset['tag']}/LICENSE"
            with urllib.request.urlopen(license_url, timeout=15) as response:
                license_data = response.read(64 * 1024 + 1)
            if hashlib.sha256(license_data).hexdigest() != license_hash:
                raise ValueError(f"Unexpected {license_name} hash")
            license_file = stage / license_name
            license_file.write_bytes(license_data)
            candidate.replace(core_dir / executable)
            license_file.replace(core_dir / license_name)


def extract_awg_cab(package: Path, cabinet: Path) -> None:
    """Read the embedded CAB from the MSI database without running the installer."""
    msi = ctypes.WinDLL("msi.dll", winmode=0x800)  # LOAD_LIBRARY_SEARCH_SYSTEM32

    def check(code: int) -> None:
        if code:
            raise OSError(f"Could not read the AmneziaWG MSI database (Windows error {code})")

    with ExitStack() as handles:
        database = UINT()
        check(msi.MsiOpenDatabaseW(str(package), None, ctypes.byref(database)))
        handles.callback(msi.MsiCloseHandle, database)
        view = UINT()
        sql = "SELECT Data FROM _Streams WHERE Name = 'cab1.cab'"
        check(msi.MsiDatabaseOpenViewW(database, sql, ctypes.byref(view)))
        handles.callback(msi.MsiCloseHandle, view)
        check(msi.MsiViewExecute(view, 0))
        record = UINT()
        check(msi.MsiViewFetch(view, ctypes.byref(record)))
        handles.callback(msi.MsiCloseHandle, record)

        with cabinet.open("xb") as file:
            buffer = ctypes.create_string_buffer(65_536)
            while True:
                count = DWORD(len(buffer))
                check(msi.MsiRecordReadStream(record, 1, buffer, ctypes.byref(count)))
                if not count.value:
                    break
                file.write(buffer.raw[:count.value])


def fetch_awg(core_dir: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="fetch-awg-", dir=core_dir) as directory:
        stage = Path(directory)
        package, cabinet = stage / "awg.msi", stage / "awg.cab"
        engine._stream_download(AWG, package, 16 * 1024 * 1024)
        extract_awg_cab(package, cabinet)
        extracted = stage / "extracted"
        extracted.mkdir()
        expand = Path(os.environ["SystemRoot"]) / "System32" / "expand.exe"
        subprocess.run([str(expand), str(cabinet), "-F:*", str(extracted)], check=True, timeout=20)
        if any(not (extracted / name).is_file() for name in AWG_FILES):
            raise OSError("The AmneziaWG release is missing required files")
        dest = core_dir / "amneziawg"
        dest.mkdir(exist_ok=True)
        for name in AWG_FILES:
            (extracted / name).replace(dest / name)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--with-awg", action="store_true", help="Also fetch the pinned AmneziaWG binaries")
    args = parser.parse_args()
    if os.name != "nt":
        parser.exit(1, "The bundled Windows cores must be prepared on Windows.\n")
    print(f"Downloading sing-box {SINGBOX['tag']}…")
    ok, detail = engine.install_core_update(SINGBOX)
    if not ok:
        parser.exit(1, f"Could not fetch sing-box: {detail}\n")
    print(f"Downloading Xray {XRAY['tag']}…")
    try:
        fetch_xray(Path(__file__).resolve().parent)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, subprocess.SubprocessError) as error:
        parser.exit(1, f"Could not fetch Xray: {error}\n")
    print("Downloading Mieru and Juicity…")
    try:
        fetch_external_clients(Path(__file__).resolve().parent)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
        parser.exit(1, f"Could not fetch external clients: {error}\n")
    if args.with_awg:
        print(f"Downloading AmneziaWG {AWG['tag']}…")
        try:
            fetch_awg(Path(__file__).resolve().parent)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            parser.exit(1, f"Could not fetch AmneziaWG: {error}\n")


if __name__ == "__main__":
    main()
