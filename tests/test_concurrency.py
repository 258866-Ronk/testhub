"""Exercise Flask request dispatch and worker DB transactions on isolated SQLite."""
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

import pytest

from testhub import config, db, store
from testhub.api import app
from testhub.security import make_token


@pytest.fixture
def submit(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "BACKEND", "sqlite")
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "race.db"))
    db.init_db()
    monkeypatch.setattr(app, "_booted", True, raising=False)
    token = make_token("op", "OPERATOR")

    def post(key, mode="sequential", suite=1):
        with app.test_client() as client:
            response = client.post("/api/v1/runs", headers={"Authorization": "Bearer "+token},
                                   json=dict(suiteId=suite, mode=mode, idempotencyKey=key))
            return response.status_code, response.get_json()
    return post


def race(n, fn):
    gate = Barrier(n, timeout=15)

    def call(i):
        gate.wait()
        return fn(i)
    with ThreadPoolExecutor(n) as pool:
        return list(pool.map(call, range(n)))


def counts():
    with closing(db.connect()) as c:
        return tuple(c.execute("SELECT COUNT(*) FROM " + name).fetchone()[0]
                     for name in ("th_run", "th_outbox"))


def test_concurrent_retry_then_worker_race(submit):
    replies = race(20, lambda _: submit("same"))
    assert all(code == 200 for code, _ in replies)
    runs = [body["data"] for _, body in replies]
    assert len({r["run_no"] for r in runs}) == sum(r["created"] for r in runs) == 1
    assert counts() == (1, 1)
    won = [msg for msg in race(8, lambda _: store.claim_outbox()) if msg]
    assert len(won) == 1
    with closing(db.connect()) as c:
        row = c.execute("""SELECT r.status, r.attempt, o.status FROM th_run r
                           JOIN th_outbox o ON o.run_id=r.id WHERE r.run_no=?""",
                        (runs[0]["run_no"],)).fetchone()
        assert tuple(row) == ("RUNNING", 1, "PROCESSING")


def test_different_tasks_do_not_collapse(submit):
    replies = race(12, lambda i: submit(f"task-{i}"))
    assert all(code == 200 and r["data"]["created"] for code, r in replies)
    assert len({r["data"]["run_no"] for _, r in replies}) == 12
    assert counts() == (12, 12)


def test_same_key_incompatible_payload(submit):
    replies = race(10, lambda i: submit("collision", ("sequential", "parallel")[i % 2]))
    assert sorted(code for code, _ in replies) == [200]*5 + [409]*5
    assert submit("collision", suite=2)[0] == 409
    assert counts() == (1, 1)


def test_outbox_failure_rolls_back_run(submit):
    with closing(db.connect()) as c:
        c.execute("""CREATE TRIGGER fail_delivery BEFORE INSERT ON th_outbox
                     BEGIN SELECT RAISE(ABORT,'delivery interrupted'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="delivery interrupted"):
        store.create_run(1, "retry", "sequential")
    assert counts() == (0, 0)
    with closing(db.connect()) as c:
        c.execute("DROP TRIGGER fail_delivery")
    assert submit("retry")[1]["data"]["created"]
    assert counts() == (1, 1)
