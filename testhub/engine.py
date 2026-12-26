"""Run real AutoTest Pro against an immutable per-run input snapshot."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from . import config


def _snapshot(work, run_no, mode):
    # Publish both inputs together. Retry with the original inputs, even if
    # a developer changes the YAML/CSV while the worker is backing off.
    inputs = work / "inputs"
    if not inputs.exists():
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            staged = Path(tmp) / "inputs"
            for folder in ("testcases", "environments"):
                shutil.copytree(Path(config.ENGINE_SOURCE) / folder, staged / folder)
            if not (staged / "environments/default.yaml").is_file():
                raise RuntimeError("Missing snapshot environment")
            metadata = {"runNo": run_no, "mode": mode, "engineCli": str(config.ENGINE_CLI),
                        "sourceRoot": str(config.ENGINE_SOURCE), "capturedAt": time.strftime("%Y-%m-%d %H:%M:%S")}
            (staged / "config-snapshot.json").write_text(
                json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
            staged.rename(inputs)
    shutil.copyfile(inputs / "config-snapshot.json", work / "config-snapshot.json")
    return inputs


def _stats(report, rc, duration_ms):
    if not isinstance(report, dict) or any(
            type(report.get(k)) is not int or report[k] < 0 for k in ("total", "passed", "failed")):
        raise RuntimeError("Invalid report counters")
    total, passed, failed = (report[k] for k in ("total", "passed", "failed"))
    cases = report.get("cases")
    if not total or passed + failed != total or not isinstance(cases, list) or len(cases) != total:
        raise RuntimeError("Missing cases or inconsistent report totals")
    for case in cases:
        if (not isinstance(case, dict) or type(case.get("passed")) is not bool
                or not isinstance(case.get("name"), str)
                or type(case.get("statusCode")) is not int
                or type(case.get("responseTimeMs")) is not int or case["responseTimeMs"] < 0):
            raise RuntimeError("Invalid report case")
    if sum(c["passed"] for c in cases) != passed or rc != int(failed > 0):
        raise RuntimeError("Report conflicts with cases or exit code")
    return {"total": total, "passed": passed, "failed": failed,
            "pass_rate": round(passed * 100.0 / total, 1),
            "duration_ms": duration_ms, "cases": cases}


def run_engine(run_no, mode):
    if not Path(config.ENGINE_CLI).is_file():
        raise RuntimeError("Missing AutoTest Pro engine. Check TESTHUB_ENGINE_SOURCE.")
    work = (Path(config.WORK_ROOT) / run_no).resolve()
    work.mkdir(parents=True, exist_ok=True)
    inputs = _snapshot(work, run_no, mode)
    report = work / "report.json"
    report.unlink(missing_ok=True)
    # Port 0 lets the mock server bind atomically, without a check/use race.
    cmd = [config.ENGINE_PYTHON, "-m", "autotest.cli", "--mode", mode,
           "--root", str(inputs / "testcases"), "--env", str(inputs / "environments/default.yaml"),
           "--port", "0", "--report-json", str(report), "--out", str(work / "reports")]
    (work / "command.txt").write_text(subprocess.list2cmdline(cmd), encoding="utf-8")
    started = time.perf_counter()
    with (work / "engine.log").open("w", encoding="utf-8") as log:
        try:
            proc = subprocess.run(cmd, cwd=config.ENGINE_SOURCE, stdout=log,
                                  stderr=subprocess.STDOUT, timeout=config.TIMEOUT_SEC)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"Engine timeout after {config.TIMEOUT_SEC}s") from exc
    duration = int((time.perf_counter() - started) * 1000)
    if not report.is_file():
        raise RuntimeError(f"Engine produced no report.json (rc={proc.returncode})")
    return _stats(json.loads(report.read_text(encoding="utf-8")), proc.returncode, duration)
