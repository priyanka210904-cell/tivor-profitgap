"""Keys and encryption (02 §5.2 envelope encryption, §16.5 local doubles; CLAUDE.md S1, S3, item 79).

    from pg.crypto import get_kms
    kms = get_kms()                                   # PG_ENV=local (or unset) -> the fake KMS (key file)
    plaintext_dek, wrapped = kms.generate_data_key(kms.key_id, {"client_id": cid, "env": "local"})
    kms.decrypt(wrapped, {"client_id": cid, "env": "local"}) == plaintext_dek

Files: `pg.crypto.files.store_file / read_file / shred_client`. Column values: `pg.crypto.envelope`.
"""

from __future__ import annotations

from typing import Protocol

from pg.core.env import setting


class CryptoError(RuntimeError):
    """Something could not be encrypted or decrypted. The message is plain and safe to log (no key material)."""


class DecryptError(CryptoError):
    """The bytes do not open with this client's key (wrong client, tampered or truncated)."""


class KeyShreddedError(CryptoError):
    """The client's key was destroyed (crypto-shred, 02 §5.2): its files can never be read again."""


class KeyDisabledError(CryptoError):
    """The KMS key itself is disabled."""


class Kms(Protocol):
    """The one surface (02 §16.5): AWS KMS in staging/production, the fake KMS locally."""

    key_id: str

    def generate_data_key(self, key_id: str, context: dict[str, str] | None = None) -> tuple[bytes, bytes]: ...

    def decrypt(self, wrapped: bytes, context: dict[str, str] | None = None) -> bytes: ...

    def sign(self, key_id: str, message: bytes) -> bytes: ...

    # HMAC-SHA256 with a key that never leaves KMS (AWS KMS GenerateMac; the platform label key of 02 §5.4,
    # CLAUDE.md item 61). Owner decision 2026-10-21 (harshan, step 4d).
    def generate_mac(self, key_id: str, message: bytes) -> bytes: ...

    def get_public_key(self, key_id: str) -> bytes: ...

    def disable_key(self, key_id: str) -> None: ...


def env_name() -> str:
    return setting("PG_ENV", "local")


def get_kms() -> Kms:
    env = env_name()
    if env in ("staging", "production"):
        raise CryptoError(f"PG_ENV={env} needs AWS KMS, which is not built yet; the fake KMS refuses to run here.")
    from pg.crypto.fake_kms import FakeKms

    return FakeKms()
