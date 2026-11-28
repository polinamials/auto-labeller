import argparse
import importlib.util
import os
from pathlib import Path
import sys


def create_app(argv=None, backend=None):
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle
    from .backend import Backend

    if QQuickStyle.name() != "Material":
        QQuickStyle.setStyle("Material")
    app = QGuiApplication.instance() or QGuiApplication(argv or sys.argv)
    app.setOrganizationName("DatasetAutoLabeller")
    app.setApplicationName("DatasetAutoLabeller")
    app.setApplicationDisplayName("Dataset Auto-Labeler")
    backend = backend or Backend()
    engine = QQmlApplicationEngine()
    backend.setParent(engine)
    engine.rootContext().setContextProperty("backend", backend)
    engine.load(QUrl.fromLocalFile(str(Path(__file__).parent / "qml" / "Main.qml")))
    if not engine.rootObjects():
        raise RuntimeError("QML failed to load")
    return app, engine, backend


def main():
    from .qt_environment import restart_with_bundled_qt
    restart_with_bundled_qt()
    import faulthandler
    if sys.stderr is not None:
        faulthandler.enable()
    parser = argparse.ArgumentParser()
    parser.add_argument("--quit-after", type=float, help="Quit after N seconds (launch verification)")
    args = parser.parse_args()
    # The install check imports SAM 3 before Qt. Match that order here, rather
    # than first loading Triton's native extension from the labeling QThread.
    # Keep collection/review usable for base installs without the SAM extra.
    stub = (os.environ.get("AUTO_LABELER_INFERENCE") or os.environ.get("SCREW_INFERENCE")) == "stub"
    if not stub and all(importlib.util.find_spec(name) is not None for name in ("torch", "transformers")):
        from .inference import load_sam3_dependencies
        load_sam3_dependencies()
    from PySide6.QtCore import QTimer

    app, engine, backend = create_app()
    if args.quit_after:
        def stop():
            if backend.state["busy"]:
                QTimer.singleShot(100, stop)
            else:
                app.quit()
        QTimer.singleShot(int(args.quit_after*1000), stop)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
