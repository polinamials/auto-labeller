"""Keep inherited Qt SDK paths out of the wheel-based application's runtime.

Only the child process environment changes. CUDA and other non-Qt library
directories, display settings, and the user's shell environment are preserved.
This module must remain usable without importing PySide6 or other dependencies.
"""
import os
from pathlib import Path
import re
import sys


def clean_qt_environment(environment=None):
    environment = dict(os.environ if environment is None else environment)
    for name in ("QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH", "QML_IMPORT_PATH", "QML2_IMPORT_PATH"):
        environment.pop(name, None)
    if sys.platform == "linux":
        if "LD_LIBRARY_PATH" in environment:
            paths = environment["LD_LIBRARY_PATH"].split(os.pathsep)
            # Inspect contents rather than matching '/opt/Qt': SDKs can live
            # anywhere, while CUDA paths must remain available to PyTorch.
            paths = [path for path in paths if not _contains_qt_libraries(path)]
            if paths:
                environment["LD_LIBRARY_PATH"] = os.pathsep.join(paths)
            else:
                environment.pop("LD_LIBRARY_PATH", None)
        if "LD_PRELOAD" in environment:
            libraries = re.split(r"[\s:]+", environment["LD_PRELOAD"])
            libraries = [library for library in libraries
                         if library and not Path(library).name.startswith(("libQt5", "libQt6"))]
            if libraries:
                environment["LD_PRELOAD"] = " ".join(libraries)
            else:
                environment.pop("LD_PRELOAD", None)
    return environment


def _contains_qt_libraries(path):
    try:
        return any(Path(path or ".").glob("libQt[56]*.so*"))
    except OSError:
        return False


def restart_with_bundled_qt():
    """Restart a CLI before native imports: the ELF loader reads paths at startup."""
    environment = clean_qt_environment()
    if environment != dict(os.environ):
        print("Using bundled Qt; isolating inherited Qt SDK paths for this process.", file=sys.stderr)
        # Preserve -m, console entry points, interpreter flags, and app arguments.
        os.execve(sys.executable, [sys.executable, *sys.orig_argv[1:]], environment)
