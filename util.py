"""
Shared utilities — logging + safe source execution.

Embodies the error-handling philosophy (CLAUDE.md §12): never die silently,
never let one source crash the whole run.
"""

import os
from datetime import datetime

import config


def log(message: str, level: str = "INFO") -> None:
    """Append a timestamped line to logs/runs.log and echo to stdout."""
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} [{level}] {message}"
    try:
        with open(config.RUNS_LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass  # logging must never crash the run
    print(line)


def fetch_status(source_name: str, fetch_fn) -> tuple[list, str]:
    """Run a source's fetch(). Returns (items, status), where status is "ok", "empty" or "error".

    Never raises: one source must never crash the run. But "nothing came back" is not logged as OK.
    A dead feed and a quiet day produce the same item count, so the log has to say which sources
    returned nothing instead of reporting them alongside the healthy ones.
    """
    try:
        results = fetch_fn()
    except Exception as e:  # noqa: BLE001 — intentional catch-all per §12
        log(f"[ERROR] {source_name}: {e}", level="ERROR")
        return [], "error"
    if not results:
        log(f"[WARN] {source_name}: 0 items (a quiet day, or the source has broken)", level="WARN")
        return [], "empty"
    log(f"[OK] {source_name}: {len(results)} items")
    return results, "ok"


def safe_fetch(source_name: str, fetch_fn) -> list:
    """Run a source's fetch(), returning [] (not raising) on any failure."""
    return fetch_status(source_name, fetch_fn)[0]


def report_degraded(degraded: dict, total: int) -> str:
    """Name every source that came back empty or failed: one log line, plus a section on the
    GitHub Actions run page when running in Actions. Returns the log line.

    The run itself still succeeds. A site being down must not stop the daily hunt, so this makes a
    degraded run visible instead of failing it.
    """
    if not degraded:
        return ""
    errors = sorted(n for n, s in degraded.items() if s == "error")
    empty = sorted(n for n, s in degraded.items() if s == "empty")
    parts = ([f"failed: {', '.join(errors)}"] if errors else []) + \
            ([f"empty: {', '.join(empty)}"] if empty else [])
    line = f"[DEGRADED] {len(degraded)}/{total} sources: " + "; ".join(parts)
    log(line, level="WARN")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        rows = "\n".join(f"| {n} | {degraded[n]} |" for n in errors + empty)
        try:
            with open(summary, "a", encoding="utf-8") as f:
                f.write(f"### {len(degraded)} of {total} sources came back empty or failed\n\n"
                        f"| source | status |\n|---|---|\n{rows}\n\n"
                        "The run still completed. Check the log lines for these sources.\n")
        except OSError:
            pass  # reporting must never crash the run
    return line
