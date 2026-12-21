"""Tests for deploy/envfile.py: values written by it must read back identically through python-dotenv."""
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / 'deploy' / 'envfile.py'

_spec = importlib.util.spec_from_file_location('envfile', SCRIPT)
envfile = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(envfile)

TRICKY = [
    'plain',
    'with space',
    '  leading and trailing  ',
    'hash # inside',
    'dollar $HOME and $$ and $',
    'back\\slash \\n not a newline',
    "single ' quote",
    'double " quote',
    'both \' and " quotes',
    'equals = sign',
    'Кирилица Пол:',
    'scrypt$32768$8$1$c2FsdA==$aGFzaA==',
    '',
]


def run_cli(*args, stdin=b''):
    return subprocess.run([sys.executable, str(SCRIPT), *args], input=stdin, capture_output=True, check=False)


@pytest.mark.parametrize('value', TRICKY)
def test_round_trip_through_dotenv(tmp_path, value):
    path = tmp_path / '.env'
    envfile.set_value(str(path), 'KEY', value)
    assert dotenv_values(path)['KEY'] == value
    assert envfile.get_value(str(path), 'KEY') == value


def test_set_replaces_first_and_drops_duplicates_keeps_other_lines(tmp_path):
    path = tmp_path / '.env'
    path.write_text('# comment\nA=1\nKEY=old\nB=2\nKEY=older\n', encoding='utf-8')
    envfile.set_value(str(path), 'KEY', 'new')
    assert path.read_text(encoding='utf-8') == "# comment\nA=1\nKEY='new'\nB=2\n"


def test_set_appends_and_creates_file(tmp_path):
    path = tmp_path / '.env'
    envfile.set_value(str(path), 'X', 'y')
    envfile.set_value(str(path), 'Z', 'w')
    assert dotenv_values(path) == {'X': 'y', 'Z': 'w'}


def test_get_missing_and_last_assignment_wins(tmp_path):
    path = tmp_path / '.env'
    assert envfile.get_value(str(path), 'NOPE') == ''
    path.write_text('K=first\nK="second"\n', encoding='utf-8')
    assert envfile.get_value(str(path), 'K') == 'second'
    assert envfile.get_value(str(path), 'MISSING', 'dflt') == 'dflt'


def test_has(tmp_path):
    path = tmp_path / '.env'
    path.write_text('EMPTY=\nexport FULL=1\n', encoding='utf-8')
    assert envfile.has_key(str(path), 'EMPTY')
    assert envfile.has_key(str(path), 'FULL')
    assert not envfile.has_key(str(path), 'OTHER')


def test_unset_removes_all_assignments(tmp_path):
    path = tmp_path / '.env'
    path.write_text('A=1\nOLD=x\n# keep\nOLD=y\nB=2\n', encoding='utf-8')
    assert envfile.unset_value(str(path), 'OLD') is True
    assert path.read_text(encoding='utf-8') == 'A=1\n# keep\nB=2\n'
    assert envfile.unset_value(str(path), 'OLD') is False


def test_unset_missing_file_is_noop(tmp_path):
    path = tmp_path / '.env'
    assert envfile.unset_value(str(path), 'X') is False
    assert not path.exists()


@pytest.mark.parametrize('value', ['two\nlines', 'cr\rhere', 'nul\0', 'var ${HOME} here'])
def test_rejects_unstorable_values_without_echoing_them(tmp_path, value):
    path = tmp_path / '.env'
    with pytest.raises(envfile.EnvFileError) as exc:
        envfile.set_value(str(path), 'KEY', value)
    assert value not in str(exc.value)
    assert not path.exists()


@pytest.mark.parametrize('key', ['', '1ABC', 'A-B', 'A B', 'A=B'])
def test_rejects_bad_keys(tmp_path, key):
    with pytest.raises(envfile.EnvFileError):
        envfile.set_value(str(tmp_path / '.env'), key, 'v')


@pytest.mark.skipif(os.name == 'nt', reason='POSIX file modes')
def test_mode_600(tmp_path):
    path = tmp_path / '.env'
    path.write_text('A=1\n', encoding='utf-8')
    os.chmod(path, 0o644)
    envfile.set_value(str(path), 'B', '2')
    assert (path.stat().st_mode & 0o777) == 0o600
    envfile.unset_value(str(path), 'A')
    assert (path.stat().st_mode & 0o777) == 0o600


def test_atomic_write_leaves_no_temp_files(tmp_path):
    path = tmp_path / '.env'
    for i in range(3):
        envfile.set_value(str(path), f'K{i}', 'v')
    envfile.unset_value(str(path), 'K0')
    assert sorted(p.name for p in tmp_path.iterdir()) == ['.env']


def test_cli_set_get_has_unset(tmp_path):
    path = str(tmp_path / '.env')
    secret = 'p@ss # $w0rd \'"Кир'
    r = run_cli('set', path, 'PW', stdin=(secret + '\n').encode('utf-8'))
    assert r.returncode == 0 and r.stdout == b'' and r.stderr == b''
    r = run_cli('get', path, 'PW')
    assert r.returncode == 0 and r.stdout.decode('utf-8').rstrip('\r\n') == secret
    assert dotenv_values(path)['PW'] == secret
    assert run_cli('has', path, 'PW').returncode == 0
    assert run_cli('has', path, 'NOPE').returncode == 1
    assert run_cli('unset', path, 'PW').returncode == 0
    assert run_cli('has', path, 'PW').returncode == 1
    assert run_cli('unset', path, 'PW').returncode == 0


def test_cli_strips_only_one_trailing_newline(tmp_path):
    path = str(tmp_path / '.env')
    assert run_cli('set', path, 'V', stdin=b'value  \r\n').returncode == 0
    assert dotenv_values(path)['V'] == 'value  '


def test_cli_error_never_contains_value(tmp_path):
    path = str(tmp_path / '.env')
    r = run_cli('set', path, 'PW', stdin=b'top${SECRET}value\n')
    assert r.returncode == 2
    assert b'SECRET' not in r.stderr and b'top' not in r.stderr


def test_cli_usage(tmp_path):
    assert run_cli('bogus', str(tmp_path / '.env'), 'K').returncode == 2
    assert run_cli('get').returncode == 2
