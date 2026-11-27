from app.services.qdrant_client import chunk_point_id


def test_chunk_point_id_is_deterministic_uuid() -> None:
    p1 = chunk_point_id("tenant-1", "doc-1", 2, 14, 0)
    p2 = chunk_point_id("tenant-1", "doc-1", 2, 14, 0)
    p3 = chunk_point_id("tenant-1", "doc-1", 3, 14, 0)
    assert p1 == p2
    assert p1 != p3
    assert len(p1) == 36
