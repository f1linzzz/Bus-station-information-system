"""Правила работы диспетчерской. Стоимость в целых рублях, время местное."""

import hashlib
import hmac
import secrets
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

Row = dict[str, Any]

ADMIN, DISP, CASH, PASS = ROLES = ("Администратор", "Диспетчер", "Кассир", "Пассажир")
PLAN, BOARD, LATE, WAY, DONE, CANCEL = STATES = (
    "Запланирован",
    "Посадка",
    "Задерживается",
    "В пути",
    "Прибыл",
    "Отменён",
)
NEXT: dict[str, list[str]] = {
    PLAN: [BOARD, LATE, CANCEL],
    BOARD: [WAY, LATE, CANCEL],
    LATE: [BOARD, LATE, CANCEL],
    WAY: [DONE],
    DONE: [],
    CANCEL: [],
}
BUS_STATES = ["Исправен", "На обслуживании", "Неисправен", "Списан"]
DRIVER_STATES = ["Работает", "В отпуске", "На больничном", "Уволен"]
FIELDS = {
    "cities": "name",
    "platforms": "name",
    "drivers": "name birth phone license category expires hired state",
    "buses": "brand model plate vin year seats state note",
    "routes": "code origin destination km minutes price",
    "passengers": "name phone",
}
FMT = "%Y-%m-%d %H:%M"


def stamp(t: datetime | None = None) -> str:
    return (t or datetime.now()).strftime(FMT)


def check(ok: object, msg: str) -> None:
    if not ok:
        raise ValueError(msg)


def password(value: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", value.encode(), salt, 600000)


def sale_quote(trip: Row) -> tuple[object, ...]:
    return tuple(
        trip[k]
        for k in (
            "number",
            "path",
            "departure",
            "expected",
            "price",
            "bus",
            "seats",
            "gate",
        )
    )


class Station:
    def __init__(self, path: str | Path, demo: bool = True) -> None:
        self.db = sqlite3.connect(path, timeout=5, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.uid: int | None = None
        self.db.executescript(
            Path(__file__).with_name("schema.sql").read_text(encoding="utf8")
        )
        if demo and not self.one("SELECT id FROM users"):
            from demo import seed

            seed(self)
        self._migrate_events()

    def _migrate_events(self) -> None:
        # В старой схеме отмена заменяла причину задержки, но сохраняла минуты.
        if self.db.execute("PRAGMA user_version").fetchone()[0] >= 1:
            return
        with self.atomic():
            if self.db.execute("PRAGMA user_version").fetchone()[0] >= 1:
                return
            self.run(
                """
                INSERT INTO trip_events(trip,number,path,departure,status,delay,reason)
                SELECT id,number,path,departure,?,delay,
                       CASE WHEN status=? THEN '' ELSE coalesce(reason,'') END
                FROM board WHERE delay>0
                """,
                LATE,
                CANCEL,
            )
            self.run(
                """
                INSERT INTO trip_events(trip,number,path,departure,status,reason)
                SELECT id,number,path,departure,status,coalesce(reason,'')
                FROM board WHERE status=?
                """,
                CANCEL,
            )
            self.db.execute("PRAGMA user_version=1")

    def trip_history(self, key: int) -> list[Row]:
        self.allow(DISP)
        self.trip(key)
        return self.rows(
            """
            SELECT e.*,u.login,
                   substr(datetime(e.departure,'+'||e.delay||' minutes'),1,16) AS expected
            FROM trip_events e LEFT JOIN users u ON u.id=e.actor
            WHERE e.trip=? ORDER BY e.id
            """,
            key,
        )

    def rows(self, sql: str, *params: object) -> list[Row]:
        return [dict(r) for r in self.db.execute(sql, params)]

    def one(self, sql: str, *params: object) -> Row | None:
        row = self.db.execute(sql, params).fetchone()
        return dict(row) if row else None

    def _required(
        self,
        sql: str,
        *params: object,
        message: str = "Запись не найдена. Обновите данные.",
    ) -> Row:
        row = self.one(sql, *params)
        if row is None:
            raise ValueError(message)
        return row

    def run(self, sql: str, *params: object) -> int:
        cursor = self.db.execute(sql, params)
        if cursor.lastrowid is None:
            raise RuntimeError("SQLite не вернул идентификатор записи.")
        return cursor.lastrowid

    @contextmanager
    def atomic(self) -> Iterator[None]:
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def log(self, action: str, detail: object) -> None:
        self.run(
            "INSERT INTO audit_log(stamp,actor,action,detail) VALUES(?,?,?,?)",
            stamp(),
            self.uid,
            action,
            str(detail),
        )

    def allow(self, *roles: str) -> Row:
        u = self._required(
            "SELECT id,login,role,name FROM users WHERE id=? AND enabled=1",
            self.uid,
            message="Недостаточно прав. Проверьте учётную запись.",
        )
        check(
            u and (not roles or u["role"] in (ADMIN, *roles)),
            "Недостаточно прав. Проверьте учётную запись.",
        )
        return u

    def _create(
        self, login: str, pw: str, role: str, name: str, phone: str = ""
    ) -> int:
        login = login.strip().casefold()
        check(
            role in ROLES and name.strip() and len(login) >= 3,
            "Укажите имя и логин от 3 символов.",
        )
        check(len(pw) >= 8, "Пароль должен содержать не менее 8 символов.")
        salt = secrets.token_bytes(16)
        uid = self.run(
            "INSERT INTO users(login,salt,digest,role,name) VALUES(?,?,?,?,?)",
            login,
            salt,
            password(pw, salt),
            role,
            name.strip(),
        )
        if role == PASS:
            check(phone.strip(), "Укажите телефон.")
            self.run(
                "INSERT INTO passengers(name,phone,user_id) VALUES(?,?,?)",
                name.strip(),
                phone,
                uid,
            )
        self.log("Создана учётная запись", login)
        return uid

    def register(
        self, login: str, pw: str, name: str, phone: str = "", role: str = PASS
    ) -> int:
        with self.atomic():
            if role != PASS:
                self.allow(ADMIN)
            return self._create(login, pw, role, name, phone)

    def login(self, login: str, pw: str) -> Row:
        self.uid = None
        u = self._required(
            "SELECT * FROM users WHERE login=?",
            login.strip().casefold(),
            message="Неверный логин или пароль, либо доступ заблокирован.",
        )
        check(
            u
            and u["enabled"]
            and hmac.compare_digest(u["digest"], password(pw, u["salt"])),
            "Неверный логин или пароль, либо доступ заблокирован.",
        )
        self.uid = u["id"]
        self.log("Вход", u["login"])
        return self.allow()

    def change_password(self, old: str, new: str) -> None:
        with self.atomic():
            u = self.allow()
            v = self._required("SELECT * FROM users WHERE id=?", self.uid)
            check(
                hmac.compare_digest(v["digest"], password(old, v["salt"])),
                "Неверный текущий пароль.",
            )
            check(len(new) >= 8, "Минимальная длина пароля — 8 символов.")
            salt = secrets.token_bytes(16)
            self.run(
                "UPDATE users SET salt=?,digest=? WHERE id=?",
                salt,
                password(new, salt),
                self.uid,
            )
            self.log("Смена пароля", u["login"])

    def toggle(self, key: int) -> None:
        with self.atomic():
            self.allow(ADMIN)
            check(key != self.uid, "Нельзя заблокировать собственную запись.")
            self.run("UPDATE users SET enabled=1-enabled WHERE id=?", key)
            self.log("Изменение доступа", key)

    def save(self, table: str, data: Row, key: int | None = None) -> int:
        with self.atomic():
            self.allow(*((CASH,) if table == "passengers" else (DISP,)))
            check(table in FIELDS, "Неизвестный справочник.")
            fields = FIELDS[table].split()
            vals = [str(data[k]).strip() for k in fields]
            check(
                all(v or k == "note" for k, v in zip(fields, vals)),
                "Заполните обязательные поля.",
            )
            limits = {
                "routes": {"price": 999999, "minutes": 10080, "km": 20000},
                "buses": {"year": date.today().year + 1, "seats": 90},
            }
            for field, maximum in limits.get(table, {}).items():
                value = str(data[field]).strip()
                check(
                    value.isascii()
                    and value.isdecimal()
                    and 1 <= int(value) <= maximum,
                    f"Введите целое число от 1 до {maximum}.",
                )
            if table == "drivers":
                check(
                    data["birth"] < data["hired"] <= stamp()[:10],
                    "Проверьте даты рождения и приёма.",
                )
                check(data["state"] in DRIVER_STATES, "Неверный статус.")
            if table == "buses":
                check(
                    1950 <= int(data["year"]) <= date.today().year + 1,
                    "Проверьте год выпуска.",
                )
                check(len(data["vin"]) == 17, "VIN должен состоять из 17 символов.")
                check(data["state"] in BUS_STATES, "Неверный статус.")
            if key:
                if table == "routes" and self.one(
                    "SELECT id FROM trips WHERE route=?", key
                ):
                    old = self._required("SELECT * FROM routes WHERE id=?", key)
                    check(
                        all(
                            str(old[k]) == str(data[k]) for k in fields if k != "price"
                        ),
                        "На маршрут уже назначены рейсы. Для изменения пути создайте новый маршрут.",
                    )
                if table == "buses":
                    old = self._required("SELECT * FROM buses WHERE id=?", key)
                    if int(data["seats"]) != old["seats"]:
                        check(
                            not self.one("SELECT id FROM trips WHERE bus=?", key),
                            "У автобуса есть рейсы. Для другой вместимости добавьте новый автобус.",
                        )
                if table == "passengers":
                    check(
                        not self.one(
                            "SELECT id FROM passengers WHERE id=? AND user_id IS NOT NULL",
                            key,
                        ),
                        "Это профиль зарегистрированного пассажира.",
                    )
                self.run(
                    f"UPDATE {table} SET "
                    + ",".join(k + "=?" for k in fields)
                    + " WHERE id=?",
                    *vals,
                    key,
                )
            else:
                key = self.run(
                    f"INSERT INTO {table} ({','.join(fields)}) VALUES ({','.join('?' for _ in fields)})",
                    *vals,
                )
            self.log("Сохранение записи", f"{table} № {key}")
            return key

    def delete(self, table: str, key: int) -> None:
        with self.atomic():
            self.allow(DISP)
            check(
                table in (*FIELDS, "trips") and table != "passengers",
                "Удаление недоступно.",
            )
            if table == "trips":
                check(
                    self.trip(key)["status"] == PLAN
                    and not self.one("SELECT id FROM tickets WHERE trip=?", key),
                    "Удалить можно только запланированный рейс без истории продаж.",
                )
            self.run(f"DELETE FROM {table} WHERE id=?", key)
            self.log("Удаление", f"{table} № {key}")

    def trip(self, key: int) -> Row:
        row = self._required(
            "SELECT * FROM board WHERE id=?",
            key,
            message="Рейс не найден. Обновите расписание.",
        )
        return row

    def _resources(
        self,
        bus: int,
        driver: int,
        platform: int,
        start: datetime,
        end: datetime,
        key: int | None = None,
    ) -> Row:
        check(
            self.one("SELECT id FROM platforms WHERE id=?", platform),
            "Выберите существующую платформу.",
        )
        b = self._required("SELECT * FROM buses WHERE id=?", bus)
        d = self._required("SELECT * FROM drivers WHERE id=?", driver)
        check(
            b and b["state"] == BUS_STATES[0],
            "Автобус недоступен. Проверьте техническое состояние.",
        )
        check(d and d["state"] == DRIVER_STATES[0], "Водитель недоступен.")
        check(
            d["expires"] >= stamp(end)[:10] and "D" in d["category"].upper(),
            "Проверьте срок действия прав и категорию D.",
        )
        rows = self.rows(
            """SELECT * FROM trips WHERE id<>? AND status NOT IN (?,?)
             AND (bus=? OR driver=? OR platform=?)""",
            key or 0,
            DONE,
            CANCEL,
            bus,
            driver,
            platform,
        )
        for t in rows:
            delta = timedelta(minutes=t["delay"])
            left = datetime.fromisoformat(t["departure"]) + delta
            right = datetime.fromisoformat(t["arrival"]) + delta
            if t["departed"]:
                actual = datetime.fromisoformat(t["departed"])
                # До отметки о прибытии занят и текущий минутный интервал.
                next_minute = datetime.now().replace(
                    second=0, microsecond=0
                ) + timedelta(minutes=1)
                right = max(right, actual + (right - left), next_minute)
                left = min(left, actual)
            if start < right and left < end:
                for field, value, label in [
                    ("bus", bus, "Автобус занят"),
                    ("driver", driver, "Водитель занят"),
                ]:
                    check(value != t[field], label + " на рейсе " + t["number"])
            if platform == t["platform"] and abs((start - left).total_seconds()) < 1200:
                raise ValueError(
                    "Платформа занята за 20 минут до отправления рейса " + t["number"]
                )
        return b

    def schedule(
        self,
        number: str,
        route: int,
        bus: int,
        driver: int,
        platform: int,
        departure: str,
        key: int | None = None,
        days: int = 1,
    ) -> int:
        with self.atomic():
            self.allow(DISP)
            check(
                number.strip() and 1 <= days <= 31 and (not key or days == 1),
                "Проверьте номер и число дней.",
            )
            r = self._required(
                "SELECT * FROM routes WHERE id=?", route, message="Выберите маршрут."
            )
            old = self.trip(key) if key else None
            if old:
                check(
                    old["status"] in (PLAN, LATE, BOARD),
                    "Рейс уже закрыт для изменений.",
                )
                if self.one("SELECT id FROM tickets WHERE trip=?", key):
                    check(
                        old["route"] == route
                        and number == old["number"]
                        and old["departure"] == departure,
                        "У рейса есть билеты. Для переноса используйте задержку, для смены маршрута — отмену.",
                    )
            result = None
            for i in range(days):
                start = datetime.fromisoformat(departure) + timedelta(days=i)
                end = start + timedelta(minutes=r["minutes"])
                shift = timedelta(minutes=old["delay"] if old else 0)
                check(
                    stamp(start + shift) >= stamp()
                    or (old and old["departure"] == departure),
                    "Нельзя создать рейс в прошлом.",
                )
                b = self._resources(
                    bus, driver, platform, start + shift, end + shift, key
                )
                num = (
                    number.strip() if days == 1 else f"{number.strip()}-{start:%Y%m%d}"
                )
                price = old["price"] if old and route == old["route"] else r["price"]
                args = (
                    num,
                    route,
                    bus,
                    driver,
                    platform,
                    stamp(start),
                    stamp(end),
                    price,
                )
                if old:
                    check(
                        not self.one(
                            "SELECT id FROM tickets WHERE trip=? AND refunded IS NULL AND seat>?",
                            key,
                            b["seats"],
                        ),
                        "В новом автобусе отсутствуют проданные места.",
                    )
                    self.run(
                        "UPDATE trips SET number=?,route=?,bus=?,driver=?,platform=?,departure=?,arrival=?,price=? WHERE id=?",
                        *args,
                        key,
                    )
                    result = old["id"]
                else:
                    result = self.run(
                        "INSERT INTO trips(number,route,bus,driver,platform,departure,arrival,price) VALUES(?,?,?,?,?,?,?,?)",
                        *args,
                    )
                self.log("Изменение расписания", num)
            if result is None:
                raise ValueError("Не создано ни одного рейса.")
            return result

    def move(self, key: int, status: str, reason: str = "", delay: int = 0) -> None:
        with self.atomic():
            self.allow(DISP)
            t = self.trip(key)
            check(
                status in NEXT[t["status"]],
                "Этот переход недоступен. Обновите расписание.",
            )
            now = stamp()
            if status in (CANCEL, LATE):
                check(reason.strip(), "Укажите причину.")
                t["reason"] = reason.strip()
            if status == LATE:
                check(
                    type(delay) is int and 1 <= delay <= 1440,
                    "Укажите задержку от 1 до 1440 минут.",
                )
                t["delay"] = delay
            if status in (LATE, BOARD, WAY):
                planned = datetime.fromisoformat(t["departure"])
                start = planned + timedelta(minutes=t["delay"])
                if status == WAY:
                    check(now >= stamp(start), "Время отправления ещё не наступило.")
                    start = datetime.fromisoformat(now)
                    t["departed"] = now
                self._resources(
                    t["bus"],
                    t["driver"],
                    t["platform"],
                    start,
                    start + (datetime.fromisoformat(t["arrival"]) - planned),
                    key,
                )
            if status == DONE:
                t["arrived"] = now
            self.run(
                "UPDATE trips SET status=?,reason=?,delay=?,departed=?,arrived=? WHERE id=?",
                status,
                t["reason"],
                t["delay"],
                t["departed"],
                t["arrived"],
                key,
            )
            self.run(
                """
                INSERT INTO trip_events(trip,number,path,departure,stamp,actor,status,delay,reason)
                VALUES(?,?,?,?,?,?,?,?,?)
                """,
                key,
                t["number"],
                t["path"],
                t["departure"],
                now,
                self.uid,
                status,
                delay if status == LATE else None,
                t["reason"] if status in (LATE, CANCEL) else "",
            )
            self.log(status, t["number"] + " " + t["reason"])

    def sell(
        self,
        key: int,
        seat: int,
        passenger: int | None = None,
        quote: tuple[object, ...] | None = None,
    ) -> int:
        with self.atomic():
            u = self.allow(CASH, PASS)
            t = self.trip(key)
            check(
                t["status"] in (PLAN, BOARD, LATE) and t["expected"][:16] > stamp(),
                "Продажа на рейс закрыта.",
            )
            check(
                quote is None or quote == sale_quote(t),
                "Рейс изменён. Откройте продажу заново.",
            )
            check(
                type(seat) is int and 1 <= seat <= t["seats"], "Проверьте номер места."
            )
            if u["role"] == PASS:
                passenger = self._required(
                    "SELECT id FROM passengers WHERE user_id=?", self.uid
                )["id"]
            check(passenger, "Выберите пассажира.")
            check(
                not self.one(
                    "SELECT id FROM tickets WHERE trip=? AND seat=? AND refunded IS NULL",
                    key,
                    seat,
                ),
                "Место уже занято.",
            )
            tid = self.run(
                "INSERT INTO tickets(trip,passenger,seat,amount,sold,seller) VALUES(?,?,?,?,?,?)",
                key,
                passenger,
                seat,
                t["price"],
                stamp(),
                self.uid,
            )
            self.log("Продажа билета", tid)
            return tid

    def tickets(self, key: int | None = None) -> list[Row]:
        u = self.allow()
        return self.rows(
            """SELECT x.*, p.name, b.path,b.number,b.departure,b.status,b.gate,b.expected,b.reason
          FROM tickets x JOIN passengers p ON p.id=x.passenger JOIN board b ON b.id=x.trip
          WHERE (? IS NULL OR x.id=?) AND (?<>? OR p.user_id=?) ORDER BY x.id DESC""",
            key,
            key,
            u["role"],
            PASS,
            self.uid,
        )

    def refund(self, key: int) -> None:
        with self.atomic():
            self.allow(CASH, PASS)
            check(key is not None, "Выберите билет.")
            rows = self.tickets(key)
            check(
                rows and not rows[0]["refunded"], "Билет недоступен или уже возвращён."
            )
            check(rows[0]["status"] not in (WAY, DONE), "Рейс уже отправлен.")
            self.run(
                "UPDATE tickets SET refunded=?, refund_by=? WHERE id=?",
                stamp(),
                self.uid,
                key,
            )
            self.log("Возврат билета", key)
