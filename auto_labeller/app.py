import argparse
from pathlib import Path
import sys

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle

from .backend import Backend


def create_app(argv=None, backend=None):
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
    parser = argparse.ArgumentParser()
    parser.add_argument("--quit-after", type=float, help="Quit after N seconds (launch verification)")
    args = parser.parse_args()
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
