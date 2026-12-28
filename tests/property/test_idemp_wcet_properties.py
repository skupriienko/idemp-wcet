"""Tier 3 Property: Hypothesis differential parity and band-semigroup idempotence."""

from __future__ import annotations

import re

from hypothesis import given, settings
from hypothesis import strategies as st

from idemp_wcet.contracts import EffectClass, EffectOp
from idemp_wcet.idemp_check import verify_band_semigroup
from idemp_wcet.wcet_schmitt import thompson_match_fuel

SAFE_PATTERNS = st.sampled_from(["[a-z]+", "(ab|cd)*", "a+b+", "[0-9]{1,4}", "x(y|z)+"])
SAMPLE_TEXTS = st.text(alphabet="abcdxyz0123", min_size=0, max_size=12)


@settings(max_examples=40, deadline=None)
@given(pattern=SAFE_PATTERNS, text=SAMPLE_TEXTS)
def test_thompson_rust_python_re_fullmatch_parity(pattern: str, text: str) -> None:
    expected = re.fullmatch(pattern, text) is not None
    rust_res = thompson_match_fuel(pattern, text, no_rust=False)
    py_res = thompson_match_fuel(pattern, text, no_rust=True)
    assert rust_res["matched"] is expected
    assert py_res["matched"] is expected
    assert rust_res["steps_used"] == py_res["steps_used"]


@settings(max_examples=40, deadline=None)
@given(
    kind=st.sampled_from(list(EffectClass)),
    keyed=st.booleans(),
    cas=st.booleans(),
    txn=st.booleans(),
)
def test_band_semigroup_idempotence_invariant(
    kind: EffectClass,
    keyed: bool,
    cas: bool,
    txn: bool,
) -> None:
    op = EffectOp(
        name="op",
        effect_class=kind,
        has_idempotency_key=keyed,
        has_cas_guard=cas,
        atomic_txn_bound=txn,
    )
    r1 = verify_band_semigroup((op,), in_retry_scope=True, no_rust=False)
    r2 = verify_band_semigroup((op,), in_retry_scope=True, no_rust=True)
    assert r1["verdict"] == r2["verdict"]
    assert r1["witness_sha256"] == r2["witness_sha256"]
