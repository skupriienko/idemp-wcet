"""Tier 1 Unit: 4-class effect lattice, retry scope detection, and atomic_txn_bound."""

from __future__ import annotations

from idemp_wcet.contracts import EffectClass, EffectOp
from idemp_wcet.idemp_check import scan_python_source_idemp, verify_band_semigroup


def test_effect_lattice_band_semigroup() -> None:
    put_op = EffectOp(name="set_status", effect_class=EffectClass.IDEMPOTENT_PUT)
    cas_op = EffectOp(
        name="upsert_balance",
        effect_class=EffectClass.MONOTONIC_CAS_UPSERT,
        has_idempotency_key=True,
        has_cas_guard=True,
        atomic_txn_bound=True,
    )
    res_white = verify_band_semigroup((put_op, cas_op), in_retry_scope=True)
    assert res_white["verdict"] == "WHITE_BAND_SEMIGROUP"
    assert res_white["idempotent"] is True

    delta_op = EffectOp(name="inc_balance", effect_class=EffectClass.NON_IDEMPOTENT_DELTA)
    res_black = verify_band_semigroup((delta_op,), in_retry_scope=True)
    assert res_black["verdict"] == "BLACK_NON_IDEMPOTENT_DELTA"
    assert res_black["idempotent"] is False
    assert res_black["witness_trace"]["diverged"] is True


def test_atomic_txn_bound_required_for_keyed_delta() -> None:
    unbounded = EffectOp(
        name="debit",
        effect_class=EffectClass.NON_IDEMPOTENT_DELTA,
        has_idempotency_key=True,
        has_cas_guard=True,
        atomic_txn_bound=False,
    )
    assert verify_band_semigroup((unbounded,), in_retry_scope=True)["idempotent"] is False

    bounded = EffectOp(
        name="debit",
        effect_class=EffectClass.NON_IDEMPOTENT_DELTA,
        has_idempotency_key=True,
        has_cas_guard=True,
        atomic_txn_bound=True,
    )
    assert verify_band_semigroup((bounded,), in_retry_scope=True)["idempotent"] is True


def test_retry_decorator_scan() -> None:
    src = """
@retry
def charge_user(db, amount):
    db.charge(amount)
"""
    res = scan_python_source_idemp(src)
    assert res["verdict"] == "BLACK_NON_IDEMPOTENT_HANDLER"
    assert res["handler_count"] == 1
