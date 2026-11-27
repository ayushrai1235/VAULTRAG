import re
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from app.services.parsing import PageContent
from app.services.qdrant_client import chunk_point_id

CHUNKING_VERSION = "contextual-v1.0"
_TOKEN_RE = re.compile(r"\S+")


@dataclass
class ChunkResult:
    chunk_id: UUID
    raw_text: str
    contextualized_text: str
    anchor_type: Literal["page", "section"]
    page_number: int | None
    section_heading: str | None
    chunk_index: int
    token_count: int


def _split_tokens_with_overlap(
    text: str, chunk_size: int, overlap: int
) -> list[tuple[str, int]]:
    matches = list(_TOKEN_RE.finditer(text))
    if not matches:
        return []
    if len(matches) <= chunk_size:
        return [(text.strip(), len(matches))]

    chunks: list[tuple[str, int]] = []
    step = max(1, chunk_size - overlap)
    start_idx = 0
    while start_idx < len(matches):
        end_idx = min(len(matches), start_idx + chunk_size)
        char_start = matches[start_idx].start()
        char_end = matches[end_idx - 1].end()
        segment = text[char_start:char_end].strip()
        if segment:
            chunks.append((segment, end_idx - start_idx))
        if end_idx >= len(matches):
            break
        start_idx += step
    return chunks


def chunk_document(
    *,
    tenant_id: UUID,
    doc_id: UUID,
    document_version: int,
    doc_title: str,
    pages: list[PageContent],
    chunk_size: int = 500,
    overlap: int = 60,
) -> list[ChunkResult]:
    """Chunk parsed pages/sections with deterministic structural context prepending.

    PDF chunks never cross page boundaries. Every chunk receives a deterministic
    UUIDv5 ID derived from (tenant_id, doc_id, version, page_or_section, chunk_index).
    """
    results: list[ChunkResult] = []
    global_idx = 0

    for page in pages:
        split_items = _split_tokens_with_overlap(page.text, chunk_size, overlap)
        anchor_key: int | str = (
            page.page_number
            if page.anchor_type == "page" and page.page_number is not None
            else (page.section_heading or "section")
        )
        anchor_label = (
            f"Page {page.page_number}"
            if page.anchor_type == "page" and page.page_number is not None
            else f"Section {page.section_heading or '#document'}"
        )
        section_label = page.section_heading or "Body"

        for raw_segment, tok_count in split_items:
            cid = UUID(
                chunk_point_id(
                    str(tenant_id),
                    str(doc_id),
                    document_version,
                    anchor_key,
                    global_idx,
                )
            )
            contextualized = (
                f"[Document: {doc_title} | Section: {section_label} | {anchor_label}]\n"
                f"{raw_segment}"
            )
            results.append(
                ChunkResult(
                    chunk_id=cid,
                    raw_text=raw_segment,
                    contextualized_text=contextualized,
                    anchor_type=page.anchor_type,
                    page_number=page.page_number,
                    section_heading=page.section_heading,
                    chunk_index=global_idx,
                    token_count=tok_count,
                )
            )
            global_idx += 1

    return results
