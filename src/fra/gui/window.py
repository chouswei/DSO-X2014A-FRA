"""MainWindow: settings, connect, start, stop, plot and export on the GUI thread (FRA-UI-01..03, FRA-EXP-05).
It talks to the GuiController only. A QTimer drives controller.poll. Needs PySide6."""
from __future__ import annotations

import enum
from typing import Any

from PySide6.QtCore import QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from fra.contracts import ExportOutcome, OutputLoad, ProbeRatio

from .controller import POLL_INTERVAL_MS, SETUP_FIELDS, GuiController
from .display import connect_enabled, export_allowed, start_enabled, stop_enabled
from .plot import BodePlotView

_INT_FIELDS = {"pointsPerDecade", "inputChannel", "outputChannel", "averages", "tcpPort"}
_FLOAT_FIELDS = {"startFrequency", "stopFrequency", "amplitude", "offset", "settleTime"}
_ENUM_FIELDS: dict[str, type[enum.Enum]] = {
    "outputLoad": OutputLoad, "inputProbe": ProbeRatio, "outputProbe": ProbeRatio}
_UNSET = "(unset)"


class MainWindow(QMainWindow):
    def __init__(self, controller: GuiController) -> None:
        super().__init__()
        self.controller = controller
        self.setWindowTitle("FRA")
        self.setup_editors: dict[str, QWidget] = {}
        self.plot_view = BodePlotView()
        self.plot_view.plot_data = controller.plot_data  # one PlotData: the controller's
        self._drawn = 0

        form = QFormLayout()
        for name in SETUP_FIELDS:
            editor = self._make_editor(name)
            self.setup_editors[name] = editor
            form.addRow(name, editor)
        self.connect_button = QPushButton("Connect")
        self.start_button = QPushButton("Start")
        self.stop_button = QPushButton("Stop")
        self.export_button = QPushButton("Export CSV")
        self.save_button = QPushButton("Save settings")
        self.load_button = QPushButton("Load settings")
        self.status_label = QLabel("")
        buttons = QHBoxLayout()
        for b in (self.connect_button, self.start_button, self.stop_button, self.export_button):
            buttons.addWidget(b)
        side = QVBoxLayout()
        side.addLayout(form)
        side.addWidget(self.save_button)
        side.addWidget(self.load_button)
        side.addStretch(1)
        body = QHBoxLayout()
        body.addLayout(side)
        body.addWidget(self.plot_view, 1)
        root = QVBoxLayout()
        root.addLayout(body, 1)
        root.addLayout(buttons)
        root.addWidget(self.status_label)
        central = QWidget()
        central.setLayout(root)
        self.setCentralWidget(central)

        self.connect_button.clicked.connect(self._on_connect)
        self.start_button.clicked.connect(self._on_start)
        self.stop_button.clicked.connect(self._on_stop)
        self.export_button.clicked.connect(self._on_export)
        self.save_button.clicked.connect(self._on_save)
        self.load_button.clicked.connect(self._on_load)

        self.timer = QTimer(self)
        self.timer.setInterval(POLL_INTERVAL_MS)
        self.timer.timeout.connect(self.poll)
        self.timer.start()
        self._show_editors()
        self._refresh()

    # --- editors ------------------------------------------------------------------------------------
    def _make_editor(self, name: str) -> QWidget:
        if name in _ENUM_FIELDS:
            box = QComboBox()
            box.addItem(_UNSET, None)
            for member in _ENUM_FIELDS[name]:
                box.addItem(member.name, member)
            box.currentIndexChanged.connect(lambda _i, n=name: self._commit(n))
            return box
        if name == "autoScale":
            box = QComboBox()
            box.addItem(_UNSET, None)
            box.addItem("on", True)
            box.addItem("off", False)
            box.currentIndexChanged.connect(lambda _i, n=name: self._commit(n))
            return box
        line = QLineEdit()
        line.editingFinished.connect(lambda n=name: self._commit(n))
        return line

    def _read_editor(self, name: str) -> Any:
        editor = self.setup_editors[name]
        if isinstance(editor, QComboBox):
            return editor.currentData()
        assert isinstance(editor, QLineEdit)
        text = editor.text().strip()
        if not text:
            return None
        if name in _INT_FIELDS:
            return int(text)
        if name in _FLOAT_FIELDS:
            return float(text)
        return text

    def _commit(self, name: str) -> bool:
        try:
            self.controller.set_setup(name, self._read_editor(name))
        except ValueError as exc:
            self.status_label.setText(f"{name}: not a valid value ({exc})")
            return False
        return True

    def _commit_all(self) -> bool:
        return all([self._commit(n) for n in SETUP_FIELDS])

    def _show_editors(self) -> None:
        for name, value in self.controller.setup_values.items():
            editor = self.setup_editors[name]
            if isinstance(editor, QComboBox):
                editor.blockSignals(True)
                editor.setCurrentIndex(max(0, editor.findData(value)))
                editor.blockSignals(False)
            elif isinstance(editor, QLineEdit):
                editor.setText("" if value is None else str(value))

    def set_setup_value(self, name: str, value: Any) -> None:
        self.controller.set_setup(name, value)
        self._show_editors()

    # --- buttons ------------------------------------------------------------------------------------
    def _on_connect(self) -> None:
        if self._commit_all():
            self.controller.connect()
        self._refresh()

    def _on_start(self) -> None:
        self.controller.start()
        self._refresh()

    def _on_stop(self) -> None:
        self.controller.stop()
        self._refresh()

    def _on_export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export CSV", "", "CSV (*.csv)",
                                              options=QFileDialog.Option.DontConfirmOverwrite)
        if not path:
            return
        outcome = self.controller.export(path)
        if outcome is ExportOutcome.refusedFileExists:
            answer = QMessageBox.question(self, "Export CSV", "The file exists. Overwrite it?")
            if answer == QMessageBox.StandardButton.Yes:
                self.controller.export(path, overwrite=True)
        self._refresh()

    def _on_save(self) -> None:
        if self._commit_all():
            self.controller.save_setup()
        self._refresh()

    def _on_load(self) -> None:
        self.controller.load_setup()
        self._show_editors()
        self._refresh()

    # --- poll and state -----------------------------------------------------------------------------
    def poll(self) -> None:
        self.controller.poll()
        self.plot_view.redraw()
        self._refresh()

    def _refresh(self) -> None:
        state = self.controller.display_state
        self.connect_button.setEnabled(connect_enabled(state))
        self.start_button.setEnabled(start_enabled(state))
        self.stop_button.setEnabled(stop_enabled(state))
        self.export_button.setEnabled(export_allowed(state))
        text = self.controller.status_text
        self.status_label.setText(f"{state.value}: {text}" if text else state.value)

    def closeEvent(self, event: QCloseEvent) -> None:
        self.timer.stop()
        self.controller.close()
        super().closeEvent(event)
