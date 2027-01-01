"""Write and summarize safe, per-run diagnostic events. No request data or raw errors."""
from collections import Counter
import argparse
import json
from pathlib import Path
from . import config, store


def failure_kind(exc):
    message = str(exc)
    if message.startswith("Engine timeout"):
        return "engine_timeout"
    if message.startswith("Missing AutoTest"):
        return "engine_missing"
    if message.startswith("Engine produced no report"):
        return "report_missing"
    if isinstance(exc, json.JSONDecodeError) or message.startswith(
            ("Report conflicts", "Invalid report", "Missing cases", "Invalid case")):
        return "report_invalid"
    return "platform_error"


def record(task, kind, action):
    folder = Path(config.WORK_ROOT) / task["run_no"]
    event = dict(time=store.now(), run=task["run_no"], attempt=task["attempt"],
                 kind=kind, action=action)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / "events.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event) + "\n")
    except OSError:
        # A diagnostic write must not requeue a committed result.
        print("Cannot write event for", task["run_no"], flush=True)


def summarize(root, run=None):
    counts = Counter()
    invalid = 0
    for path in Path(root).glob("RUN-*/events.jsonl"):
        if run and path.parent.name != run:
            continue
        with path.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                try:
                    row = json.loads(line)
                    key = (row["kind"], row["action"])
                    if row["run"] != path.parent.name or not all(isinstance(x, str) for x in key):
                        raise ValueError()
                    counts[key] += 1
                except (KeyError, ValueError, TypeError):
                    invalid += 1
    return counts, invalid


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--run")
    args = parser.parse_args()
    counts, invalid = summarize(config.WORK_ROOT, args.run)
    for (kind, action), count in sorted(counts.items()):
        print(kind, action, count)
    print("malformed events:", invalid)
    if invalid or not counts:
        raise SystemExit(1)
