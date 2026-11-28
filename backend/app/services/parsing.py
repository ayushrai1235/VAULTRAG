import asyncio
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pymupdf
from langdetect import DetectorFactory, LangDetectException, detect
from markdown_it import MarkdownIt

from app.core.config import get_settings
from app.core.constants import ErrorCode

DetectorFactory.seed = 0
PARSER_VERSION = "pymupdf-md-v1.0"


@dataclass
class PageContent:
    anchor_type: Literal["page", "section"]
    page_number: int | None
    section_heading: str | None
    text: str


@dataclass
class ParseResult:
    pages: list[PageContent]
    total_pages: int
    language: str = "en"
    non_english_uncalibrated: bool = False
    error_code: ErrorCode | None = None
    error_message: str | None = None


def _detect_language(text: str) -> tuple[str, bool]:
    sample = text.strip()[:4000]
    if len(sample) < 20:
        return "en", False
    try:
        lang = str(detect(sample))
    except LangDetectException:
        return "en", False
    return lang, (lang != "en")


def _slugify_heading(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return f"#{slug or 'section'}"


def _parse_pdf_sync(file_path: str, max_pages: int, max_chars: int) -> ParseResult:
    try:
        doc = pymupdf.open(file_path)
    except (pymupdf.FileDataError, RuntimeError, OSError) as exc:
        return ParseResult(
            pages=[],
            total_pages=0,
            error_code=ErrorCode.ERR_CORRUPTED_FILE,
            error_message=f"Unable to open PDF file: {exc}",
        )

    try:
        if doc.needs_pass or doc.is_encrypted:
            return ParseResult(
                pages=[],
                total_pages=0,
                error_code=ErrorCode.ERR_ENCRYPTED_PDF,
                error_message="Password-protected or encrypted PDFs are not supported.",
            )

        total_pages = doc.page_count
        if total_pages > max_pages:
            return ParseResult(
                pages=[],
                total_pages=total_pages,
                error_code=ErrorCode.ERR_PAGE_LIMIT_EXCEEDED,
                error_message=f"PDF has {total_pages} pages, exceeding limit of {max_pages}.",
            )

        pages: list[PageContent] = []
        total_non_ws = 0
        total_chars = 0
        combined_sample: list[str] = []

        for idx in range(total_pages):
            page = doc.load_page(idx)
            # Sort blocks in top-to-bottom, left-to-right reading order
            blocks = page.get_text("blocks")
            text_blocks = [
                b[4].strip()
                for b in sorted(blocks, key=lambda blk: (round(blk[1], 1), round(blk[0], 1)))
                if len(b) >= 5 and isinstance(b[4], str) and b[4].strip()
            ]
            page_text = "\n\n".join(text_blocks) if text_blocks else page.get_text("text").strip()
            total_chars += len(page_text)
            if total_chars > max_chars:
                return ParseResult(
                    pages=[],
                    total_pages=total_pages,
                    error_code=ErrorCode.ERR_CORRUPTED_FILE,
                    error_message=(
                        f"Extracted text exceeds maximum character limit ({max_chars})."
                    ),
                )
            non_ws = len(re.sub(r"\s+", "", page_text))
            total_non_ws += non_ws
            if page_text:
                combined_sample.append(page_text)
                pages.append(
                    PageContent(
                        anchor_type="page",
                        page_number=idx + 1,
                        section_heading=None,
                        text=page_text,
                    )
                )

        if total_non_ws < 50:
            return ParseResult(
                pages=[],
                total_pages=total_pages,
                error_code=ErrorCode.ERR_EMPTY_TEXT,
                error_message="Document contains fewer than 50 extractable non-whitespace characters.",
            )

        lang, non_en = _detect_language("\n".join(combined_sample))
        return ParseResult(
            pages=pages,
            total_pages=total_pages,
            language=lang,
            non_english_uncalibrated=non_en,
        )
    finally:
        doc.close()


def _parse_markdown_sync(file_path: str, max_chars: int) -> ParseResult:
    try:
        raw = Path(file_path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return ParseResult(
            pages=[],
            total_pages=0,
            error_code=ErrorCode.ERR_CORRUPTED_FILE,
            error_message=f"Unable to read Markdown file: {exc}",
        )

    if len(raw) > max_chars:
        return ParseResult(
            pages=[],
            total_pages=0,
            error_code=ErrorCode.ERR_CORRUPTED_FILE,
            error_message=f"Markdown document exceeds maximum character limit ({max_chars}).",
        )

    if len(re.sub(r"\s+", "", raw)) < 50:
        return ParseResult(
            pages=[],
            total_pages=0,
            error_code=ErrorCode.ERR_EMPTY_TEXT,
            error_message="Document contains fewer than 50 extractable non-whitespace characters.",
        )

    md = MarkdownIt("commonmark").enable("table")
    tokens = md.parse(raw)
    lines = raw.splitlines()

    # Collect heading line positions using AST tokens
    heading_starts: list[tuple[int, str]] = []
    for idx, tok in enumerate(tokens):
        if tok.type == "heading_open" and tok.map:
            inline_tok = tokens[idx + 1] if idx + 1 < len(tokens) else None
            heading_text = inline_tok.content.strip() if inline_tok else "Section"
            heading_starts.append((tok.map[0], heading_text))

    sections: list[PageContent] = []
    if not heading_starts:
        sections.append(
            PageContent(
                anchor_type="section",
                page_number=None,
                section_heading="#document",
                text=raw.strip(),
            )
        )
    else:
        first_line = heading_starts[0][0]
        if first_line > 0:
            preamble = "\n".join(lines[:first_line]).strip()
            if preamble:
                sections.append(
                    PageContent(
                        anchor_type="section",
                        page_number=None,
                        section_heading="#overview",
                        text=preamble,
                    )
                )

        for i, (start_line, heading_title) in enumerate(heading_starts):
            end_line = heading_starts[i + 1][0] if i + 1 < len(heading_starts) else len(lines)
            sec_text = "\n".join(lines[start_line:end_line]).strip()
            if sec_text:
                sections.append(
                    PageContent(
                        anchor_type="section",
                        page_number=None,
                        section_heading=_slugify_heading(heading_title),
                        text=sec_text,
                    )
                )

    lang, non_en = _detect_language(raw)
    return ParseResult(
        pages=sections,
        total_pages=len(sections),
        language=lang,
        non_english_uncalibrated=non_en,
    )


async def parse_pdf(file_path: str) -> ParseResult:
    """Parse a PDF asynchronously in a worker thread with timeout and size guardrails."""
    settings = get_settings()
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(
                _parse_pdf_sync,
                file_path,
                settings.MAX_PAGES,
                settings.MAX_EXTRACTED_CHARS,
            ),
            timeout=settings.PARSE_TIMEOUT_SECONDS,
        )
    except TimeoutError:
        return ParseResult(
            pages=[],
            total_pages=0,
            error_code=ErrorCode.ERR_CORRUPTED_FILE,
            error_message="Document parsing timed out.",
        )


async def parse_markdown(file_path: str) -> ParseResult:
    """Parse a Markdown document asynchronously with timeout and size guardrails."""
    settings = get_settings()
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(
                _parse_markdown_sync, file_path, settings.MAX_EXTRACTED_CHARS
            ),
            timeout=settings.PARSE_TIMEOUT_SECONDS,
        )
    except TimeoutError:
        return ParseResult(
            pages=[],
            total_pages=0,
            error_code=ErrorCode.ERR_CORRUPTED_FILE,
            error_message="Document parsing timed out.",
        )
