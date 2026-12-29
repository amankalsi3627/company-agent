import os

import pytest

from agent.db import Store


@pytest.fixture
def store():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to run database tests")
    db = Store(url)
    db.setup()
    with db.connect() as conn:
        conn.execute("TRUNCATE companies, signals, verdicts, runs RESTART IDENTITY CASCADE")
        conn.execute("UPDATE run_button SET last_used_at = 'epoch'")
    return db
