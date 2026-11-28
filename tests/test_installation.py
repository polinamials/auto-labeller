import subprocess
import sys
import os

import pytest

from scripts import install
from auto_labeller.qt_environment import clean_qt_environment


@pytest.mark.parametrize('profile', ['cuda13', 'cuda12', 'cpu'])
def test_install_dry_run_is_independent_of_cwd_and_does_not_create_environment(tmp_path, profile):
    target = tmp_path / 'venv with spaces'
    result = subprocess.run([sys.executable, str(install.ROOT / 'scripts' / 'install.py'), profile,
                             '--venv', str(target), '--with-tests', '--dry-run'],
                            cwd=tmp_path, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert not target.exists()
    assert f'torch-{profile}.txt' in result.stdout
    assert str(install.ROOT / 'requirements.txt') in result.stdout
    assert str(install.ROOT / 'requirements' / 'dev.txt') in result.stdout
    assert 'check_install.py' in result.stdout
    assert '--extra-index-url' not in result.stdout


def test_runtime_switch_is_rejected_before_any_install_step(tmp_path, monkeypatch, capsys):
    target = tmp_path / 'existing'
    python = install.python_path(target)
    python.parent.mkdir(parents=True)
    python.write_text('placeholder executable; the environment probe is controlled by this test')
    (target / 'pyvenv.cfg').write_text('version = test\n')
    before = {p: p.read_bytes() for p in target.rglob('*') if p.is_file()}
    monkeypatch.setattr(install, 'inspect_environment', lambda _: {
        'python': list(sys.version_info[:2]), 'torch_present': True, 'cuda': '13.2', 'torch': '2.15.0+cu132'})
    commands = []
    monkeypatch.setattr(install, 'run', lambda *args: commands.append(args))
    assert install.main(['cuda12', '--venv', str(target)]) == 1
    assert not commands
    assert {p: p.read_bytes() for p in target.rglob('*') if p.is_file()} == before
    assert 'not modified' in capsys.readouterr().err


@pytest.mark.skipif(sys.platform != 'linux', reason='Linux shared library loader regression')
def test_qt_isolation_preserves_cuda_and_does_not_change_parent_environment(tmp_path):
    qt = tmp_path / 'custom Qt' / 'lib'
    qt.mkdir(parents=True)
    (qt / 'libQt6DBus.so.6').write_text('incompatible SDK library')
    cuda = str(tmp_path / 'cuda' / 'lib64')
    environment = {'LD_LIBRARY_PATH': os.pathsep.join([str(qt), cuda]),
                   'LD_PRELOAD': '/opt/Qt/lib/libQt6Core.so.6',
                   'QT_PLUGIN_PATH': '/opt/Qt/plugins',
                   'QT_QPA_PLATFORM_PLUGIN_PATH': '/opt/Qt/plugins/platforms',
                   'QML_IMPORT_PATH': '/opt/Qt/qml', 'QML2_IMPORT_PATH': '/opt/Qt/qml',
                   'QT_QPA_PLATFORM': 'offscreen', 'HF_TOKEN': 'test-token'}
    original = environment.copy()
    cleaned = clean_qt_environment(environment)
    assert cleaned == {'LD_LIBRARY_PATH': cuda, 'QT_QPA_PLATFORM': 'offscreen', 'HF_TOKEN': 'test-token'}
    assert environment == original
    assert clean_qt_environment(cleaned) == cleaned


@pytest.mark.skipif(sys.platform != 'linux', reason='Linux shared library loader regression')
def test_app_restarts_before_loading_conflicting_qt_libraries(tmp_path):
    qt = tmp_path / 'external-qt'
    qt.mkdir()
    (qt / 'libQt6DBus.so.6').write_text('not a valid shared library')
    environment = dict(os.environ, LD_LIBRARY_PATH=str(qt),
                       QT_PLUGIN_PATH=str(qt), QML2_IMPORT_PATH=str(qt),
                       QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software',
                       XDG_DATA_HOME=str(tmp_path / 'data'), XDG_CONFIG_HOME=str(tmp_path / 'config'))
    # Prove this directory really poisons native loading in a fresh interpreter.
    broken = subprocess.run([sys.executable, '-c', 'import ctypes; ctypes.CDLL("libQt6DBus.so.6")'],
                            env=environment, capture_output=True, text=True, timeout=15)
    assert broken.returncode != 0
    assert 'file too short' in broken.stderr
    result = subprocess.run([sys.executable, '-m', 'auto_labeller.app', '--quit-after', '0.1'],
                            cwd=install.ROOT, env=environment, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert result.stderr.count('isolating inherited Qt SDK paths') == 1


def test_cli_imports_sam3_before_qt_and_worker_reuses_native_modules(tmp_path):
    pytest.importorskip('torch')
    pytest.importorskip('transformers')
    code = '''
import sys, threading, importlib.util
from auto_labeller import app, inference
registry = sys.argv[1]
original_load = inference.load_sam3_dependencies
def checked_load():
    assert threading.current_thread() is threading.main_thread()
    assert not any(name.startswith('PySide6') for name in sys.modules)
    result = original_load()
    assert 'transformers.models.sam3.modeling_sam3' in sys.modules
    if sys.platform == 'linux' and importlib.util.find_spec('triton') is not None:
        assert 'triton._C.libtriton' in sys.modules
    inference.load_sam3_dependencies = original_load
    print('SAM 3 imported before Qt', flush=True)
    return result
inference.load_sam3_dependencies = checked_load
original_create = app.create_app
completed = []
references = []
def create_app():
    from PySide6.QtCore import QThread, QTimer
    from auto_labeller.backend import Backend, Worker
    qt_app, engine, backend = original_create(backend=Backend(registry))
    expected = original_load()
    def operation(progress):
        assert threading.current_thread() is not threading.main_thread()
        assert original_load() is expected
        from transformers import Sam3Model, Sam3Processor
        assert (Sam3Model, Sam3Processor) == expected[1:]
        return 'Worker imports passed'
    thread = QThread()
    worker = Worker(operation)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    worker.succeeded.connect(completed.append)
    worker.failed.connect(lambda message: completed.append('ERROR: ' + message))
    worker.finished.connect(thread.quit)
    thread.finished.connect(qt_app.quit)
    references.extend([thread, worker])
    QTimer.singleShot(0, thread.start)
    return qt_app, engine, backend
app.create_app = create_app
sys.argv = [sys.argv[0], '--quit-after', '10']
assert app.main() == 0
assert completed == ['Worker imports passed'], completed
print(completed[0], flush=True)
'''
    environment = clean_qt_environment()
    environment.update(QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software')
    environment.pop('AUTO_LABELER_INFERENCE', None)
    environment.pop('SCREW_INFERENCE', None)
    result = subprocess.run([sys.executable, '-X', 'faulthandler', '-c', code, str(tmp_path / 'registry.json')],
                            cwd=install.ROOT, env=environment, capture_output=True, text=True, timeout=45)
    assert result.returncode == 0, result.stderr
    assert 'SAM 3 imported before Qt' in result.stdout
    assert 'Worker imports passed' in result.stdout
