"""The live link: shows results and starts runs. Research itself happens in GitHub Actions."""

import os
from contextlib import asynccontextmanager
from datetime import UTC
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from jinja2 import Environment, FileSystemLoader

from agent.db import Store

COOLDOWN_SECONDS = 120
FIT_LABEL = {
    "strong": "Strong fit",
    "possible": "Possible fit",
    "poor": "Poor fit",
    "not_enough_info": "Not enough information",
}
PART_LABEL = {
    "sources_found": "Sources found",
    "criteria_covered": "Criteria covered",
    "sources_cited": "Sources cited",
    "quotes_verified": "Quotes verified",
    "agreement": "Evidence agrees",
}
templates = Environment(
    loader=FileSystemLoader(Path(__file__).with_name("templates")), autoescape=True
)


def store() -> Store:
    return Store(os.environ["DATABASE_URL"])


@asynccontextmanager
async def lifespan(_: FastAPI):
    store().setup()
    yield


app = FastAPI(title="Company intelligence agent", lifespan=lifespan)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.get("/", response_class=HTMLResponse)
def home():
    db = store()
    sheet_id = os.environ.get("SHEET_ID", "")
    return templates.get_template("index.html").render(
        companies=db.list_companies(),
        runs=db.list_runs(),
        utc=UTC,
        fit_label=FIT_LABEL,
        part_label=PART_LABEL,
        sheet_url=f"https://docs.google.com/spreadsheets/d/{sheet_id}/edit" if sheet_id else "",
    )


@app.get("/health")
def health():
    try:
        with store().connect() as conn:
            conn.execute("SELECT 1")
    except Exception:
        return JSONResponse({"status": "database unavailable"}, status_code=503)
    return {"status": "ok"}


@app.get("/api/companies")
def companies():
    return store().list_companies()


@app.get("/api/companies/{company_id}")
def company(company_id: int):
    found = store().list_companies(company_id)
    if not found:
        raise HTTPException(404, "No company with that id")
    return found[0]


@app.get("/api/runs")
def runs():
    return store().list_runs(50)


@app.post("/run", status_code=202)
def run():
    """Open to reviewers on purpose; the cooldown and per-run limit protect the free quotas."""
    repo, token = os.environ.get("GITHUB_REPO"), os.environ.get("GITHUB_DISPATCH_TOKEN")
    if not repo or not token:
        raise HTTPException(503, "Run now isn't set up: add GITHUB_REPO and GITHUB_DISPATCH_TOKEN")
    db = store()
    latest = db.list_runs(1)
    if latest and latest[0]["status"] == "running":
        raise HTTPException(409, "A run is already in progress")
    if not db.press_run_button(COOLDOWN_SECONDS):
        raise HTTPException(429, "A run was just requested. Try again in two minutes")
    try:
        response = httpx.post(
            f"https://api.github.com/repos/{repo}/actions/workflows/pipeline.yml/dispatches",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
            },
            json={"ref": os.environ.get("GITHUB_BRANCH") or "main"},
            timeout=20,
        )
        response.raise_for_status()
    except httpx.HTTPStatusError as error:
        db.release_run_button()
        code = error.response.status_code
        raise HTTPException(
            502, f"GitHub refused to start the run (HTTP {code}). Check the token and repo name"
        ) from error
    except httpx.HTTPError as error:
        db.release_run_button()
        raise HTTPException(502, "Could not reach GitHub. Try again") from error
    return {"message": "Run requested. Results usually take a few minutes"}
