"""Tier 1 Unit: @invariant_contract/@rule_contract, zero circular imports, and CC <= 10."""

from __future__ import annotations

import ast
from pathlib import Path

from idemp_wcet.contracts import invariant_contract, rule_contract


@invariant_contract(invariant="f(f(s)) == f(s)", fuel_c=32, fuel_b=64)
def _sample_invariant_handler(x: int) -> int:
    return x


@rule_contract(name="linear_parser", max_star_height=1, require_idempotent=True)
def _sample_rule_handler(s: str) -> str:
    return s


def test_contract_decorators_preserve_behavior_and_metadata() -> None:
    assert _sample_invariant_handler(42) == 42
    meta_inv = _sample_invariant_handler.__contract_meta__  # type: ignore[attr-defined]
    assert meta_inv["kind"] == "invariant_contract"
    assert meta_inv["fuel_c"] == 32

    assert _sample_rule_handler("ok") == "ok"
    meta_rule = _sample_rule_handler.__contract_meta__  # type: ignore[attr-defined]
    assert meta_rule["kind"] == "rule_contract"
    assert meta_rule["max_star_height"] == 1


def test_zero_circular_imports_between_green_and_blue() -> None:
    pkg_dir = Path(__file__).resolve().parents[2] / "src" / "idemp_wcet"
    wcet_src = (pkg_dir / "wcet_schmitt.py").read_text(encoding="utf-8")
    idemp_src = (pkg_dir / "idemp_check.py").read_text(encoding="utf-8")

    assert "idemp_check" not in wcet_src
    assert "wcet_schmitt" not in idemp_src


def _mccabe_cc(fn: ast.AST) -> int:
    cc = 1
    for node in ast.walk(fn):
        if isinstance(node, (ast.If, ast.While, ast.For, ast.AsyncFor, ast.ExceptHandler, ast.With, ast.AsyncWith, ast.IfExp)):
            cc += 1
        elif isinstance(node, ast.BoolOp):
            cc += len(node.values) - 1
        elif isinstance(node, ast.comprehension):
            cc += 1 + len(node.ifs)
    return cc


def test_all_python_functions_respect_cc_le_10() -> None:
    pkg_dir = Path(__file__).resolve().parents[2] / "src" / "idemp_wcet"
    violations: list[str] = []
    for py_file in sorted(pkg_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                cc = _mccabe_cc(node)
                if cc > 10:
                    violations.append(f"{py_file.name}:{node.name}={cc}")
    assert not violations, f"McCabe CC > 10 violations: {violations}"
