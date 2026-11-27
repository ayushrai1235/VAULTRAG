from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest

from app.core.config import get_settings
from app.core.exceptions import AuthenticationError
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)


def test_password_hashing_roundtrip() -> None:
    hashed = hash_password("StrongPass123!")
    assert hashed != "StrongPass123!"
    assert verify_password("StrongPass123!", hashed) is True
    assert verify_password("WrongPass", hashed) is False


def test_access_token_roundtrip_and_claims() -> None:
    uid = uuid4()
    tid = uuid4()
    token = create_access_token(user_id=uid, tenant_id=tid, roles=["hr", "public"])
    payload = decode_token(token, expected_type="access")
    assert payload["sub"] == str(uid)
    assert payload["tid"] == str(tid)
    assert payload["roles"] == ["hr", "public"]
    assert payload["type"] == "access"


def test_expired_jwt_rejected() -> None:
    settings = get_settings()
    expired = jwt.encode(
        {
            "sub": str(uuid4()),
            "exp": datetime.now(UTC) - timedelta(minutes=5),
            "iss": "vaultrag",
            "aud": "vaultrag-api",
            "type": "access",
        },
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )
    with pytest.raises(AuthenticationError):
        decode_token(expired, expected_type="access")


def test_bad_signature_rejected() -> None:
    bad = jwt.encode(
        {
            "sub": str(uuid4()),
            "exp": datetime.now(UTC) + timedelta(minutes=10),
            "iss": "vaultrag",
            "aud": "vaultrag-api",
            "type": "access",
        },
        "wrong-secret-key-0000000000000000",
        algorithm="HS256",
    )
    with pytest.raises(AuthenticationError):
        decode_token(bad, expected_type="access")


def test_refresh_token_cannot_be_used_as_access_token() -> None:
    uid = uuid4()
    refresh_tok = create_refresh_token(user_id=uid)
    with pytest.raises(AuthenticationError):
        decode_token(refresh_tok, expected_type="access")

    decoded = decode_token(refresh_tok, expected_type="refresh")
    assert decoded["sub"] == str(uid)
    assert decoded["type"] == "refresh"
