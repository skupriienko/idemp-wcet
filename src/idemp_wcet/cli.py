"""Command-line interface for idemp-wcet."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from idemp_wcet import __version__
from idemp_wcet.contracts import MAX_NFA_STATES, MAX_STDIN_BYTES
from idemp_wcet.idemp_check import scan_python_source_idemp
from idemp_wcet.pipeline import audit_handler
from idemp_wcet.rust_bridge import call_rust_worker, find_rust_worker
from idemp_wcet.wcet_schmitt import (
    analyze_regex_nfa,
    scan_python_source_wcet,
    synthesize_pump,
    thompson_match_fuel,
)


def _read_source_bounded(target: str) -> str:
    if target == "-":
        raw = sys.stdin.buffer.read(MAX_STDIN_BYTES + 1)
        if len(raw) > MAX_STDIN_BYTES:
            raise ValueError(f"stdin exceeds {MAX_STDIN_BYTES} byte limit")
        return raw.decode("utf-8")
    p = Path(target)
    raw = p.read_bytes()
    if len(raw) > MAX_STDIN_BYTES:
        raise ValueError(f"file {target} exceeds {MAX_STDIN_BYTES} byte limit")
    return raw.decode("utf-8")


def _emit(payload: dict[str, Any], as_json: bool) -> int:
    if as_json:
        print(json.dumps(payload, sort_keys=True))
    else:
        print(f"verdict={payload.get('verdict')} ok={payload.get('ok')}")
    return 0 if str(payload.get("verdict", "")).startswith("WHITE") else 1


def _cmd_scan_regex(args: argparse.Namespace) -> int:
    p = Path(args.target)
    if args.target == "-" or p.is_file():
        src = _read_source_bounded(args.target)
        res = scan_python_source_wcet(src, max_states=args.max_states, no_rust=args.no_rust)
    else:
        res = analyze_regex_nfa(
            args.target,
            max_states=args.max_states,
            no_rust=args.no_rust,
        )
    return _emit(res, args.json)


def _cmd_pump(args: argparse.Namespace) -> int:
    res = synthesize_pump(args.pattern, max_len=args.max_len, no_rust=args.no_rust)
    return _emit(res, args.json)


def _cmd_match(args: argparse.Namespace) -> int:
    res = thompson_match_fuel(
        args.pattern,
        args.text,
        fuel_c=args.fuel_c,
        fuel_b=args.fuel_b,
        no_rust=args.no_rust,
    )
    return _emit(res, args.json)


def _cmd_scan_idemp(args: argparse.Namespace) -> int:
    src = _read_source_bounded(args.path)
    res = scan_python_source_idemp(src, strict=args.strict, no_rust=args.no_rust)
    return _emit(res, args.json)


def _cmd_audit_handler(args: argparse.Namespace) -> int:
    src = _read_source_bounded(args.path)
    res = audit_handler(src, strict=args.strict, no_rust=args.no_rust)
    return _emit(res, args.json)


def _cmd_doctor(args: argparse.Namespace) -> int:
    worker = find_rust_worker()
    ping = call_rust_worker({"cmd": "ping"})
    res: dict[str, Any] = {
        "ok": True,
        "verdict": "WHITE_DOCTOR_OK",
        "version": __version__,
        "rust_worker_path": str(worker) if worker else None,
        "rust_ping": ping,
        "max_nfa_states": MAX_NFA_STATES,
        "max_stdin_bytes": MAX_STDIN_BYTES,
    }
    return _emit(res, args.json)


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for idemp-wcet."""
    parser = argparse.ArgumentParser(
        prog="idemp-wcet",
        description="Algebraic retry idempotence prover and ReDoS/WCET Schmitt breaker.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="subcmd", required=True)

    p_sr = sub.add_parser("scan-regex", help="Scan regex pattern or Python file for ReDoS.")
    p_sr.add_argument("target")
    p_sr.add_argument("--max-states", type=int, default=MAX_NFA_STATES)
    p_sr.add_argument("--json", action="store_true")
    p_sr.add_argument("--no-rust", action="store_true")

    p_pm = sub.add_parser("pump", help="Synthesize ReDoS pump witness u*v^k*w.")
    p_pm.add_argument("pattern")
    p_pm.add_argument("--max-len", type=int, default=128)
    p_pm.add_argument("--json", action="store_true")
    p_pm.add_argument("--no-rust", action="store_true")

    p_mt = sub.add_parser("match", help="Linear Thompson-NFA match with step-fuel ceiling.")
    p_mt.add_argument("pattern")
    p_mt.add_argument("text")
    p_mt.add_argument("--fuel-c", type=int, default=64)
    p_mt.add_argument("--fuel-b", type=int, default=128)
    p_mt.add_argument("--json", action="store_true")
    p_mt.add_argument("--no-rust", action="store_true")

    p_si = sub.add_parser("scan-idemp", help="Scan Python file for retry-scope idempotence.")
    p_si.add_argument("path")
    p_si.add_argument("--strict", action="store_true")
    p_si.add_argument("--json", action="store_true")
    p_si.add_argument("--no-rust", action="store_true")

    p_ah = sub.add_parser("audit-handler", help="Unified GREEN<->BLUE handler audit.")
    p_ah.add_argument("path")
    p_ah.add_argument("--strict", action="store_true")
    p_ah.add_argument("--json", action="store_true")
    p_ah.add_argument("--no-rust", action="store_true")

    p_doc = sub.add_parser("doctor", help="Check Rust worker and invariants.")
    p_doc.add_argument("--json", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for idemp-wcet CLI."""
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    dispatch = {
        "scan-regex": _cmd_scan_regex,
        "pump": _cmd_pump,
        "match": _cmd_match,
        "scan-idemp": _cmd_scan_idemp,
        "audit-handler": _cmd_audit_handler,
        "doctor": _cmd_doctor,
    }
    try:
        return dispatch[args.subcmd](args)
    except (OSError, ValueError, SyntaxError) as exc:
        err = {"ok": False, "verdict": "BLACK_INPUT_ERROR", "reason": str(exc)}
        print(json.dumps(err, sort_keys=True))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
