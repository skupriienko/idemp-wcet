"""Tier 1 Unit: Glushkov/Thompson NFA EDA/IDA, fuel ceiling, and Richardson step doubling."""

from __future__ import annotations

from idemp_wcet.wcet_schmitt import (
    analyze_regex_nfa,
    richardson_profile,
    synthesize_pump,
    thompson_match_fuel,
)


def test_eda_nested_quantifier_detected() -> None:
    res = analyze_regex_nfa("(a+)+$")
    assert res["verdict"] == "BLACK_REDOS_AMBIGUOUS_NFA"
    assert res["ambiguity_kind"] == "EDA"
    assert res["star_height"] >= 2
    assert res["witness"] is not None
    assert res["witness"]["payload"].endswith("!")


def test_ida_adjacent_stars_detected() -> None:
    res = synthesize_pump("a*a*", max_len=32)
    assert res["verdict"] == "BLACK_REDOS_AMBIGUOUS_NFA"
    assert res["ambiguity_kind"] == "IDA"
    assert res["witness"]["v"] == "a"


def test_linear_disjoint_quantifiers_white() -> None:
    res = analyze_regex_nfa("a+b+")
    assert res["verdict"] == "WHITE_LINEAR_CERTIFIED"
    assert res["ambiguous_cycles"] == 0
    assert res["witness"] is None


def test_thompson_fuel_ceiling_enforced() -> None:
    ok_res = thompson_match_fuel("[a-z]+", "hello", fuel_c=64, fuel_b=128)
    assert ok_res["verdict"] == "WHITE_LINEAR_CERTIFIED"
    assert ok_res["matched"] is True

    fail_res = thompson_match_fuel("(a|b|c)*", "abcabc", fuel_c=1, fuel_b=1)
    assert fail_res["verdict"] == "BLACK_STEP_FUEL_EXHAUSTED"


def test_richardson_step_doubling_linear_vs_quadratic() -> None:
    lin = richardson_profile(lambda n: 4 * n + 7, base_n=32)
    assert lin["verdict"] == "WHITE_LINEAR_CERTIFIED"
    assert lin["alpha_hat"] <= 1.05

    quad = richardson_profile(lambda n: n * n, base_n=32)
    assert quad["verdict"] == "BLACK_SUPERLINEAR_DRIFT"
    assert quad["alpha_hat"] >= 1.95
