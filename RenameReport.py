"""Local, searchable declaration report. All paths refer to the original snapshot."""
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QSortFilterProxyModel
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QHBoxLayout,
                               QLabel, QLineEdit, QPlainTextEdit, QPushButton, QTableView)
from Overlays import FloatingDialog


def location(row):
    return f"{row['path']}:{row['line']}:{row['column']}"


def state(row):
    return {"renamed": "Renombrada", "already": "Existente", "preserved": "Método conservado"}.get(
        row["status"], "Pendiente")


def overview(report):
    return (f"{report['batches']} grupos en serie · {report['scanned']} archivos JS/TS "
            f"· {report['source_bytes']/1024:.0f} KiB · {len(report['preserved_methods'])} métodos conservados")


class SymbolRows(QAbstractTableModel):
    columns = ("Grupo", "Antes", "Ahora", "Ubicaciones", "Declaración original", "Estado")

    def __init__(self, report, parent):
        super().__init__(parent)
        self.rows = report["symbols"] + report["preserved_methods"]
        self.cells = [(r["batch"] or "—", r["old"], r["next"], r["locations"] or "—",
                       location(r), state(r)) for r in self.rows]

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return len(self.columns)

    def headerData(self, section, orientation, role):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return self.columns[section]

    def data(self, index, role=Qt.DisplayRole):
        if index.isValid() and role in (Qt.DisplayRole, Qt.ToolTipRole):
            return self.cells[index.row()][index.column()]


class SymbolFilter(QSortFilterProxyModel):
    query = ""
    group = 0

    def filterAcceptsRow(self, index, parent):
        model = self.sourceModel()
        row = model.rows[index]
        if self.group and row["batch"] != self.group:
            return False
        return (not self.query or any(self.query in str(v).casefold() for v in model.cells[index])
                or any(self.query in p.casefold() for p in row["uses"]))


class RenameReport(FloatingDialog):
    def __init__(self, report, owner):
        super().__init__("Mapa de funciones · " + report["brand"], "files", owner, (1100, 710))
        self.body_layout.addWidget(QLabel(overview(report)))
        tools = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar nombre, archivo, uso o estado")
        tools.addWidget(self.search, 1)
        self.group = QComboBox()
        self.group.addItem("Todos los grupos")
        for i in range(report["batches"]):
            self.group.addItem(f"Grupo {i+1}")
        tools.addWidget(self.group)
        self.count = QLabel()
        tools.addWidget(self.count)
        copy = QPushButton("Copiar tabla")
        copy.clicked.connect(self.copy_table)
        tools.addWidget(copy)
        self.body_layout.addLayout(tools)
        self.table = QTableView()
        self.model = SymbolRows(report, self)
        self.proxy = SymbolFilter(self)
        self.proxy.setSourceModel(self.model)
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(0, Qt.AscendingOrder)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.setStyleSheet("""
            QTableView {background:#202020; color:#eee; border:1px solid #414141;
                selection-background-color:#294456; selection-color:white;}
            QHeaderView::section {background:#333; color:#eee; padding:7px; border:none;}
        """)
        for col, width in enumerate((74, 152, 275, 115, 268, 160)):
            self.table.setColumnWidth(col, width)
        self.body_layout.addWidget(self.table, 1)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMaximumHeight(122)
        self.body_layout.addWidget(self.details)
        self.search.textChanged.connect(self.refresh)
        self.group.currentIndexChanged.connect(self.refresh)
        self.table.selectionModel().currentRowChanged.connect(self.select)
        self.refresh()

    def refresh(self):
        self.proxy.beginFilterChange()
        self.proxy.query = self.search.text().strip().casefold()
        self.proxy.group = self.group.currentIndex()
        self.proxy.endFilterChange()
        self.count.setText(f"{self.proxy.rowCount()} de {self.model.rowCount()}")
        if self.proxy.rowCount():
            self.table.selectRow(0)
            self.table.scrollToTop()
            self.select(self.proxy.index(0, 0))
        else:
            self.details.clear()

    def select(self, index):
        if not index.isValid():
            return
        row = self.model.rows[self.proxy.mapToSource(index).row()]
        files = "\n".join(row["uses"]) or "Sin sustituciones en esta declaración."
        calls = set(row.get("calls", ()))
        targets = [f"{r['old']} ({location(r)})" for r in self.model.rows if r.get("id") in calls]
        if targets:
            files = "Llamadas resueltas · " + ", ".join(targets) + "\n" + files
        if row.get("signature"):
            files = row["signature"] + "\n" + files
        self.details.setPlainText(f"{row['old']} → {row['next']}   ·   {location(row)}\n{files}")

    def copy_table(self):
        lines = ["\t".join(self.model.columns)]
        for i in range(self.proxy.rowCount()):
            row = self.proxy.mapToSource(self.proxy.index(i, 0)).row()
            lines.append("\t".join(map(str, self.model.cells[row])))
        QApplication.clipboard().setText("\n".join(lines))


def add_report_button(window, widget, report):
    if not report.get("symbols"):
        return
    button = QPushButton(f"Ver mapa de funciones · {report.get('brand', '')} · {len(report['symbols'])}", widget)
    button.setToolTip(overview(report))
    button.clicked.connect(lambda: RenameReport(report, window).exec())
    widget.layout().addWidget(button)
