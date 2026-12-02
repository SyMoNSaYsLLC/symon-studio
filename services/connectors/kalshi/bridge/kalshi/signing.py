"""Load a Kalshi API key and create signed GET headers."""
import base64
import os
import time
from pathlib import Path

REST_HOST = {"demo": "https://external-api.demo.kalshi.co",
             "production": "https://external-api.kalshi.com"}


class Credentials:
    def __init__(self, environment, key_id, private_key):
        if environment not in REST_HOST or not key_id.isascii() or not key_id or any(c.isspace() for c in key_id):
            raise ValueError("Invalid Kalshi environment or key ID")
        self.environment, self.key_id, self.private_key = environment, key_id, private_key

    @classmethod
    def from_env(cls):
        from cryptography.hazmat.primitives.asymmetric import ed25519, rsa
        from cryptography.hazmat.primitives.serialization import load_pem_private_key
        key_id, filename = os.getenv("KALSHI_KEY_ID"), os.getenv("KALSHI_PRIVATE_KEY_FILE")
        if not key_id or not filename:
            raise ValueError("Set both KALSHI_KEY_ID and KALSHI_PRIVATE_KEY_FILE to start the bridge")
        try:
            key = load_pem_private_key(Path(filename).read_bytes(), password=None)
        except (OSError, ValueError, TypeError):
            raise ValueError("Could not load the configured Kalshi private key") from None
        if not isinstance(key, (ed25519.Ed25519PrivateKey, rsa.RSAPrivateKey)):
            raise ValueError("Expected a Kalshi Ed25519 or RSA private key")
        return cls(os.getenv("KALSHI_PRIVATE_ENV", "production"), key_id, key)

    def headers(self, path, timestamp=None):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa
        stamp = str(time.time_ns() // 1_000_000 if timestamp is None else timestamp)
        data = (stamp + "GET" + path.split("?", 1)[0]).encode()
        key = self.private_key
        if isinstance(key, ed25519.Ed25519PrivateKey):
            sig = key.sign(data)
        elif isinstance(key, rsa.RSAPrivateKey):
            digest = hashes.SHA256()
            sig = key.sign(data, padding.PSS(mgf=padding.MGF1(digest), salt_length=digest.digest_size), digest)
        else:
            raise ValueError("Expected a Kalshi Ed25519 or RSA private key")
        return {"KALSHI-ACCESS-KEY": self.key_id, "KALSHI-ACCESS-TIMESTAMP": stamp,
                "KALSHI-ACCESS-SIGNATURE": base64.b64encode(sig).decode("ascii")}
