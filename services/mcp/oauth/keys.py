"""The authorization server's ES256 signing key (02 §7.5). One P-256 private key in a PEM file named by
OAUTH_SIGNING_KEY_FILE. No default and no built-in key (S1): missing setting or file means refuse to start.
Production can swap this for a KMS-held key behind the same `SigningKey` shape.

    python -m services.mcp.oauth.keys create data/oauth-signing-key.pem
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from services.mcp import settings

ALGORITHM = "ES256"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


@dataclass(frozen=True)
class SigningKey:
    private_key: ec.EllipticCurvePrivateKey
    kid: str
    public_jwk: dict

    def jwks(self) -> dict:
        return {"keys": [self.public_jwk]}


def _public_jwk(key: ec.EllipticCurvePrivateKey) -> tuple[str, dict]:
    nums = key.public_key().public_numbers()
    jwk = {"crv": "P-256", "kty": "EC", "x": _b64(nums.x.to_bytes(32, "big")), "y": _b64(nums.y.to_bytes(32, "big"))}
    kid = _b64(hashlib.sha256(json.dumps(jwk, sort_keys=True, separators=(",", ":")).encode()).digest())  # RFC 7638
    return kid, jwk | {"kid": kid, "use": "sig", "alg": ALGORITHM}


def load_signing_key() -> SigningKey:
    path = Path(settings.oauth_signing_key_file())           # MissingSettingError when unset
    if not path.is_file():
        raise RuntimeError(f"OAUTH_SIGNING_KEY_FILE points to {path}, which does not exist. Make one with: "
                           "python -m services.mcp.oauth.keys create <path>")
    key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    if not isinstance(key, ec.EllipticCurvePrivateKey) or key.curve.name != "secp256r1":
        raise RuntimeError("OAUTH_SIGNING_KEY_FILE must hold a P-256 (ES256) private key.")
    kid, jwk = _public_jwk(key)
    return SigningKey(key, kid, jwk)


def create_key_file(path: str | os.PathLike) -> str:
    """Write a new P-256 private key (PEM). Refuses to overwrite an existing file."""
    path = Path(path)
    if path.exists():
        raise SystemExit(f"{path} already exists; not overwriting a signing key.")
    path.parent.mkdir(parents=True, exist_ok=True)
    pem = ec.generate_private_key(ec.SECP256R1()).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    path.write_bytes(pem)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return str(path)


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] != "create":
        print("usage: python -m services.mcp.oauth.keys create <path>")
        return 2
    print(f"Wrote {create_key_file(argv[1])}. Set OAUTH_SIGNING_KEY_FILE to this path in .env.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
