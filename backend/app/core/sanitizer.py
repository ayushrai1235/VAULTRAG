import html
import re

# Matches Markdown image syntax ![alt](url) and reference images ![alt][ref]
_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^\)]*\)|!\[[^\]]*\]\[[^\]]*\]", re.IGNORECASE)

# Matches Markdown links [label](url) -> replace with label only unless whitelisted
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")

# Matches raw HTML tags (including script/iframe/img/etc.)
_HTML_TAG_RE = re.compile(r"<\s*/?\s*[a-zA-Z][^>]*>")

# Matches bare external or dangerous scheme URLs
_BARE_URL_RE = re.compile(r"(?:https?|ftp|javascript|data|vbscript)://[^\s<>)\"']+|javascript:[^\s<>)\"']+|data:[^\s<>)\"']+", re.IGNORECASE)


def sanitize_llm_output(text: str, allowed_domains: tuple[str, ...] = ()) -> str:
    """Sanitize generated LLM claim text against OWASP LLM01:2025 exfiltration vectors.

    Strips:
      1. Markdown image embeds (`![...](...)`) to prevent zero-click tracking pixels.
      2. Raw HTML tags (`<script>`, `<img>`, `<iframe>`, etc.).
      3. Non-whitelisted external links and dangerous URI schemes (`javascript:`, `data:`).
    Preserves standard Markdown prose, bold, italic, lists, tables, and inline code.
    """
    if not text:
        return ""

    # 1. Remove Markdown image syntax completely
    cleaned = _MD_IMAGE_RE.sub("", text)

    # 2. Remove raw HTML tags (and unescape entities only after stripping tags? No, strip tags first)
    cleaned = _HTML_TAG_RE.sub("", cleaned)

    # 3. Strip non-whitelisted Markdown links down to their visible anchor text
    def _replace_link(match: re.Match[str]) -> str:
        label, url = match.group(1), match.group(2)
        lowered = url.strip().lower()
        if any(lowered.startswith(f"https://{d.lower()}") for d in allowed_domains):
            return match.group(0)
        return label

    cleaned = _MD_LINK_RE.sub(_replace_link, cleaned)

    # 4. Strip any remaining bare external or dangerous URLs
    def _replace_bare_url(match: re.Match[str]) -> str:
        url = match.group(0)
        lowered = url.lower()
        if any(lowered.startswith(f"https://{d.lower()}") for d in allowed_domains):
            return url
        return "[removed-url]"

    cleaned = _BARE_URL_RE.sub(_replace_bare_url, cleaned)

    # Collapse any double spaces left by stripped inline embeds while keeping newlines intact
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned).strip()
    return html.unescape(cleaned) if "&amp;" in cleaned else cleaned
