import hashlib
import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import engine


def release_asset(payload, tag="v1.14.8"):
    return {
        "tag": tag,
        "url": "https://github.com/SagerNet/sing-box/releases/download/v1.14.8/sing-box-1.14.8-windows-amd64.zip",
        "size": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
    }


def release_response(payload):
    response = io.BytesIO(payload)
    response.headers = {}
    return patch.object(engine.urllib.request, "build_opener",
                        return_value=SimpleNamespace(open=lambda *args, **kwargs: response))


class UpdateTests(unittest.TestCase):
    def test_digest_mismatch_prevents_installer_launch(self):
        payload = b"installer"
        asset = {**release_asset(payload), "sha256": "0" * 64}
        with release_response(payload), patch.object(engine.subprocess, "Popen") as launch:
            ok, _ = engine.download_and_run_installer(asset)
        self.assertFalse(ok)
        launch.assert_not_called()

    def test_oversized_response_is_rejected_without_content_length(self):
        payload = b"installer"
        with tempfile.TemporaryDirectory() as directory:
            dest = Path(directory) / "setup.exe"
            with release_response(payload + b"extra"), self.assertRaises(ValueError):
                engine._stream_download(release_asset(payload), dest, 1024)
            self.assertLessEqual(dest.stat().st_size, len(payload))

    def test_core_replace_error_preserves_installed_binary(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("build/sing-box.exe", b"new executable")
        payload = buffer.getvalue()
        with tempfile.TemporaryDirectory() as directory:
            core_dir = Path(directory)
            original = core_dir / "sing-box.exe"
            original.write_bytes(b"working executable")
            with (release_response(payload), patch.object(engine, "_CORE_DIR", core_dir),
                  patch.object(engine, "core_version", return_value="v1.14.8"),
                  patch.object(engine.subprocess, "run", return_value=SimpleNamespace(returncode=0)),
                  patch.object(engine.os, "replace", side_effect=PermissionError) as replace):
                ok, _ = engine.install_core_update(release_asset(payload))
            self.assertFalse(ok)
            replace.assert_called_once()
            self.assertEqual(original.read_bytes(), b"working executable")
            self.assertEqual(list(core_dir.iterdir()), [original])

    def test_upgrade_uses_numeric_version_order(self):
        self.assertTrue(engine.newer_release("v1.14.10", "v1.14.8"))
        self.assertFalse(engine.newer_release("v1.14.8", "v1.14.10"))
        self.assertTrue(engine.newer_release("v1.14.8", "v1.14.8-rc.2"))

    def test_locked_sing_box_restores_its_prior_cronet(self):
        release = io.BytesIO()
        with zipfile.ZipFile(release, "w") as archive:
            archive.writestr("build/sing-box.exe", b"new executable")
            archive.writestr("build/libcronet.dll", b"new dependency")
        payload = release.getvalue()
        replace_file = engine.os.replace

        def lock_executable(source, destination):
            if Path(destination).name == "sing-box.exe":
                raise PermissionError("test lock")
            replace_file(source, destination)

        with tempfile.TemporaryDirectory() as directory:
            core_dir = Path(directory)
            executable, library = core_dir / "sing-box.exe", core_dir / "libcronet.dll"
            executable.write_bytes(b"prior executable")
            library.write_bytes(b"prior dependency")
            with (release_response(payload), patch.object(engine, "_CORE_DIR", core_dir),
                  patch.object(engine, "core_version", return_value="v1.14.8"),
                  patch.object(engine.subprocess, "run", return_value=SimpleNamespace(returncode=0)),
                  patch.object(engine.os, "replace", side_effect=lock_executable)):
                ok, _ = engine.install_core_update(release_asset(payload))
            self.assertFalse(ok)
            self.assertEqual(executable.read_bytes(), b"prior executable")
            self.assertEqual(library.read_bytes(), b"prior dependency")


if __name__ == "__main__":
    unittest.main()
