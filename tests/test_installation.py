import subprocess
import sys

import pytest

from scripts import install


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
