from pathlib import Path
from uuid import uuid4

import pymupdf
import pytest

from app.core.constants import ErrorCode
from app.services.chunking import chunk_document
from app.services.parsing import parse_markdown, parse_pdf


def _make_pdf(path: Path, pages_text: list[str], encrypt_password: str | None = None) -> None:
    doc = pymupdf.open()
    for text in pages_text:
        page = doc.new_page()
        page.insert_text((72, 72), text)
    if encrypt_password:
        doc.save(
            str(path),
            encryption=pymupdf.PDF_ENCRYPT_AES_256,
            owner_pw=encrypt_password,
            user_pw=encrypt_password,
        )
    else:
        doc.save(str(path))
    doc.close()


@pytest.mark.asyncio
async def test_parse_pdf_and_contextual_chunking(tmp_path: Path) -> None:
    pdf_path = tmp_path / "handbook.pdf"
    p1 = "Full-time employees receive 21 days of paid annual leave per calendar year. " * 3
    p2 = "Expense reports must be submitted within 14 days of travel completion. " * 3
    _make_pdf(pdf_path, [p1, p2])

    parsed = await parse_pdf(str(pdf_path))
    assert parsed.error_code is None
    assert parsed.total_pages == 2
    assert parsed.pages[0].page_number == 1
    assert parsed.pages[1].page_number == 2

    tid, did = uuid4(), uuid4()
    chunks = chunk_document(
        tenant_id=tid,
        doc_id=did,
        document_version=1,
        doc_title="handbook.pdf",
        pages=parsed.pages,
        chunk_size=500,
        overlap=60,
    )
    assert len(chunks) == 2
    assert chunks[0].page_number == 1
    assert chunks[1].page_number == 2
    assert chunks[0].contextualized_text.startswith(
        "[Document: handbook.pdf | Section: Body | Page 1]"
    )
    assert "annual leave" in chunks[0].raw_text


@pytest.mark.asyncio
async def test_parse_pdf_guardrails(tmp_path: Path) -> None:
    enc_path = tmp_path / "encrypted.pdf"
    _make_pdf(enc_path, ["Secret content that is long enough to pass empty check." * 2], encrypt_password="pw")
    res_enc = await parse_pdf(str(enc_path))
    assert res_enc.error_code == ErrorCode.ERR_ENCRYPTED_PDF

    empty_path = tmp_path / "empty.pdf"
    _make_pdf(empty_path, ["Hi"])
    res_empty = await parse_pdf(str(empty_path))
    assert res_empty.error_code == ErrorCode.ERR_EMPTY_TEXT


@pytest.mark.asyncio
async def test_parse_markdown_sections(tmp_path: Path) -> None:
    md_path = tmp_path / "policy.md"
    md_path.write_text(
        "# Leave Policy\n\nFull-time employees receive 21 days of paid leave annually.\n\n"
        "## Intern Policy\n\nInterns receive 5 days of paid sick leave per term.\n",
        encoding="utf-8",
    )
    parsed = await parse_markdown(str(md_path))
    assert parsed.error_code is None
    assert len(parsed.pages) == 2
    assert parsed.pages[0].anchor_type == "section"
    assert parsed.pages[0].section_heading == "#leave-policy"
    assert parsed.pages[1].section_heading == "#intern-policy"
