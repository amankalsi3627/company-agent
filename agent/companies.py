"""Turn whatever someone typed in the Sheet into one stable identity per company."""

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

# Profile pages on these sites are not a company's own website.
SHARED_HOSTS = (
    "linkedin.com", "facebook.com", "instagram.com", "x.com", "twitter.com",
    "crunchbase.com", "github.com", "google.com", "wikipedia.org", "youtube.com",
)  # fmt: skip


@dataclass(frozen=True)
class Company:
    key: str  # unique in the database, so the same company is never stored twice
    name: str
    website: str  # "" when missing or unusable


def clean_website(raw: str) -> str:
    raw = raw.strip()
    if not raw or re.search(r"\s", raw):
        return ""
    if "://" not in raw:
        raw = f"https://{raw}"
    try:
        parts = urlsplit(raw)
        host = (parts.hostname or "").lower().rstrip(".")
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not re.fullmatch(r"[^.]+(\.[^.]+)+", host):
        return ""
    if any(host == h or host.endswith(f".{h}") for h in SHARED_HOSTS):
        return ""
    return f"{parts.scheme}://{host}{parts.path.rstrip('/')}"


def identify(name: str, website: str) -> Company | None:
    name = re.sub(r"\s+", " ", name).strip()[:120]
    site = clean_website(website)
    if site:
        host = (urlsplit(site).hostname or "").removeprefix("www.")
        return Company(f"site:{host}", name or host, site)
    if name:
        return Company(f"name:{name.casefold()}", name, "")
    return None
