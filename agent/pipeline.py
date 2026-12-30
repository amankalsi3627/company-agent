"""The whole run: python -m agent.pipeline"""

import argparse
import logging
import sys
import time
from datetime import UTC, datetime

import httpx

from agent.companies import Company
from agent.config import Config, load_config
from agent.db import Store
from agent.judge import GeminiJudge, JudgeUnavailable
from agent.models import Signal
from agent.scoring import finalise, verdict_without_signals
from agent.signals.collect import Collector
from agent.signals.website import Browser, describe

log = logging.getLogger("agent")
FIT_LABEL = {
    "strong": "Strong fit",
    "possible": "Possible fit",
    "poor": "Poor fit",
    "not_enough_info": "Not enough information",
}
RETRY_WORDS = {"refresh", "retry"}  # type one of these in the status column to redo a company


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")


def sheet_fields(v: dict) -> dict[str, str]:
    lines = [f"• {e['claim']} — “{e['quote']}” ({e['url']})" for e in v["evidence"]]
    return {
        "status": "done",
        "fit": FIT_LABEL[v["fit"]],
        "confidence": f"{v['confidence']:.0%}",
        "evidence": "\n".join([v["reasoning"], *lines]),
        "question": v["question"],
        "updated_at": now(),
    }


class TryAgainLater(Exception):
    """Every source failed, and at least one failure looks temporary."""


class Pipeline:
    def __init__(self, config: Config, store: Store, sheet, collector, judge):
        self.config, self.store, self.sheet = config, store, sheet
        self.collector, self.judge = collector, judge

    def run(self, trigger: str) -> int:
        """Returns an exit code: 0 is fine, 1 means someone should look."""
        run_id = self.store.start_run(trigger)
        if run_id is None:
            log.info("Another run is still active, so this one stops here.")
            return 0
        processed = failed = 0
        notes: list[str] = []
        status = "failed"
        try:
            todo = self._find_work(notes)
            deadline = time.monotonic() + self.config.max_minutes * 60
            batch = todo[: self.config.max_companies]
            for position, (company, redo) in enumerate(batch):
                if time.monotonic() > deadline:
                    notes.append(f"Time limit: {len(batch) - position} left for the next run")
                    break
                log.info("Working on %s", company.name)
                try:
                    self._process(company, redo)
                    processed += 1
                except JudgeUnavailable as error:
                    # Signals are saved, so the next run continues from here.
                    failed += 1
                    notes.append(f"Stopped judging at {company.name}: {error}")
                    self._write(company, {"status": "waiting - will retry", "updated_at": now()})
                    break
                except Exception as error:
                    failed += 1
                    log.exception("%s failed", company.name)
                    notes.append(f"{company.name}: {describe(error)}")
                    self._record_failure(company, error)
            if len(todo) > len(batch):
                notes.append(f"{len(todo) - len(batch)} more companies left for the next run")
            status = "done" if not failed else "done with errors"
        except Exception as error:
            log.exception("The run could not continue")
            notes.append(describe(error))
        finally:
            self.store.finish_run(run_id, status, processed, failed, "; ".join(notes))
        log.info("Run %s: %s judged, %s failed. %s", status, processed, failed, "; ".join(notes))
        return 1 if status == "failed" or (failed and not processed) else 0

    def _find_work(self, notes: list[str]) -> list[tuple[Company, bool]]:
        """Decide from the database, not the Sheet, what still needs doing."""
        rows: dict[str, list] = {}
        for row in self.sheet.read():
            rows.setdefault(row.company.key, []).append(row)
        todo = []
        for key, group in rows.items():
            company, statuses = group[0].company, {r.status for r in group}
            redo = bool(statuses & RETRY_WORDS)
            saved = self.store.get_company(key)
            if saved and not redo:
                if saved["status"] == "done":
                    if statuses != {"done"}:  # an earlier write failed, or this is a new duplicate
                        self._write(company, sheet_fields(self.store.get_verdict(saved["id"])))
                    continue
                if saved["attempts"] >= self.config.max_attempts:
                    continue
            todo.append((company, redo))
        return todo

    def _process(self, company: Company, redo: bool) -> None:
        company_id = self.store.begin_company(company.key, company.name, company.website, redo)
        self._write(company, {"status": "researching", "updated_at": now()})

        signals = [] if redo else [
            Signal.model_validate(s)
            for s in self.store.recent_signals(company_id, self.config.reuse_signals_hours)
        ]  # fmt: skip
        if not any(s.status == "ok" for s in signals):
            signals = self.collector.collect(company)
            self.store.save_signals(company_id, signals)
        for s in signals:
            log.info("  %-8s %-6s %s", s.kind, s.status, s.error or s.url)

        usable = any(s.status == "ok" for s in signals)
        if not usable and any(s.temporary for s in signals):
            attempts = self.store.get_company(company.key)["attempts"]
            if attempts + 1 < self.config.max_attempts:
                raise TryAgainLater("; ".join(s.error for s in signals if s.temporary))
        if usable:
            output = self.judge.judge(company.name, signals)
            verdict = finalise(output, signals, self.judge.model)
        else:
            verdict = verdict_without_signals(signals)
        self.store.save_verdict(company_id, verdict)
        self._write(company, sheet_fields(verdict.model_dump()))
        log.info("  verdict: %s, %.0f%%", verdict.fit, verdict.confidence * 100)

    def _write(self, company: Company, fields: dict[str, str]) -> None:
        """A Sheet hiccup must not lose work: the database has it and the next run syncs it."""
        try:
            self.sheet.write(company.key, fields)
        except Exception as error:
            log.warning("  could not update the Sheet: %s", describe(error))

    def _record_failure(self, company: Company, error: Exception) -> None:
        try:
            saved = self.store.get_company(company.key)
            if not saved:
                return
            attempts = self.store.set_status(saved["id"], "error", describe(error), failed=True)
            given_up = attempts >= self.config.max_attempts
            status = "failed - type 'retry' here" if given_up else "error - will retry"
            self._write(company, {"status": status, "updated_at": now()})
        except Exception:
            log.exception("Could not record the failure")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--trigger", default="manual", help="what started this run")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    config = load_config()
    store = Store(config.database_url)
    store.setup()

    from agent.sheets import Sheet  # imported late so tests don't need Google libraries

    sheet = Sheet(config.google_credentials, config.sheet_id)
    headers = {"User-Agent": "company-agent/1.0"}
    with httpx.Client(timeout=20, follow_redirects=True, headers=headers) as http:
        with Browser() as browser:
            return Pipeline(
                config, store, sheet,
                Collector(browser, http, config.github_token),
                GeminiJudge(
                    config.gemini_api_key, [config.gemini_model, *config.gemini_backup_models], http
                ),
            ).run(args.trigger)  # fmt: skip


if __name__ == "__main__":
    sys.exit(main())
