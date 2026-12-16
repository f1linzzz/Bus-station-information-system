"""Запуск без монитора. Открывает все доступные разделы для каждой роли."""
import importlib.util
import os
import unittest
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')

@unittest.skipUnless(importlib.util.find_spec('PySide6'),'Установите зависимости интерфейса')
class UITests(unittest.TestCase):
    def test_pages(self):
        from main import QApplication,Window,Login,Station,theme,Form,day,datebox
        app=QApplication.instance() or QApplication([])
        theme()
        s=Station(':memory:')
        self.addCleanup(s.db.close)
        login=Login(s)
        login.show()
        app.processEvents()
        login.close()
        with patch('widgets.error') as errors:
            for username in ['admin','dispatch','cash','pass']:
                s.login(username,'Demo2026')
                win=Window(s)
                win.show()
                for key in list(win.nav_buttons):
                    win.open_page(key)
                    app.processEvents()
                    self.assertFalse(errors.called,str(errors.call_args))
                win.open_page('board')
                self.assertGreater(win.grid.rowCount(),0)
                with patch.object(Form,'submit',return_value=False):
                    if win.ops:
                        win.trip_form('new')
                        for k in ['buses','drivers','routes','cities','platforms']:
                            win.edit(k,True)
                    if win.seller:
                        win.date.setDate(win.date.date().addDays(1))
                        win.sale()
                win.timer.stop()
                win.close()
                win.deleteLater()
                app.processEvents()
