import os

import httpx
import pytest
from fastapi.testclient import TestClient

from agent.models import Evidence, Signal, Verdict
from web import app as web


@pytest.fixture
def client(store, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", os.environ["TEST_DATABASE_URL"])
    monkeypatch.setenv("GITHUB_REPO", "me/repo")
    monkeypatch.setenv("GITHUB_DISPATCH_TOKEN", "secret-token")
    with TestClient(web.app) as c:
        yield c


def fake_github(monkeypatch, status):
    calls = []

    def post(url, **kwargs):
        calls.append(url)
        return httpx.Response(status, request=httpx.Request("POST", url))

    monkeypatch.setattr(web.httpx, "post", post)
    return calls


def test_page_and_api_show_verdicts_and_escape_html(client, store):
    company_id = store.begin_company("site:a.com", "<script>x</script>", "https://a.com", False)
    store.save_signals(company_id, [Signal(kind="news", status="ok", text="t")])
    parts = {"sources_found": 1, "criteria_covered": 1, "sources_cited": 1, "quotes_verified": 1,
             "agreement": 1, "total": 0.8}  # fmt: skip
    e = Evidence(criterion="growth", direction="supports", claim="Growing", signal_id="news",
                 quote="quote", url="https://n.test")  # fmt: skip
    store.save_verdict(company_id, Verdict(fit="strong", confidence=0.8, confidence_parts=parts,
                       reasoning="r", evidence=[e], question="q?", model="m"))  # fmt: skip
    page = client.get("/").text
    assert "Strong fit" in page and "80% confidence" in page and "<script>x" not in page
    assert client.get(f"/api/companies/{company_id}").json()["fit"] == "strong"
    assert client.get("/api/companies/999").status_code == 404
    assert client.get("/health").json() == {"status": "ok"}


def test_run_now_starts_the_workflow_once(client, monkeypatch):
    calls = fake_github(monkeypatch, 204)
    assert client.post("/run").status_code == 202
    assert client.post("/run").status_code == 429
    assert len(calls) == 1 and calls[0].endswith("me/repo/actions/workflows/pipeline.yml/dispatches")


def test_run_now_failure_is_clear_and_does_not_use_the_cooldown(client, monkeypatch):
    fake_github(monkeypatch, 401)
    first, second = client.post("/run"), client.post("/run")
    assert first.status_code == second.status_code == 502
    assert "token" in first.json()["detail"] and "secret-token" not in first.text


def test_run_now_waits_for_the_active_run(client, store, monkeypatch):
    fake_github(monkeypatch, 204)
    store.start_run("test")
    assert client.post("/run").status_code == 409
