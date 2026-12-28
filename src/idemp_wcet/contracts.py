"""Generic contract decorators and shared constants for idemp-wcet."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from functools import wraps
from typing import ParamSpec, TypeVar

MAX_NFA_STATES = 4096
MAX_STDIN_BYTES = 4_194_304
MAX_WIRE_CHARS = 8000

P = ParamSpec("P")
R = TypeVar("R")


class EffectClass(str, Enum):
    """4-class algebraic effect lattice for retryable handlers."""

    PURE_READ = "pure_read"
    IDEMPOTENT_PUT = "idempotent_put"
    MONOTONIC_CAS_UPSERT = "monotonic_cas_upsert"
    NON_IDEMPOTENT_DELTA = "non_idempotent_delta"


@dataclass(frozen=True, slots=True)
class EffectOp:
    """Single side-effect operation extracted from a handler AST."""

    name: str
    effect_class: EffectClass
    has_idempotency_key: bool = False
    has_cas_guard: bool = False
    atomic_txn_bound: bool = False
    local_volatile_key: bool = False
    split_commit: bool = False


@dataclass(frozen=True, slots=True)
class ComplexityBound:
    """Schmitt-trigger complexity bound for regex/loop execution."""

    star_height: int
    ambiguous_cycles: int
    alpha_hat: float
    fuel_limit: int
    steps_used: int


def evaluate_schmitt_breaker(bound: ComplexityBound) -> str:
    """Evaluate two-threshold Schmitt hysteresis complexity bound fail-closed."""
    if bound.ambiguous_cycles > 0 or bound.star_height > 1:
        return "BLACK_REDOS_AMBIGUOUS_NFA"
    if bound.alpha_hat > 1.35:
        return "BLACK_SUPERLINEAR_DRIFT"
    if bound.steps_used > bound.fuel_limit:
        return "BLACK_STEP_FUEL_EXHAUSTED"
    if bound.alpha_hat <= 1.25:
        return "WHITE_LINEAR_CERTIFIED"
    return "BLACK_HYSTERESIS_FAIL_CLOSED"


def rule_contract(
    *,
    name: str = "linear_idempotent_rule",
    max_star_height: int = 1,
    require_idempotent: bool = True,
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Bind a static complexity and idempotence rule contract to a callable."""

    def decorator(fn: Callable[P, R]) -> Callable[P, R]:
        @wraps(fn)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            return fn(*args, **kwargs)

        wrapper.__contract_meta__ = {  # type: ignore[attr-defined]
            "kind": "rule_contract",
            "name": name,
            "max_star_height": max_star_height,
            "require_idempotent": require_idempotent,
        }
        return wrapper

    return decorator


def invariant_contract(
    *,
    invariant: str = "f(f(s)) == f(s) and steps <= c*n + b",
    fuel_c: int = 64,
    fuel_b: int = 128,
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Bind a formal algebraic/WCET invariant contract to a handler."""

    def decorator(fn: Callable[P, R]) -> Callable[P, R]:
        @wraps(fn)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            return fn(*args, **kwargs)

        wrapper.__contract_meta__ = {  # type: ignore[attr-defined]
            "kind": "invariant_contract",
            "invariant": invariant,
            "fuel_c": fuel_c,
            "fuel_b": fuel_b,
        }
        return wrapper

    return decorator
