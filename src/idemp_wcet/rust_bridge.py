"""Subprocess bridge to Pure Safe Rust idemp-wcet-worker with 4 MiB guard."""

from __future__ import annotations

import json
import shutil
import subprocess  # nosec B404
from pathlib import Path
from typing import Any

from idemp_wcet.contracts import MAX_STDIN_BYTES


def find_rust_worker() -> Path | None:
    """Locate the compiled idemp-wcet-worker binary if available."""
    pkg_bin = Path(__file__).resolve().parent / "_bin" / "idemp-wcet-worker"
    if pkg_bin.is_file():
        return pkg_bin
    repo_bin = (
        Path(__file__).resolve().parents[2]
        / "rust"
        / "target"
        / "release"
        / "idemp-wcet-worker"
    )
    if repo_bin.is_file():
        return repo_bin
    found = shutil.which("idemp-wcet-worker")
    return Path(found) if found else None


def call_rust_worker(
    payload: dict[str, Any],
    *,
    timeout_s: float = 5.0,
    no_rust: bool = False,
) -> dict[str, Any] | None:
    """Invoke idemp-wcet-worker over bounded stdio JSON; return None on fallback."""
    if no_rust:
        return None
    worker = find_rust_worker()
    if worker is None:
        return None
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    if len(raw) > MAX_STDIN_BYTES:
        return {
            "ok": False,
            "verdict": "BLACK_PAYLOAD_TOO_LARGE",
            "reason": f"payload {len(raw)} bytes exceeds {MAX_STDIN_BYTES} byte guard",
        }
    try:
        proc = subprocess.run(  # nosec B603
            [str(worker)],
            input=raw,
            capture_output=True,
            timeout=timeout_s,
            shell=False,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    try:
        data = json.loads(proc.stdout.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None
