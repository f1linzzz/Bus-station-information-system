"""Синтетический набор для защиты, создаётся один раз."""

from datetime import datetime, timedelta

from station import BOARD, DONE, LATE, PLAN, ROLES, WAY, Station, stamp


def seed(s: Station) -> None:
    with s.atomic():
        for login, role in zip(["admin", "dispatch", "cash", "pass"], ROLES):
            s._create(
                login,
                "Demo2026",
                role,
                "Алексей Орлов" if login == "pass" else role,
                "+7 000 000-00-01",
            )
        for n, name in enumerate(
            [
                "Елена Власова",
                "Виктор Миронов",
                "Олег Данилов",
                "Алина Никитина",
                "Лев Волков",
                "Анна Петрова",
                "Зоя Жукова",
                "Олег Марков",
            ],
            2,
        ):
            s.run(
                "INSERT INTO passengers(name,phone) VALUES(?,?)",
                name,
                f"+7 000 000-00-{n:02}",
            )
        s.run("INSERT INTO cities(name) VALUES('Краснодар')")
        for i, (city, km, minutes, price, driver) in enumerate(
            [
                ("Анапа", 170, 210, 850, "Иван Котов"),
                ("Сочи", 290, 360, 1800, "Пётр Фомин"),
                ("Ростов-на-Дону", 280, 270, 1400, "Антон Романов"),
                ("Новороссийск", 150, 180, 790, "Олег Львов"),
                ("Геленджик", 185, 230, 980, "Вадим Данилов"),
                ("Майкоп", 130, 155, 720, "Андрей Громов"),
                ("Туапсе", 180, 220, 950, "Владимир Зотов"),
                ("Армавир", 215, 250, 1010, "Илья Беляев"),
            ],
            1,
        ):
            s.run("INSERT INTO cities(name) VALUES(?)", city)
            s.run(
                "INSERT INTO routes(code,origin,destination,km,minutes,price) VALUES(?,1,?,?,?,?)",
                str(100 + i),
                i + 1,
                km,
                minutes,
                price,
            )
            s.run(
                "INSERT INTO drivers VALUES(?,?, '1984-05-07',?,?,'D','2035-09-10','2020-03-01','Работает')",
                i,
                driver,
                f"+7 000 000-01-{i:02}",
                f"DEMO-{i}",
            )
            s.run(
                "INSERT INTO buses VALUES(?,'ПАЗ','Вектор',?,?,2022,?,'Исправен','')",
                i,
                f"А{100 + i}ВК 23",
                f"DEMO{i:013}",
                20 + i * 2,
            )
            if i <= 4:
                s.run("INSERT INTO platforms(name) VALUES(?)", str(i))
        now = datetime.now()
        for day in range(-6, 14):
            for i, r in enumerate(s.rows("SELECT * FROM routes ORDER BY id"), 1):
                start = (now + timedelta(days=day)).replace(
                    hour=5 + i * 2, minute=0, second=0, microsecond=0
                )
                end = start + timedelta(minutes=r["minutes"])
                state = (
                    DONE
                    if end <= now
                    else WAY
                    if start <= now
                    else BOARD
                    if start - now < timedelta(minutes=20)
                    else LATE
                    if i == 7 and not day
                    else PLAN
                )
                late = state == LATE
                tid = s.run(
                    """INSERT INTO trips VALUES(NULL,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    f"{100 + i}-{start:%y%m%d}",
                    i,
                    i,
                    i,
                    (i - 1) % 4 + 1,
                    stamp(start),
                    stamp(end),
                    state,
                    25 if late else 0,
                    "Дорожные работы" if late else "",
                    stamp(start) if start <= now else None,
                    stamp(end) if state == DONE else None,
                    r["price"],
                )
                for seat in range(1, 2 + (day + i * 3) % 8):
                    s.run(
                        "INSERT INTO tickets(trip,passenger,seat,amount,sold,seller) VALUES(?,?,?,?,?,3)",
                        tid,
                        (i + seat + day) % 9 + 1,
                        seat,
                        r["price"],
                        stamp(
                            min(now, start - timedelta(hours=2))
                            - timedelta(days=(seat + day + i) % 7)
                        ),
                    )
