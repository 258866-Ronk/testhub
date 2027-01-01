"""Compare an API result to persisted counters and independently aggregated cases."""
from .db import connect

QUERY = """
SELECT r.run_no, r.status, r.total, r.passed, r.failed,
       COUNT(c.id) AS n,
       SUM(CASE WHEN c.passed=1 THEN 1 ELSE 0 END) AS ok_count,
       SUM(CASE WHEN c.passed=0 THEN 1 ELSE 0 END) AS bad_count
FROM th_run r LEFT JOIN th_run_case c ON r.id=c.run_id
WHERE r.run_no=?
GROUP BY r.id, r.run_no, r.status, r.total, r.passed, r.failed
"""


def reconcile(run_no, snapshot):
    conn = connect()
    try:
        row = conn.execute(QUERY, (run_no,)).fetchone()
    finally:
        conn.close()
    if row is None:
        return {"consistent": False, "issues": ["missing_run"]}
    issues = []
    for field in ("run_no", "status", "total", "passed", "failed"):
        if type(snapshot.get(field)) is not type(row[field]) or snapshot[field] != row[field]:
            issues.append("api." + field)
    counts = dict(total=int(row["n"]), passed=int(row["ok_count"]), failed=int(row["bad_count"]))
    for field, value in counts.items():
        if value != row[field]:
            issues.append("cases." + field)
    if counts["passed"] + counts["failed"] != counts["total"]:
        issues.append("cases.invalid_result")
    if row["status"] not in ("SUCCESS", "FAILED"):
        issues.append("not_terminal")
    elif row["status"] == "SUCCESS" and (not counts["total"] or counts["failed"]):
        issues.append("false_success")
    elif row["status"] == "FAILED" and counts["total"] and not counts["failed"]:
        issues.append("false_failure")
    # Platform faults can terminate before a single case runs.
    return {"consistent": not issues, "issues": issues, "counts": counts}
