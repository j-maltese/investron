import logging
import time

import httpx
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import jwt, JWTError
from app.config import get_settings

logger = logging.getLogger(__name__)

# auto_error=False so missing tokens don't 403 before we can check DEBUG mode
security = HTTPBearer(auto_error=False)

# Hardcoded dev user returned when DEBUG=true — safe because DEBUG is never
# true in production (Railway doesn't set it).
_DEV_USER = {
    "id": "dev-user-001",
    "email": "dev@investron.local",
    "role": "authenticated",
}

# ---------------------------------------------------------------------------
# JWKS cache — Supabase publishes signing keys at a well-known endpoint.
# We cache for 5 minutes to avoid fetching on every request.
# ---------------------------------------------------------------------------
_jwks_cache: dict | None = None
_jwks_fetched_at: float = 0
_JWKS_TTL = 300  # seconds

# Only asymmetric algorithms are accepted. Supabase signs user tokens with the
# project's current signing key (ECC P-256 → ES256). RS256 is allowed in case the
# key is ever rotated to RSA. HS256 (shared secret) is intentionally excluded.
_ALLOWED_ALGS = {"ES256", "RS256"}


async def _get_supabase_jwks(supabase_url: str) -> dict:
    """Fetch and cache Supabase's public JWKS (signing keys)."""
    global _jwks_cache, _jwks_fetched_at
    now = time.time()
    if _jwks_cache and (now - _jwks_fetched_at) < _JWKS_TTL:
        return _jwks_cache

    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{supabase_url}/auth/v1/.well-known/jwks.json",
            timeout=10,
        )
        resp.raise_for_status()
        _jwks_cache = resp.json()
        _jwks_fetched_at = now
        logger.info(f"Fetched JWKS from Supabase ({len(_jwks_cache.get('keys', []))} keys)")
        return _jwks_cache


def _extract_user(payload: dict) -> dict:
    """Extract user info from a verified JWT payload."""
    user_id = payload.get("sub")
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token: missing user ID",
        )
    return {
        "id": user_id,
        "email": payload.get("email"),
        "role": payload.get("role"),
    }


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
) -> dict:
    """Validate Supabase JWT token and return user info.

    When DEBUG=true, skips JWT verification and returns a hardcoded test user
    so the full app works locally without a Supabase account.

    Production verification is JWKS-only: tokens must be signed with one of
    Supabase's asymmetric signing keys (ES256/RS256), checked against the public
    keys Supabase publishes. There is deliberately NO shared-secret (HS256) path —
    see the SECURITY note below.
    """
    settings = get_settings()

    # Dev bypass: return fake user without any token validation
    if settings.debug:
        logger.debug("DEBUG mode: returning dev user (JWT verification skipped)")
        return _DEV_USER

    # Production: require and validate JWT
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = credentials.credentials
    try:
        header = jwt.get_unverified_header(token)
    except JWTError:
        # Garbage that isn't even a JWT — reject cleanly instead of a 500.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )
    kid = header.get("kid")
    alg = header.get("alg")

    # SECURITY — why there is no HS256 / shared-secret fallback here anymore:
    #
    # The project moved to an ECC (P-256) signing key in early 2026; every real
    # Supabase token since then is ES256 and carries a `kid`. The old HS256 path
    # verified against SUPABASE_JWT_SECRET (and, worse, fell back to the PUBLIC
    # publishable key when that was unset). After the Oct 2026 Railway incident that
    # secret must be treated as leaked, so any HS256 path would only ever accept
    # *forged* tokens. Removing it means a leaked shared secret can no longer mint
    # a login here, regardless of what is set in the environment.
    #
    # We also pin the algorithm: the token header is attacker-controlled, so we only
    # accept asymmetric algorithms, and the header's alg must match the key's own alg.
    # This blocks "algorithm confusion" tricks (e.g. claiming HS256 and using the
    # public key as an HMAC secret).
    if alg not in _ALLOWED_ALGS or not kid or not settings.supabase_url:
        logger.warning(f"Rejected token: alg={alg!r}, kid present={bool(kid)}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )

    # Supabase publishes its public signing keys at {url}/auth/v1/.well-known/jwks.json
    try:
        jwks = await _get_supabase_jwks(settings.supabase_url)
        for key in jwks.get("keys", []):
            if key.get("kid") != kid:
                continue
            key_alg = key.get("alg")
            if key_alg and key_alg != alg:
                logger.warning(f"Rejected token: header alg {alg} != key alg {key_alg} (kid={kid})")
                break
            payload = jwt.decode(
                token,
                key,
                algorithms=[alg],
                options={"verify_aud": False},
            )
            return _extract_user(payload)
        else:
            logger.warning(f"No JWKS key matched kid={kid}")
    except JWTError as e:
        logger.error(f"JWKS verification failed: {e}")
    except Exception as e:
        logger.error(f"JWKS fetch/parse error: {e}")

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired token",
    )
