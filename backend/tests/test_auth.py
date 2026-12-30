"""Verification of the Clerk tokens, with real signatures: the other tests replace `require_auth`."""

import base64
import hashlib
import hmac
import json
import time
from typing import Any

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.core import auth
from app.core.permissions import ADMIN, EDITOR, READER

KID = "clerk-key"
CLERK_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _jwk(key: rsa.RSAPrivateKey) -> dict[str, str]:
    numbers = key.public_key().public_numbers()
    return {
        "kty": "RSA",
        "kid": KID,
        "alg": "RS256",
        "use": "sig",
        "n": _b64(numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, "big")),
        "e": _b64(numbers.e.to_bytes(3, "big")),
    }


def _signing_input(header: dict[str, Any], claims: dict[str, Any]) -> str:
    now = int(time.time())
    payload = {"sub": "user_1", "role": EDITOR, "iat": now, "nbf": now - 10, "exp": now + 60, **claims}
    return ".".join(_b64(json.dumps(part).encode()) for part in (header, payload))


def _token(key: rsa.RSAPrivateKey = CLERK_KEY, kid: str = KID, **claims: Any) -> str:
    """Sign a token without the library under test."""
    message = _signing_input({"alg": "RS256", "typ": "JWT", "kid": kid}, claims)
    return f"{message}.{_b64(key.sign(message.encode(), padding.PKCS1v15(), hashes.SHA256()))}"


def _hs256_token(secret: bytes) -> str:
    message = _signing_input({"alg": "HS256", "typ": "JWT", "kid": KID}, {"role": ADMIN})
    return f"{message}.{_b64(hmac.new(secret, message.encode(), hashlib.sha256).digest())}"


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(auth, "_jwks_cache", {"data": {"keys": [_jwk(CLERK_KEY)]}, "fetched_at": time.time()})
    app = FastAPI()

    @app.get("/me")
    def me(claims: dict[str, Any] = Depends(auth.require_auth)) -> dict[str, Any]:
        return claims

    @app.get("/admin")
    def admin(claims: dict[str, Any] = Depends(auth.require_roles([ADMIN]))) -> dict[str, Any]:
        return claims

    return TestClient(app, raise_server_exceptions=False)


def _get(client: TestClient, token: str, path: str = "/me") -> int:
    return client.get(path, headers={"Authorization": f"Bearer {token}"}).status_code


def test_a_valid_token_gives_its_claims(client: TestClient) -> None:
    response = client.get("/me", headers={"Authorization": f"Bearer {_token()}"})
    assert response.status_code == 200
    assert response.json()["sub"] == "user_1"
    assert client.get("/me", params={"token": _token()}).status_code == 200


def test_the_audience_is_not_checked(client: TestClient) -> None:
    assert _get(client, _token(aud="another-app")) == 200


def test_a_missing_token_is_refused(client: TestClient) -> None:
    assert client.get("/me").status_code == 401


@pytest.mark.parametrize("token", ["abc", "a.b.c", "...", "é.é.é"])
def test_a_malformed_token_is_refused(client: TestClient, token: str) -> None:
    assert client.get("/me", params={"token": token}).status_code == 401


def test_a_token_signed_by_another_key_is_refused(client: TestClient) -> None:
    assert _get(client, _token(key=OTHER_KEY)) == 401
    assert _get(client, _token(kid="unknown")) == 401


def test_changed_claims_are_refused(client: TestClient) -> None:
    header, _payload, signature = _token().split(".")
    payload = _token(role=ADMIN).split(".")[1]
    assert _get(client, f"{header}.{payload}.{signature}") == 401


def test_other_algorithms_are_refused(client: TestClient) -> None:
    public_key = CLERK_KEY.public_key()
    spki = serialization.PublicFormat.SubjectPublicKeyInfo
    for encoding in (serialization.Encoding.PEM, serialization.Encoding.DER):
        assert _get(client, _hs256_token(public_key.public_bytes(encoding, spki))) == 401
    unsigned = _signing_input({"alg": "none", "typ": "JWT", "kid": KID}, {"role": ADMIN})
    assert _get(client, f"{unsigned}.") == 401


def test_an_expired_token_is_refused(client: TestClient) -> None:
    assert _get(client, _token(exp=int(time.time()) - 30)) == 401


def test_a_small_clock_difference_with_clerk_is_accepted(client: TestClient) -> None:
    now = int(time.time())
    assert _get(client, _token(iat=now + 3, nbf=now + 3)) == 200
    assert _get(client, _token(nbf=now + 60)) == 401


def test_the_role_is_checked(client: TestClient) -> None:
    assert _get(client, _token(role="unknown")) == 403
    assert _get(client, _token(role=READER), "/admin") == 403
    assert _get(client, _token(role=ADMIN), "/admin") == 200
