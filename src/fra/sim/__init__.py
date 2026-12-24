"""fra.sim: the simulated DSO-X 2014A, its WaveGen and a device under test.

Pure standard library. The command spellings come from fra.contracts.scpi_table.
"""
from fra.sim.duts import LinearDut, RcDut, ThroughDut
from fra.sim.instrument import SimInstrument, WaveGenState, running_sim

__all__ = ["LinearDut", "RcDut", "SimInstrument", "ThroughDut", "WaveGenState", "running_sim"]
