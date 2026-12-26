from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from testhub import config, db, engine, store, worker


def stats(passed):
    return {"total": 1, "failed": int(not passed), "passed": int(passed),
            "pass_rate": 100 if passed else 0, "duration_ms": 3,
            "cases": [{"name": "check", "passed": passed, "statusCode": 200, "responseTimeMs": 2}]}


class TestExecution(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        cfg = patch.multiple(config, DB_PATH=str(self.root / "demo.db"), WORK_ROOT=str(self.root / "runs"))
        cfg.start()
        self.addCleanup(cfg.stop)
        db.init_db()

    def test_failed_assertion_is_terminal_without_retry(self):
        task = store.create_run(1, "negative", "sequential")
        msg = store.claim_outbox()
        with patch.object(engine, "run_engine", return_value=stats(False)):
            worker._process_one(msg)
        result = store.get_run(task["run_no"])
        self.assertEqual((result["status"], result["failed"], result["attempt"]), ("FAILED", 1, 1))
        self.assertIsNone(store.claim_outbox())
        with db.connect() as conn:
            self.assertEqual(conn.execute("SELECT status FROM th_outbox").fetchone()[0], "DONE")
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM th_dead_letter").fetchone()[0], 0)

    def test_engine_fault_is_retried(self):
        task = store.create_run(1, "fault", "sequential")
        with patch.object(config, "MAX_RETRIES", 1), patch.object(engine, "run_engine", side_effect=RuntimeError):
            worker._process_one(store.claim_outbox())
        self.assertEqual(store.get_run(task["run_no"])["status"], "PENDING")

    def test_invalid_reports_are_rejected(self):
        for report, rc in [(stats(False), 0), (stats(True), 1), (stats(True), 2),
                           (dict(stats(True), total=0), 0), (dict(stats(True), cases=[]), 0),
                           (dict(stats(True), cases=stats(False)["cases"]), 0)]:
            with self.assertRaises(RuntimeError):
                engine._stats(report, rc, 3)

    def copy_engine(self):
        if not Path(config.ENGINE_CLI).is_file():
            self.skipTest("Requires sibling autotest-pro")
        source = self.root / "engine copy"
        for folder in ("testcases", "environments", "autotest"):
            shutil.copytree(Path(config.ENGINE_SOURCE) / folder, source / folder)
        shutil.copyfile(config.ENGINE_CLI, source / "run_demo.py")
        cfg = patch.multiple(config, ENGINE_SOURCE=str(source), ENGINE_CLI=str(source / "run_demo.py"))
        cfg.start()
        self.addCleanup(cfg.stop)
        return source

    def test_real_cli_failure_keeps_all_case_results(self):
        health = self.copy_engine() / "testcases/06_health.yaml"
        body = health.read_text(encoding="utf-8")
        health.write_text(body.replace("expected: 200", "expected: 201"), encoding="utf-8")
        task = store.create_run(1, "real-failure", "parallel")
        worker._process_one(store.claim_outbox())
        r = store.get_run(task["run_no"])
        self.assertEqual((r["status"], r["passed"], r["failed"], r["attempt"]), ("FAILED", 7, 1, 1))
        with db.connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM th_run_case").fetchone()[0], 8)
            self.assertEqual(conn.execute("SELECT status FROM th_outbox").fetchone()[0], "DONE")

    def test_snapshot_cli_and_retry(self):
        source = self.copy_engine()
        a = engine.run_engine("RUN-1", "sequential")
        (source / "testcases/04_login_csv.yaml").write_text("invalid: [", encoding="utf-8")
        (source / "environments/default.yaml").write_text("invalid: [", encoding="utf-8")
        b = engine.run_engine("RUN-1", "sequential")
        self.assertEqual((a["passed"], b["passed"]), (8, 8))
        with self.assertRaises(RuntimeError):
            engine.run_engine("RUN-2", "sequential")
        with patch.object(engine.subprocess, "run") as invoke:
            invoke.return_value.returncode = 0
            with self.assertRaisesRegex(RuntimeError, "no report"):
                engine.run_engine("RUN-1", "sequential")
