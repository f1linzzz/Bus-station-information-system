from html import escape
from pathlib import Path

from station import CANCEL, CASH, DISP, LATE, Station, check, stamp

Document = tuple[str, list[str], list[list[object]]]
KINDS = [
    "Диспетчерская ведомость",
    "Список пассажиров",
    "Продажи и возвраты",
    "Задержки и отмены",
    "Загрузка автобусов",
]


def report(s: Station, kind: int, day: str, key: int | None = None) -> Document:
    s.allow(DISP, CASH) if kind == 2 else s.allow(DISP)
    if kind == 1:
        if key is None:
            raise ValueError("Выберите рейс.")
        t = s.trip(key)
        head = ["Место", "Пассажир", "Телефон", "Билет"]
        data = s.rows(
            """SELECT x.seat,p.name,p.phone,x.id FROM tickets x JOIN passengers p ON x.passenger=p.id
                     WHERE trip=? AND refunded IS NULL ORDER BY seat""",
            key,
        )
        label = t["number"] + " · " + t["path"] + " · " + t["departure"]
    elif kind == 2:
        head = ["Время", "Билет", "Рейс", "Направление", "Операция", "Руб."]
        data = s.rows(
            """SELECT sold,id,number,path,'Продажа' AS op,amount FROM
                (SELECT x.*,b.number,b.path FROM tickets x JOIN board b ON b.id=x.trip)
                WHERE date(sold)=? UNION ALL
                SELECT x.refunded,x.id,b.number,b.path,'Возврат',-x.amount FROM tickets x JOIN board b ON b.id=x.trip
                WHERE date(x.refunded)=? ORDER BY 1""",
            day,
            day,
        )
        label = day + " · Итого " + str(sum(a["amount"] for a in data)) + " руб."
    elif kind == 3:
        head = [
            "Рейс",
            "Направление",
            "План",
            "Событие",
            "Мин.",
            "Причина",
            "Записано",
            "Логин",
        ]
        data = s.rows(
            """
            SELECT e.number,e.path,substr(e.departure,12) AS planned,e.status,e.delay,
                   nullif(e.reason,'') AS reason,coalesce(e.stamp,'До обновления') AS recorded,u.login
            FROM trip_events e LEFT JOIN users u ON u.id=e.actor
            WHERE e.departure>=? AND e.departure<date(?,'+1 day') AND e.status IN (?,?)
            ORDER BY e.departure,e.trip,e.id
            """,
            day,
            day,
            LATE,
            CANCEL,
        )
        label = day
    else:
        head, columns, extra = {
            0: (
                [
                    "Рейс",
                    "Направление",
                    "План",
                    "Факт выезда",
                    "Факт прибытия",
                    "Пл.",
                    "Автобус",
                    "Водитель",
                    "Статус",
                ],
                "number,path,substr(departure,12),departed,arrived,gate,plate,pilot,status",
                "",
            ),
            4: (
                [
                    "Рейс",
                    "Маршрут",
                    "Автобус",
                    "Мест",
                    "Продано",
                    "Свободно",
                    "Загрузка, %",
                ],
                "number,path,plate,seats,taken,seats-taken,round(100.0*taken/seats,1)",
                "AND status<>'Отменён'",
            ),
        }[kind]
        data = s.rows(
            f"SELECT {columns} FROM board WHERE date(departure)=? {extra} ORDER BY departure",
            day,
        )
        label = day
    return KINDS[kind] + " · " + label, head, [list(a.values()) for a in data]


def ticket(s: Station, key: int) -> Document:
    rows = s.tickets(key)
    check(rows, "Нет доступа к билету.")
    t = rows[0]
    return (
        f"Билет № {key} · Учебный образец",
        ["Реквизит", "Значение"],
        [
            [label, t[k]]
            for label, k in [
                ("Пассажир", "name"),
                ("Направление", "path"),
                ("Рейс", "number"),
                ("Отправление по плану", "departure"),
                ("Ожидаемое отправление", "expected"),
                ("Платформа", "gate"),
                ("Место", "seat"),
                ("Цена, руб.", "amount"),
                ("Дата оформления", "sold"),
                ("Статус рейса", "status"),
            ]
        ]
        + [
            [
                "Состояние билета",
                "Возвращён"
                if t["refunded"]
                else "Рейс отменён"
                if t["status"] == "Отменён"
                else "Оформлен",
            ]
        ],
    )


def export(
    filename: str | Path, title: str, head: list[str], rows: list[list[object]]
) -> None:
    if str(filename).lower().endswith(".xlsx"):
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
        from openpyxl.utils import get_column_letter

        w = Workbook()
        sheet = w.worksheets[0]
        sheet.title = "Автовокзал"
        sheet.append([title])
        sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(head))
        sheet.append(head)
        for row in rows:
            sheet.append(row)
        for line in sheet:
            for c in line:
                if c.data_type == "f":
                    c.data_type = "s"
        for i, c in enumerate(sheet[2], 1):
            c.fill = PatternFill("solid", fgColor="174C51")
            c.font = Font(color="FFFFFF", bold=True)
            sheet.column_dimensions[get_column_letter(i)].width = min(
                60, 4 + max(len(str(v.value)) for v in sheet[get_column_letter(i)][1:])
            )
        sheet.freeze_panes = "A3"
        sheet.auto_filter.ref = f"A2:{get_column_letter(len(head))}{sheet.max_row}"
        w.save(filename)
        return
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import (
        LongTable,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        TableStyle,
    )

    paths = [
        "C:/Windows/Fonts/arial.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    font = next((x for x in paths if Path(x).exists()), None)
    if font is None:
        raise ValueError("Установите Arial или DejaVu Sans для вывода кириллицы.")
    pdfmetrics.registerFont(TTFont("Station", font))
    doc = SimpleDocTemplate(
        str(filename),
        pagesize=landscape(A4) if len(head) > 5 else A4,
        leftMargin=32,
        rightMargin=32,
        topMargin=36,
        bottomMargin=36,
    )

    def para(x: object, size: int = 9, color: str = "#162D39") -> Paragraph:
        return Paragraph(
            escape(str(x if x is not None else "—")),
            ParagraphStyle(
                "text",
                fontName="Station",
                fontSize=size,
                leading=size * 1.35,
                textColor=colors.HexColor(color),
            ),
        )

    content = [[para(x, 9, "#FFFFFF") for x in head]] + [
        [para(x) for x in row] for row in rows
    ]
    table = LongTable(
        content, colWidths=[(doc.width - 12) / len(head)] * len(head), repeatRows=1
    )
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#174C51")),
                (
                    "ROWBACKGROUNDS",
                    (0, 1),
                    (-1, -1),
                    [colors.white, colors.HexColor("#EFF4F4")],
                ),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    doc.build(
        [
            para("АВТОВОКЗАЛ   /   КРАСНОДАР      •      " + stamp()),
            Spacer(1, 12),
            para(title, 16),
            Spacer(1, 18),
            table,
            Spacer(1, 10),
            para("Учебные данные. Документ не даёт права на проезд."),
        ]
    )
