"""Запуск без монитора. Открывает все доступные разделы для каждой роли."""

import importlib.util
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@unittest.skipUnless(
    importlib.util.find_spec("PySide6"), "Установите зависимости интерфейса"
)
class UITests(unittest.TestCase):
    def test_pages(self) -> None:
        from main import Form, Login, QApplication, Station, Window, theme

        app = QApplication.instance() or QApplication([])
        theme()
        s = Station(":memory:")
        self.addCleanup(s.db.close)
        login = Login(s)
        login.show()
        app.processEvents()
        login.close()
        with patch("widgets.error") as errors:
            for username in ["admin", "dispatch", "cash", "pass"]:
                s.login(username, "Demo2026")
                win = Window(s)
                win.show()
                for key in list(win.nav_buttons):
                    win.open_page(key)
                    app.processEvents()
                    self.assertFalse(errors.called, str(errors.call_args))
                win.open_page("board")
                self.assertGreater(win.grid.rowCount(), 0)
                with patch.object(Form, "submit", return_value=False):
                    if win.ops:
                        win.trip_form("new")
                        for k in ["buses", "drivers", "routes", "cities", "platforms"]:
                            win.edit(k, True)
                    if win.seller:
                        win.date.setDate(win.date.date().addDays(1))
                        win.sale()
                win.timer.stop()
                win.close()
                win.deleteLater()
                app.processEvents()

    def test_refresh_and_lock(self) -> None:
        from main import QApplication, QDate, Station, Window, day
        from station import LATE

        app = QApplication.instance() or QApplication([])
        s = Station(":memory:")
        self.addCleanup(s.db.close)
        admin = s.login("admin", "Demo2026")["id"]
        tomorrow = QDate.currentDate().addDays(20)
        key = s.schedule(
            "Проверка", 1, 1, 1, 1, tomorrow.toString("yyyy-MM-dd") + " 10:00"
        )
        s.sell(key, 1, 1)
        passenger = s.login("pass", "Demo2026")["id"]
        win = Window(s)
        self.addCleanup(win.close)
        win.show()
        app.processEvents()
        with patch("widgets.error") as errors:
            win.date.setDate(tomorrow)
            win.search.setText("Проверка")
            win.tick()
            self.assertEqual(win.grid.selected()["id"], key)
            self.assertEqual(day(win.date), tomorrow.toString("yyyy-MM-dd"))
            win.open_page("tickets")
            win.search.setText("Проверка")
            s.uid = admin
            s.move(key, LATE, "Туман", 35)
            s.uid = passenger
            win.tick()
            self.assertEqual(win.grid.selected()["eta"][-5:], "10:35")
            self.assertEqual(win.grid.selected()["reason"], "Туман")
            errors.assert_not_called()
            s.uid = admin
            s.toggle(passenger)
            s.uid = passenger
            win.tick()
            self.assertTrue(win.logout)
            self.assertFalse(win.isVisible())
            errors.assert_called_once()

    def test_database_path(self) -> None:
        from pathlib import Path

        import main

        with patch.dict(os.environ, STATION_DIR=""):
            self.assertEqual(
                main.database_path(),
                Path(main.__file__).resolve().parent / "data" / "station.db",
            )
            with (
                patch("sys.frozen", True, create=True),
                patch("sys.executable", str(Path.cwd() / "dist" / "Avtovokzal.exe")),
            ):
                self.assertEqual(
                    main.database_path(), Path.cwd() / "dist" / "data" / "station.db"
                )
                os.environ["STATION_DIR"] = "demo"
                self.assertEqual(main.database_path(), Path("demo") / "station.db")

    def test_status_dialog_and_logout(self) -> None:
        from PySide6.QtCore import QDate, QTimer
        from PySide6.QtWidgets import (
            QApplication,
            QComboBox,
            QDialog,
            QLineEdit,
            QPushButton,
            QSpinBox,
        )

        from main import Form, Grid, Window
        from station import LATE, Station

        app = QApplication.instance() or QApplication([])
        station = Station(":memory:")
        self.addCleanup(station.db.close)
        station.login("dispatch", "Demo2026")
        win = Window(station)
        self.addCleanup(win.close)
        win.show()
        app.processEvents()
        win.date.setDate(QDate.currentDate().addDays(1))
        key = win.grid.selected()["id"]

        def fill_delay() -> None:
            dialog = QApplication.activeModalWidget()
            if isinstance(dialog, Form):
                status = dialog.inputs["status"]
                delay = dialog.inputs["delay"]
                reason = dialog.inputs["reason"]
                if (
                    isinstance(status, QComboBox)
                    and isinstance(delay, QSpinBox)
                    and isinstance(reason, QLineEdit)
                ):
                    status.setCurrentIndex(status.findData(LATE))
                    if delay.isEnabled() and reason.isEnabled():
                        delay.setValue(20)
                        reason.setText("Туман")
                        next(
                            b for b in dialog.findChildren(QPushButton) if b.isDefault()
                        ).click()
                        return
                dialog.reject()

        QTimer.singleShot(0, fill_delay)
        with patch("widgets.error") as errors:
            win.change_status()
            errors.assert_not_called()
        self.assertEqual(station.trip(key)["delay"], 20)
        self.assertEqual(station.trip(key)["reason"], "Туман")
        reasons = []

        def inspect_history() -> None:
            dialog = QApplication.activeModalWidget()
            if isinstance(dialog, QDialog):
                for grid in dialog.findChildren(Grid):
                    reasons.append(grid.selected()["reason"])
                dialog.reject()

        QTimer.singleShot(0, inspect_history)
        win.show_history()
        self.assertEqual(reasons, ["Туман"])
        QTimer.singleShot(0, win.exit_user)
        QTimer.singleShot(2000, win.loop.quit)
        win.loop.exec()
        self.assertTrue(win.logout)
