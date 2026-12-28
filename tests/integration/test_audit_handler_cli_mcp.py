"""Tier 2 Integration: Unified audit-handler CLI --json, MCP --self-test, and Rust vs --no-rust parity."""

from __future__ import annotations

import json
from pathlib import Path

from idemp_wcet.cli import main as cli_main
from idemp_wcet.mcp_server import MAX_WIRE_CHARS, handle_request, run_self_test


def test_audit_handler_cli_rust_vs_no_rust_parity(tmp_path: Path, capsys: object) -> None:
    sample = tmp_path / "handler.py"
    sample.write_text(
        "@retry\ndef handle(db, key):\n    db.upsert(key=key, cas=1)\n",
        encoding="utf-8",
    )
    rc_rust = cli_main(["audit-handler", str(sample), "--json"])
    out_rust = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    rc_py = cli_main(["audit-handler", str(sample), "--json", "--no-rust"])
    out_py = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]

    assert rc_rust == rc_py == 0
    assert out_rust["verdict"] == out_py["verdict"] == "WHITE_HANDLER_CERTIFIED"
    assert out_rust["receipt_sha256"] == out_py["receipt_sha256"]


def test_audit_handler_rejects_redos_or_non_idempotent(tmp_path: Path, capsys: object) -> None:
    bad = tmp_path / "bad_handler.py"
    bad.write_text(
        "import re\n@retry\ndef handle(db, text):\n    db.balance += 1\n    return re.match('(a+)+$', text)\n",
        encoding="utf-8",
    )
    rc = cli_main(["audit-handler", str(bad), "--json"])
    out = json.loads(capsys.readouterr().out)  # type: ignore[attr-defined]
    assert rc == 1
    assert out["verdict"] == "BLACK_HANDLER_REJECTED"


def test_mcp_self_test_and_wire_ceiling() -> None:
    assert run_self_test() == 0
    resp = handle_request({"jsonrpc": "2.0", "id": 99, "method": "tools/list"})
    assert len(resp["result"]["tools"]) == 7
    wire = json.dumps(resp)
    assert len(wire) <= MAX_WIRE_CHARS
