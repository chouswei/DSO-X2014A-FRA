"""The fail table of the sweep engine (FRA-SWP-09): one response per SweepFault."""

from __future__ import annotations

import enum
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from fra.contracts import SweepFault


class SweepResponse(enum.Enum):
    """The desk enum def SweepResponse."""

    goToFailedState = "goToFailedState"
    stopAndOutputOff = "stopAndOutputOff"
    retryPoint = "retryPoint"
    reportOnly = "reportOnly"
    stayAndRefuse = "stayAndRefuse"


@dataclass(frozen=True, kw_only=True)
class FailureMode:
    fault: SweepFault
    response: SweepResponse
    outputOffFirst: bool


def _row(fault: SweepFault, response: SweepResponse, off_first: bool) -> tuple[SweepFault, FailureMode]:
    return fault, FailureMode(fault=fault, response=response, outputOffFirst=off_first)


_R = SweepResponse
FAIL_TABLE: Mapping[SweepFault, FailureMode] = MappingProxyType(dict([
    _row(SweepFault.startRefused, _R.stayAndRefuse, False),
    _row(SweepFault.connectFailed, _R.goToFailedState, False),
    _row(SweepFault.linkError, _R.stopAndOutputOff, True),
    _row(SweepFault.instrumentDisconnected, _R.stopAndOutputOff, True),
    _row(SweepFault.acquisitionFailed, _R.retryPoint, False),
    _row(SweepFault.clipping, _R.reportOnly, False),
    _row(SweepFault.samplingRefused, _R.reportOnly, False),
    _row(SweepFault.retryLimitReached, _R.stopAndOutputOff, True),
    _row(SweepFault.commandTimeout, _R.stopAndOutputOff, True),
    _row(SweepFault.pointTimeout, _R.stopAndOutputOff, True),
]))
