import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from reports import export, report, ticket
from station import ADMIN, BOARD, CANCEL, DONE, LATE, WAY, Station, stamp


class Tests(unittest.TestCase):
    def test_trip_events(self) -> None:
        self.s.login("dispatch", "Demo2026")
        self.s.move(self.key, LATE, "Туман", 20)
        self.s.move(self.key, LATE, "Ремонт дороги", 45)
        self.s.move(self.key, BOARD)
        self.s.move(self.key, CANCEL, "Закрытие трассы")
        history = self.s.trip_history(self.key)
        self.assertEqual([e["delay"] for e in history], [20, 45, None, None])
        self.assertEqual(
            [e["reason"] for e in history],
            ["Туман", "Ремонт дороги", "", "Закрытие трассы"],
        )
        self.assertEqual(
            history[1]["expected"], stamp(self.start + timedelta(minutes=45))
        )
        self.assertTrue(all(e["login"] == "dispatch" and e["stamp"] for e in history))
        doc = report(self.s, 3, stamp(self.start)[:10])
        self.assertEqual(
            [row[3:6] for row in doc[2]],
            [
                [LATE, 20, "Туман"],
                [LATE, 45, "Ремонт дороги"],
                [CANCEL, None, "Закрытие трассы"],
            ],
        )
        self.assertEqual(
            report(self.s, 3, stamp(self.start + timedelta(days=1))[:10])[2], []
        )
        from openpyxl import load_workbook

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "history.xlsx"
            export(path, *doc)
            export(path.with_suffix(".pdf"), *doc)
            wb = load_workbook(path)
            self.assertEqual(
                list(wb.worksheets[0].values)[2:], [tuple(row) for row in doc[2]]
            )
            wb.close()
        for user in ("cash", "pass"):
            self.s.login(user, "Demo2026")
            with self.assertRaises(ValueError):
                self.s.trip_history(self.key)
            with self.assertRaises(ValueError):
                report(self.s, 3, stamp(self.start)[:10])

    def test_event_rollback(self) -> None:
        before = self.s.trip(self.key)
        with (
            patch.object(self.s, "log", side_effect=sqlite3.OperationalError),
            self.assertRaises(sqlite3.OperationalError),
        ):
            self.s.move(self.key, LATE, "Туман", 10)
        self.assertEqual(self.s.trip_history(self.key), [])
        self.assertEqual(self.s.trip(self.key), before)

    def test_event_migration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.db"
            old = sqlite3.connect(path)
            self.s.db.backup(old)
            old.executescript("DROP TABLE trip_events; PRAGMA user_version=0;")
            old.execute(
                "UPDATE trips SET status=?,reason=?,delay=35 WHERE id=?",
                (CANCEL, "Поломка", self.key),
            )
            old.commit()
            old.close()
            for _ in range(2):
                migrated = Station(path)
                try:
                    migrated.uid = self.admin
                    events = migrated.trip_history(self.key)
                    self.assertEqual(
                        [(e["status"], e["reason"], e["delay"]) for e in events],
                        [(LATE, "", 35), (CANCEL, "Поломка", None)],
                    )
                    self.assertTrue(
                        all(e["stamp"] is None and e["actor"] is None for e in events)
                    )
                    self.assertEqual(migrated.rows("PRAGMA foreign_key_check"), [])
                finally:
                    migrated.db.close()

    def test_changed_sale(self) -> None:
        from station import sale_quote

        for change in (
            lambda: self.s.move(self.key, LATE, "Погода", 15),
            lambda: self.s.schedule("Т1", 1, 2, 1, 1, stamp(self.start), key=self.key),
            lambda: self.s.schedule("Т1", 1, 2, 1, 2, stamp(self.start), key=self.key),
        ):
            quote = sale_quote(self.s.trip(self.key))
            change()
            with self.assertRaisesRegex(ValueError, "изменён"):
                self.s.sell(self.key, 1, 2, quote)
        self.assertEqual(self.s.trip(self.key)["taken"], 0)
        self.s.sell(self.key, 1, 2, sale_quote(self.s.trip(self.key)))

    def test_two_cashiers(self) -> None:
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        barrier = Barrier(2)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "shared.db"
            db = sqlite3.connect(path)
            self.s.db.backup(db)
            db.close()

            def buy(person: int) -> str:
                s = Station(path)
                try:
                    s.login("cash", "Demo2026")
                    barrier.wait(timeout=10)
                    s.sell(self.key, 1, person)
                    return "Продано"
                except ValueError as e:
                    return str(e)
                finally:
                    s.db.close()

            with ThreadPoolExecutor(2) as pool:
                self.assertCountEqual(
                    pool.map(buy, [2, 3]), ["Продано", "Место уже занято."]
                )
            reopened = Station(path)
            try:
                self.assertEqual(reopened.trip(self.key)["taken"], 1)
                self.assertEqual(reopened.rows("PRAGMA foreign_key_check"), [])
            finally:
                reopened.db.close()

    def test_reject_invalid_input(self) -> None:
        self.assertRaisesRegex(ValueError, "номер места", self.s.sell, self.key, 1.5, 2)
        with self.assertRaises(ValueError):
            self.s.move(self.key, LATE, "Погода", 1441)
        with self.assertRaisesRegex(ValueError, "платформу"):
            self.s.schedule("Т2", 1, 2, 2, 999, stamp(self.start))
        with self.assertRaises(ValueError):
            self.s.save(
                "routes",
                {
                    "code": "Т",
                    "origin": 1,
                    "destination": 2,
                    "minutes": 60,
                    "price": 12.5,
                    "km": 10,
                },
            )

    def test_roles_and_refund_report(self) -> None:
        self.s.login("cash", "Demo2026")
        tid = self.s.sell(self.key, 3, 2)
        with self.assertRaises(ValueError):
            report(self.s, 1, stamp(self.start)[:10], self.key)
        self.s.login("dispatch", "Demo2026")
        with self.assertRaises(ValueError):
            self.s.sell(self.key, 1, 1)
        self.s.move(self.key, LATE, "Погода", 30)
        self.assertEqual(
            self.s.tickets(tid)[0]["expected"][:16],
            stamp(self.start + timedelta(minutes=30)),
        )
        self.s.move(self.key, CANCEL, "Закрыта дорога")
        self.s.login("cash", "Demo2026")
        self.s.refund(tid)
        rows = report(self.s, 2, stamp()[:10])[2]
        self.assertCountEqual([row[-1] for row in rows if row[1] == tid], [850, -850])
        with self.assertRaises(ValueError):
            self.s.refund(tid)

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.path = Path(cls.tmp.name) / "base.db"
        s = Station(cls.path)
        cls.admin = s.login("admin", "Demo2026")["id"]
        s.db.close()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def setUp(self) -> None:
        self.s = Station(":memory:", demo=False)
        db = sqlite3.connect(self.path)
        db.backup(self.s.db)
        db.close()
        self.s.uid = self.admin
        self.addCleanup(self.s.db.close)
        self.start = datetime.now().replace(
            hour=8, minute=0, second=0, microsecond=0
        ) + timedelta(days=30)
        self.key = self.s.schedule("Т1", 1, 1, 1, 1, stamp(self.start))

    def test_vehicle_still_on_way(self) -> None:
        self.s.move(self.key, BOARD)
        with patch("station.datetime", wraps=datetime) as dt:
            dt.now.return_value = self.start
            self.s.move(self.key, WAY)
            dt.now.return_value = self.start + timedelta(hours=4)
            departure = stamp(dt.now.return_value)
            with self.assertRaisesRegex(ValueError, "Автобус занят"):
                self.s.schedule("Т2", 1, 1, 2, 2, departure)
            self.s.move(self.key, DONE)
            self.s.schedule("Т2", 1, 1, 2, 2, departure)

    def test_bus_back_to_back(self) -> None:
        self.s.schedule("Т2", 2, 1, 2, 1, stamp(self.start + timedelta(minutes=210)))
        self.assertEqual(self.s.trip(self.key)["bus"], 1)

    def test_overlap(self) -> None:
        for bus, driver, platform, reason in [
            (2, 1, 2, "Водитель"),
            (1, 2, 2, "Автобус"),
            (2, 2, 1, "Платформа"),
        ]:
            with self.assertRaisesRegex(ValueError, reason):
                self.s.schedule("Т2", 1, bus, driver, platform, stamp(self.start))

    def test_last_seat(self) -> None:
        for i in range(1, 23):
            self.s.sell(self.key, i, 1)
        with self.assertRaisesRegex(ValueError, "занято"):
            self.s.sell(self.key, 22, 2)
        self.assertEqual(self.s.trip(self.key)["taken"], 22)

    def test_cancel_before_sale(self) -> None:
        self.s.move(self.key, CANCEL, "Ремонт дороги")
        with self.assertRaisesRegex(ValueError, "закрыта"):
            self.s.sell(self.key, 1, 1)
        self.assertEqual(self.s.trip(self.key)["taken"], 0)

    def test_refund(self) -> None:
        tid = self.s.sell(self.key, 2, 1)
        self.s.refund(tid)
        with self.assertRaises(ValueError):
            self.s.refund(tid)
        self.s.sell(self.key, 2, 2)
        self.assertEqual(self.s.trip(self.key)["taken"], 1)

    def test_permissions(self) -> None:
        tid = self.s.sell(self.key, 1, 2)
        self.s.login("pass", "Demo2026")
        self.assertFalse(self.s.tickets(tid))
        with self.assertRaises(ValueError):
            self.s.refund(tid)
        with self.assertRaises(ValueError):
            self.s.move(self.key, BOARD)
        with self.assertRaises(ValueError):
            self.s.register("unauthorized", "password", "test", role=ADMIN)
        tid2 = self.s.sell(self.key, 2, 2)
        self.assertEqual(self.s.tickets(tid2)[0]["passenger"], 1)

    def test_password(self) -> None:
        self.s.register("guest", "Password1", "Гость", "000")
        self.s.login("guest", "Password1")
        self.s.change_password("Password1", "Password2")
        with self.assertRaises(ValueError):
            self.s.login("guest", "Password1")
        self.assertTrue(self.s.login("guest", "Password2"))

    def test_capacity(self) -> None:
        self.s.schedule("Т1", 1, 2, 1, 1, stamp(self.start), key=self.key)
        self.s.sell(self.key, 24, 1)
        with self.assertRaisesRegex(ValueError, "места"):
            self.s.schedule("Т1", 1, 1, 1, 1, stamp(self.start), key=self.key)

    def test_driver_and_bus(self) -> None:
        self.s.run("UPDATE drivers SET expires='2000-01-01' WHERE id=2")
        self.s.run("UPDATE buses SET state='Списан' WHERE id=3")
        for b, d in [(2, 2), (3, 3)]:
            with self.assertRaises(ValueError):
                self.s.schedule("Т3", 2, b, d, 2, stamp(self.start))

    def test_series_rollback(self) -> None:
        with self.assertRaises(ValueError):
            self.s.schedule(
                "Д", 1, 1, 1, 1, stamp(self.start - timedelta(days=1)), days=3
            )
        self.assertIsNone(self.s.one("SELECT id FROM trips WHERE number LIKE 'Д-%'"))

    def test_transitions(self) -> None:
        with self.assertRaises(ValueError):
            self.s.move(self.key, DONE)
        self.s.move(self.key, LATE, "Погода", 30)
        self.s.move(self.key, BOARD)
        with patch("station.datetime", wraps=datetime) as dt:
            dt.now.return_value = self.start + timedelta(minutes=29)
            with self.assertRaisesRegex(ValueError, "ещё не наступило"):
                self.s.move(self.key, WAY)
            dt.now.return_value = self.start + timedelta(minutes=30)
            self.s.move(self.key, WAY)
            dt.now.return_value = self.start + timedelta(hours=4)
            self.s.move(self.key, DONE)
        self.assertEqual(self.s.trip(self.key)["status"], DONE)

    def test_exports(self) -> None:
        from openpyxl import load_workbook

        tid = self.s.sell(self.key, 2, 1)
        with tempfile.TemporaryDirectory() as tmp:
            docs = [
                report(self.s, k, stamp(self.start)[:10], self.key) for k in range(5)
            ]
            docs.append(ticket(self.s, tid))
            for doc in docs:
                file = Path(tmp) / "demo.pdf"
                export(file, *doc)
                self.assertTrue(file.read_bytes().startswith(b"%PDF"))
                book = Path(tmp) / "demo.xlsx"
                export(book, *doc)
                wb = load_workbook(book)
                self.assertEqual(wb.worksheets[0]["A1"].value, doc[0])
                wb.close()


if __name__ == "__main__":
    unittest.main()
