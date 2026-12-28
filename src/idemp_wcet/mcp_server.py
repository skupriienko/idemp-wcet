"""JSON-RPC 2.0 Stdio MCP server for idemp-wcet with 7 tools and --self-test."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from typing import Any

from idemp_wcet import __version__
from idemp_wcet.contracts import (
    MAX_NFA_STATES,
    MAX_STDIN_BYTES,
    MAX_WIRE_CHARS,
    EffectClass,
    EffectOp,
)
from idemp_wcet.idemp_check import verify_band_semigroup
from idemp_wcet.pipeline import audit_handler
from idemp_wcet.rust_bridge import call_rust_worker, find_rust_worker
from idemp_wcet.wcet_schmitt import (
    analyze_regex_nfa,
    richardson_profile,
    synthesize_pump,
    thompson_match_fuel,
)

TOOLS_SPEC: list[dict[str, Any]] = [
    {
        "name": "idemp_wcet_analyze_regex",
        "description": "Analyze a regex pattern for Glushkov/Thompson NFA ambiguity and star height.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string"},
                "max_states": {"type": "integer", "default": MAX_NFA_STATES},
            },
            "required": ["pattern"],
        },
    },
    {
        "name": "idemp_wcet_synthesize_pump",
        "description": "Synthesize a minimal ReDoS pump witness u*v^k*w for an ambiguous regex.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string"},
                "max_len": {"type": "integer", "default": 128},
            },
            "required": ["pattern"],
        },
    },
    {
        "name": "idemp_wcet_thompson_guard",
        "description": "Execute linear Thompson-NFA match with deterministic step-fuel B(n)=c*n+b.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string"},
                "text": {"type": "string"},
                "fuel_c": {"type": "integer", "default": 64},
                "fuel_b": {"type": "integer", "default": 128},
            },
            "required": ["pattern", "text"],
        },
    },
    {
        "name": "idemp_wcet_richardson_profile",
        "description": "Estimate empirical growth exponent alpha_hat via deterministic step doubling.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string"},
                "base_n": {"type": "integer", "default": 32},
            },
            "required": ["pattern"],
        },
    },
    {
        "name": "idemp_wcet_verify_semigroup",
        "description": "Verify f(f(s)) == f(s) band-semigroup idempotence over EffectOps.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ops": {"type": "array"},
                "in_retry_scope": {"type": "boolean", "default": True},
            },
            "required": ["ops"],
        },
    },
    {
        "name": "idemp_wcet_audit_handler",
        "description": "Unified GREEN<->BLUE audit of Python handler source for idempotence and WCET.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "source": {"type": "string"},
                "strict": {"type": "boolean", "default": False},
            },
            "required": ["source"],
        },
    },
    {
        "name": "idemp_wcet_doctor",
        "description": "Inspect Rust worker availability, bounds, and server health.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def _truncate_wire(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    if len(encoded) <= MAX_WIRE_CHARS:
        return encoded
    trimmed = {
        "ok": payload.get("ok", True),
        "verdict": payload.get("verdict", "WHITE"),
        "truncated": True,
        "summary": encoded[: MAX_WIRE_CHARS - 128],
    }
    return json.dumps(trimmed, sort_keys=True, separators=(",", ":"))


def _tool_verify_semigroup(args: dict[str, Any]) -> dict[str, Any]:
    raw_ops = args.get("ops") or []
    ops = tuple(
        EffectOp(
            name=str(item.get("name", "op")),
            effect_class=EffectClass(str(item.get("kind", "non_idempotent_delta"))),
            has_idempotency_key=bool(item.get("keyed", False)),
            has_cas_guard=bool(item.get("cas_guarded", False)),
            atomic_txn_bound=bool(item.get("atomic_txn_bound", False)),
        )
        for item in raw_ops
    )
    return verify_band_semigroup(ops, in_retry_scope=bool(args.get("in_retry_scope", True)))


def _tool_doctor(_args: dict[str, Any]) -> dict[str, Any]:
    worker = find_rust_worker()
    return {
        "ok": True,
        "verdict": "WHITE_DOCTOR_OK",
        "version": __version__,
        "rust_worker": str(worker) if worker else None,
        "rust_ping": call_rust_worker({"cmd": "ping"}),
    }


def _call_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    handlers = {
        "idemp_wcet_analyze_regex": lambda a: analyze_regex_nfa(
            str(a.get("pattern", "")),
            max_states=int(a.get("max_states", MAX_NFA_STATES)),
        ),
        "idemp_wcet_synthesize_pump": lambda a: synthesize_pump(
            str(a.get("pattern", "")),
            max_len=int(a.get("max_len", 128)),
        ),
        "idemp_wcet_thompson_guard": lambda a: thompson_match_fuel(
            str(a.get("pattern", "")),
            str(a.get("text", "")),
            fuel_c=int(a.get("fuel_c", 64)),
            fuel_b=int(a.get("fuel_b", 128)),
        ),
        "idemp_wcet_richardson_profile": lambda a: richardson_profile(
            lambda n: int(
                thompson_match_fuel(
                    str(a.get("pattern", "[a-z]+")),
                    "a" * n,
                    fuel_c=256,
                    fuel_b=512,
                )["steps_used"]
            ),
            base_n=int(a.get("base_n", 32)),
        ),
        "idemp_wcet_verify_semigroup": _tool_verify_semigroup,
        "idemp_wcet_audit_handler": lambda a: audit_handler(
            str(a.get("source", "")),
            strict=bool(a.get("strict", False)),
        ),
        "idemp_wcet_doctor": _tool_doctor,
    }
    handler = handlers.get(name)
    if handler is None:
        return {"ok": False, "verdict": "BLACK_UNKNOWN_TOOL", "reason": f"unknown tool: {name}"}
    return handler(args)


def handle_request(req: dict[str, Any]) -> dict[str, Any]:
    """Dispatch a single JSON-RPC 2.0 MCP request."""
    req_id = req.get("id")
    method = str(req.get("method", ""))
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "serverInfo": {"name": "idemp-wcet-mcp", "version": __version__},
                "capabilities": {"tools": {}},
            },
        }
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS_SPEC}}
    if method == "tools/call":
        params = req.get("params") or {}
        tool_name = str(params.get("name", ""))
        args = params.get("arguments") or {}
        result = _call_tool(tool_name, args if isinstance(args, dict) else {})
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"content": [{"type": "text", "text": _truncate_wire(result)}]},
        }
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def run_self_test() -> int:
    """Exercise initialize, tools/list, and all 7 tools deterministically."""
    init_resp = handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert "result" in init_resp
    list_resp = handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    tools = list_resp["result"]["tools"]
    assert len(tools) == 7

    sample_calls = [
        ("idemp_wcet_analyze_regex", {"pattern": "(a+)+$"}),
        ("idemp_wcet_synthesize_pump", {"pattern": "a*a*"}),
        ("idemp_wcet_thompson_guard", {"pattern": "[a-z]+", "text": "hello"}),
        ("idemp_wcet_richardson_profile", {"pattern": "[a-z]+", "base_n": 16}),
        ("idemp_wcet_verify_semigroup", {"ops": [{"name": "put", "kind": "idempotent_put"}]}),
        ("idemp_wcet_audit_handler", {"source": "def ok(x):\n    return x\n"}),
        ("idemp_wcet_doctor", {}),
    ]
    for idx, (tname, targs) in enumerate(sample_calls, start=3):
        resp = handle_request(
            {"jsonrpc": "2.0", "id": idx, "method": "tools/call", "params": {"name": tname, "arguments": targs}}
        )
        wire = resp["result"]["content"][0]["text"]
        assert len(wire) <= MAX_WIRE_CHARS
        parsed = json.loads(wire)
        assert parsed.get("ok") is True
    print(json.dumps({"ok": True, "verdict": "WHITE_MCP_SELF_TEST_PASS", "tools": 7}))
    return 0


def serve_stdio() -> int:
    """Read newline-delimited JSON-RPC 2.0 requests from stdin with 4 MiB guard."""
    while True:
        raw = sys.stdin.buffer.readline(MAX_STDIN_BYTES + 1)
        if not raw:
            break
        if len(raw) > MAX_STDIN_BYTES:
            err = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32600, "message": "request exceeded 4 MiB guard"},
            }
            print(json.dumps(err), flush=True)
            continue
        line = raw.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        req = json.loads(line)
        print(json.dumps(handle_request(req), separators=(",", ":")), flush=True)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for idemp-wcet-mcp."""
    parser = argparse.ArgumentParser(prog="idemp-wcet-mcp")
    parser.add_argument("--self-test", action="store_true", help="Run deterministic MCP self-test.")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.self_test:
        return run_self_test()
    return serve_stdio()


if __name__ == "__main__":
    raise SystemExit(main())
