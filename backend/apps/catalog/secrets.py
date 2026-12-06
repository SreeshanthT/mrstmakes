"""Printer LAN access codes are kept encrypted (Fernet) and decrypted only for the shop bridge.

The key comes from PRINTER_CODE_KEY (a Fernet key: `python -c "from cryptography.fernet import Fernet;
print(Fernet.generate_key().decode())"`). Without it, a key is derived from DJANGO_SECRET_KEY. Changing
either key makes the stored codes unreadable: enter them again in the panel.
"""
import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


def _fernet() -> Fernet:
    key = getattr(settings, "PRINTER_CODE_KEY", "")
    if not key:
        digest = hashlib.sha256(f"printer-code:{settings.SECRET_KEY}".encode()).digest()
        key = base64.urlsafe_b64encode(digest).decode()
    return Fernet(key.encode() if isinstance(key, str) else key)


def encrypt_code(code: str) -> str:
    return _fernet().encrypt(code.encode()).decode() if code else ""


def decrypt_code(token: str) -> str | None:
    """The plain code, "" when none is set, or None when it cannot be read (the key changed)."""
    if not token:
        return ""
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        return None
