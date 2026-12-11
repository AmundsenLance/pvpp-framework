"""Build 2.3.267: the issuer's key file. EVALUATION ONLY: a private key on disk, owner-only. A deployment holds the key outside
the runtime (the signer interface is before 1.0)."""
import base64
import os
import stat

from pvpp_runtime.governed import IssuerKey


class IssuerError(Exception):
    """The key file or the issuer's configuration is not usable. The message never contains key material."""


def _private(raw):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    return Ed25519PrivateKey.from_private_bytes(raw)


def keygen(path):
    """Create a new key file, owner-only (0600), never overwriting. Returns the public key (base64)."""
    raw = os.urandom(32)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise IssuerError("KEY_FILE_EXISTS") from None
    except OSError:
        raise IssuerError("KEY_FILE_NOT_WRITABLE") from None
    with os.fdopen(fd, "w") as f:
        f.write(base64.b64encode(raw).decode("ascii") + "\n")
        f.flush(); os.fsync(f.fileno())
    return IssuerKey(_private(raw)).public_b64


def load_key(path):
    """Read the key file. Refuses anything but a regular, owner-only file of the right length."""
    try:
        st = os.lstat(path)
    except OSError:
        raise IssuerError("KEY_FILE_MISSING") from None
    if not stat.S_ISREG(st.st_mode):
        raise IssuerError("KEY_FILE_NOT_REGULAR")
    if st.st_mode & 0o077:
        raise IssuerError("KEY_FILE_PERMISSIONS")
    if hasattr(os, "getuid") and st.st_uid != os.getuid():
        raise IssuerError("KEY_FILE_OWNER")
    try:
        with open(path, "r") as f: text = f.read().strip()
        raw = base64.b64decode(text, validate=True)
    except (OSError, ValueError):
        raise IssuerError("KEY_FILE_UNREADABLE") from None
    if len(raw) != 32:
        raise IssuerError("KEY_FILE_LENGTH")
    return IssuerKey(_private(raw))
