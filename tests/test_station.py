import os
import sqlite3
import tempfile
import unittest
from datetime import datetime,timedelta
from pathlib import Path
from unittest.mock import patch
from station import Station,stamp,PLAN,BOARD,WAY,DONE,CANCEL,LATE,ADMIN
from reports import report,ticket,export

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.path=Path(cls.tmp.name)/'base.db'
        s=Station(cls.path)
        cls.admin=s.login('admin','Demo2026')['id']
        s.db.close()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.s=Station(':memory:',demo=False)
        db=sqlite3.connect(self.path)
        db.backup(self.s.db)
        db.close()
        self.s.uid=self.admin
        self.addCleanup(self.s.db.close)
        self.start=datetime.now().replace(hour=8,minute=0,second=0,microsecond=0)+timedelta(days=30)
        self.key=self.s.schedule('Т1',1,1,1,1,stamp(self.start))

    def test_bus_back_to_back(self):
        self.s.schedule('Т2',2,1,2,1,stamp(self.start+timedelta(minutes=210)))
        self.assertEqual(self.s.trip(self.key)['bus'],1)

    def test_overlap(self):
        for bus,driver,platform,reason in [(2,1,2,'Водитель'),(1,2,2,'Автобус'),(2,2,1,'Платформа')]:
            with self.assertRaisesRegex(ValueError,reason):
                self.s.schedule('Т2',1,bus,driver,platform,stamp(self.start))

    def test_last_seat(self):
        for i in range(1,23):
            self.s.sell(self.key,i,1)
        with self.assertRaisesRegex(ValueError,'занято'):
            self.s.sell(self.key,22,2)
        self.assertEqual(self.s.trip(self.key)['taken'],22)

    def test_cancel_before_sale(self):
        self.s.move(self.key,CANCEL,'Ремонт дороги')
        with self.assertRaisesRegex(ValueError,'закрыта'):
            self.s.sell(self.key,1,1)
        self.assertEqual(self.s.trip(self.key)['taken'],0)

    def test_refund(self):
        tid=self.s.sell(self.key,2,1)
        self.s.refund(tid)
        with self.assertRaises(ValueError):
            self.s.refund(tid)
        self.s.sell(self.key,2,2)
        self.assertEqual(self.s.trip(self.key)['taken'],1)

    def test_permissions(self):
        tid=self.s.sell(self.key,1,2)
        self.s.login('pass','Demo2026')
        self.assertFalse(self.s.tickets(tid))
        with self.assertRaises(ValueError):
            self.s.refund(tid)
        with self.assertRaises(ValueError):
            self.s.move(self.key,BOARD)
        with self.assertRaises(ValueError):
            self.s.register('unauthorized','password','test',role=ADMIN)
        tid2=self.s.sell(self.key,2,2)
        self.assertEqual(self.s.tickets(tid2)[0]['passenger'],1)

    def test_password(self):
        self.s.register('guest','Password1','Гость','000')
        self.s.login('guest','Password1')
        self.s.change_password('Password1','Password2')
        with self.assertRaises(ValueError):
            self.s.login('guest','Password1')
        self.assertTrue(self.s.login('guest','Password2'))

    def test_capacity(self):
        self.s.schedule('Т1',1,2,1,1,stamp(self.start),key=self.key)
        self.s.sell(self.key,24,1)
        with self.assertRaisesRegex(ValueError,'места'):
            self.s.schedule('Т1',1,1,1,1,stamp(self.start),key=self.key)

    def test_driver_and_bus(self):
        self.s.run("UPDATE drivers SET expires='2000-01-01' WHERE id=2")
        self.s.run("UPDATE buses SET state='Списан' WHERE id=3")
        for b,d in [(2,2),(3,3)]:
            with self.assertRaises(ValueError):
                self.s.schedule('Т3',2,b,d,2,stamp(self.start))

    def test_series_rollback(self):
        with self.assertRaises(ValueError):
            self.s.schedule('Д',1,1,1,1,stamp(self.start-timedelta(days=1)),days=3)
        self.assertIsNone(self.s.one("SELECT id FROM trips WHERE number LIKE 'Д-%'"))

    def test_transitions(self):
        with self.assertRaises(ValueError):
            self.s.move(self.key,DONE)
        self.s.move(self.key,LATE,'Погода',30)
        self.s.move(self.key,BOARD)
        with patch('station.datetime',wraps=datetime) as dt:
            dt.now.return_value=self.start+timedelta(minutes=30)
            self.s.move(self.key,WAY)
            dt.now.return_value=self.start+timedelta(hours=4)
            self.s.move(self.key,DONE)
        self.assertEqual(self.s.trip(self.key)['status'],DONE)

    def test_exports(self):
        from openpyxl import load_workbook
        tid=self.s.sell(self.key,2,1)
        with tempfile.TemporaryDirectory() as tmp:
            docs=[report(self.s,k,stamp(self.start)[:10],self.key) for k in range(5)]
            docs.append(ticket(self.s,tid))
            for doc in docs:
                file=Path(tmp)/'demo.pdf'
                export(file,*doc)
                self.assertTrue(file.read_bytes().startswith(b'%PDF'))
                book=Path(tmp)/'demo.xlsx'
                export(book,*doc)
                wb=load_workbook(book)
                self.assertEqual(wb.active['A1'].value,doc[0])
                wb.close()

if __name__=='__main__':
    unittest.main()
