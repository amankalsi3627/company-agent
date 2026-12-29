from psycopg.conninfo import make_conninfo

from agent import db


def test_connects_when_the_network_cannot_look_up_the_host(store, monkeypatch):
    asked = []
    monkeypatch.setattr(db, "look_up", lambda host: asked.append(host) or "127.0.0.1")
    broken = db.Store(make_conninfo(store.url, host="no-such-host.invalid"))
    broken.setup()
    assert broken.list_runs() == [] and asked == ["no-such-host.invalid"]
