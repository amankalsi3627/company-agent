"""Real Chromium against a small local site whose text only exists after JavaScript runs."""

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from agent.signals.website import Browser

LONG = "We move freight for 900 shops across the region every single day. " * 4
PAGES = {
    "/": f"<p id=t></p><a href='/work'>Careers</a><a href='https://github.com/acme'>Code</a>"
         f"<script>document.getElementById('t').textContent = '{LONG}'</script>",
    "/work": f"<p>{LONG}</p><a href='/list'>See open roles</a>",
    "/list": f"<p>Data entry clerk, Pune. {LONG}</p>",
}  # fmt: skip


@pytest.fixture(scope="module")
def site():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            blocked = self.path.startswith("/blocked")
            page = PAGES.get(self.path)
            self.send_response(403 if blocked else 200 if page else 404)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write((page or "nope").encode())

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def test_reads_javascript_pages_and_follows_careers_links(site):
    with Browser(allow_private=True) as browser:
        signals, github = browser.collect(site)
        blocked, _ = browser.collect(f"{site}/blocked")
    assert [(s.kind, s.status) for s in signals] == [
        ("website", "ok"), ("careers", "ok"), ("openings", "ok")]  # fmt: skip
    assert "900 shops" in signals[0].text and "Data entry clerk" in signals[2].text
    assert github == "acme"
    assert blocked[0].status == "failed" and "not bypassed" in blocked[0].error
    assert blocked[1].status == "empty"


def test_private_and_missing_sites_fail_cleanly(site):
    with Browser() as browser:
        for url in (site, "https://no-such-company.invalid"):
            signals, _ = browser.collect(url)
            assert {s.status for s in signals} == {"failed"}
