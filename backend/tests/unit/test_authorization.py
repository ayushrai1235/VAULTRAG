from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.core.authorization import AuthorizationService
from app.core.exceptions import AuthzUnavailableError, ForbiddenError


def _mock_result(scalar=None, rows=None):
    res = MagicMock()
    res.scalar_one_or_none.return_value = scalar
    res.all.return_value = rows or []
    return res


@pytest.mark.asyncio
async def test_compute_acl_tokens() -> None:
    uid = uuid4()
    membership = SimpleNamespace(user_id=uid, roles=["hr", "public"], is_tenant_admin=False)
    authz = AuthorizationService()
    tokens = authz.compute_acl_tokens(membership)
    assert tokens == ["role:hr", "role:public", f"user:{uid}"]


@pytest.mark.asyncio
async def test_resolve_membership_revoked_raises_forbidden() -> None:
    db = AsyncMock()
    db.execute = AsyncMock(side_effect=[MagicMock(), _mock_result(scalar=None)])
    authz = AuthorizationService()
    with pytest.raises(ForbiddenError):
        await authz.resolve_membership(db, uuid4(), uuid4())


@pytest.mark.asyncio
async def test_check_document_access_role_scoped() -> None:
    uid = uuid4()
    tid = uuid4()
    doc_id = uuid4()
    membership = SimpleNamespace(user_id=uid, roles=["hr", "public"], is_tenant_admin=False)
    doc = SimpleNamespace(id=doc_id, tenant_id=tid, status="indexed", deleted_at=None)

    # Sequence of db.execute calls:
    # 1. set_tenant_context
    # 2. resolve_membership -> membership
    # 3. Document query -> doc
    # 4. DocumentPermission query -> perm id (authorized)
    db = AsyncMock()
    db.execute = AsyncMock(
        side_effect=[
            MagicMock(),
            _mock_result(scalar=membership),
            _mock_result(scalar=doc),
            _mock_result(scalar=uuid4()),
        ]
    )
    authz = AuthorizationService()
    assert await authz.check_document_access(db, uid, tid, doc_id) is True

    # Now simulate finance doc without permission
    db.execute = AsyncMock(
        side_effect=[
            MagicMock(),
            _mock_result(scalar=membership),
            _mock_result(scalar=doc),
            _mock_result(scalar=None),
        ]
    )
    assert await authz.check_document_access(db, uid, tid, doc_id) is False


@pytest.mark.asyncio
async def test_check_document_access_admin_sees_all_tenant_docs() -> None:
    uid = uuid4()
    tid = uuid4()
    doc_id = uuid4()
    membership = SimpleNamespace(user_id=uid, roles=["public"], is_tenant_admin=True)
    doc = SimpleNamespace(id=doc_id, tenant_id=tid, status="indexed", deleted_at=None)

    db = AsyncMock()
    db.execute = AsyncMock(
        side_effect=[
            MagicMock(),
            _mock_result(scalar=membership),
            _mock_result(scalar=doc),
        ]
    )
    authz = AuthorizationService()
    assert await authz.check_document_access(db, uid, tid, doc_id) is True


@pytest.mark.asyncio
async def test_batch_filter_chunks_drops_stale_or_revoked() -> None:
    uid = uuid4()
    tid = uuid4()
    doc_ok = uuid4()
    doc_stale = uuid4()
    c1, c2, c3 = uuid4(), uuid4(), uuid4()
    membership = SimpleNamespace(user_id=uid, roles=["hr"], is_tenant_admin=False)

    db = AsyncMock()
    db.execute = AsyncMock(
        side_effect=[
            MagicMock(),
            _mock_result(scalar=membership),
            _mock_result(rows=[(doc_ok, 2)]),
        ]
    )
    authz = AuthorizationService()
    allowed = await authz.batch_filter_chunks(
        db,
        uid,
        tid,
        [(c1, doc_ok, 2), (c2, doc_ok, 1), (c3, doc_stale, 1)],
    )
    assert allowed == {c1}


@pytest.mark.asyncio
async def test_resolve_membership_db_timeout_fails_closed() -> None:
    db = AsyncMock()
    db.execute = AsyncMock(side_effect=TimeoutError("DB timed out"))
    authz = AuthorizationService()
    with pytest.raises(AuthzUnavailableError) as exc_info:
        await authz.resolve_membership(db, uuid4(), uuid4())
    assert exc_info.value.status_code == 503
