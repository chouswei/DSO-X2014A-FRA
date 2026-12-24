"""GuiController: the presenter of MainWindow, Qt-free (FRA-UI-01, FRA-UI-03, FRA-EXP-05, FRA-SYS-03).

It reads the worker only through drain_status and drain_points, writes to it only through post_command, and
never does instrument I/O. The host and port reach the worker only inside the posted SweepConfig, before
requestConnect (FRA-SWP-17). The controller feeds the ResultStore from the drained points: do not also pass
that store to the worker as its PointPort, or each point is stored twice.
"""
from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

from fra import settings as settings_io
from fra.contracts import (
    ExportOutcome,
    ExportPort,
    ExportRequest,
    GuiDisplayState,
    LinkEvent,
    LinkEventKind,
    MeasurementPoint,
    OutputLoad,
    ProbeRatio,
    SweepCommand,
    SweepCommandCode,
    SweepStatus,
    WorkerFacade,
)
from fra.settings import Settings
from fra.store import ResultStore

from .display import display_state_for, export_allowed
from .plotdata import PlotData

# PROVISIONAL: the owner decision MainWindow.responseBound (GUI unresponsive bound) is open.
POLL_INTERVAL_MS = 50
# PROVISIONAL: seconds the GUI waits for the worker on exit (worker bound safeStopTime is open).
SHUTDOWN_TIMEOUT_S = 5.0

#: The setup fields the GUI edits, keyed by Settings field name (FRA-SWP-20, FRA-SWP-17).
SETUP_FIELDS = (
    "startFrequency", "stopFrequency", "pointsPerDecade", "amplitude", "offset", "outputLoad",
    "inputChannel", "outputChannel", "inputProbe", "outputProbe", "settleTime", "averages", "autoScale",
    "host", "tcpPort",
)
_ENUMS: dict[str, type[OutputLoad] | type[ProbeRatio]] = {
    "outputLoad": OutputLoad, "inputProbe": ProbeRatio, "outputProbe": ProbeRatio}


class GuiController:
    def __init__(self, facade: WorkerFacade, *, store: ResultStore, exporter: ExportPort, settings: Settings,
                 settings_path: Path | str | None = None) -> None:
        self._facade = facade
        self._store = store
        self.exporter = exporter
        self._settings = settings
        self._settings_path = settings_path
        self._state = GuiDisplayState.disconnected
        self._status_text = ""
        self._warnings: list[str] = []
        self._closed = False
        self.plot_data = PlotData()

    # --- read side ----------------------------------------------------------------------------------
    @property
    def display_state(self) -> GuiDisplayState:
        return self._state

    @property
    def status_text(self) -> str:
        return self._status_text

    @property
    def warnings(self) -> list[str]:
        return self._warnings

    @property
    def setup_values(self) -> dict[str, Any]:
        return {name: getattr(self._settings, name) for name in SETUP_FIELDS}

    # --- commands -----------------------------------------------------------------------------------
    def connect(self) -> None:
        """FRA-SWP-17: post the setup (host and port inside it), then requestConnect."""
        try:
            config = self._settings.to_sweep_config()
        except ValueError as exc:
            self._status_text = f"setup refused: {exc}"
            return
        self._facade.post_command(config)
        self._facade.post_command(SweepCommand(code=SweepCommandCode.requestConnect))

    def start(self) -> None:
        self._facade.post_command(SweepCommand(code=SweepCommandCode.requestStart))

    def stop(self) -> None:
        self._facade.post_command(SweepCommand(code=SweepCommandCode.requestStop))

    def configure(self) -> None:
        """ConfigureRequested, the GUI's own event: done goes back to idle."""
        if self._state is GuiDisplayState.done:
            self._state = GuiDisplayState.idle

    def poll(self) -> None:
        """One drain of status events and one of points: the only way the controller reads the worker."""
        for event in self._facade.drain_status():
            self._on_event(event)
        for point in self._facade.drain_points():
            self._on_point(point)

    def close(self) -> None:
        """AppExitRequested: shut the worker down once, drain once more, leave for disconnected."""
        if self._closed:
            return
        self._closed = True
        ended = self._facade.shutdown(SHUTDOWN_TIMEOUT_S)
        self.poll()
        self._state = GuiDisplayState.disconnected
        if not ended:
            self._status_text = "worker did not stop in time; output state unknown"

    def export(self, path: Path | str, *, overwrite: bool = False) -> ExportOutcome | None:
        """FRA-EXP-05: only in disconnected, idle and done. Refusals are shown; None: state refused."""
        if not export_allowed(self._state):
            self._status_text = f"export refused: not possible while {self._state.value}"
            return None
        reply = self.exporter.export(ExportRequest(path=str(path), overwriteConfirmed=overwrite))
        outcome = reply.result
        extra = getattr(reply, "detail", None)
        detail = f": {extra}" if extra else ""
        self._status_text = f"export {outcome.value}{detail}"
        return outcome

    # --- setup --------------------------------------------------------------------------------------
    def set_setup(self, name: str, value: Any) -> None:
        if name not in SETUP_FIELDS:
            raise KeyError(name)
        if name in _ENUMS and isinstance(value, str):
            value = _ENUMS[name][value.rsplit(".", 1)[-1]]
        setattr(self._settings, name, value)

    def save_setup(self) -> None:
        try:
            settings_io.save(self._settings, self._settings_path)
        except OSError as exc:
            self._status_text = f"settings not saved: {exc}"
            return
        self._status_text = "settings saved"

    def load_setup(self) -> None:
        try:
            loaded = settings_io.load(self._settings_path)
        except (ValueError, OSError) as exc:  # ValueError covers bad JSON and every settings rule
            self._status_text = f"settings not loaded: {exc}"
            return
        for f in dataclasses.fields(Settings):
            setattr(self._settings, f.name, getattr(loaded, f.name))
        self._status_text = "settings loaded"

    # --- events -------------------------------------------------------------------------------------
    def _on_event(self, event: SweepStatus | LinkEvent) -> None:
        if isinstance(event, SweepStatus):
            self._state = display_state_for(event.stateName)
            self._status_text = self._state.value
            if event.outputStateUnknown:
                self._status_text += " (output state unknown)"
            if event.lastWarning is not None:
                text = str(getattr(event.lastWarning, "value", event.lastWarning))
                if not self._warnings or self._warnings[-1] != text:
                    self._warnings.append(text)
                self._status_text += f" [warning: {text}]"
            return
        detail = f": {event.detail}" if event.detail else ""
        if event.kind is LinkEventKind.connected:
            self._status_text = f"connected: {event.identification or ''}".rstrip()
        else:
            self._status_text = f"link {event.kind.value}{detail}"
        if event.kind is LinkEventKind.error and event.detail:
            self._status_text = event.detail

    def _on_point(self, point: MeasurementPoint) -> None:
        self._store.on_point(point)
        self.plot_data.add_point(point)
