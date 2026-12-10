"""Argon2id password hashing, PyJWT token generation/revocation, and RBAC dependencies."""

import hashlib
import hmac
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from bson import ObjectId
from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import get_settings
from app.db.mongodb import get_database
from app.models.documents import serialize_user

bearer_scheme = HTTPBearer(auto_error=False)
ACCESS_TOKEN_COOKIE_NAME = "findit_access_token"

# Actively maintained Argon2id password hasher (OWASP recommended parameters)
_argon2_hasher = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=4,
    hash_len=32,
    salt_len=16,
)


def validate_password_strength(password: str) -> None:
    if len(password) < 8:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must be at least 8 characters long.",
        )
    if len(password) > 128:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must not exceed 128 characters.",
        )
    if not re.search(r"[A-Za-z]", password) or not re.search(r"[0-9]", password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must contain at least one letter and one number.",
        )


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _argon2_hasher.hash(password)


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a password against an Argon2id hash (with fallback for legacy scrypt hashes)."""
    if stored_hash.startswith("$argon2"):
        try:
            return _argon2_hasher.verify(stored_hash, password)
        except (VerifyMismatchError, InvalidHashError):
            return False

    # Backward-compatible verification for existing scrypt hashes
    parts = stored_hash.split(":")
    if len(parts) != 2:
        return False
    salt, expected_hex = parts
    if not salt or not expected_hex:
        return False
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt.encode("utf-8"),
        n=16384,
        r=8,
        p=1,
        dklen=64,
    ).hex()
    return hmac.compare_digest(derived, expected_hex)


def needs_password_rehash(stored_hash: str) -> bool:
    """Return True if a legacy scrypt hash or outdated Argon2id parameter set should be upgraded."""
    if not stored_hash.startswith("$argon2"):
        return True
    try:
        return _argon2_hasher.check_needs_rehash(stored_hash)
    except Exception:
        return True


def verify_constant_time(candidate: str, expected: str) -> bool:
    return hmac.compare_digest(candidate.encode("utf-8"), expected.encode("utf-8"))


def create_access_token(user_id: str, email: str, role: str) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=settings.jwt_expire_minutes)
    payload = {
        "sub": user_id,
        "jti": str(uuid.uuid4()),
        "email": email,
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    return jwt.encode(payload, settings.get_jwt_secret(), algorithm=settings.jwt_algorithm)


def set_auth_cookie(response: Response, token: str) -> None:
    """Attach an HttpOnly, SameSite, Secure (in production) session cookie."""
    settings = get_settings()
    is_prod = settings.environment.lower() == "production"
    response.set_cookie(
        key=ACCESS_TOKEN_COOKIE_NAME,
        value=token,
        max_age=settings.jwt_expire_minutes * 60,
        httponly=True,
        secure=is_prod,
        samesite="none" if is_prod else "lax",
        path="/api",
    )


def clear_auth_cookie(response: Response) -> None:
    """Clear the HttpOnly auth cookie on logout."""
    settings = get_settings()
    is_prod = settings.environment.lower() == "production"
    response.delete_cookie(
        key=ACCESS_TOKEN_COOKIE_NAME,
        httponly=True,
        secure=is_prod,
        samesite="none" if is_prod else "lax",
        path="/api",
    )


def decode_access_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.get_jwt_secret(),
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "jti", "exp", "iat"]},
        )
        return payload
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired. Please sign in again.",
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
        ) from exc


async def revoke_token(jti: str, exp_timestamp: int) -> None:
    """Persist a revoked JWT identifier in MongoDB with TTL auto-cleanup."""
    db = get_database()
    expires_dt = datetime.fromtimestamp(exp_timestamp, tz=timezone.utc)
    await db.revoked_tokens.update_one(
        {"jti": jti},
        {"$setOnInsert": {"jti": jti, "expiresAt": expires_dt, "revokedAt": datetime.now(timezone.utc)}},
        upsert=True,
    )


async def get_current_token_payload(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> dict[str, Any]:
    token: str | None = None
    if credentials and credentials.scheme.lower() == "bearer":
        token = credentials.credentials
    else:
        token = request.cookies.get(ACCESS_TOKEN_COOKIE_NAME)

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please sign in.",
        )
    payload = decode_access_token(token)
    db = get_database()
    if await db.revoked_tokens.find_one({"jti": payload["jti"]}):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="This session has been signed out. Please sign in again.",
        )
    return payload


async def get_current_user(
    payload: dict[str, Any] = Depends(get_current_token_payload),
) -> dict[str, Any]:
    user_id = payload.get("sub")
    if not user_id or not ObjectId.is_valid(user_id):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user identifier in token.",
        )

    db = get_database()
    user_doc = await db.users.find_one({"_id": ObjectId(user_id)})
    if not user_doc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account no longer exists.",
        )
    # Role is strictly loaded from MongoDB—never trusted from client input
    return serialize_user(user_doc)


def require_role(*allowed_roles: str):
    async def _dependency(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        if current_user.get("role") not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient role permissions for this resource.",
            )
        return current_user

    return _dependency


require_admin = require_role("admin")
require_student = require_role("student")
