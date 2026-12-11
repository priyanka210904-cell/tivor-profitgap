"""Fake KMS for local development (02 §16.5; CLAUDE.md item 79). Same surface as AWS KMS.

The master key (KEK) lives in a key file named by FAKE_KMS_KEY_FILE. There is no default and no built-in key
(S1): with the setting or the file missing, it refuses. Make a key file once:

    python -m pg.crypto.fake_kms create .devdata/fake-kms.key

- generate_data_key(key_id, context) -> (32 random bytes, those bytes wrapped with AES-256-GCM under the KEK)
- decrypt(wrapped, context)          -> the 32 bytes; the context (e.g. {"client_id", "env"}) must match exactly,
                                        so a client's key cannot be unwrapped for another client
- sign / get_public_key              -> ECDSA P-256 over SHA-256 (the production signing key's algorithm)
- generate_mac(key_id, message)      -> HMAC-SHA256 under a key that never leaves the double (AWS KMS GenerateMac)
- disable_key(key_id)                -> every later call with that key refuses (crypto-shred tests)
Refuses to run when PG_ENV is staging or production.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sys
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from pg.core.env import MissingSettingError, require_env
from pg.crypto import CryptoError, DecryptError, KeyDisabledError, env_name

WRAP_MAGIC = b"FKMS1"
_P256_ORDER = int("FFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551", 16)


def _refuse_outside_local() -> None:
    if env_name() in ("staging", "production"):
        raise CryptoError(f"The fake KMS never runs with PG_ENV={env_name()}.")


def create_key_file(path: str | os.PathLike) -> str:
    """Write a new key file (dev helper). Refuses to overwrite one: losing it makes every local file unreadable."""
    _refuse_outside_local()
    target = Path(path)
    if target.exists():
        raise CryptoError(f"{target} already exists; not overwritten.")
    target.parent.mkdir(parents=True, exist_ok=True)
    kek = secrets.token_bytes(32)
    key_id = f"fake-kms/{secrets.token_hex(8)}"
    target.write_text(json.dumps({"key_id": key_id, "kek": kek.hex()}), encoding="utf-8")
    return key_id


def _context_bytes(context: dict[str, str] | None) -> bytes:
    return json.dumps(context or {}, sort_keys=True, separators=(",", ":")).encode("utf-8")


class FakeKms:
    def __init__(self, path: str | os.PathLike | None = None) -> None:
        _refuse_outside_local()
        self.path = Path(path) if path is not None else Path(require_env("FAKE_KMS_KEY_FILE"))
        if not self.path.is_file():
            raise MissingSettingError(
                f"The fake KMS key file {self.path} does not exist. Make one with: "
                f"python -m pg.crypto.fake_kms create {self.path}")
        doc = json.loads(self.path.read_text(encoding="utf-8"))
        self.key_id: str = doc["key_id"]
        self._kek = bytes.fromhex(doc["kek"])
        if len(self._kek) != 32:
            raise CryptoError("The fake KMS key file does not hold a 256-bit key.")

    # --- key state -------------------------------------------------------------------------------------------
    @property
    def _disabled_file(self) -> Path:
        return self.path.with_name(self.path.name + ".disabled")

    def _disabled(self) -> set[str]:
        try:
            return set(json.loads(self._disabled_file.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return set()

    def _check(self, key_id: str) -> None:
        if key_id != self.key_id:
            raise CryptoError("Unknown KMS key.")
        if key_id in self._disabled():
            raise KeyDisabledError("The KMS key is disabled; nothing it wrapped can be opened.")

    def disable_key(self, key_id: str) -> None:
        self._check(key_id)
        self._disabled_file.write_text(json.dumps(sorted(self._disabled() | {key_id})), encoding="utf-8")

    # --- data keys -------------------------------------------------------------------------------------------
    def _aad(self, key_id: str, context: dict[str, str] | None) -> bytes:
        return WRAP_MAGIC + b"|" + key_id.encode("utf-8") + b"|" + _context_bytes(context)

    def generate_data_key(self, key_id: str, context: dict[str, str] | None = None) -> tuple[bytes, bytes]:
        self._check(key_id)
        dek = secrets.token_bytes(32)
        nonce = secrets.token_bytes(12)
        kid = key_id.encode("utf-8")
        wrapped = (WRAP_MAGIC + len(kid).to_bytes(1, "big") + kid + nonce
                   + AESGCM(self._kek).encrypt(nonce, dek, self._aad(key_id, context)))
        return dek, wrapped

    def decrypt(self, wrapped: bytes, context: dict[str, str] | None = None) -> bytes:
        wrapped = bytes(wrapped)
        if not wrapped.startswith(WRAP_MAGIC):
            raise DecryptError("This is not a key wrapped by the fake KMS.")
        n = wrapped[len(WRAP_MAGIC)]
        start = len(WRAP_MAGIC) + 1
        key_id = wrapped[start:start + n].decode("utf-8")
        self._check(key_id)
        nonce, body = wrapped[start + n:start + n + 12], wrapped[start + n + 12:]
        try:
            return AESGCM(self._kek).decrypt(nonce, body, self._aad(key_id, context))
        except InvalidTag:
            raise DecryptError("The wrapped key does not open with this context (wrong client or environment).") \
                from None

    # --- signing (approval records, 02 §5.2) -------------------------------------------------------------------
    def _signing_key(self) -> ec.EllipticCurvePrivateKey:
        seed = HKDF(algorithm=hashes.SHA256(), length=48, salt=None, info=b"fake-kms sign p256").derive(self._kek)
        return ec.derive_private_key(int.from_bytes(seed, "big") % (_P256_ORDER - 1) + 1, ec.SECP256R1())

    def sign(self, key_id: str, message: bytes) -> bytes:
        self._check(key_id)
        return self._signing_key().sign(message, ec.ECDSA(hashes.SHA256()))

    # --- HMAC (the platform label key, 02 §5.4 label_memory) ----------------------------------------------------
    def _mac_key(self) -> bytes:
        return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"fake-kms label hmac").derive(self._kek)

    def generate_mac(self, key_id: str, message: bytes) -> bytes:
        """HMAC-SHA256 under a key derived from the key file and never returned (as AWS KMS GenerateMac)."""
        self._check(key_id)
        return hmac.new(self._mac_key(), message, hashlib.sha256).digest()

    def get_public_key(self, key_id: str) -> bytes:
        self._check(key_id)
        return self._signing_key().public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] != "create":
        print("usage: python -m pg.crypto.fake_kms create <path>")
        return 2
    key_id = create_key_file(argv[1])
    print(f"made fake KMS key {key_id} in {argv[1]}; set FAKE_KMS_KEY_FILE={argv[1]} in .env")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
