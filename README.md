# DSO-X2014A-FRA
Frequency response analysis (Bode plots) with a Keysight DSO-X 2014A oscilloscope and its built-in WaveGen

## Development

- Python 3.11+. `python -m pip install -e ".[dev]"`, then `python -m pytest -q`, `ruff check .`, `python -m mypy`.
- Optional extras: `gui` (PySide6, pyqtgraph; tests run offscreen), `package` (PyInstaller).
- The design lives on a SysMLEdge desk (`dso-x2014a-fra`); `sysml-models/` is the exported backup and is not edited by hand. See `CLAUDE.md`.
- CI runs on ubuntu and on a `windows-2025` runner. That is Windows Server and approximates Windows 11; the real Windows 11 check is a manual smoke run of the built exe.
