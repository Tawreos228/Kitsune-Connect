import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QMetaObject, QObject, QUrl
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import app
import engine


class DesktopShellTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        os.environ.setdefault("QT_QUICK_BACKEND", "software")
        QQuickStyle.setStyle("Basic")
        cls.qt = QApplication.instance() or QApplication([])

    def test_pages_load_and_leaving_dashboard_closes_server_picker(self):
        qml_root = Path(__file__).resolve().parents[1] / "qml"
        with (
            tempfile.TemporaryDirectory() as state,
            patch.object(engine, "state_dir", return_value=Path(state)),
            patch.object(engine, "is_admin", return_value=False),
            patch.object(engine, "core_version", return_value=None),
            patch.object(engine, "latest_singbox_release", return_value=None),
            patch.object(engine, "latest_kitsune_release", return_value=None),
            patch.object(engine, "scan_apps_raw", return_value=[]),
        ):
            backend = app.Backend()
            backend._replace_group_servers([backend._make_server({
                "protocol": "vless", "address": "192.0.2.1", "port": 443, "name": "us США | TCP | Reality",
            })])
            scene = QQmlApplicationEngine()
            warnings = []
            scene.warnings.connect(lambda entries: warnings.extend(x.toString() for x in entries))
            scene.rootContext().setContextProperty("backend", backend)
            scene.rootContext().setContextProperty("appCtl", None)
            scene.addImportPath(str(qml_root))
            scene.load(QUrl.fromLocalFile(str(qml_root / "App" / "Main.qml")))
            self.assertTrue(scene.rootObjects(), warnings)
            window = scene.rootObjects()[0]
            window.resize(880, 580)
            window.setProperty("settingsSnapshot", json.dumps({
                "firstRunDone": True, "setSubAutoRefresh": False,
            }))
            self.assertTrue(QMetaObject.invokeMethod(window, "importSettings"))
            self.qt.processEvents()
            flag = window.findChild(QObject, "selectedServerFlag")
            self.assertEqual(flag.property("countryCode"), "US")
            for _ in range(30):
                if flag.property("ready"):
                    break
                QTest.qWait(20)
            self.assertTrue(flag.property("ready"))

            picker = window.findChild(QObject, "serverPicker")
            popup = window.findChild(QObject, "serverPickerPopup")
            self.assertTrue(QMetaObject.invokeMethod(picker, "click"))
            self.assertTrue(popup.property("visible"))

            pages = ("locationsPage", "routingPage", "settingsPage", "dashboardPage")
            for index, name in zip((1, 2, 3, 0), pages):
                window.setProperty("currentIndex", index)
                self.qt.processEvents()
                self.assertTrue(window.findChild(QObject, name).property("visible"))
                if index == 1:
                    QTest.qWait(200)
                self.assertFalse(popup.property("visible"))

            old_background = window.property("color")
            window.setProperty("settingsSnapshot", json.dumps({
                "firstRunDone": True, "themeScheme": "light", "setSubAutoRefresh": False,
            }))
            self.assertTrue(QMetaObject.invokeMethod(window, "importSettings"))
            QTest.qWait(95)
            intermediate = window.property("color")
            QTest.qWait(250)
            self.assertNotEqual(intermediate, old_background)
            self.assertNotEqual(intermediate, window.property("color"))

            self.assertFalse(warnings)
            window.hide()
            del scene
