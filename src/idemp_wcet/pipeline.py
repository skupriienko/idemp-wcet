"""Unified GREEN <-> BLUE async handler resilience pipeline."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from idemp_wcet.contracts import MAX_NFA_STATES, MAX_STDIN_BYTES
from idemp_wcet.idemp_check import scan_python_source_idemp
from idemp_wcet.wcet_schmitt import scan_python_source_wcet


def audit_handler(
    source: str,
    *,
    strict: bool = False,
    max_states: int = MAX_NFA_STATES,
    no_rust: bool = False,
) -> dict[str, Any]:
    """Jointly verify retry-idempotence (BLUE) and linear ReDoS/WCET bounds (GREEN)."""
    raw_bytes = source.encode("utf-8")
    if len(raw_bytes) > MAX_STDIN_BYTES:
        return {
            "ok": False,
            "verdict": "BLACK_PAYLOAD_TOO_LARGE",
            "reason": f"source exceeds {MAX_STDIN_BYTES} bytes",
        }
    green = scan_python_source_wcet(source, max_states=max_states, no_rust=no_rust)
    blue = scan_python_source_idemp(source, strict=strict, no_rust=no_rust)
    green_ok = str(green["verdict"]).startswith("WHITE")
    blue_ok = str(blue["verdict"]).startswith("WHITE")
    verdict = "WHITE_HANDLER_CERTIFIED" if (green_ok and blue_ok) else "BLACK_HANDLER_REJECTED"
    canonical = json.dumps(
        {"verdict": verdict, "green": green["verdict"], "blue": blue["verdict"]},
        sort_keys=True,
        separators=(",", ":"),
    )
    return {
        "ok": True,
        "verdict": verdict,
        "green_wcet": green,
        "blue_idemp": blue,
        "receipt_sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
    }
