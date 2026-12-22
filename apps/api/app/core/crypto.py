"""Application-level encryption (Fernet) and keyed hashing helpers (S7)."""

import hashlib
import hmac
import json
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


class CryptoConfigError(RuntimeError):
    pass


def _fernet() -> Fernet:
    key = get_settings().field_encryption_key
    if not key:
        raise CryptoConfigError("FIELD_ENCRYPTION_KEY is not set")
    return Fernet(key.encode())


def encrypt_text(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt_text(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise CryptoConfigError("ciphertext cannot be decrypted with the current key") from exc


def encrypt_json(value: Any) -> str:
    return encrypt_text(canonical_json(value))


def decrypt_json(token: str) -> Any:
    return json.loads(decrypt_text(token))


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def code_hash(code: str, purpose: str) -> str:
    key = get_settings().code_hmac_key
    if not key:
        raise CryptoConfigError("CODE_HMAC_KEY is not set")
    return hmac.new(key.encode(), f"{purpose}:{code}".encode(), hashlib.sha256).hexdigest()


def constant_time_equal(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())
