"""Admin password hashing (scrypt) and secret-key generation. Standard library only.

The setup wizard runs this with the system ``python3`` before the virtualenv exists, so it must not import
anything outside the standard library (and must not import the rest of the package at module level).

Stored format: ``scrypt$<n>$<r>$<p>$<salt b64>$<hash b64>`` (16-byte salt, 32-byte key).

CLI (run from the checkout root or with the venv python)::

    python3 -m elm_tracker.passwords hash     # reads ONE line (the password) from stdin, prints the hash
    python3 -m elm_tracker.passwords secret   # prints a new random 64-hex secret key

The password is read from stdin, never from argv, so it does not show up in ``ps`` or the shell history.
"""
import base64
import binascii
import hashlib
import hmac
import secrets
import sys

N, R, P = 32768, 8, 1
SALT_BYTES = 16
KEY_BYTES = 32
MAXMEM = 64 * 1024 * 1024
_MAX_N = 1 << 20  # refuse absurd cost parameters from a tampered .env (memory exhaustion)


def _scrypt(pw: bytes, salt: bytes, n: int, r: int, p: int, dklen: int) -> bytes:
    return hashlib.scrypt(pw, salt=salt, n=n, r=r, p=p, maxmem=MAXMEM, dklen=dklen)


def hash_password(pw: str) -> str:
    """Return a salted scrypt hash of pw in the ``scrypt$...`` format."""
    if not isinstance(pw, str) or pw == '':
        raise ValueError('password must be a non-empty string')
    salt = secrets.token_bytes(SALT_BYTES)
    key = _scrypt(pw.encode('utf-8'), salt, N, R, P, KEY_BYTES)
    b64 = lambda b: base64.b64encode(b).decode('ascii')  # noqa: E731 pylint: disable=unnecessary-lambda-assignment
    return f'scrypt${N}${R}${P}${b64(salt)}${b64(key)}'


def verify_password(pw: str, stored: str) -> bool:
    """True if pw matches the stored hash. Constant-time compare; False for empty/malformed stored values."""
    if not isinstance(pw, str) or not isinstance(stored, str) or not stored:
        return False
    parts = stored.strip().split('$')
    if len(parts) != 6 or parts[0] != 'scrypt':
        return False
    try:
        n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
        salt = base64.b64decode(parts[4], validate=True)
        expected = base64.b64decode(parts[5], validate=True)
    except (ValueError, binascii.Error):
        return False
    if n < 2 or n > _MAX_N or n & (n - 1) or not 1 <= r <= 32 or not 1 <= p <= 16 or not salt or not expected:
        return False
    try:
        got = _scrypt(pw.encode('utf-8'), salt, n, r, p, len(expected))
    except (ValueError, MemoryError):
        return False
    return hmac.compare_digest(got, expected)


def new_secret() -> str:
    """A new random 64-hex-character secret key (for ELM_SECRET_KEY)."""
    return secrets.token_hex(32)


def main(argv=None) -> int:
    """CLI entry point: ``hash`` (password on stdin) or ``secret``."""
    argv = sys.argv[1:] if argv is None else argv
    if argv == ['hash']:
        line = sys.stdin.readline()
        pw = line[:-1] if line.endswith('\n') else line
        pw = pw[:-1] if pw.endswith('\r') else pw
        if not pw:
            print('error: empty password on stdin', file=sys.stderr)
            return 2
        print(hash_password(pw))
        return 0
    if argv == ['secret']:
        print(new_secret())
        return 0
    print('usage: python3 -m elm_tracker.passwords hash|secret   (hash reads the password from stdin)',
          file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
