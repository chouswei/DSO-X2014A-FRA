"""The desktop GUI (Software::MainWindow, FRA-UI-01..03, FRA-EXP-05, FRA-SYS-02, FRA-SYS-03).

The GUI runs on the GUI thread only. It never does instrument I/O and never sleeps: it talks to the
measurement worker through the WorkerFacade (post_command, drain_status, drain_points, shutdown) and nothing
else. The sweep worker owns the link on its own thread.

Qt-free logic (display, plotdata, controller) imports without PySide6. The Qt layer (plot, window) needs the
extra ``gui`` (PySide6, pyqtgraph) and is imported only by the code that builds the window.
"""
