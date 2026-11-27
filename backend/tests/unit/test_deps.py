from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.api.deps import get_current_user
from app.core.exceptions import AuthenticationError, AuthzUnavailableError
from app.core.security import create_access_token, create_refresh_token


@pytest.mark.asyncio
async def test_get_current_user_missing_token_raises_401() -> None:
    db = AsyncMock()
    with pytest.raises(AuthenticationError):
        await get_current_user(token=None, db=db)


@pytest.mark.asyncio
async def test_get_current_user_refresh_token_rejected() -> None:
    db = AsyncMock()
    tok = create_refresh_token(user_id=uuid4())
    with pytest.raises(AuthenticationError):
        await get_current_user(token=tok, db=db)


@pytest.mark.asyncio
async def test_get_current_user_db_timeout_fails_closed_503() -> None:
    db = AsyncMock()
    db.execute = AsyncMock(side_effect=TimeoutError("DB timeout"))
    tok = create_access_token(user_id=uuid4(), tenant_id=uuid4(), roles=["public"])
    with pytest.raises(AuthzUnavailableError) as exc_info:
        await get_current_user(token=tok, db=db)
    assert exc_info.value.status_code == 503


@pytest.mark.asyncio
async def test_get_current_user_active_user_resolved() -> None:
    uid = uuid4()
    tid = uuid4()
    user_obj = SimpleNamespace(id=uid, email="u@example.com", is_platform_operator=False, status="active")
    res = MagicMock()
    res.scalar_one_or_none.return_value = user_obj

    db = AsyncMock()
    db.execute = AsyncMock(side_effect=[MagicMock(), MagicMock(), res])

    tok = create_access_token(user_id=uid, tenant_id=tid, roles=["hr"])
    authed = await get_current_user(token=tok, db=db)
    assert authed.user_id == uid
    assert authed.active_tenant_id == tid
