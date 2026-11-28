#!/usr/bin/env python3
"""Create/reuse a local venv and install one explicit PyTorch runtime profile.

This bootstrap uses only the Python standard library. It never removes a venv,
installs a driver, or changes the system Python environment.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import platform
import shlex
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from auto_labeller.qt_environment import clean_qt_environment

PROFILES = {"cuda13": "13.2", "cuda12": "12.6", "cpu": None}


def python_path(directory):
    return directory / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def command_text(command):
    arguments = [str(arg) for arg in command]
    return subprocess.list2cmdline(arguments) if os.name == "nt" else shlex.join(arguments)


def run(command, dry_run=False):
    print("+ " + command_text(command), flush=True)
    if not dry_run:
        subprocess.run([str(arg) for arg in command], cwd=ROOT, check=True, env=clean_qt_environment())


def inspect_environment(python):
    source = '''
import importlib.util, json, sys
info = {"python": list(sys.version_info[:2]), "torch_present": False}
if importlib.util.find_spec("torch") is not None:
    import torch
    info.update(torch_present=True, cuda=torch.version.cuda, torch=torch.__version__)
print(json.dumps(info))
'''
    result = subprocess.run([str(python), "-c", source], text=True, capture_output=True, check=True,
                            env=clean_qt_environment())
    return json.loads(result.stdout)


def validate_existing(info, profile):
    if tuple(info["python"]) != sys.version_info[:2]:
        raise ValueError("The existing venv uses a different Python version. Run its interpreter, or choose a new --venv directory.")
    expected = PROFILES[profile]
    if info["torch_present"] and info["cuda"] != expected:
        actual = "CPU" if info["cuda"] is None else f"CUDA {info['cuda']}"
        desired = "CPU" if expected is None else f"CUDA {expected}"
        raise ValueError(f"This venv already contains {actual} PyTorch; requested {desired}. "
                         f"Choose a separate environment, e.g. --venv .venv-{profile}. The existing venv was not modified.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=PROFILES, help="CUDA 13.2, CUDA 12.6, or CPU")
    parser.add_argument("--venv", type=Path, default=Path(".venv"), help="Environment directory, relative to the project (default: .venv)")
    parser.add_argument("--with-tests", action="store_true", help="Also install pytest and pytest-qt")
    parser.add_argument("--dry-run", action="store_true", help="Print the install plan without creating or changing anything")
    args = parser.parse_args(argv)
    if sys.implementation.name != "cpython" or not (3, 11) <= sys.version_info[:2] <= (3, 14):
        parser.error("Use standard CPython 3.11–3.14 (3.12 or 3.13 recommended for a new target machine).")
    if sys.platform not in ("linux", "win32") or platform.machine().lower() not in ("x86_64", "amd64"):
        parser.error("These pinned profiles target Linux / Windows x86-64.")
    if sys.platform == "linux":
        libc, version = platform.libc_ver()
        if libc != "glibc" or tuple(map(int, version.split(".")[:2])) < (2, 34):
            parser.error("The pinned PySide6 Linux wheels require glibc 2.34 or newer (e.g. Ubuntu 22.04+).")
    if sysconfig_is_free_threaded():
        parser.error("Use a standard GIL-enabled Python build; free-threaded Qt builds are not covered by these profiles.")
    directory = args.venv.expanduser()
    if not directory.is_absolute():
        directory = ROOT / directory
    directory = directory.resolve()
    python = python_path(directory)
    try:
        if directory.exists() and not (directory / "pyvenv.cfg").is_file():
            raise ValueError(f"{directory} exists but is not a virtual environment. Choose a new --venv directory.")
        if directory.exists() and not args.dry_run:
            if not python.exists():
                raise ValueError(f"The venv at {directory} has no Python executable; choose a new --venv directory.")
            validate_existing(inspect_environment(python), args.profile)
        if not directory.exists():
            print(f"Create virtual environment: {directory}", flush=True)
            if not args.dry_run:
                venv.EnvBuilder(with_pip=True).create(directory)
        run([python, "-m", "pip", "install", "--upgrade", "pip", "setuptools>=77.0.3", "wheel"], args.dry_run)
        # Separate pip calls keep the specialized PyTorch index from affecting
        # application packages; an --extra-index-url fallback could mix runtimes.
        run([python, "-m", "pip", "install", "--only-binary=:all:", "-r", ROOT / "requirements" / f"torch-{args.profile}.txt"], args.dry_run)
        command = [python, "-m", "pip", "install", "--only-binary=:all:", "-r", ROOT / "requirements.txt"]
        if args.with_tests:
            command += ["-r", ROOT / "requirements" / "dev.txt"]
        run(command, args.dry_run)
        run([python, "-m", "pip", "install", "--no-deps", "--no-build-isolation", "-e", ROOT], args.dry_run)
        run([python, "-m", "pip", "check"], args.dry_run)
        run([python, ROOT / "scripts" / "check_install.py", args.profile], args.dry_run)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"Installation failed: {error}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as error:
        if error.stderr:
            print(error.stderr, file=sys.stderr)
        print(f"Step failed (exit {error.returncode}). Fix the reported problem and rerun; no environment was deleted.", file=sys.stderr)
        return error.returncode
    print("\nPlan complete." if args.dry_run else "\nInstallation and dependency checks passed.")
    print(("Launch (cmd.exe): " if os.name == "nt" else "Launch: ") + command_text([python, "-m", "auto_labeller.app"]))
    hf = python.parent / ("hf.exe" if os.name == "nt" else "hf")
    print("For model access, run: " + command_text([hf, "auth", "login"]))
    return 0


def sysconfig_is_free_threaded():
    import sysconfig
    return bool(sysconfig.get_config_var("Py_GIL_DISABLED"))


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
