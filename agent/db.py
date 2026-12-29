"""All database access. Each call opens a short connection, which suits serverless Postgres."""

import time
from contextlib import contextmanager
from pathlib import Path

import httpx
import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

SCHEMA = Path(__file__).with_name("schema.sql")


def look_up(host: str) -> str | None:
    """Find a host's address through Google's public DNS, for networks whose own DNS fails."""
    try:
        reply = httpx.get(
            "https://dns.google/resolve", params={"name": host, "type": "A"}, timeout=10
        )
        answers = reply.raise_for_status().json().get("Answer", [])
    except (httpx.HTTPError, ValueError):
        return None
    return next((a["data"] for a in answers if a["type"] == 1), None)


class Store:
    def __init__(self, url: str):
        self.url = url
        self.options = {}

    @contextmanager
    def connect(self):
        for attempt in range(3):
            try:
                conn = psycopg.connect(
                    self.url, row_factory=dict_row, connect_timeout=15, prepare_threshold=None,
                    **self.options,
                )  # fmt: skip
                break
            except psycopg.OperationalError as error:
                if "resolve host" in str(error) and not self.options:
                    # The host name is still sent and checked by TLS; only the lookup changes.
                    address = look_up(conninfo_to_dict(self.url)["host"])
                    if address:
                        self.options = {"hostaddr": address}
                        continue
                if attempt == 2:
                    raise
                time.sleep(2 * (attempt + 1))
        with conn:  # commits on success, rolls back on error, then closes
            yield conn

    def setup(self) -> None:
        with self.connect() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(7201)")  # web app and job may start together
            conn.execute(SCHEMA.read_text(encoding="utf-8"))

    # --- runs -----------------------------------------------------------------
    def start_run(self, trigger: str) -> int | None:
        """Returns a run id, or None if another run is still active."""
        with self.connect() as conn:
            conn.execute(
                """UPDATE runs SET status = 'abandoned', finished_at = now(),
                   note = 'Never finished; released so new runs can start'
                   WHERE status = 'running' AND started_at < now() - interval '30 minutes'"""
            )
            row = conn.execute(
                """INSERT INTO runs (trigger) VALUES (%s)
                   ON CONFLICT DO NOTHING RETURNING id""",
                (trigger,),
            ).fetchone()
        return row["id"] if row else None

    def finish_run(self, run_id: int, status: str, processed: int, failed: int, note: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """UPDATE runs SET status = %s, finished_at = now(), processed = %s,
                   failed = %s, note = %s WHERE id = %s""",
                (status, processed, failed, note[:1000], run_id),
            )

    # --- companies --------------------------------------------------------------
    def get_company(self, key: str) -> dict | None:
        with self.connect() as conn:
            return conn.execute("SELECT * FROM companies WHERE key = %s", (key,)).fetchone()

    def begin_company(self, key: str, name: str, website: str, reset: bool) -> int:
        with self.connect() as conn:
            return conn.execute(
                """INSERT INTO companies (key, name, website, status)
                   VALUES (%s, %s, %s, 'researching')
                   ON CONFLICT (key) DO UPDATE SET name = excluded.name,
                     website = excluded.website, status = 'researching', updated_at = now(),
                     attempts = CASE WHEN %s THEN 0 ELSE companies.attempts END
                   RETURNING id""",
                (key, name, website, reset),
            ).fetchone()["id"]

    def set_status(self, company_id: int, status: str, error: str = "", failed=False) -> int:
        """Returns how many attempts have failed so far."""
        with self.connect() as conn:
            return conn.execute(
                """UPDATE companies SET status = %s, last_error = %s, updated_at = now(),
                   attempts = attempts + %s WHERE id = %s RETURNING attempts""",
                (status, error[:500], int(failed), company_id),
            ).fetchone()["attempts"]

    # --- signals ----------------------------------------------------------------
    def save_signals(self, company_id: int, signals: list) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM signals WHERE company_id = %s", (company_id,))
            for position, s in enumerate(signals):
                conn.execute(
                    """INSERT INTO signals
                       (company_id, kind, position, status, url, text, error, links)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                    (company_id, s.kind, position, s.status, s.url,
                     s.text.replace("\x00", ""), s.error[:500],
                     Jsonb([link.model_dump() for link in s.links])),
                )  # fmt: skip

    def recent_signals(self, company_id: int, hours: int) -> list[dict]:
        with self.connect() as conn:
            return conn.execute(
                """SELECT kind, status, url, text, error, links FROM signals
                   WHERE company_id = %s AND collected_at > now() - make_interval(hours => %s)
                   ORDER BY position""",
                (company_id, hours),
            ).fetchall()

    # --- verdicts ---------------------------------------------------------------
    def save_verdict(self, company_id: int, v) -> None:
        with self.connect() as conn:
            conn.execute(
                """INSERT INTO verdicts (company_id, fit, confidence, confidence_parts, reasoning,
                     evidence, question, adjustments, model)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (company_id) DO UPDATE SET fit = excluded.fit,
                     confidence = excluded.confidence,
                     confidence_parts = excluded.confidence_parts,
                     reasoning = excluded.reasoning, evidence = excluded.evidence,
                     question = excluded.question, adjustments = excluded.adjustments,
                     model = excluded.model, created_at = now()""",
                (company_id, v.fit, v.confidence, Jsonb(v.confidence_parts), v.reasoning,
                 Jsonb([e.model_dump() for e in v.evidence]), v.question,
                 Jsonb(v.adjustments), v.model),
            )  # fmt: skip
            conn.execute(
                """UPDATE companies SET status = 'done', attempts = 0, last_error = '',
                   updated_at = now() WHERE id = %s""",
                (company_id,),
            )

    def get_verdict(self, company_id: int) -> dict | None:
        with self.connect() as conn:
            return conn.execute(
                "SELECT * FROM verdicts WHERE company_id = %s", (company_id,)
            ).fetchone()

    # --- reading for the web app --------------------------------------------------
    def list_companies(self, company_id: int | None = None) -> list[dict]:
        with self.connect() as conn:
            return conn.execute(
                """SELECT c.id, c.key, c.name, c.website, c.status, c.last_error, c.updated_at,
                     v.fit, v.confidence, v.confidence_parts, v.reasoning, v.evidence, v.question,
                     v.adjustments, v.model, v.created_at AS judged_at,
                     COALESCE((SELECT jsonb_agg(jsonb_build_object('kind', s.kind,
                         'status', s.status, 'url', s.url, 'error', s.error) ORDER BY s.position)
                       FROM signals s WHERE s.company_id = c.id), '[]') AS signals
                   FROM companies c LEFT JOIN verdicts v ON v.company_id = c.id
                   WHERE %s::bigint IS NULL OR c.id = %s
                   ORDER BY c.updated_at DESC LIMIT 500""",
                (company_id, company_id),
            ).fetchall()

    def list_runs(self, limit: int = 10) -> list[dict]:
        with self.connect() as conn:
            return conn.execute(
                "SELECT * FROM runs ORDER BY id DESC LIMIT %s", (limit,)
            ).fetchall()

    def press_run_button(self, cooldown_seconds: int) -> bool:
        """True if allowed. A single UPDATE, so two clicks at once can't both pass."""
        with self.connect() as conn:
            row = conn.execute(
                """UPDATE run_button SET last_used_at = now()
                   WHERE id = 1 AND last_used_at < now() - make_interval(secs => %s)
                   RETURNING id""",
                (cooldown_seconds,),
            ).fetchone()
        return row is not None

    def release_run_button(self) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE run_button SET last_used_at = 'epoch' WHERE id = 1")
