"""OAuth resource-server support.

The server never handles passwords. ChatGPT gets an access token from your
OAuth provider (Auth0, Okta, Entra ID, Keycloak...), and this module checks the
token's signature, issuer, audience, expiry and scope before any tool runs.
The organisation claim decides which documents the caller can see.
"""

from __future__ import annotations

import os
import time
from typing import Any

import jwt
from jwt import PyJWKClient

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken

REQUIRED_SCOPE = os.environ.get("AUTH_REQUIRED_SCOPE", "docs:read")
ORG_CLAIM = os.environ.get("AUTH_ORG_CLAIM", "org_id")
DEFAULT_ORG = os.environ.get("DEFAULT_ORG", "demo")


def auth_enabled() -> bool:
    return os.environ.get("AUTH_MODE", "none").lower() == "oauth"


class JWTVerifier:
    """Verify RS256/ES256 access tokens against the issuer's JWKS."""

    def __init__(self, issuer: str, audience: str, jwks_url: str | None = None,
                 jwks: dict[str, Any] | None = None, leeway: int = 30):
        self.issuer = issuer
        self.audience = audience
        self.leeway = leeway
        self._static_keys = jwt.PyJWKSet.from_dict(jwks) if jwks else None
        self._client = None if jwks else PyJWKClient(jwks_url or issuer.rstrip("/") + "/.well-known/jwks.json")

    def _key_for(self, token: str):
        if self._static_keys is not None:
            kid = jwt.get_unverified_header(token).get("kid")
            for key in self._static_keys.keys:
                if kid is None or key.key_id == kid:
                    return key.key
            raise jwt.InvalidTokenError("Unknown signing key")
        return self._client.get_signing_key_from_jwt(token).key

    def decode(self, token: str) -> dict[str, Any]:
        return jwt.decode(
            token,
            self._key_for(token),
            algorithms=["RS256", "ES256"],
            audience=self.audience,
            issuer=self.issuer,
            leeway=self.leeway,
            options={"require": ["exp", "iss", "aud"]},
        )

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            claims = self.decode(token)
        except Exception:
            return None
        scopes = _scopes(claims)
        if REQUIRED_SCOPE and REQUIRED_SCOPE not in scopes:
            return None
        aud = claims.get("aud")
        return AccessToken(
            token=token,
            client_id=str(claims.get("azp") or claims.get("client_id") or "unknown"),
            scopes=scopes,
            expires_at=int(claims["exp"]),
            resource=self.audience if (aud == self.audience or (isinstance(aud, list) and self.audience in aud)) else None,
            subject=claims.get("sub"),
            claims=claims,
        )


def _scopes(claims: dict[str, Any]) -> list[str]:
    raw = claims.get("scope") or claims.get("scp") or []
    if isinstance(raw, str):
        return raw.split()
    return list(raw)


def current_org() -> str:
    """Organisation of the caller; the demo organisation when auth is off."""
    if not auth_enabled():
        return DEFAULT_ORG
    token = get_access_token()
    if token is None:
        raise PermissionError("Not authenticated")
    if token.expires_at and token.expires_at < time.time():
        raise PermissionError("Token expired")
    org = (token.claims or {}).get(ORG_CLAIM)
    return str(org) if org else DEFAULT_ORG
