"""BodePlotView: gain (dB) and phase (deg) against log frequency, per point (FRA-UI-02, FRA-SYS-02).
Needs PySide6 and pyqtgraph (extra ``gui``)."""
from __future__ import annotations

import pyqtgraph as pg
from PySide6.QtWidgets import QVBoxLayout, QWidget

from fra.contracts import MeasurementPoint

from .plotdata import PlotData

CLIP_MARK_COLOR = "r"


class BodePlotView(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.plot_data = PlotData()
        self._layout_widget = pg.GraphicsLayoutWidget()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._layout_widget)
        gain = self._layout_widget.addPlot(row=0, col=0)
        phase = self._layout_widget.addPlot(row=1, col=0)
        gain.setLabel("left", "Gain", units="dB")
        phase.setLabel("left", "Phase", units="deg")
        phase.setLabel("bottom", "Frequency", units="Hz")
        for p in (gain, phase):
            p.setLogMode(x=True, y=False)
            p.showGrid(x=True, y=True)
        phase.setXLink(gain)
        self.plots = [gain, phase]
        self.gain_curve = gain.plot(pen="y")
        self.phase_curve = phase.plot(pen="c")
        # Clipped points get a warning mark on the gain curve.
        self.clip_marks = gain.plot(pen=None, symbol="x", symbolSize=12, symbolPen=CLIP_MARK_COLOR)

    def add_point(self, point: MeasurementPoint) -> None:
        self.plot_data.add_point(point)
        self.redraw()

    def redraw(self) -> None:
        d = self.plot_data
        self.gain_curve.setData(d.frequencies, d.gain_db)
        self.phase_curve.setData(d.frequencies, d.phase_deg)
        clipped = set(d.clipped_frequencies)
        marks = [(f, g) for f, g in zip(d.frequencies, d.gain_db) if f in clipped]
        self.clip_marks.setData([m[0] for m in marks], [m[1] for m in marks])

    def clear(self) -> None:
        self.plot_data.clear()
        self.redraw()
