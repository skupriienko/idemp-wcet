"""Tier 5 FMEA Poka-Yoke tests (FMEA-338-01..04 and FMEA-337-01..04)."""

from __future__ import annotations

import re
import time

from idemp_wcet.contracts import EffectClass, EffectOp
from idemp_wcet.idemp_check import scan_python_source_idemp, verify_band_semigroup
from idemp_wcet.wcet_schmitt import (
    analyze_regex_nfa,
    richardson_profile,
    synthesize_pump,
    thompson_match_fuel,
)


def test_polynomial_ida_adjacent_stars_detected_with_pump() -> None:
    """FMEA-338-01: Polynomial IDA (O(n^2)) adjacent stars detected with pump witness."""
    res = synthesize_pump("a*a*", max_len=32)
    assert res["verdict"] == "BLACK_REDOS_AMBIGUOUS_NFA"
    assert res["ambiguity_kind"] == "IDA"
    assert res["witness"] is not None
    assert len(res["witness"]["payload"]) >= 8


def test_bounded_quantifier_bomb_hits_max_states_fail_closed() -> None:
    """FMEA-338-02 [MEDIUM (M)]: Bounded quantifier bomb hits MAX_NFA_STATES=4096 fail-closed."""
    t0 = time.perf_counter()
    res_rust = analyze_regex_nfa("a{1,1000000}", no_rust=False)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    res_py = analyze_regex_nfa("a{1,1000000}", no_rust=True)

    assert res_rust["verdict"] == "BLACK_MAX_STATES_EXCEEDED"
    assert res_py["verdict"] == "BLACK_MAX_STATES_EXCEEDED"
    assert elapsed_ms < 500.0


def test_thompson_rust_python_re_differential_parity() -> None:
    """FMEA-338-03: Differential parity across Rust Thompson-NFA, Python fallback, and stdlib re."""
    cases = [
        ("[a-z]+", "hello"),
        ("[a-z]+", "hello123"),
        ("(ab|cd)+", "abcdab"),
        ("a{2,4}", "aaa"),
        ("a{2,4}", "a"),
    ]
    for pat, txt in cases:
        rust_res = thompson_match_fuel(pat, txt, no_rust=False)
        py_res = thompson_match_fuel(pat, txt, no_rust=True)
        expected = re.fullmatch(pat, txt) is not None
        assert rust_res["matched"] is expected
        assert py_res["matched"] is expected


def test_richardson_deterministic_step_count_zero_variance() -> None:
    """FMEA-338-04: Deterministic step count yields zero variance across repeated runs."""
    r1 = richardson_profile(lambda n: 8 * n + 16, base_n=32)
    r2 = richardson_profile(lambda n: 8 * n + 16, base_n=32)
    assert r1 == r2
    assert r1["alpha_hat"] <= 1.05


def test_implicit_while_try_retry_loop_detected_as_retry_scope() -> None:
    """FMEA-337-01: Implicit while/try retry loop detected without @retry decorator."""
    src = """
def poll_and_debit(account):
    attempts = 0
    while attempts < 3:
        try:
            account.balance += 10
            break
        except RuntimeError:
            attempts += 1
"""
    res = scan_python_source_idemp(src)
    assert res["verdict"] == "BLACK_NON_IDEMPOTENT_HANDLER"
    assert res["handlers"][0]["in_retry_scope"] is True


def test_uuid4_generated_inside_retry_body_rejected_black() -> None:
    """FMEA-337-02: Local uuid4() idempotency key inside retry body rejected fail-closed."""
    src = """
@retry
def send_payment(client, amount):
    idempotency_key = str(uuid.uuid4())
    client.upsert(amount=amount, idempotency_key=idempotency_key, cas=1)
"""
    res = scan_python_source_idemp(src)
    assert res["verdict"] == "BLACK_NON_IDEMPOTENT_HANDLER"
    assert res["handlers"][0]["verdict"] == "BLACK_VOLATILE_KEY"


def test_rust_python_1to1_witness_sha256_parity() -> None:
    """FMEA-337-03: 1:1 Rust vs Python witness_sha256 parity."""
    ops = (EffectOp(name="inc_balance", effect_class=EffectClass.NON_IDEMPOTENT_DELTA),)
    rust_res = verify_band_semigroup(ops, in_retry_scope=True, no_rust=False)
    py_res = verify_band_semigroup(ops, in_retry_scope=True, no_rust=True)
    assert rust_res["verdict"] == py_res["verdict"] == "BLACK_NON_IDEMPOTENT_DELTA"
    assert rust_res["witness_sha256"] == py_res["witness_sha256"]
    assert len(rust_res["witness_sha256"]) == 64


def test_split_commit_key_and_delta_fails_closed() -> None:
    """FMEA-337-04: Split-commit of idempotency key and delta fails closed."""
    src = """
@retry
def split_handler(db, idempotency_key, delta):
    db.record_key(idempotency_key)
    db.commit()
    db.balance += delta
    db.commit()
"""
    res = scan_python_source_idemp(src)
    assert res["verdict"] == "BLACK_NON_IDEMPOTENT_HANDLER"
    assert res["handlers"][0]["verdict"] == "BLACK_SPLIT_COMMIT"
