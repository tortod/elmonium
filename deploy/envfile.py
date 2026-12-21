#!/usr/bin/env python3
"""Read and write KEY=value settings in the tracker's .env file without putting secrets on a command line.

    python3 deploy/envfile.py set FILE KEY  < value   value comes from stdin (one line, trailing newline dropped)
    python3 deploy/envfile.py get FILE KEY            print the value ('' if the key is missing)
    python3 deploy/envfile.py has FILE KEY            exit 0 if KEY is present, 1 if not
    python3 deploy/envfile.py unset FILE KEY          remove every assignment of KEY (no error if it is missing)

Values are written quoted so that python-dotenv (used by the app) reads back exactly what was stored: spaces,
# $ \\ ' " = Cyrillic and leading/trailing spaces all survive. Two things cannot be stored and are rejected:
line breaks, and the sequence ${...} (python-dotenv would expand it as a variable, even inside quotes).

Other lines and comments are preserved. The file is replaced atomically (temp file + os.replace) with mode 600,
keeping the previous owner when run as root. Standard library only: it runs with the system python3 before the
app's virtualenv exists. Error messages never contain the value.
"""
import os
import re
import sys
import tempfile

KEY_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')
LINE_RE = re.compile(r'^[ \t]*(?:export[ \t]+)?([A-Za-z_][A-Za-z0-9_.]*)[ \t]*=[ \t]*(.*)$')
INTERP_RE = re.compile(r'\$\{[^}]*\}')
# Same patterns python-dotenv uses, so get_value() agrees with dotenv_values() for anything set_value() writes.
SINGLE_RE = re.compile(r"'((?:\\'|[^'])*)'")
DOUBLE_RE = re.compile(r'"((?:\\"|[^"])*)"')
SINGLE_ESC = re.compile(r"\\[\\']")
DOUBLE_ESC = re.compile(r"\\[\\'\"abfnrtv]")
DOUBLE_MAP = {'\\\\': '\\', "\\'": "'", '\\"': '"', '\\a': '\a', '\\b': '\b', '\\f': '\f', '\\n': '\n',
              '\\r': '\r', '\\t': '\t', '\\v': '\v'}


class EnvFileError(ValueError):
    """Invalid key or value (the message never contains the value)."""


def check_key(key):
    """Raise EnvFileError unless key is a plain shell-style variable name."""
    if not KEY_RE.match(key or ''):
        raise EnvFileError(f'invalid key name: {key!r}')


def check_value(value):
    """Raise EnvFileError for values python-dotenv cannot round-trip."""
    if any(c in value for c in '\r\n\0'):
        raise EnvFileError('the value must be a single line (no line breaks)')
    if INTERP_RE.search(value):
        raise EnvFileError('the value must not contain ${...} (python-dotenv would treat it as a variable)')


def quote(value):
    """Quote value for a .env file: single quotes unless it contains ', then double quotes."""
    check_value(value)
    escaped = value.replace('\\', '\\\\')
    if "'" not in value:
        return "'" + escaped + "'"
    return '"' + escaped.replace('"', '\\"') + '"'


def parse_value(raw):
    """Parse the text after 'KEY=' the way python-dotenv does (without variable expansion)."""
    m = SINGLE_RE.match(raw)
    if m:
        return SINGLE_ESC.sub(lambda e: e.group(0)[1], m.group(1))
    m = DOUBLE_RE.match(raw)
    if m:
        return DOUBLE_ESC.sub(lambda e: DOUBLE_MAP[e.group(0)], m.group(1))
    return re.sub(r'\s+#.*', '', raw).rstrip()


def _read_lines(path):
    try:
        with open(path, encoding='utf-8', errors='surrogateescape', newline='') as fh:
            return fh.read().splitlines()
    except FileNotFoundError:
        return []


def _find(lines, key):
    """Indexes of the lines that assign key."""
    out = []
    for i, line in enumerate(lines):
        m = LINE_RE.match(line)
        if m and m.group(1) == key:
            out.append(i)
    return out


def get_value(path, key, default=''):
    """Value of key in path (last assignment wins, like python-dotenv); default if missing."""
    check_key(key)
    lines = _read_lines(path)
    idx = _find(lines, key)
    if not idx:
        return default
    return parse_value(LINE_RE.match(lines[idx[-1]]).group(2))


def has_key(path, key):
    """True if path assigns key (even to an empty value)."""
    check_key(key)
    return bool(_find(_read_lines(path), key))


def set_value(path, key, value):
    """Set key=value in path: replace the first assignment, drop duplicates, or append. Atomic, mode 600."""
    check_key(key)
    new_line = f'{key}={quote(value)}'
    lines = _read_lines(path)
    idx = _find(lines, key)
    if idx:
        lines[idx[0]] = new_line
        for i in reversed(idx[1:]):
            del lines[i]
    else:
        lines.append(new_line)
    _atomic_write(path, '\n'.join(lines) + '\n')


def unset_value(path, key):
    """Remove every assignment of key from path. Returns True if something was removed (file untouched otherwise)."""
    check_key(key)
    lines = _read_lines(path)
    idx = _find(lines, key)
    if not idx:
        return False
    for i in reversed(idx):
        del lines[i]
    _atomic_write(path, '\n'.join(lines) + '\n' if lines else '')
    return True


def _atomic_write(path, text):
    directory = os.path.dirname(os.path.abspath(path))
    try:
        st = os.stat(path)
    except FileNotFoundError:
        st = None
    fd, tmp = tempfile.mkstemp(dir=directory, prefix='.envfile.', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', errors='surrogateescape', newline='\n') as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, 0o600)
        if st is not None and hasattr(os, 'chown') and hasattr(os, 'geteuid') and os.geteuid() == 0:
            os.chown(tmp, st.st_uid, st.st_gid)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _read_stdin_value():
    data = sys.stdin.buffer.read().decode('utf-8')
    if data.endswith('\r\n'):
        data = data[:-2]
    elif data.endswith('\n'):
        data = data[:-1]
    return data


def main(argv=None):
    """Command-line entry point; returns the exit code."""
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 3 or argv[0] not in ('set', 'get', 'has', 'unset'):
        sys.stderr.write('usage: envfile.py set|get|has|unset FILE KEY   (set reads the value from stdin)\n')
        return 2
    cmd, path, key = argv
    try:
        if cmd == 'set':
            set_value(path, key, _read_stdin_value())
            return 0
        if cmd == 'has':
            return 0 if has_key(path, key) else 1
        if cmd == 'unset':
            unset_value(path, key)
            return 0
        sys.stdout.buffer.write(get_value(path, key).encode('utf-8', 'surrogateescape') + b'\n')
        sys.stdout.flush()
        return 0
    except EnvFileError as exc:
        sys.stderr.write(f'envfile: {key}: {exc}\n')
        return 2
    except UnicodeDecodeError:
        sys.stderr.write(f'envfile: {key}: the value is not valid UTF-8 text\n')
        return 2
    except OSError as exc:
        sys.stderr.write(f'envfile: {path}: {exc.strerror or exc}\n')
        return 2


if __name__ == '__main__':
    sys.exit(main())
