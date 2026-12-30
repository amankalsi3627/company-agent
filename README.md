# Company intelligence agent

Add a company to a Google Sheet. The agent researches it from public pages, decides whether it is
**likely to need AI automation in the next 6 months**, and writes the verdict, confidence,
evidence and a follow-up question back into the same row. It runs every 30 minutes by itself.

- Live app: [company-agent-iddj.onrender.com](https://company-agent-iddj.onrender.com) (the free server sleeps when idle, so the first visit can take about a minute)
- Google Sheet: [Company Intelligence Agent](https://docs.google.com/spreadsheets/d/1CWw1d18ToBoCZlj6neKcY-KL50MMMAc5vU1tpSMMC-A/edit)

## How it works

```mermaid
flowchart LR
  Clock[GitHub Actions<br>every 30 min] --> Worker
  Button[Run now button<br>on Render] --> Worker
  Sheet[(Google Sheet)] -->|new rows| Worker[Worker container<br>in GitHub Actions]
  Worker --> Signals[Website and careers: Playwright<br>News: RSS, Code: GitHub API]
  Signals --> DB[(Neon Postgres)]
  DB --> Judge[Gemini verdict]
  Judge --> Check[Code checks quotes<br>and sets confidence]
  Check --> DB
  Check -->|verdict| Sheet
  DB --> Page[Results page and API<br>on Render]
```

## What "fit" means

A good fit is a company **likely to need AI automation in the next 6 months**. The LLM weighs:

| Criterion | What counts |
|---|---|
| Manual work (most important) | Hiring for, or describing, repetitive work such as data entry or support |
| Growth | New sites, funding, launches or fast hiring |
| Scale | Many customers, orders, documents, locations or staff |
| Tech gap | Little sign of in-house automation. Building their own AI counts against |
| Readiness | Signs that they buy or adopt software, or have budget |

- **Strong:** manual-work evidence plus another criterion, from two different sources
- **Possible:** some evidence in favour, but something important is missing or mixed
- **Poor:** at least two pieces of real evidence that they don't need it
- **Not enough information:** the signals don't settle it

## Keeping the judgment honest

The LLM reasons, and plain code checks it (`agent/scoring.py`):

1. **Quotes are verified.** Every claim must quote a signal word for word. Quotes that aren't in the source are removed.
2. **The LLM never sets the confidence.** Code calculates it:
   `(0.35 × sources found + 0.35 × criteria covered + 0.30 × sources cited) × quotes verified × agreement`.
   It is capped at 45% if all evidence comes from one source, and at 90% overall. It is a
   rule-based score, not a probability. I chose the weights by judgment.
3. **Weak evidence lowers the verdict.** Below 35% it becomes "not enough information". Finding
   nothing is never treated as proof of a poor fit.

## When things go wrong

| Problem | What happens |
|---|---|
| A website is down or blocks bots | Recorded as failed, other signals are still used, confidence drops. Blocks are never bypassed |
| One company crashes | The run continues. It is retried up to 3 times, then marked failed |
| Gemini is overloaded | Retried, then two backup models are tried in turn. The verdict records which model answered |
| Every source is busy or slow | Retried on later runs instead of being recorded as "nothing found" |
| Gemini quota runs out | Signals are kept, and the next run (within 24 hours) continues without researching again |
| The Sheet can't be written | The verdict is safe in Postgres and the next run syncs it |
| The same company is added twice | Matched by domain: one database record, both rows filled in |
| Two runs start together | A unique index in Postgres lets only one through |

To research a company again, type `refresh` in its status cell.

## Why these tools

| Choice | Why | Instead of |
|---|---|---|
| GitHub Actions as worker | Free on public repos, has enough memory for a browser, and already required | Running Chromium on Render's 512 MB free plan |
| Render | Free Docker hosting. It sleeps when idle, but the schedule doesn't depend on it | Cloud Run, which needs a billing account |
| Playwright | Many careers pages are empty until JavaScript runs | Plain HTTP requests |
| Neon Postgres | Wakes itself after idle time | Supabase, whose free projects pause and need a manual restore |
| Gemini | Free tier and JSON output that follows a schema | Paid APIs |
| Plain Python | The steps always run in the same order, so they are easy to test | n8n, LangChain, agent frameworks |
| No RAG | One company's signals fit in one prompt. I'd add pgvector for long documents or questions across companies | A vector database |

## Setup

You need free accounts for GitHub, Google Cloud, Google AI Studio, Neon and Render.

1. **Sheet.** Create a Google Sheet with `company` and `website` in the first row. The agent adds the other headings. The Sheet ID is the long part of its URL between `/d/` and `/edit`.
2. **Google Sheets access.** In Google Cloud, create a project, enable the **Google Sheets API**, create a **service account** (no roles needed), then create a **JSON key** for it. Share the Sheet with the service account's email as **Editor**.
3. **Neon.** Create a project and copy its connection string.
4. **Gemini.** Create an API key in Google AI Studio.
5. **Run it on your laptop** (Python 3.12 or newer):
   ```bash
   python -m venv .venv
   source .venv/bin/activate        # Windows: .venv\Scripts\activate
   pip install -r requirements-dev.txt
   playwright install chromium
   cp .env.example .env             # Windows: copy .env.example .env
   # Fill in .env and put the JSON key here as service-account.json
   python -m agent.pipeline
   uvicorn web.app:app --reload     # then open http://localhost:8000
   ```
6. **GitHub.** Push to a **public** repo with a `main` branch. Under Settings → Secrets and variables → Actions, add `DATABASE_URL`, `SHEET_ID`, `GEMINI_API_KEY` and `GOOGLE_SERVICE_ACCOUNT_JSON` (paste the whole file). Open the Actions tab and run **Run pipeline** once.
7. **Token for "Run now".** Create a fine-grained personal access token for this one repo, with **Actions: Read and write** only.
8. **Render.** Create a free Web Service from the repo using Docker. Add `DATABASE_URL`, `SHEET_ID`, `GITHUB_REPO` (`username/repo`) and `GITHUB_DISPATCH_TOKEN`. Set the health check path to `/health`.

**Before pushing, run `git status` and check that `.env` and `service-account.json` are not listed.**

## API

| Endpoint | What it does |
|---|---|
| `GET /` | Results page |
| `POST /run` | Starts a run (at most one every 2 minutes) |
| `GET /api/companies`, `/api/companies/{id}` | Verdicts, evidence and signal status |
| `GET /api/runs` | Recent runs and what failed |
| `GET /health` | Checks the app and database |

## Tests

`pytest` covers the full run against real Postgres (Sheet, web and LLM are faked), quote checking,
confidence, retries, duplicates, and Chromium on a local JavaScript site. Database tests are
skipped unless `TEST_DATABASE_URL` is set. Use a throwaway database: **the tests empty it.**

## How good are the verdicts?

_Not measured yet._ Label 15-20 companies in `eval/labels.csv` before looking at the agent's
answers, run `python -m eval.run`, and paste the table here.

## Known limits

- GitHub's scheduled runs can start late, and stop after 60 days without repo activity.
- Each run handles at most 10 companies, to stay inside the free LLM quota.
- News is matched by company name, so a very common name can bring in the wrong company.
- GitHub activity is only used when the company's homepage links to its account.
- `/run` is open so reviewers can try it. A real product would need a login.

## What I'd change next

- Start a run as soon as a row is added, using Google Apps Script
- Tune the confidence weights against a larger labelled set
- Re-check companies monthly and show what changed
