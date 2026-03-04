"""
Encryption-at-rest for PII (email, full_name, identity labels).
Uses Fernet (symmetric). Set PII_ENCRYPTION_KEY in env (base64, 32 bytes).
If unset, no encryption (plaintext) for backward compatibility.
"""
import os
import base64
from typing import Optional

_fernet = None


def _get_fernet():
    global _fernet
    if _fernet is not None:
        return _fernet
    key = os.environ.get("PII_ENCRYPTION_KEY")
    if not key:
        return None
    try:
        from cryptography.fernet import Fernet
        # Allow base64 key or raw 32-byte key (we base64url-encode it)
        raw = base64.urlsafe_b64decode(key)
        if len(raw) != 32:
            raw = base64.urlsafe_b64decode(key + "==")
        key_b64 = base64.urlsafe_b64encode(raw).decode()
        _fernet = Fernet(key_b64)
        return _fernet
    except Exception:
        return None


def encrypt_pii(plain: Optional[str]) -> Optional[str]:
    if plain is None or plain == "":
        return plain
    f = _get_fernet()
    if not f:
        return plain
    try:
        return f.encrypt(plain.encode("utf-8")).decode("ascii")
    except Exception:
        return plain


def decrypt_pii(cipher: Optional[str]) -> Optional[str]:
    if cipher is None or cipher == "":
        return cipher
    f = _get_fernet()
    if not f:
        return cipher
    try:
        return f.decrypt(cipher.encode("ascii")).decode("utf-8")
    except Exception:
        return cipher
