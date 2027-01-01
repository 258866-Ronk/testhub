"""Configuration. Env vars override defaults. Zero external service required."""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _env(name, default):
    return os.environ.get(name, default)


DB_PATH = _env("TESTHUB_DB", os.path.join(BASE, "data", "testhub.db"))
SECRET = _env("TESTHUB_SECRET", "testhub-demo-secret-change-me")
# Sister project AutoTest Pro CLI (sibling directory by default)
ENGINE_PYTHON = _env("TESTHUB_ENGINE_PYTHON", sys.executable)
_sibling = os.path.join(os.path.dirname(BASE), "autotest-pro")
_legacy = os.path.join(os.path.dirname(BASE), "py-autotest-pro")
if not os.path.isfile(os.path.join(_sibling, "run_demo.py")) and os.path.isfile(os.path.join(_legacy, "run_demo.py")):
    _sibling = _legacy
_cli = os.getenv("TESTHUB_ENGINE_CLI")
ENGINE_SOURCE = os.path.abspath(_env("TESTHUB_ENGINE_SOURCE", os.path.dirname(_cli) if _cli else _sibling))
ENGINE_CLI = os.path.abspath(_cli or os.path.join(ENGINE_SOURCE, "run_demo.py"))
WORK_ROOT = _env("TESTHUB_WORK_ROOT", os.path.join(BASE, "data", "runs"))
TIMEOUT_SEC = int(_env("TESTHUB_TIMEOUT", "60"))
MAX_RETRIES = int(_env("TESTHUB_MAX_RETRIES", "3"))
POLL_INTERVAL = float(_env("TESTHUB_POLL", "0.5"))

BACKEND = _env("TESTHUB_BACKEND", "sqlite")
if BACKEND not in {"sqlite", "mysql"}:
    raise ValueError("TESTHUB_BACKEND must be sqlite or mysql")
