"""Tier 4 Fuzz: SplitMix64 adversarial regexes, quantifier bombs, AST nests, and > 4 MiB payload guard."""

from __future__ import annotations

from idemp_wcet.contracts import MAX_STDIN_BYTES
from idemp_wcet.pipeline import audit_handler
from idemp_wcet.rust_bridge import call_rust_worker
from idemp_wcet.wcet_schmitt import analyze_regex_nfa


def _splitmix64(seed: int) -> int:
    z = (seed + 0x9E3779B97F4A7C15) & 0xFFFFFFFFFFFFFFFF
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & 0xFFFFFFFFFFFFFFFF
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & 0xFFFFFFFFFFFFFFFF
    return z ^ (z >> 31)


def test_splitmix64_adversarial_regex_fuzz() -> None:
    tokens = ["a", "b", "+", "*", "?", "(", ")", "|", "[a-z]", "\\1", "{1,50000}"]
    state = 0x123456789ABCDEF0
    for _ in range(50):
        parts: list[str] = []
        for _ in range(6):
            state = _splitmix64(state)
            parts.append(tokens[state % len(tokens)])
        pat = "".join(parts)
        res_rust = analyze_regex_nfa(pat, no_rust=False)
        res_py = analyze_regex_nfa(pat, no_rust=True)
        assert res_rust["verdict"] == res_py["verdict"]


def test_over_4mib_payload_rejected_fail_closed() -> None:
    oversized = "x" * (MAX_STDIN_BYTES + 16)
    res_pipe = audit_handler(oversized)
    assert res_pipe["ok"] is False
    assert res_pipe["verdict"] == "BLACK_PAYLOAD_TOO_LARGE"

    res_bridge = call_rust_worker({"cmd": "ping", "pad": oversized})
    assert res_bridge is not None
    assert res_bridge["ok"] is False
    assert res_bridge["verdict"] == "BLACK_PAYLOAD_TOO_LARGE"
