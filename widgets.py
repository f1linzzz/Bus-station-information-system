import logging
import sqlite3
from collections.abc import Callable, Sequence

from PySide6.QtCore import QDate, QDateTime, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDateEdit,
    QDateTimeEdit,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from station import Row

Choice = str | tuple[int, str]
FieldKind = str | tuple[int, int] | list[str] | list[tuple[int, str]]
Field = tuple[str, str, FieldKind]


def theme(dark: bool = False) -> None:
    bg, paper, fg, line, muted, hover, accent = (
        ("#161e26", "#1f2b35", "#e5eff0", "#354751", "#a6b8bf", "#30434b", "#75d6ca")
        if dark
        else (
            "#f4f6f7",
            "#ffffff",
            "#162e3b",
            "#d9e1e4",
            "#536977",
            "#e4f2ef",
            "#106c64",
        )
    )
    app = QApplication.instance()
    if not isinstance(app, QApplication):
        raise TypeError("Сначала создайте QApplication.")
    app.setStyleSheet(f"""
    QWidget {{font-family:"Segoe UI","Helvetica Neue",Arial; font-size:14px; color:{fg}}}
    QMainWindow,QDialog,QMessageBox,QScrollArea,QWidget#base {{background:{bg}}}
    QLabel#title {{font-size:24px;font-weight:700;}}
    QLabel#hint {{color:{muted};font-size:13px}}
    QFrame#rail {{background:#132d3a;border:0}}
    QFrame#rail QLabel {{color:#d4e4eb}}
    QFrame#rail QLabel#brand {{font-size:18px;font-weight:700;color:white;padding:12px 5px}}
    QPushButton {{background:{paper};border:1px solid {line};border-radius:5px;padding:8px 12px;font-weight:500;}}
    QPushButton:hover {{background:{hover};border-color:{accent}}}
    QPushButton:disabled {{color:{muted};background:{bg}}}
    QPushButton#main,QPushButton#seat:checked {{background:#106c64;color:white;border:1px solid #106c64;}}
    QPushButton#main:hover {{background:#158477}}
    QPushButton#danger {{color:#d65547}}
    QPushButton#nav {{text-align:left;color:#c5d6de;background:transparent;border:0;padding:10px 12px;}}
    QPushButton#nav:checked {{color:white;background:#235566;font-weight:bold}}
    QPushButton#nav:hover {{background:#274452}}
    QPushButton:focus {{border:2px solid {accent}}}
    QLineEdit,QComboBox,QSpinBox,QDateEdit,QDateTimeEdit {{background:{paper};border:1px solid {line};border-radius:5px;padding:7px;min-height:18px}}
    QLineEdit:focus,QComboBox:focus {{border:1px solid {accent}}}
    QTableWidget,QListView,QMenu {{background:{paper};border:1px solid {line};selection-background-color:{hover};selection-color:{fg};outline:none}}
    QTableWidget::item {{border-bottom:1px solid {line};padding:4px}}
    QTableWidget::item:selected {{background:{hover};color:{fg}}}
    QHeaderView::section {{background:{bg};color:{muted};border:0;border-bottom:1px solid {line};padding:9px;font-weight:600;}}
    QProgressBar {{border:0;background:{line};max-height:9px;border-radius:4px}}
    QProgressBar::chunk {{background:#248e81;border-radius:4px}}
    QToolTip {{color:{fg};background:{paper};border:1px solid {line}}}
    """)


def label(text: object, name: str = "") -> QLabel:
    w = QLabel(str(text))
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setObjectName(name)
    return w


def button(text: str, fn: Callable[[], object], name: str = "") -> QPushButton:
    b = QPushButton(text)
    b.setObjectName(name)
    b.setAutoDefault(False)
    b.clicked.connect(lambda checked=False: fn())
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def line(*items: QWidget | str | None) -> QHBoxLayout:
    lay = QHBoxLayout()
    for item in items:
        if item is None:
            lay.addStretch()
        elif isinstance(item, str):
            lay.addWidget(label(item))
        else:
            lay.addWidget(item)
    return lay


def combo(items: Sequence[Choice], value: object = None) -> QComboBox:
    c = QComboBox()
    for i in items:
        k, v = i if isinstance(i, tuple) else (i, i)
        c.addItem(str(v), k)
    if value is not None:
        c.setCurrentIndex(c.findData(value))
    c.setMaxVisibleItems(15)
    return c


def datebox(v: str | None = None) -> QDateEdit:
    w = QDateEdit(QDate.fromString(v, "yyyy-MM-dd") if v else QDate.currentDate())
    w.setCalendarPopup(True)
    w.setDisplayFormat("dd.MM.yyyy")
    return w


def day(w: QDateEdit) -> str:
    return w.date().toString("yyyy-MM-dd")


def error(parent: QWidget, e: Exception) -> None:
    text = str(e)
    if isinstance(e, sqlite3.IntegrityError):
        text = (
            "Такая запись уже существует. Проверьте уникальные поля."
            if "UNIQUE" in text
            else "Запись используется в других данных или нарушено ограничение. Проверьте поля."
        )
    QMessageBox.warning(parent, "Автовокзал", text)


def attempt(parent: QWidget, fn: Callable[[], object]) -> object:
    try:
        return fn()
    except (ValueError, sqlite3.Error, OSError) as e:
        error(parent, e)
    except Exception as e:
        logging.getLogger(__name__).exception("Непредвиденная ошибка операции")
        error(parent, e)


def confirm(parent: QWidget, text: str) -> bool:
    return (
        QMessageBox.question(parent, "Подтверждение", text)
        == QMessageBox.StandardButton.Yes
    )


class Form(QDialog):
    def __init__(
        self,
        parent: QWidget,
        title: str,
        fields: Sequence[Field],
        values: Row | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(440)
        self.layout_box = QVBoxLayout(self)
        self.layout_box.setContentsMargins(22, 12, 22, 12)
        self.layout_box.setSpacing(8)
        self.layout_box.addWidget(label(title, "title"))
        f = QFormLayout()
        f.setVerticalSpacing(6)
        f.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.layout_box.addLayout(f)
        self.inputs: dict[str, QComboBox | QDateTimeEdit | QSpinBox | QLineEdit] = {}
        for key, caption, kind in fields:
            v = (values or {}).get(key)
            if isinstance(kind, list):
                w = combo(kind, v)
            elif isinstance(kind, tuple):
                w = QSpinBox()
                w.setRange(*kind)
                w.setValue(int(v if v is not None else kind[0]))
            elif kind == "day":
                w = datebox(v)
            elif kind == "time":
                w = QDateTimeEdit(
                    QDateTime.fromString(v, "yyyy-MM-dd HH:mm")
                    if v
                    else QDateTime.currentDateTime().addSecs(3600)
                )
                w.setCalendarPopup(True)
                w.setDisplayFormat("dd.MM.yyyy  HH:mm")
            else:
                w = QLineEdit(str(v or ""))
                w.setMaxLength(120)
                if kind == "pw":
                    w.setEchoMode(QLineEdit.EchoMode.Password)
            self.inputs[key] = w
            f.addRow(caption, w)

    def data(self) -> Row:
        result = {}
        for key, w in self.inputs.items():
            if isinstance(w, QComboBox):
                if w.currentIndex() < 0:
                    raise ValueError("Сначала заполните соответствующий справочник.")
                value = w.currentData()
            elif isinstance(w, QSpinBox):
                value = w.value()
            elif isinstance(w, QDateEdit):
                value = day(w)
            elif isinstance(w, QDateTimeEdit):
                value = w.dateTime().toString("yyyy-MM-dd HH:mm")
            else:
                value = (
                    w.text()
                    if w.echoMode() == QLineEdit.EchoMode.Password
                    else w.text().strip()
                )
            result[key] = value
        return result

    def submit(self, fn: Callable[[Row], object], caption: str = "Сохранить") -> bool:
        def accept() -> None:
            fn(self.data())
            self.accept()

        ok = button(caption, lambda: attempt(self, accept), "main")
        ok.setDefault(True)
        self.layout_box.addLayout(line(None, button("Отмена", self.reject), ok))
        return self.exec() == QDialog.DialogCode.Accepted


class Grid(QTableWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(40)
        self.horizontalHeader().setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.horizontalHeader().setStretchLastSection(True)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.data_rows: Sequence[Row | Sequence[object]] = []

    def fill(
        self,
        headers: Sequence[str],
        rows: Sequence[Row | Sequence[object]],
        keys: Sequence[str] | None = None,
    ) -> None:
        self.clear()
        self.setRowCount(len(rows))
        self.setColumnCount(len(headers))
        self.setHorizontalHeaderLabels(headers)
        self.data_rows = rows
        for i, row in enumerate(rows):
            values = [row[k] for k in keys] if keys and isinstance(row, dict) else row
            for j, value in enumerate(values):
                s = str(value if value is not None else "—")
                cell = QTableWidgetItem(s)
                cell.setToolTip(s)
                if s in ("Задерживается", "Отменён", "Возвращён", "Посадка", "В пути"):
                    cell.setForeground(
                        QColor(
                            {
                                "Задерживается": "#c47b19",
                                "Отменён": "#db5b4c",
                                "Возвращён": "#db5b4c",
                            }.get(s, "#219b89")
                        )
                    )
                self.setItem(i, j, cell)
        self.resizeColumnsToContents()
        for j in range(len(headers)):
            self.setColumnWidth(j, min(350, self.columnWidth(j) + 12))
        if rows:
            self.selectRow(0)

    def selected(self) -> Row:
        if self.currentRow() < 0:
            raise ValueError("Выберите строку в таблице.")
        row = self.data_rows[self.currentRow()]
        if not isinstance(row, dict):
            raise TypeError("Выберите запись в таблице.")
        return row
