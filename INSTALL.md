# Installation

Use the bootstrap installer from a checkout of this repository. It creates `.venv`, installs the selected PyTorch build, installs the shared application requirements and the app, then checks package versions, SAM 3 imports, a tensor kernel, and headless QML startup. CUDA profiles require the GPU check to succeed; they do not silently fall back to CPU.

## Quick start

On this CUDA 13 machine:

```sh
python3 scripts/install.py cuda13
.venv/bin/python -m auto_labeller.app
```

On the CUDA 12 target machine:

```sh
python3 scripts/install.py cuda12
.venv/bin/python -m auto_labeller.app
```

Copy the project source to the target and recreate the environment there; do not copy `.venv` between machines.

Run the installer with the Python interpreter you want the environment to use, for example `python3.12 scripts/install.py cuda12`. These profiles support standard, GIL-enabled **CPython 3.11–3.14**, on **Linux or Windows x86-64**. Python 3.12 or 3.13 is a good choice for a new target installation. The Linux wheels require **glibc 2.34+**, for example Ubuntu 22.04 or later. The script does not install Python, drivers, or OS packages.

For Windows PowerShell:

```powershell
py -3.12 scripts/install.py cuda12
.\.venv\Scripts\python.exe -m auto_labeller.app
```

## Runtime profiles

| Installer argument | Runtime | torch | torchvision | Package index |
| --- | --- | --- | --- | --- |
| `cuda13` | CUDA 13.2 | 2.15.0 | 0.29.2 | `https://download.pytorch.org/whl/cu132` |
| `cuda12` | CUDA 12.6 | 2.14.1 | 0.29.1 | `https://download.pytorch.org/whl/cu126` |
| `cpu` | CPU only | 2.14.1 | 0.29.1 | `https://download.pytorch.org/whl/cpu` |

The CUDA 13 profile uses the versions already verified with live SAM 3 on this machine. The CUDA 12 pair is published in the [official PyTorch installation matrix](https://pytorch.org/get-started/previous-versions/); wheel availability is also checked directly against the official indexes.

PyTorch wheels supply their runtime libraries; you do not need to install a separate CUDA toolkit or match `nvcc` to the chosen wheel. You **do** need a compatible NVIDIA driver and GPU. The CUDA version displayed by `nvidia-smi` is a driver capability, rather than the runtime installed into this venv. NVIDIA documents CUDA 13.x compatibility from driver family 580 and CUDA 12.x from family 525, subject to [minor-version compatibility limitations](https://docs.nvidia.com/deploy/cuda-compatibility/minor-version-compatibility.html). Use a current driver supported by the target GPU; the install check tests actual kernel execution, not just `torch.cuda.is_available()`.

`cuda12` deliberately selects **12.6**, not every historical CUDA 12 minor release. It can also be tested on a machine with a compatible newer CUDA 13 driver. A host with a driver or GPU unsupported by the selected wheel must use a compatible driver/build before CUDA inference can run.

## Existing environments and optional tests

The installer reuses a compatible `.venv` without deleting it. It rejects an existing environment with a different Python version or a different PyTorch CUDA runtime **before modifying it**. To keep two installations side by side:

```sh
python3 scripts/install.py cuda12 --venv .venv-cuda12
.venv-cuda12/bin/python -m auto_labeller.app
```

Preview the plan without creating or modifying any environment:

```sh
python3 scripts/install.py cuda13 --dry-run
```

Dry run prints the plan without probing an existing runtime or checking GPU access; the real run performs those checks.

Install the test dependencies too:

```sh
python3 scripts/install.py cuda13 --with-tests
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q
```

For CPU inference, use `python3 scripts/install.py cpu` in a fresh environment. CPU and CUDA installations should use separate environment directories when kept on the same machine.

## Requirements files and manual installation

- [requirements.txt](requirements.txt): pinned shared app/SAM dependencies.
- [requirements/torch-cuda13.txt](requirements/torch-cuda13.txt): CUDA 13.2 torch/torchvision pair and index.
- [requirements/torch-cuda12.txt](requirements/torch-cuda12.txt): CUDA 12.6 pair and index.
- [requirements/torch-cpu.txt](requirements/torch-cpu.txt): CPU pair and index.
- [requirements/dev.txt](requirements/dev.txt): optional pytest dependencies.

Direct application dependencies are pinned. Transitive dependencies resolve to compatible wheels for the selected Python/platform; this is not a platform-independent, hashed lockfile. The `sam` extra in `pyproject.toml` remains available for custom setups, while the installer is the supported way to select a specific CUDA runtime.

Manual CUDA 12 installation into a **fresh** environment:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip 'setuptools>=77.0.3' wheel
.venv/bin/python -m pip install --only-binary=:all: -r requirements/torch-cuda12.txt
.venv/bin/python -m pip install --only-binary=:all: -r requirements.txt
.venv/bin/python -m pip install --no-deps --no-build-isolation -e .
.venv/bin/python -m pip check
.venv/bin/python scripts/check_install.py cuda12
```

For CUDA 13 or CPU, substitute the corresponding torch requirements file and check argument. Keep the torch and application requirements in **separate pip calls**: pip index options apply to the entire invocation. Do not combine the specialized PyTorch index with application packages or use an extra index as a runtime selector.

## Linux system libraries

On Ubuntu/Debian, Python's venv module and Qt's native display plugins may need OS packages. For Python 3.12 on Ubuntu 24.04, an example is:

```sh
sudo apt install python3.12-venv libgl1 libegl1 libopengl0 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 libxcb-keysyms1 libxcb-xinerama0
```

Use the `-venv` package matching your Python version. The installer does not run `sudo`. The headless QML dependency check verifies the app's Python/QML installation; launch the app normally to verify the target desktop's Wayland/X11 setup. In containers or restricted sessions, CUDA may require explicit GPU access even with a healthy host driver.

## Custom Qt SDK installations on Linux

An error such as `/opt/Qt/6.9.3/gcc_64/lib/libQt6DBus.so.6: undefined symbol ... Qt_6_PRIVATE_API`
means the process is mixing an external Qt SDK with the Qt libraries bundled in
PySide6. Keep the SDK installed, but launch this app with its bundled Qt libraries.
Activating a venv alone does not clear inherited native library search paths.

The installer, `scripts/check_install.py`, and both app entry points now isolate
inherited Qt paths before loading native modules. On Linux they remove directories
containing `libQt5*.so*` or `libQt6*.so*` from `LD_LIBRARY_PATH`, remove Qt entries
from `LD_PRELOAD`, and clear Qt plugin/QML search overrides for the child process.
Non-Qt library directories (including CUDA), display settings, and the parent
shell environment are preserved. The launcher restarts Python when needed because
changing `LD_LIBRARY_PATH` after process startup is too late for the native loader.

For an older checkout, use this process-local workaround from the repository root:

```sh
env -u LD_LIBRARY_PATH -u LD_PRELOAD \
    -u QT_PLUGIN_PATH -u QT_QPA_PLATFORM_PLUGIN_PATH \
    -u QML_IMPORT_PATH -u QML2_IMPORT_PATH \
    .venv/bin/python scripts/check_install.py cuda12

env -u LD_LIBRARY_PATH -u LD_PRELOAD \
    -u QT_PLUGIN_PATH -u QT_QPA_PLATFORM_PLUGIN_PATH \
    -u QML_IMPORT_PATH -u QML2_IMPORT_PATH \
    .venv/bin/python -m auto_labeller.app
```

This temporary workaround clears the full library overrides for those commands;
the updated launcher filters only Qt library entries so custom CUDA paths remain
available. Qt also [advises against system-wide `QT_PLUGIN_PATH` exports](https://doc.qt.io/qt-6/deployment-plugins.html).

## Diagnosing a crash while loading SAM 3

The installation check imports SAM 3 and runs a small CUDA kernel; it does not
download or load model weights. Passing it does not establish that a full SAM 3
prediction works on the target. A segmentation fault needs a crash traceback;
an authentication error normally raises a Python exception instead.

From the same terminal with the Qt environment corrected, capture an app crash:

```sh
.venv/bin/python -X faulthandler -u -m auto_labeller.app 2>sam3-crash.log
```

Click Auto-label and inspect `sam3-crash.log`. New launches enable fault handling
automatically and print separate SAM 3 loading and prediction stages to stderr.
Python's [`faulthandler`](https://docs.python.org/3/library/faulthandler.html)
prints thread tracebacks for fatal native signals, including segmentation faults.

To test the actual model outside Qt, without modifying a dataset:

```sh
.venv/bin/python -X faulthandler -u scripts/check_sam3.py --device cuda >sam3-check.log 2>&1
```

This uses the normal Hugging Face login/cache and may download the weights. It
loads the same `Sam3` wrapper as the app and predicts on a synthetic image. Use
`--image /path/to/image.jpg --prompt "object description"` to check a real image.
Zero detections on the synthetic image are a valid result. If this crashes too,
the failure also occurs without Qt. If it passes, compare the app traceback and
the reported stage; a passing standalone run does not prove that the threaded
GUI inference path works.

Keep the first traceback before trying workarounds. If it locates the crash in
Hugging Face's Xet download code, test a separate run with `HF_HUB_DISABLE_XET=1`
(see [Hugging Face environment variables](https://huggingface.co/docs/huggingface_hub/en/package_reference/environment_variables)).
Do not change CUDA or torch versions based solely on a segmentation fault.

If the traceback stops in `triton/knobs.py` while importing
`triton._C.libtriton` through Transformers inside `Worker.run`, the failure is
during native dependency import, before processor/weight loading. The app now
imports PyTorch and the SAM 3 classes on the main thread **before importing Qt**.
Workers reuse those imports; model weights and predictions still load/run in the
background. This adds dependency import time to startup but does not download
weights at startup. Stub mode skips these imports, and base installations without
torch/Transformers can still open the collection/review UI.

For an older checkout, try the same import order directly, from the terminal
where the Qt environment is already corrected:

```sh
.venv/bin/python -X faulthandler -u -c 'from transformers import Sam3Model, Sam3Processor; from auto_labeller.app import main; raise SystemExit(main())'
```

To verify real inference through the Qt worker after updating the source:

```sh
.venv/bin/python -X faulthandler -u scripts/check_sam3.py --device cuda --qt-worker
```

The diagnostic loads the actual model in a worker while the QML window/event loop
is running, checks that the event loop responds, and prints a result. It does not
modify datasets. A regression test also checks, in a fresh interpreter, that SAM 3
is imported before Qt and the worker reuses the initialized dependencies. These
checks do not establish the underlying native cause on a different machine; the
target still needs to confirm the startup-order workaround.

## Hugging Face access

Installation checks do not download SAM 3 weights or require credentials. Before the first real labeling run, obtain access to [facebook/sam3](https://huggingface.co/facebook/sam3), then log in on the target machine:

```sh
.venv/bin/hf auth login
.venv/bin/hf auth whoami
```

On Windows, use `.\.venv\Scripts\hf.exe`. Credentials stay in Hugging Face's normal credential storage or `HF_TOKEN`, never in requirements files. The model weights download separately on first use; installing dependencies does not verify labeling accuracy or GPU memory fit for the full model.

See [verification/installation.md](verification/installation.md) for the clean CUDA 12 install, GPU checks, application tests, and real SAM 3 smoke result.
