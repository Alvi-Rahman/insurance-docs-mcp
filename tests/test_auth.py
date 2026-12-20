import asyncio
import json
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from insurance_docs_mcp.auth import JWTVerifier

ISSUER = "https://auth.example.test/"
AUDIENCE = "https://mcp.example.test/mcp"


@pytest.fixture(scope="module")
def keys():
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private.public_key()))
    jwk.update({"kid": "test-key", "use": "sig", "alg": "RS256"})
    return private, {"keys": [jwk]}


def token(private, **overrides):
    claims = {"iss": ISSUER, "aud": AUDIENCE, "sub": "user-1", "exp": int(time.time()) + 600,
              "scope": "openid docs:read", "org_id": "demo"}
    claims.update(overrides)
    return jwt.encode(claims, private, algorithm="RS256", headers={"kid": "test-key"})


def verify(keys, tok):
    verifier = JWTVerifier(ISSUER, AUDIENCE, jwks=keys[1])
    return asyncio.run(verifier.verify_token(tok))


def test_valid_token(keys):
    access = verify(keys, token(keys[0]))
    assert access is not None
    assert "docs:read" in access.scopes
    assert access.claims["org_id"] == "demo"
    assert access.resource == AUDIENCE


@pytest.mark.parametrize("overrides", [
    {"aud": "https://someone-else.test"},
    {"iss": "https://evil.test/"},
    {"exp": int(time.time()) - 3600},
    {"scope": "openid profile"},
])
def test_rejected_tokens(keys, overrides):
    assert verify(keys, token(keys[0], **overrides)) is None


def test_wrong_signing_key(keys):
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    assert verify(keys, token(other)) is None
