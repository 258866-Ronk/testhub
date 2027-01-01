import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import os

import pytest

from testhub import config, db, store, worker, engine, diagnose
from testhub.api import app
from testhub.audit import reconcile
from testhub.security import make_token


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "BACKEND", "sqlite")
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setattr(config, "WORK_ROOT", str(tmp_path / "runs"))
    db.init_db()
    return tmp_path / "runs"


def completed():
    task = store.create_run(1, "test", "sequential")
    msg = store.claim_outbox()
    store.finish_success(msg["id"], msg["run_id"], {
        "total": 1, "passed": 1, "failed": 0, "pass_rate": 100, "duration_ms": 5,
        "cases": [{"name": "probe", "passed": True, "statusCode": 200, "responseTimeMs": 4}]})
    return task["run_no"]


def test_http_vs_sql_and_corruption_blocks_gate(isolated):
    no = completed()
    client = app.test_client()
    headers = {"Authorization": "Bearer " + make_token("viewer", "VIEWER")}
    url = "/api/v1/runs/" + no
    assert client.get(url + "/audit").status_code == 401
    snapshot = client.get(url, headers=headers).get_json()["data"]
    assert reconcile(no, snapshot)["consistent"]
    assert "api.total" in reconcile(no, dict(snapshot, total=2))["issues"]
    assert client.get(url + "/gate", headers=headers).get_json()["data"]["allowed"]
    with closing(db.connect()) as conn:
        conn.execute("DELETE FROM th_run_case WHERE run_id=(SELECT id FROM th_run WHERE run_no=?)", (no,))
        conn.commit()
    issues = client.get(url + "/audit", headers=headers).get_json()["data"]["issues"]
    assert "cases.total" in issues and "false_success" in issues
    assert not client.get(url + "/gate", headers=headers).get_json()["data"]["allowed"]


def test_repeated_seed_and_concurrent_submission(isolated):
    db.init_db()
    with closing(db.connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM th_task").fetchone()[0] == 1
    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(lambda _: store.create_run(1, "same", "parallel"), range(8)))
    assert sum(r["created"] for r in rows) == 1
    assert len({r["run_no"] for r in rows}) == 1
    assert "not_terminal" in reconcile(rows[0]["run_no"], rows[0])["issues"]
    assert store.claim_outbox() and store.claim_outbox() is None


@pytest.mark.parametrize("message,kind", [
    ("Engine timeout after 2s", "engine_timeout"),
    ("Missing AutoTest Pro engine", "engine_missing"),
    ("Engine produced no report.json", "report_missing"),
    ("Invalid report counters", "report_invalid"),
    ("internal failure", "platform_error"),
])
def test_dead_letter_diagnostics(isolated, monkeypatch, message, kind):
    def fail(*args):
        raise RuntimeError(message + " private-data")
    monkeypatch.setattr(config, "MAX_RETRIES", 0)
    monkeypatch.setattr(engine, "run_engine", fail)
    task = store.create_run(1, "fault", "sequential")
    worker._process_one(store.claim_outbox())
    log = isolated / task["run_no"] / "events.jsonl"
    assert "private-data" not in log.read_text()
    output = subprocess.check_output(
        [sys.executable, "-m", "testhub.diagnose", "--run", task["run_no"]],
        env=dict(os.environ, TESTHUB_WORK_ROOT=str(isolated)), text=True)
    assert kind + " dead_letter 1" in output
    with log.open("a") as stream:
        stream.write("truncated\n")
    assert diagnose.summarize(isolated)[1] == 1
