"""The display state of the GUI follows the sweep controller (FRA-UI-01); it adds no state machine."""
from __future__ import annotations

from fra.contracts import GuiDisplayState, SweepStateName

_MAPPING = {
    SweepStateName.idle: GuiDisplayState.disconnected,
    SweepStateName.failed: GuiDisplayState.disconnected,
    SweepStateName.connecting: GuiDisplayState.connecting,
    SweepStateName.ready: GuiDisplayState.idle,
    SweepStateName.sweeping: GuiDisplayState.sweeping,
    SweepStateName.complete: GuiDisplayState.done,
}


def display_state_for(state: SweepStateName) -> GuiDisplayState:
    """MainWindow.displayState for a controller state (desk mapping)."""
    return _MAPPING[state]


def export_allowed(state: GuiDisplayState) -> bool:
    """FRA-EXP-05: export is possible in disconnected, idle and done."""
    return state in (GuiDisplayState.disconnected, GuiDisplayState.idle, GuiDisplayState.done)


def stop_enabled(state: GuiDisplayState) -> bool:
    """FRA-UI-03: Stop is available for as long as a sweep is running, and only then."""
    return state is GuiDisplayState.sweeping


def connect_enabled(state: GuiDisplayState) -> bool:
    """A new connect works from disconnected (idle and failed controller states alike)."""
    return state is GuiDisplayState.disconnected


def start_enabled(state: GuiDisplayState) -> bool:
    """PROVISIONAL: Start is offered unless a sweep or a connect is in progress. The worker refuses a start
    from a state that cannot run one with an error event, which the status line shows."""
    return state not in (GuiDisplayState.sweeping, GuiDisplayState.connecting)
