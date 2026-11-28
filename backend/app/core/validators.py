import re

from fastapi import status

from app.core.exceptions import VaultRAGError

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}[a-z0-9]$|^[a-z0-9]$")
ROLE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,31}$")
RESERVED_ROLES = frozenset({"admin", "public"})


def normalize_email(raw_email: str) -> str:
    """Trim, lowercase, and validate basic email format."""
    email = raw_email.strip().lower()
    if not email or len(email) > 255 or not _EMAIL_RE.match(email):
        raise VaultRAGError(
            detail="Please provide a valid email address.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    return email


def normalize_company_slug(company_name: str, company_slug: str | None = None) -> str:
    """Validate an explicit slug or derive a clean URL-safe slug from company_name."""
    if company_slug is not None and company_slug.strip():
        slug = company_slug.strip().lower()
        if not _SLUG_RE.match(slug):
            raise VaultRAGError(
                detail="Company slug must contain only lowercase letters, numbers, and hyphens.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )
        return slug

    auto = re.sub(r"[^a-z0-9]+", "-", company_name.strip().lower()).strip("-")[:64].strip("-")
    if not auto:
        raise VaultRAGError(
            detail="Company name must contain at least one letter or number.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    return auto


def normalize_role_name(raw_role: str) -> str:
    """Normalize and validate a role identifier against ^[a-z0-9][a-z0-9_-]{1,31}$."""
    role = raw_role.strip().lower()
    if not ROLE_NAME_RE.match(role):
        raise VaultRAGError(
            detail=(
                f"Invalid role '{raw_role}'. Roles must be 2-32 lowercase alphanumeric "
                "characters, hyphens, or underscores."
            ),
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    return role


def normalize_roles_list(roles: list[str], *, ensure_public: bool = False) -> list[str]:
    """Deduplicate and validate a list of role identifiers."""
    seen: set[str] = set()
    normalized: list[str] = []
    for raw in roles:
        if not raw.strip():
            continue
        role = normalize_role_name(raw)
        if role not in seen:
            seen.add(role)
            normalized.append(role)

    if (ensure_public and "public" not in seen) or not normalized:
        normalized.append("public")
    return normalized
