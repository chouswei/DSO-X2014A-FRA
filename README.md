# DSO-X2014A-FRA
Frequency response analysis (Bode plots) with a Keysight DSO-X 2014A oscilloscope and its built-in WaveGen

## Development

- Python 3.11+. `python -m pip install -e ".[dev]"`, then `python -m pytest -q`, `ruff check .`, `python -m mypy`.
- Optional extras: `gui` (PySide6, pyqtgraph; tests run offscreen), `package` (PyInstaller).
- The design lives on a SysMLEdge desk (`dso-x2014a-fra`); `sysml-models/` is the exported backup and is not edited by hand. See `CLAUDE.md`.
- CI runs on ubuntu and on a `windows-2025` runner. That is Windows Server and approximates Windows 11; the real Windows 11 check is a manual smoke run of the built exe.

## Packaging

One single exe holds the GUI and the command-line interface (no installer, no folder). It is built by PyInstaller from `packaging/fra.spec` (entry script `packaging/fra_entry.py`).

- Build: `python -m pip install ".[gui,package]"`, then `python -m PyInstaller --noconfirm packaging/fra.spec`. The result is `dist/fra.exe` (`dist/fra` off Windows). `fra_bench` is a separate tool and is not bundled.
- Run: `fra.exe` opens the GUI; `fra.exe cli <command>` runs the CLI (one JSON object on stdout).
- Smoke: `python packaging/smoke_exe.py dist/fra.exe` runs the exe with a scrubbed environment (PATH is System32 and System32\Wbem only, not the Windows folder itself, which holds py.exe; no Python variables, python asserted not resolvable) through `--sim --selftest`, a CLI identify and a CLI sweep on the simulator, using `packaging/smoke_settings.json`. It prints a JSON report and the exe sha256 (stderr).
- CI: `.github/workflows/package.yml` runs on `windows-2025`, only by `workflow_dispatch` or on a tag push. It builds, smokes and uploads the exe as a workflow artifact kept 7 days. It makes no release and uses no secrets; merge is not release. The opt-in build test is `FRA_BUILD_EXE=1 python -m pytest tests/package/test_t9_exe_build.py -m slow -q`.
- Windows 11 manual check (not CI; the Server runner only approximates Windows 11): run the artifact on a real Windows 11 x64 PC with Python off the PATH, start the GUI, run the smoke above, and record the Windows build number, the exe sha256 and pass or fail in the pull request.
- Provisional choices (owner decisions open): the `cli` subcommand and the command and option names (`fra.cli.PROVISIONAL_SPEC`); the JSON settings file at `%APPDATA%\fra\settings.json` (`$XDG_CONFIG_HOME/fra/settings.json` elsewhere); the `--sim` and `--selftest` switches; the exit numbers; a console exe (a console window opens beside the GUI).
