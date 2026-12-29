"""Recent headlines from the Google News RSS feed."""

import re
import time
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

import httpx

from agent.models import Link, Signal

FEED = "https://news.google.com/rss/search"
SUFFIX = re.compile(
    r"[,\s]+(inc|llc|ltd|limited|pvt|private|corp|corporation|gmbh|plc|co)\.?$", re.I
)


def short_name(name: str) -> str:
    while (shorter := SUFFIX.sub("", name)) != name:
        name = shorter
    return name.strip()


def parse_feed(xml: bytes, name: str) -> list[Link]:
    """Keep only headlines that actually name the company; the feed also returns lookalikes."""
    mentions = re.compile(rf"(?<!\w){re.escape(name)}(?!\w)", re.I)
    items = []
    for item in ET.fromstring(xml).iter("item"):
        title = (item.findtext("title") or "").strip()
        url = (item.findtext("link") or "").strip()
        publisher = (item.findtext("source") or "").strip()
        headline = title.removesuffix(f" - {publisher}") if publisher else title
        if not mentions.search(headline) or not url.startswith("https://"):
            continue
        try:
            date = parsedate_to_datetime(item.findtext("pubDate") or "").date().isoformat()
        except ValueError:
            date = "undated"
        items.append(Link(text=f"[{date}] {headline} ({publisher or 'unknown'})", url=url))
    return items[:10]


def collect_news(name: str, http: httpx.Client, sleep=time.sleep) -> Signal:
    name = short_name(name)
    params = {"q": f'"{name}" when:1y', "hl": "en", "gl": "US", "ceid": "US:en"}
    for wait in (5, 20, None):
        try:
            response = http.get(FEED, params=params)
            response.raise_for_status()
            items = parse_feed(response.content, name)
            break
        except httpx.HTTPStatusError as error:
            status = error.response.status_code
            problem, temporary = f"News feed returned HTTP {status}", status in (429, 500, 502, 503)
        except httpx.TransportError as error:
            problem, temporary = f"News feed: {type(error).__name__}", True
        except ET.ParseError:
            problem, temporary = "News feed was unreadable", False
        if wait is None or not temporary:
            return Signal(
                kind="news", status="failed", url=FEED, error=problem, temporary=temporary
            )
        sleep(wait)
    url = str(response.url)
    if not items:
        reason = "No headlines in the past year name this company"
        return Signal(kind="news", status="empty", url=url, error=reason)
    return Signal(
        kind="news", status="ok", url=url, text="\n".join(i.text for i in items), links=items
    )
