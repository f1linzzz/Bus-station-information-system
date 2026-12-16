"""Автовокзал — рабочее место диспетчера."""

import os
import sqlite3
import sys
from collections.abc import Callable, Sequence
from datetime import date, timedelta
from pathlib import Path

from PySide6.QtCore import QDate, QEventLoop, QSettings, Qt, QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from reports import KINDS, Document, export, report, ticket
from station import (
    ADMIN,
    BOARD,
    BUS_STATES,
    CANCEL,
    CASH,
    DISP,
    DRIVER_STATES,
    LATE,
    NEXT,
    PASS,
    PLAN,
    ROLES,
    STATES,
    Row,
    Station,
    check,
    sale_quote,
    stamp,
)
from widgets import (
    Field,
    FieldKind,
    Form,
    Grid,
    attempt,
    button,
    combo,
    confirm,
    datebox,
    day,
    label,
    line,
    theme,
)

CAT = {
    "routes": (
        "Маршруты",
        "Номер|Откуда|Куда|Км|В пути, мин|Цена, ₽",
        "code origin destination km minutes price",
    ),
    "drivers": (
        "Водители",
        "ФИО|Дата рождения|Телефон|Права|Категория|Действуют до|Дата приёма|Состояние",
        "name birth phone license category expires hired state",
    ),
    "buses": (
        "Автобусы",
        "Марка|Модель|Госномер|VIN|Год|Мест|Состояние|Примечание",
        "brand model plate vin year seats state note",
    ),
    "cities": ("Города", "Город", "name"),
    "platforms": ("Платформы", "Платформа", "name"),
    "passengers": ("Пассажиры", "ФИО|Телефон", "name phone"),
    "users": ("Сотрудники и доступ", "Логин|Имя|Роль|Доступ", "login name role access"),
    "audit_log": (
        "Журнал действий",
        "Время|Логин|Действие|Подробности",
        "stamp login action detail",
    ),
}


def account(parent: QWidget, s: Station, staff: bool = False) -> bool:
    fields: list[Field] = [
        ("name", "ФИО", ""),
        ("login", "Логин", ""),
        ("pw", "Пароль от 8 знаков", "pw"),
    ]
    fields.append(
        ("role", "Роль", list(ROLES[:3])) if staff else ("phone", "Телефон", "")
    )
    return Form(
        parent, "Новый сотрудник" if staff else "Регистрация пассажира", fields
    ).submit(lambda x: s.register(**x), "Создать")


class Login(QDialog):
    def __init__(self, s: Station) -> None:
        super().__init__()
        self.setWindowTitle("Автовокзал · Вход")
        self.setMinimumWidth(405)
        box = QVBoxLayout(self)
        box.setContentsMargins(36, 15, 36, 15)
        box.setSpacing(8)
        self.login = QLineEdit()
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.EchoMode.Password)

        def enter() -> None:
            s.login(self.login.text(), self.pw.text())
            self.accept()

        ok = button("Войти", lambda: attempt(self, enter), "main")
        ok.setDefault(True)
        for w in [
            label("Автовокзал", "title"),
            label("Краснодар   /   Учебная система", "hint"),
            label("Логин"),
            self.login,
            label("Пароль"),
            self.pw,
            ok,
            button("Регистрация пассажира", lambda: account(self, s)),
            label("Демо · пароль Demo2026", "hint"),
        ]:
            box.addWidget(w)

        def demo(user: str) -> None:
            self.login.setText(user)
            self.pw.setText("Demo2026")

        for role, user in zip(ROLES, ["admin", "dispatch", "cash", "pass"]):
            box.addLayout(line(role, None, button(user, lambda u=user: demo(u))))


class Window(QMainWindow):
    def __init__(self, s: Station) -> None:
        super().__init__()
        self.s = s
        self.user = s.allow()
        self.role = self.user["role"]
        self.ops = self.role in (ADMIN, DISP)
        self.seller = self.role != DISP
        self.settings = QSettings("Avtovokzal", "Desktop")
        self.setWindowTitle("Автовокзал · Краснодар")
        self.resize(1320, 820)
        self.setMinimumSize(960, 510)
        self.logout = False
        self.loop = QEventLoop(self)
        host = QWidget()
        self.setCentralWidget(host)
        root = QHBoxLayout(host)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        rail = QFrame()
        rail.setObjectName("rail")
        rail.setFixedWidth(208)
        root.addWidget(rail)
        nav = QVBoxLayout(rail)
        nav.setSpacing(3)
        nav.setContentsMargins(12, 10, 12, 12)
        nav.addWidget(label("Автовокзал", "brand"))
        self.nav_buttons = {}
        pages = {"board": "Диспетчерская" if self.ops else "Расписание"}
        if self.role != PASS:
            pages["stats"] = "Сводка"
        pages["tickets"] = "Мои билеты" if self.role == PASS else "Билеты"
        if self.role != PASS:
            pages["reports"] = "Отчёты"
        for key, (title, _, _) in CAT.items():
            if (
                self.role == ADMIN
                or (self.ops and key not in ("users", "audit_log"))
                or (self.role == CASH and key == "passengers")
            ):
                pages[key] = title
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        menu = QFrame()
        menu.setObjectName("rail")
        buttons = QVBoxLayout(menu)
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.setSpacing(2)
        for k, title in pages.items():
            b = button(title, lambda k=k: self.open_page(k), "nav")
            b.setCheckable(True)
            buttons.addWidget(b)
            self.nav_buttons[k] = b
        buttons.addStretch()
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(menu)
        nav.addWidget(scroll, 1)
        nav.addWidget(label(self.role))
        nav.addWidget(button("Профиль · " + self.user["login"], self.profile, "nav"))
        nav.addWidget(button("Сменить тему", self.switch, "nav"))
        nav.addWidget(button("Выйти", self.exit_user, "nav"))
        self.main = QVBoxLayout()
        self.main.setContentsMargins(22, 18, 22, 18)
        self.main.setSpacing(13)
        root.addLayout(self.main, 1)
        self.title = label("", "title")
        self.clock = label("", "hint")
        self.main.addLayout(
            line(
                self.title, None, self.clock, button("Обновить", lambda: self.refresh())
            )
        )
        self.container = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(15000)
        self.open_page("board")
        self.tick()

    def tick(self) -> None:
        self.clock.setText("Местное время   " + stamp())
        if self.isVisible() and not QApplication.activeModalWidget():
            if self.page in ("board", "tickets"):
                self.refresh()
            else:
                attempt(self, self.check_session)

    def check_session(self) -> None:
        try:
            self.s.allow()
        except ValueError:
            self.exit_user()
            raise

    def closeEvent(self, event: QCloseEvent) -> None:
        self.timer.stop()
        self.loop.quit()
        event.accept()

    def exit_user(self) -> None:
        self.logout = True
        self.close()

    def switch(self) -> None:
        dark = self.settings.value("dark", "0") != "1"
        self.settings.setValue("dark", "1" if dark else "0")
        theme(dark)

    def profile(self) -> None:
        u = self.user
        f = Form(
            self,
            "Профиль",
            [("old", "Текущий пароль", "pw"), ("new", "Новый пароль", "pw")],
        )
        f.layout_box.insertWidget(1, label(u["name"] + " · " + u["role"], "hint"))
        f.submit(lambda x: self.s.change_password(**x), "Изменить пароль")

    def cmd(self, text: str, fn: Callable[[], object], style: str = "") -> QPushButton:
        def invoke() -> None:
            self.check_session()
            fn()

        return button(text, lambda: attempt(self, invoke), style)

    def open_page(self, k: str) -> None:
        if k not in self.nav_buttons:
            return
        self.page = k
        for key, w in self.nav_buttons.items():
            w.setChecked(k == key)
        self.title.setText(self.nav_buttons[k].text())
        if self.container:
            self.grid.blockSignals(True)
            self.search.blockSignals(True)
            self.date.blockSignals(True)
            self.main.removeWidget(self.container)
            self.container.hide()
            self.container.deleteLater()
        self.container = QWidget()
        self.main.addWidget(self.container, 1)
        self.box = QVBoxLayout(self.container)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(8)
        self.grid = Grid()
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("Поиск…")
        self.date = datebox()
        self.note = label("", "hint")
        self.note.setWordWrap(True)
        self.load = lambda: None
        if k == "board":
            self.board()
        elif k == "tickets":
            self.tickets_page()
        elif k == "reports":
            self.reports_page()
        elif k == "stats":
            self.stats()
        else:
            self.catalog(k)
        self.search.textChanged.connect(self.refresh)
        self.date.dateChanged.connect(self.refresh)
        self.box.addWidget(self.grid, 1)
        self.box.addWidget(self.note)
        self.refresh()

    def refresh(self, *args: object) -> None:
        def load() -> None:
            self.check_session()
            self.load()

        attempt(self, load)

    def dates(self) -> list[QWidget]:
        return [
            button("‹", lambda: self.date.setDate(self.date.date().addDays(-1))),
            self.date,
            button("›", lambda: self.date.setDate(self.date.date().addDays(1))),
            button("Сегодня", lambda: self.date.setDate(QDate.currentDate())),
        ]

    def show_rows(
        self, headers: list[str], rows: list[Row], keys: Sequence[str]
    ) -> None:
        keep = self.grid.selected().get("id") if self.grid.currentRow() >= 0 else None
        query = self.search.text().strip().casefold()
        rows = [
            r for r in rows if query in " ".join(str(r[k]) for k in keys).casefold()
        ]
        self.grid.fill(headers, rows, keys)
        for i, r in enumerate(rows):
            if keep and r.get("id") == keep:
                self.grid.selectRow(i)
                break
        self.note.setText(
            f"Записей: {len(rows)}"
            if rows
            else "Нет записей. Измените дату или условия поиска."
        )

    def board(self) -> None:
        self.search.setPlaceholderText("Номер, город, автобус…")
        self.status = combo(["Все статусы", *STATES])
        self.status.currentIndexChanged.connect(self.refresh)
        self.box.addLayout(line(*self.dates(), self.search, self.status))
        tools = []
        if self.ops:
            tools = [
                self.cmd("Новый рейс", lambda: self.trip_form("new"), "main"),
                self.cmd("Изменить", lambda: self.trip_form("edit")),
                self.cmd("Копия", lambda: self.trip_form("copy")),
                self.cmd("Статус", self.change_status),
                self.cmd("История", self.show_history),
                self.cmd("Удалить", lambda: self.remove("trips"), "danger"),
            ]
        if self.seller:
            tools.append(self.cmd("Оформить билет", self.sale, "main"))
        self.box.addLayout(line(*tools, None))
        self.info = label("")
        self.info.setWordWrap(True)
        self.box.addWidget(self.info)

        def summary() -> None:
            if self.page != "board":
                return
            if self.grid.currentRow() < 0 or self.grid.currentRow() >= len(
                self.grid.data_rows
            ):
                self.info.clear()
                return
            t = self.grid.selected()
            text = f"{t['number']}    {t['path']}    ·    {t['price']} ₽    ·    Платформа {t['gate']}"
            if self.ops:
                text += f"    ·    {t['pilot']}    ·    {t['plate']}"
            if t["reason"]:
                text += "    ·    " + t["reason"]
            if t["departed"]:
                text += "    ·    Выезд " + t["departed"]
            if t["arrived"]:
                text += "    ·    Прибытие " + t["arrived"]
            self.info.setText(text)

        self.grid.itemSelectionChanged.connect(summary)
        self.grid.cellDoubleClicked.connect(
            lambda *_: attempt(
                self, lambda: self.trip_form("edit") if self.ops else self.sale()
            )
        )

        def load() -> None:
            rows = self.s.rows(
                "SELECT * FROM board WHERE date(departure)=? ORDER BY departure",
                day(self.date),
            )
            if self.status.currentIndex():
                rows = [r for r in rows if r["status"] == self.status.currentData()]
            for r in rows:
                r["time"] = r["departure"][11:]
                r["eta"] = (
                    r["expected"][11:16] if not r["delay"] else r["expected"][:16]
                )
                r["end"] = (
                    r["arrival"][11:]
                    if r["arrival"][:10] == day(self.date)
                    else r["arrival"][5:]
                )
                r["free"] = str(r["seats"] - r["taken"]) + " / " + str(r["seats"])
            h = [
                "План",
                "Рейс",
                "Направление",
                "Статус",
                "Своб.",
                "Ожид. выезд",
                "Приб. план",
                "Пл.",
                "₽",
                "Автобус",
            ]
            self.show_rows(
                h,
                rows,
                [
                    "time",
                    "number",
                    "path",
                    "status",
                    "free",
                    "eta",
                    "end",
                    "gate",
                    "price",
                    "plate",
                ],
            )
            summary()

        self.load = load

    def options(self, table: str) -> list[tuple[int, str]]:
        sql = {
            "buses": "SELECT id,plate||' · '||brand||' · '||seats||' мест' AS name FROM buses",
            "routes": "SELECT r.id,r.code||' · '||a.name||' → '||b.name AS name FROM routes r JOIN cities a ON a.id=r.origin JOIN cities b ON b.id=r.destination",
            "passengers": "SELECT id,name||' · '||phone AS name FROM passengers",
        }.get(table, f"SELECT id,name FROM {table}")
        return [(r["id"], r["name"]) for r in self.s.rows(sql + " ORDER BY name")]

    def trip_form(self, mode: str) -> None:
        self.check_session()
        v = {} if mode == "new" else dict(self.grid.selected())
        if mode != "edit":
            v["number"] = ""
            v["departure"] = day(self.date) + " 12:00"
        fields: list[Field] = [
            ("number", "Номер рейса", ""),
            ("route", "Маршрут", self.options("routes")),
            ("departure", "Отправление", "time"),
            ("driver", "Водитель", self.options("drivers")),
            ("bus", "Автобус", self.options("buses")),
            ("platform", "Платформа", self.options("platforms")),
        ]
        if mode != "edit":
            fields.append(("days", "Дней подряд", (1, 31)))
        f = Form(self, "Изменить рейс" if mode == "edit" else "Новый рейс", fields, v)
        f.layout_box.addWidget(
            label("Время прибытия и цена определяются по маршруту.", "hint")
        )
        saved: Row = {}

        def save_trip(data: Row) -> None:
            self.s.schedule(**data, key=v["id"] if mode == "edit" else None)
            saved.update(data)

        if f.submit(save_trip):
            self.date.setDate(QDate.fromString(saved["departure"][:10], "yyyy-MM-dd"))
            self.status.setCurrentIndex(0)
            self.search.clear()
            self.refresh()
            number = saved["number"]
            if mode != "edit" and saved["days"] > 1:
                number += "-" + self.date.date().toString("yyyyMMdd")
            for index, row in enumerate(self.grid.data_rows):
                if isinstance(row, dict) and row["number"] == number:
                    self.grid.selectRow(index)
                    break

    def show_history(self) -> None:
        key = self.grid.selected()["id"]
        events = self.s.trip_history(key)
        trip = self.s.trip(key)
        dialog = QDialog(self)
        dialog.setWindowTitle("История рейса · " + trip["number"])
        dialog.resize(970, 460)
        box = QVBoxLayout(dialog)
        box.addWidget(label(f"{trip['number']} · {trip['path']} · {trip['departure']}"))
        table = Grid()
        box.addWidget(table, 1)
        detail = label("")
        detail.setWordWrap(True)
        box.addWidget(detail)
        box.addLayout(line(None, button("Закрыть", dialog.accept)))

        def describe() -> None:
            event = table.selected()
            reason = event["reason"] or (
                "Причина не сохранилась" if event["status"] in (LATE, CANCEL) else ""
            )
            detail.setText(
                f"{event['number']} · {event['path']} · План {event['departure']}"
                + (f" · {reason}" if reason else "")
            )

        for event in events:
            event["stamp"] = event["stamp"] or "До обновления"

        table.fill(
            ["Записано", "Событие", "Мин. от плана", "Ожид. выезд", "Логин", "Причина"],
            events,
            ["stamp", "status", "delay", "expected", "login", "reason"],
        )
        if events:
            table.itemSelectionChanged.connect(describe)
            table.selectRow(len(events) - 1)
            describe()
        else:
            detail.setText("Для этого рейса пока нет записей о смене статуса.")
        dialog.exec()

    def change_status(self) -> None:
        t = self.grid.selected()
        check(NEXT[t["status"]], "Рейс завершён или отменён.")
        f = Form(
            self,
            "Статус · " + t["number"],
            [
                ("status", "Новый статус", NEXT[t["status"]]),
                ("delay", "Общая задержка, мин", (0, 1440)),
                ("reason", "Причина", ""),
            ],
            {"delay": t["delay"]},
        )
        status = f.inputs["status"]
        assert isinstance(status, QComboBox)

        def update() -> None:
            state = status.currentData()
            f.inputs["delay"].setEnabled(state == LATE)
            f.inputs["reason"].setEnabled(state in (CANCEL, LATE))

        status.currentIndexChanged.connect(update)
        update()

        def apply(x: Row) -> None:
            if x["status"] == CANCEL:
                check(
                    confirm(
                        f,
                        f"Отменить рейс? Продано билетов: {t['taken']}. Возвраты оформляются отдельно.",
                    ),
                    "Отмена рейса не выполнена.",
                )
            self.s.move(t["id"], **x)

        if f.submit(apply):
            self.refresh()

    def remove(self, k: str) -> None:
        key = self.grid.selected()["id"]
        if confirm(self, "Удалить выбранную запись?"):
            self.s.delete(k, key)
            self.refresh()

    def edit(self, k: str, add: bool = False) -> int | None:
        self.check_session()
        if k == "users":
            if account(self, self.s, True):
                self.refresh()
            return
        title, labels, keys = CAT[k]
        values = (
            {
                "year": date.today().year,
                "seats": 40,
                "category": "D",
                "birth": "1985-01-01",
                "expires": (date.today() + timedelta(days=365)).isoformat(),
            }
            if add
            else self.grid.selected()
        )
        types: dict[str, FieldKind] = {
            "birth": "day",
            "expires": "day",
            "hired": "day",
            "state": BUS_STATES if k == "buses" else DRIVER_STATES,
            "year": (1950, date.today().year + 1),
            "seats": (1, 90),
            "km": (1, 20000),
            "minutes": (1, 10080),
            "price": (1, 999999),
        }
        if k == "routes":
            types.update(
                origin=self.options("cities"), destination=self.options("cities")
            )
        fields: list[Field] = [
            (field, text, types.get(field, ""))
            for field, text in zip(keys.split(), labels.split("|"))
        ]
        f = Form(self, title, fields, values)
        saved = []
        if f.submit(
            lambda x: saved.append(self.s.save(k, x, None if add else values["id"]))
        ):
            self.refresh()
            return saved[0]

    def catalog(self, k: str) -> None:
        _, labels, keys = CAT[k]
        items: list[QWidget] = [self.search]
        if k != "audit_log" and (k != "passengers" or self.seller):
            items.append(self.cmd("Добавить", lambda: self.edit(k, True), "main"))
            if k == "users":

                def toggle() -> None:
                    if confirm(self, "Изменить доступ к системе для этой записи?"):
                        self.s.toggle(self.grid.selected()["id"])
                        self.refresh()

                items.append(self.cmd("Блокировка / доступ", toggle))
            else:
                items.append(self.cmd("Изменить", lambda: self.edit(k)))
                if k != "passengers":
                    items.append(self.cmd("Удалить", lambda: self.remove(k), "danger"))
        if k == "drivers":

            def history() -> None:
                r = self.grid.selected()
                dlg = QDialog(self)
                dlg.setWindowTitle(r["name"])
                dlg.resize(760, 480)
                g = Grid()
                QVBoxLayout(dlg).addWidget(g)
                g.fill(
                    ["Дата", "Рейс", "Маршрут", "Статус"],
                    self.s.rows(
                        "SELECT * FROM board WHERE driver=? ORDER BY departure DESC",
                        r["id"],
                    ),
                    ["departure", "number", "path", "status"],
                )
                dlg.exec()

            items.append(self.cmd("Рейсы", history))
        self.box.addLayout(line(*items))

        def load() -> None:
            sql = {
                "users": "SELECT id,login,name,role,CASE enabled WHEN 1 THEN 'Открыт' ELSE 'Блокировка' END access FROM users",
                "audit_log": "SELECT a.*,u.login FROM audit_log a LEFT JOIN users u ON a.actor=u.id ORDER BY a.id DESC",
            }.get(k, f"SELECT * FROM {k} ORDER BY id")
            rows = self.s.rows(sql)
            cols = keys.split()
            if k == "routes":
                cities = dict(self.options("cities"))
                for r in rows:
                    r["from_city"] = cities[r["origin"]]
                    r["to_city"] = cities[r["destination"]]
                cols[1:3] = ["from_city", "to_city"]
            self.show_rows(labels.split("|"), rows, cols)

        self.load = load

    def sale(self) -> None:
        self.check_session()
        t = self.s.trip(self.grid.selected()["id"])
        check(
            t["status"] in (PLAN, LATE, BOARD) and t["expected"][:16] > stamp(),
            "Продажа на рейс закрыта.",
        )
        check(t["taken"] < t["seats"], "Все места проданы.")
        f = Form(self, "Билет · " + t["number"], [])
        f.layout_box.addWidget(label(t["path"] + "   /   " + t["expected"][:16]))
        people = None
        if self.role != PASS:
            people = combo(self.options("passengers"))
            people.setEditable(True)
            people.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            completer = people.completer()
            if completer is not None:
                completer.setFilterMode(Qt.MatchFlag.MatchContains)

            def add() -> None:
                added = self.edit("passengers", True)
                if added:
                    people.clear()
                    for key, text in self.options("passengers"):
                        people.addItem(text, key)
                    people.setCurrentIndex(people.findData(added))

            f.layout_box.addLayout(line(people, self.cmd("Новый пассажир", add)))
        f.layout_box.addWidget(label("Выберите место. Серые места заняты.", "hint"))
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setMinimumHeight(210)
        seats = QWidget()
        grid = QGridLayout(seats)
        group = QButtonGroup(f)
        busy = {
            r["seat"]
            for r in self.s.rows(
                "SELECT seat FROM tickets WHERE trip=? AND refunded IS NULL", t["id"]
            )
        }
        for n in range(t["seats"]):
            b = button(str(n + 1), lambda: None, "seat")
            b.setCheckable(True)
            b.setEnabled(n + 1 not in busy)
            group.addButton(b, n + 1)
            grid.addWidget(b, n // 4, n % 4 + int(n % 4 > 1))
        grid.setColumnMinimumWidth(2, 34)
        area.setWidget(seats)
        f.layout_box.addWidget(area)
        f.layout_box.addWidget(label("Учебная оплата. Деньги не списываются.", "hint"))
        result = []

        def sell(x: Row) -> None:
            passenger = None
            if people is not None:
                check(
                    people.currentIndex() >= 0
                    and people.currentText() == people.itemText(people.currentIndex()),
                    "Выберите пассажира из списка.",
                )
                passenger = people.currentData()
            check(group.checkedId() > 0, "Выберите свободное место.")
            result.append(
                self.s.sell(t["id"], group.checkedId(), passenger, sale_quote(t))
            )

        if f.submit(sell, f"Оформить за {t['price']} ₽"):
            self.refresh()
            if confirm(self, f"Билет № {result[0]} оформлен. Сохранить PDF?"):
                self.download(ticket(self.s, result[0]), "pdf")

    def tickets_page(self) -> None:
        self.search.setPlaceholderText("Номер билета, пассажир или направление")
        items: list[QWidget] = [
            self.search,
            self.cmd(
                "Билет в PDF",
                lambda: self.download(
                    ticket(self.s, self.grid.selected()["id"]), "pdf"
                ),
            ),
        ]
        if self.seller:

            def refund() -> None:
                r = self.grid.selected()
                if confirm(
                    self, f"Вернуть билет № {r['id']} на сумму {r['amount']} ₽?"
                ):
                    self.s.refund(r["id"])
                    self.refresh()

            items.append(self.cmd("Вернуть билет", refund, "danger"))
        self.box.addLayout(line(*items))

        def load() -> None:
            data = self.s.tickets()
            for r in data:
                r["eta"] = r["expected"][:16] if r["status"] != CANCEL else "—"
                r["state"] = (
                    "Возвращён"
                    if r["refunded"]
                    else "К возврату"
                    if r["status"] == CANCEL
                    else "Оформлен"
                )
            self.show_rows(
                [
                    "Билет",
                    "Состояние",
                    "Рейс",
                    "План",
                    "Ожид. выезд",
                    "Статус рейса",
                    "Направление",
                    "Место",
                    "Пассажир",
                    "₽",
                    "Причина",
                ],
                data,
                [
                    "id",
                    "state",
                    "number",
                    "departure",
                    "eta",
                    "status",
                    "path",
                    "seat",
                    "name",
                    "amount",
                    "reason",
                ],
            )

        self.load = load

    def download(self, data: Document, ext: str) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Сохранить документ",
            f"Avtovokzal_{stamp().replace(':', '-')}.{ext}",
            f"{ext.upper()} (*.{ext})",
        )
        if path:
            if not path.lower().endswith("." + ext):
                path += "." + ext
            export(path, *data)
            self.statusBar().showMessage("Сохранено: " + path, 8000)

    def reports_page(self) -> None:
        kind = combo([(i, k) for i, k in enumerate(KINDS) if self.ops or i == 2])
        route = QComboBox()
        self.box.addLayout(line(kind, *self.dates(), None))
        self.box.addLayout(
            line(
                route,
                None,
                *[
                    self.cmd(ext.upper(), lambda e=ext: self.download(current(), e))
                    for ext in ["pdf", "xlsx"]
                ],
            )
        )

        def current() -> Document:
            if kind.currentData() == 1:
                check(route.currentData(), "На эту дату нет рейсов.")
            return report(
                self.s, kind.currentData(), day(self.date), route.currentData()
            )

        def load() -> None:
            old = route.currentData()
            route.blockSignals(True)
            route.clear()
            for r in self.s.rows(
                "SELECT * FROM board WHERE date(departure)=? ORDER BY departure",
                day(self.date),
            ):
                route.addItem(r["number"] + " · " + r["path"], r["id"])
            route.setCurrentIndex(max(0, route.findData(old)))
            route.blockSignals(False)
            route.setVisible(kind.currentData() == 1)
            if kind.currentData() == 1 and not route.count():
                self.grid.fill([], [])
                self.note.setText("На эту дату нет рейсов.")
                return
            title, headers, rows = current()
            self.grid.fill(headers, rows)
            self.note.setText(title + "   ·   Строк: " + str(len(rows)))

        self.load = load
        kind.currentIndexChanged.connect(self.refresh)
        route.currentIndexChanged.connect(self.refresh)

    def stats(self) -> None:
        self.box.addLayout(line(*self.dates(), None))
        total = label("")
        total.setWordWrap(True)
        self.box.addWidget(total)
        chart = QGridLayout()
        self.box.addLayout(chart)
        self.box.addWidget(
            label("Отправления по направлениям · выбранная дата", "hint")
        )

        def load() -> None:
            while chart.count():
                item = chart.takeAt(0)
                if item is None:
                    break
                widget = item.widget()
                if widget is not None:
                    widget.deleteLater()
            d = day(self.date)
            trips = self.s.rows("SELECT * FROM board WHERE date(departure)=?", d)
            active = [t for t in trips if t["status"] != CANCEL]
            used = sum(r["taken"] for r in active)
            capacity = sum(r["seats"] for r in active)
            sales = self.s.rows(
                """WITH RECURSIVE days(d) AS (SELECT date(?,'-6 days') UNION ALL
                SELECT date(d,'+1 day') FROM days WHERE d<?)
                SELECT d,(SELECT count(*) FROM tickets WHERE date(sold)=d) n,
                coalesce((SELECT sum(amount) FROM tickets WHERE date(sold)=d),0)-
                coalesce((SELECT sum(amount) FROM tickets WHERE date(refunded)=d),0) net FROM days""",
                d,
                d,
            )
            total.setText(
                f"Рейсов: {len(trips)}     Загрузка: {100 * used / max(1, capacity):.0f}%     Продано за день: {sales[-1]['n']}     Выручка с учётом возвратов: {sales[-1]['net']:,} ₽".replace(
                    ",", " "
                )
            )
            for col, heading, values in [
                (0, "Продажи · билетов", [(x["d"][5:], x["n"]) for x in sales]),
                (
                    3,
                    "Рейсы по статусам",
                    [
                        (state, sum(t["status"] == state for t in trips))
                        for state in STATES
                    ],
                ),
            ]:
                chart.addWidget(label(heading, "hint"), 0, col, 1, 3)
                for i, (name, n) in enumerate(values, 1):
                    bar = QProgressBar()
                    bar.setTextVisible(False)
                    bar.setRange(0, max(1, max(v for _, v in values)))
                    bar.setValue(n)
                    chart.addWidget(label(name), i, col)
                    chart.addWidget(bar, i, col + 1)
                    chart.addWidget(label(str(n) + "    "), i, col + 2)
            data = self.s.rows(
                """SELECT path,count(*) trips,sum(taken) sold,sum(seats) capacity,
              round(100.0*sum(taken)/sum(seats),1) occupancy FROM board
              WHERE date(departure)=? AND status<>? GROUP BY path ORDER BY sold DESC""",
                d,
                CANCEL,
            )
            self.grid.fill(
                ["Направление", "Рейсы", "Билеты", "Места", "Загрузка, %"],
                data,
                ["path", "trips", "sold", "capacity", "occupancy"],
            )
            self.note.setText(
                "Загрузка рассчитана по действующим билетам без отменённых рейсов."
            )

        self.load = load


def database_path() -> Path:
    override = os.environ.get("STATION_DIR")
    if override:
        return Path(override) / "station.db"
    # В сборке PyInstaller __file__ указывает на временный каталог распаковки.
    entry = sys.executable if getattr(sys, "frozen", False) else __file__
    return Path(entry).resolve().parent / "data" / "station.db"


def main() -> None:
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName("Avtovokzal")
    theme(QSettings("Avtovokzal", "Desktop").value("dark", "0") == "1")
    path = database_path()
    try:
        path.parent.mkdir(exist_ok=True, parents=True)
        s = Station(path)
    except (OSError, sqlite3.Error) as exc:
        QMessageBox.critical(
            None,
            "Автовокзал",
            f"Не удалось открыть базу {path}. Проверьте права на запись или задайте STATION_DIR.\n{exc}",
        )
        return
    app.setQuitOnLastWindowClosed(False)
    while Login(s).exec() == QDialog.DialogCode.Accepted:
        win = Window(s)
        win.showMaximized()
        win.loop.exec()
        s.uid = None
        win.deleteLater()
        if not win.logout:
            break
    s.db.close()


if __name__ == "__main__":
    main()
