"""Automated security test suite for FindIt AI authentication, JWT revocation, RBAC, and privacy protection."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt
import pytest
from bson import ObjectId
from fastapi import HTTPException

from app.core.config import get_settings
from app.core.rate_limit import SlidingWindowRateLimiter
from app.core.security import (
    ACCESS_TOKEN_COOKIE_NAME,
    create_access_token,
    decode_access_token,
    hash_password,
    needs_password_rehash,
    revoke_token,
    validate_password_strength,
    verify_password,
)
from app.db import mongodb
from app.models.documents import serialize_item
from scripts.run_multi_agent_demo import _InMemoryCollection, _InMemoryDatabase


class _AuthTestDatabase(_InMemoryDatabase):
    def __init__(self) -> None:
        super().__init__()
        self.revoked_tokens = _InMemoryCollection()


@pytest.fixture
def auth_db(monkeypatch):
    db = _AuthTestDatabase()
    monkeypatch.setattr(mongodb.mongo, "db", db)
    return db


def test_argon2id_password_hashing_never_stores_plaintext():
    plain = "CampusSecure2026"
    hashed = hash_password(plain)
    assert hashed.startswith("$argon2id$")
    assert plain not in hashed
    assert verify_password(plain, hashed) is True
    assert verify_password("WrongPass2026", hashed) is False
    assert needs_password_rehash(hashed) is False
    assert needs_password_rehash("legacy_salt:legacy_hex") is True


def test_password_strength_validation_rejects_weak_passwords():
    for weak in ("short1", "onlyletters", "12345678"):
        with pytest.raises(HTTPException) as exc:
            validate_password_strength(weak)
        assert exc.value.status_code == 400
    validate_password_strength("StrongCampus99")


def test_jwt_generation_verification_and_expiration_enforcement():
    settings = get_settings()
    uid = str(ObjectId())
    token = create_access_token(uid, "student@campus.edu", "student")
    payload = decode_access_token(token)
    assert payload["sub"] == uid
    assert payload["role"] == "student"
    assert "jti" in payload and "exp" in payload and "iat" in payload

    # Expired token MUST fail with 401
    expired_payload = {
        "sub": uid,
        "jti": "expired-jti",
        "email": "student@campus.edu",
        "role": "student",
        "iat": int((datetime.now(timezone.utc) - timedelta(hours=2)).timestamp()),
        "exp": int((datetime.now(timezone.utc) - timedelta(minutes=5)).timestamp()),
    }
    expired_token = jwt.encode(expired_payload, settings.get_jwt_secret(), algorithm=settings.jwt_algorithm)
    with pytest.raises(HTTPException) as exc:
        decode_access_token(expired_token)
    assert exc.value.status_code == 401

    # Tampered signature MUST fail with 401
    tampered = jwt.encode(payload, "wrong-signing-secret-key", algorithm=settings.jwt_algorithm)
    with pytest.raises(HTTPException) as exc2:
        decode_access_token(tampered)
    assert exc2.value.status_code == 401


@pytest.mark.asyncio
async def test_server_side_token_revocation_persists_jti(auth_db):
    exp_ts = int((datetime.now(timezone.utc) + timedelta(minutes=30)).timestamp())
    await revoke_token("jti-test-1234", exp_ts)
    stored = await auth_db.revoked_tokens.find_one({"jti": "jti-test-1234"})
    assert stored is not None
    assert stored["jti"] == "jti-test-1234"


def test_sensitive_ownership_clue_redacted_for_other_students():
    owner_id = str(ObjectId())
    other_student_id = str(ObjectId())
    admin_id = str(ObjectId())
    item_doc = {
        "_id": ObjectId(),
        "reportCode": "FND-22222",
        "userId": ObjectId(owner_id),
        "reportedBy": owner_id,
        "reporterName": "Finder One",
        "reporterEmail": "finder@campus.edu",
        "type": "found",
        "itemName": "Leather Wallet",
        "description": "Found brown leather wallet near Student Union.",
        "category": "ID Cards & Keys",
        "location": "Student Union Commons",
        "date": "2026-12-09",
        "time": "12:00",
        "hiddenDetail": "Contains a blue metro pass and initials K.R.",
        "status": "open",
        "createdAt": "2026-12-09T12:00:00+00:00",
        "updatedAt": "2026-12-09T12:00:00+00:00",
    }

    # Unrelated student MUST NOT receive hiddenDetail
    student_view = serialize_item(item_doc, viewer_id=other_student_id, viewer_role="student")
    assert "hiddenDetail" not in student_view

    # Original reporter and Campus Administrator MAY see hiddenDetail
    owner_view = serialize_item(item_doc, viewer_id=owner_id, viewer_role="student")
    admin_view = serialize_item(item_doc, viewer_id=admin_id, viewer_role="admin")
    assert owner_view.get("hiddenDetail") == item_doc["hiddenDetail"]
    assert admin_view.get("hiddenDetail") == item_doc["hiddenDetail"]


@pytest.mark.asyncio
async def test_sliding_window_rate_limiter_enforces_429():
    limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=60)

    class _FakeClient:
        host = "198.51.100.42"

    class _FakeRequest:
        headers: dict[str, str] = {}
        client = _FakeClient()

    req = _FakeRequest()
    await limiter(req)  # type: ignore[arg-type]
    await limiter(req)  # type: ignore[arg-type]
    with pytest.raises(HTTPException) as exc:
        await limiter(req)  # type: ignore[arg-type]
    assert exc.value.status_code == 429
    assert ACCESS_TOKEN_COOKIE_NAME == "findit_access_token"
