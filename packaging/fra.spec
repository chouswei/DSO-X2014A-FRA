# PyInstaller spec: ONE FILE (GUI and CLI in one exe, no installer, no folder).
# Build from the repo root: pyinstaller --noconfirm packaging/fra.spec   (output: dist/fra or dist/fra.exe)
# PROVISIONAL: console=True so the CLI can write its one JSON object to stdout (a windowed exe has no stdout
# on Windows); the console window beside the GUI is the accepted price. The owner may choose two exes later.
from PyInstaller.utils.hooks import collect_submodules

hidden = ["PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets", "pyqtgraph"]
hidden += collect_submodules("pyqtgraph") + collect_submodules("fra")

a = Analysis(
    ["fra_entry.py"],
    pathex=["../src"],
    binaries=[],
    datas=[],
    hiddenimports=hidden,
    hookspath=[],
    runtime_hooks=[],
    excludes=["fra_bench", "tkinter"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="fra",
    debug=False,
    strip=False,
    upx=False,
    console=True,
)
