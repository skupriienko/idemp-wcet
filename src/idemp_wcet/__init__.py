"""idemp-wcet: Algebraic Retry Idempotence Prover & Linear-Time ReDoS/WCET Schmitt Breaker."""

from __future__ import annotations

from idemp_wcet.contracts import (
    MAX_NFA_STATES,
    MAX_STDIN_BYTES,
    MAX_WIRE_CHARS,
    ComplexityBound,
    EffectClass,
    EffectOp,
    evaluate_schmitt_breaker,
    invariant_contract,
    rule_contract,
)
from idemp_wcet.idemp_check import scan_python_source_idemp, verify_band_semigroup
from idemp_wcet.pipeline import audit_handler
from idemp_wcet.wcet_schmitt import (
    analyze_regex_nfa,
    richardson_profile,
    scan_python_source_wcet,
    synthesize_pump,
    thompson_match_fuel,
)

__version__ = "0.1.0"

__all__ = [
    "MAX_NFA_STATES",
    "MAX_STDIN_BYTES",
    "MAX_WIRE_CHARS",
    "ComplexityBound",
    "EffectClass",
    "EffectOp",
    "__version__",
    "analyze_regex_nfa",
    "audit_handler",
    "evaluate_schmitt_breaker",
    "invariant_contract",
    "richardson_profile",
    "rule_contract",
    "scan_python_source_idemp",
    "scan_python_source_wcet",
    "synthesize_pump",
    "thompson_match_fuel",
    "verify_band_semigroup",
]
