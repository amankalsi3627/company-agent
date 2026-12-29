"""Signals from the company's own site, collected with a real browser (Playwright).

A browser is needed because many company sites and job boards are empty until their
JavaScript runs. Pages that block automated visitors are recorded as failed, not bypassed.
"""

import ipaddress
import re
import socket
from urllib.parse import urljoin, urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from agent.models import Signal

CAREERS = re.compile(r"\b(careers?|jobs?|join[ -]us|work[ -](with|for|at)|vacanc\w+|hiring)\b", re.I)
OPENINGS = re.compile(
    r"\b(open(ings?| roles?| positions?| jobs?)|(view|see|browse|search|explore|current)\b.{0,15}"
    r"\b(jobs|roles|positions|openings|vacancies))\b",
    re.I,
)
GITHUB = re.compile(r"^https?://(?:www\.)?github\.com/([A-Za-z0-9-]+)/?(?:[?#].*)?$", re.I)
BLOCKED = re.compile(
    r"captcha|verify (that )?you are (a )?human|access denied|attention required|"
    r"checking your browser|unusual traffic",
    re.I,
)


class PageProblem(Exception):
    def __init__(self, message: str, temporary: bool = False):
        super().__init__(message)
        self.temporary = temporary


def is_public_host(host: str) -> bool:
    """Anyone can edit the Sheet, so never let a row point the browser at a private network."""
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
        return bool(addresses) and all(ipaddress.ip_address(a).is_global for a in addresses)
    except (OSError, ValueError, UnicodeError):
        return False


def describe(error: Exception) -> str:
    message = str(error).strip().splitlines()[0] if str(error).strip() else type(error).__name__
    return message[:200]


def pick_link(links: list[dict], pattern: re.Pattern, current: str) -> str | None:
    here = current.split("#")[0].rstrip("/")
    for link in links:
        url = urljoin(current, link["href"]).split("#")[0]
        path = re.sub(r"[-_/.]", " ", urlsplit(url).path)
        if not url.startswith(("http://", "https://")) or url.rstrip("/") == here:
            continue
        if len(link["text"]) < 60 and (pattern.search(link["text"]) or pattern.search(path)):
            return url
    return None


class Browser:
    """One browser for the whole run; a clean context for every company."""

    def __init__(self, allow_private: bool = False):
        self.allow_private = allow_private  # only tests turn this on
        self.hosts: dict[str, bool] = {}

    def __enter__(self):
        self.playwright = sync_playwright().start()
        self.browser = self.playwright.chromium.launch()
        return self

    def __exit__(self, *_):
        try:
            self.browser.close()
        finally:
            self.playwright.stop()

    def _filter(self, route):
        parts = urlsplit(route.request.url)
        host = parts.hostname or ""
        if parts.scheme in ("http", "https") and host not in self.hosts:
            self.hosts[host] = self.allow_private or is_public_host(host)
        allowed = parts.scheme in ("data", "blob") or self.hosts.get(host, False)
        if not allowed or route.request.resource_type in ("image", "media", "font"):
            route.abort()
        else:
            route.continue_()

    def _open(self, page, url: str) -> tuple[str, list[dict]]:
        response = page.goto(url, wait_until="domcontentloaded", timeout=25_000)
        # A redirect can reach a new host after the first check, so check where we ended up.
        host = urlsplit(page.url).hostname or ""
        if not self.allow_private and not is_public_host(host):
            raise PageProblem("Address is not on the public internet")
        try:
            page.wait_for_load_state("networkidle", timeout=6_000)
        except PlaywrightError:
            pass  # busy pages never go quiet; read what is there
        try:  # some sites draw their content late
            page.wait_for_function(
                "document.body && document.body.innerText.trim().length > 300", timeout=10_000
            )
        except PlaywrightError:
            pass  # a genuinely short page
        text = page.evaluate("document.body ? document.body.innerText : ''")
        text = re.sub(r"[ \t\xa0]+", " ", text)
        text = re.sub(r"\s*\n\s*", "\n", text).strip()
        status = response.status if response else 0
        if status in (401, 403, 429) or (len(text) < 1500 and BLOCKED.search(text)):
            raise PageProblem(f"Site blocks automated visitors (HTTP {status}); not bypassed")
        if status >= 400:
            raise PageProblem(f"Page returned HTTP {status}", temporary=status >= 500)
        links = page.evaluate(
            """[...document.querySelectorAll('a[href]')].slice(0, 800).map(
                 a => ({href: a.href, text: (a.innerText || a.ariaLabel || '').trim()}))"""
        )
        return text, [link for link in links if isinstance(link["href"], str)]

    def collect(self, website: str) -> tuple[list[Signal], str | None]:
        """Returns website, careers and openings signals, plus the GitHub account it links to."""
        if not website:
            reason = "No usable website in the Sheet"
            return [Signal(kind="website", status="empty", error=reason),
                    Signal(kind="careers", status="empty", error=reason)], None  # fmt: skip
        host = urlsplit(website).hostname or ""
        if not self.allow_private and not is_public_host(host):
            reason = "Website address does not exist or is not public"
            return [Signal(kind="website", status="failed", url=website, error=reason),
                    Signal(kind="careers", status="failed", url=website, error=reason)], None  # fmt: skip

        context = self.browser.new_context(service_workers="block", accept_downloads=False)
        try:
            context.route("**/*", self._filter)
            page = context.new_page()
            home, links = self._read(page, "website", website, 6_000)
            if home.status == "failed" and website.startswith("https://"):
                retry, links = self._read(page, "website", "http" + website[5:], 6_000)
                home = retry if retry.status != "failed" else home
            github = next((m[1] for a in links if (m := GITHUB.match(a["href"]))), None)

            careers_url = pick_link(links, CAREERS, home.url)
            guessed = careers_url is None
            careers, links = self._read(
                page, "careers", careers_url or urljoin(website + "/", "/careers"), 8_000
            )
            if guessed and careers.status == "failed" and "HTTP 404" in careers.error:
                careers = Signal(kind="careers", status="empty", error="No careers page found")
            signals = [home, careers]
            if careers.status == "ok" and (jobs_url := pick_link(links, OPENINGS, careers.url)):
                signals.append(self._read(page, "openings", jobs_url, 8_000)[0])
            return signals, github
        finally:
            context.close()

    def _read(self, page, kind: str, url: str, limit: int) -> tuple[Signal, list[dict]]:
        try:
            text, links = self._open(page, url)
        except (PageProblem, PlaywrightError) as error:
            temporary = getattr(error, "temporary", "Timeout" in str(error))
            return Signal(
                kind=kind, status="failed", url=url, error=describe(error), temporary=temporary
            ), []
        if len(text) < 150:
            reason = "Page has almost no text"
            return Signal(kind=kind, status="empty", url=page.url, error=reason), links
        return Signal(kind=kind, status="ok", url=page.url, text=text[:limit]), links
