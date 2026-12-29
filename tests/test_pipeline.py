"""The full run against a real Postgres, with the Sheet, web and LLM replaced by fakes."""

import pytest

from agent.config import Config
from agent.judge import JudgeUnavailable
from agent.models import Evidence, JudgeOutput, Signal
from agent.pipeline import Pipeline
from agent.sheets import HEADERS, parse_rows


class FakeSheet:
    def __init__(self, *companies):
        self.rows = [dict(zip(HEADERS, [c, w, s] + [""] * 5, strict=True)) for c, w, s in companies]
        self.broken = False

    def read(self):
        return parse_rows([HEADERS] + [list(r.values()) for r in self.rows])

    def write(self, key, fields):
        if self.broken:
            raise RuntimeError("Sheets is down")
        for row in self.read():
            if row.company.key == key:
                self.rows[row.number - 2].update(fields)


class FakeCollector:
    def __init__(self):
        self.calls = []

    def collect(self, company):
        self.calls.append(company.name)
        if company.name == "Crash":
            raise RuntimeError("browser crashed")
        if company.name == "Busy":
            return [Signal(kind="news", status="failed", error="HTTP 429", temporary=True)]
        if company.name == "Ghost":
            return [Signal(kind="website", status="failed", error="does not exist")]
        return [Signal(kind="careers", status="ok", url="https://x.test", text="Hiring data entry clerks"),
                Signal(kind="news", status="ok", url="https://n.test", text="Opened two warehouses")]  # fmt: skip


class FakeJudge:
    model = "fake"
    unavailable = False

    def judge(self, name, signals):
        if self.unavailable:
            raise JudgeUnavailable("quota")
        return JudgeOutput(fit="strong", reasoning="r", question="q?", evidence=[
            Evidence(criterion="manual_work", direction="supports", claim="c", signal_id="S1",
                     quote="Hiring data entry clerks"),
            Evidence(criterion="growth", direction="supports", claim="c", signal_id="S2",
                     quote="Opened two warehouses")])  # fmt: skip


@pytest.fixture
def make(store):
    def build(*companies):
        config = Config("", "", "", "")
        return Pipeline(config, store, FakeSheet(*companies), FakeCollector(), FakeJudge())

    return build


def count(store, table):
    with store.connect() as conn:
        return conn.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"]


def test_new_row_becomes_a_verdict(make):
    p = make(("Acme", "acme.com", ""))
    assert p.run("test") == 0
    row = p.sheet.rows[0]
    assert (row["status"], row["fit"]) == ("done", "Strong fit")
    assert "Hiring data entry clerks" in row["evidence"] and row["question"] == "q?"


def test_reruns_and_duplicate_rows_do_no_extra_work(make, store):
    p = make(("Acme", "acme.com", ""), ("ACME Inc", "https://www.acme.com/", ""))
    p.run("test")
    p.run("test")
    assert p.collector.calls == ["Acme"]
    assert count(store, "companies") == count(store, "verdicts") == 1
    assert [r["status"] for r in p.sheet.rows] == ["done", "done"]


def test_one_bad_company_does_not_stop_the_rest(make):
    p = make(("Crash", "crash.com", ""), ("Ghost", "ghost.com", ""), ("Acme", "acme.com", ""))
    assert p.run("test") == 0
    assert [r["status"] for r in p.sheet.rows] == ["error - will retry", "done", "done"]
    assert p.sheet.rows[1]["fit"] == "Not enough information"
    assert p.store.list_runs()[0]["status"] == "done with errors"


def test_temporary_failures_are_retried_before_giving_a_final_answer(make):
    p = make(("Busy", "busy.com", ""))
    p.run("test")
    assert p.sheet.rows[0]["status"] == "error - will retry"
    p.run("test")
    p.run("test")
    assert (p.sheet.rows[0]["status"], p.sheet.rows[0]["confidence"]) == ("done", "0%")


def test_gives_up_after_three_attempts_until_asked_to_retry(make):
    p = make(("Crash", "crash.com", ""))
    for _ in range(5):
        p.run("test")
    assert len(p.collector.calls) == 3 and p.sheet.rows[0]["status"].startswith("failed")
    p.sheet.rows[0]["status"] = "retry"
    p.run("test")
    assert len(p.collector.calls) == 4


def test_quota_runs_out_then_next_run_continues_without_researching_again(make):
    p = make(("Acme", "acme.com", ""), ("Beta", "beta.com", ""))
    p.judge.unavailable = True
    p.run("test")
    assert p.sheet.rows[0]["status"] == "waiting - will retry"
    p.judge.unavailable = False
    p.run("test")
    assert p.collector.calls == ["Acme", "Beta"]
    assert [r["status"] for r in p.sheet.rows] == ["done", "done"]


def test_failed_sheet_write_is_synced_by_the_next_run(make):
    p = make(("Acme", "acme.com", ""))
    p.sheet.broken = True
    p.run("test")
    assert p.sheet.rows[0]["status"] == ""
    p.sheet.broken = False
    p.run("test")
    assert p.sheet.rows[0]["fit"] == "Strong fit" and p.collector.calls == ["Acme"]


def test_refresh_researches_again(make, store):
    p = make(("Acme", "acme.com", ""))
    p.run("test")
    p.sheet.rows[0]["status"] = "refresh"
    p.run("test")
    assert p.collector.calls == ["Acme", "Acme"] and count(store, "verdicts") == 1


def test_only_one_run_at_a_time(make, store):
    p = make(("Acme", "acme.com", ""))
    active = store.start_run("other")
    assert p.run("test") == 0 and p.collector.calls == []
    store.finish_run(active, "done", 0, 0, "")
    p.run("test")
    assert p.collector.calls == ["Acme"]
