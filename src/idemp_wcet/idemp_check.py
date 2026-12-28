"""BLUE component: Static band-semigroup RPC/async effect idempotence prover."""

from __future__ import annotations

import ast
import hashlib
from typing import Any

from idemp_wcet.contracts import EffectClass, EffectOp
from idemp_wcet.rust_bridge import call_rust_worker

_RETRY_DECORATOR_TOKENS = ("retry", "backoff", "retrying", "tenacity")
_VOLATILE_CALL_TOKENS = ("uuid4", "uuid1", "urandom", "time", "monotonic", "randint", "random")
_DELTA_CALL_TOKENS = ("append", "extend", "insert", "post", "charge", "debit", "increment", "incr")
_PUT_CALL_TOKENS = ("put", "upsert", "set_value", "on_conflict")
_KEY_TOKENS = ("idempotency_key", "idemp_key", "request_id", "dedup_key")
_CAS_TOKENS = ("cas", "etag", "version", "if_match", "on_conflict")


def _call_name(node: ast.Call) -> str:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return "call"


def _has_retry_decorator(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for dec in fn.decorator_list:
        dump = ast.dump(dec).lower()
        if any(tok in dump for tok in _RETRY_DECORATOR_TOKENS):
            return True
    return False


def _has_implicit_retry_loop(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for node in ast.walk(fn):
        if isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
            has_try = any(isinstance(sub, ast.Try) for sub in ast.walk(node))
            if has_try:
                return True
    return False


def _has_volatile_key_in_body(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for node in ast.walk(fn):
        if isinstance(node, ast.Assign):
            targets = " ".join(ast.dump(t).lower() for t in node.targets)
            val_dump = ast.dump(node.value).lower()
            if any(k in targets for k in _KEY_TOKENS) and any(
                v in val_dump for v in _VOLATILE_CALL_TOKENS
            ):
                return True
        if isinstance(node, ast.Call):
            name = _call_name(node).lower()
            if name in ("uuid4", "uuid1"):
                return True
    return False


def _has_atomic_txn(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for node in ast.walk(fn):
        if isinstance(node, (ast.With, ast.AsyncWith)):
            dump = ast.dump(node).lower()
            if any(tok in dump for tok in ("transaction", "atomic", "txn", "begin")):
                return True
    return False


def _is_key_write_call(name: str) -> bool:
    return "key" in name and any(w in name for w in ("save", "record", "write", "store"))


def _is_delta_call(name: str) -> bool:
    return any(tok in name for tok in _DELTA_CALL_TOKENS)


def _fn_calls_lower(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    out: list[str] = []
    for n in ast.walk(fn):
        if isinstance(n, ast.Call):
            out.append(_call_name(n).lower())
    return out


def _fn_has_augassign(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for n in ast.walk(fn):
        if isinstance(n, ast.AugAssign):
            return True
    return False


def _detect_split_commit(fn: ast.FunctionDef | ast.AsyncFunctionDef, atomic_txn: bool) -> bool:
    if atomic_txn:
        return False
    calls = _fn_calls_lower(fn)
    commit_count = calls.count("commit")
    has_key_write = any(_is_key_write_call(c) for c in calls)
    has_delta = _fn_has_augassign(fn) or any(_is_delta_call(c) for c in calls)
    return (commit_count >= 2 or has_key_write) and has_delta


def _classify_call_op(
    cname: str,
    *,
    keyed: bool,
    cas_guarded: bool,
    atomic_txn: bool,
    volatile_key: bool,
    split_commit: bool,
) -> EffectOp | None:
    low = cname.lower()
    if any(tok in low for tok in _DELTA_CALL_TOKENS):
        kind = EffectClass.NON_IDEMPOTENT_DELTA
    elif any(tok in low for tok in _PUT_CALL_TOKENS):
        kind = EffectClass.MONOTONIC_CAS_UPSERT if cas_guarded else EffectClass.IDEMPOTENT_PUT
    else:
        return None
    return EffectOp(
        name=cname,
        effect_class=kind,
        has_idempotency_key=keyed,
        has_cas_guard=cas_guarded,
        atomic_txn_bound=atomic_txn,
        local_volatile_key=volatile_key,
        split_commit=split_commit,
    )


def _extract_fn_ops(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[EffectOp, ...]:
    src_dump = ast.dump(fn).lower()
    flags = {
        "keyed": any(tok in src_dump for tok in _KEY_TOKENS),
        "cas_guarded": any(tok in src_dump for tok in _CAS_TOKENS),
        "atomic_txn": _has_atomic_txn(fn),
        "volatile_key": _has_volatile_key_in_body(fn),
    }
    flags["split_commit"] = _detect_split_commit(fn, flags["atomic_txn"])

    ops: list[EffectOp] = []
    for node in ast.walk(fn):
        if isinstance(node, ast.AugAssign):
            target_id = node.target.id if isinstance(node.target, ast.Name) else "state"
            ops.append(
                EffectOp(
                    name=f"aug_{target_id}",
                    effect_class=EffectClass.NON_IDEMPOTENT_DELTA,
                    has_idempotency_key=flags["keyed"],
                    has_cas_guard=flags["cas_guarded"],
                    atomic_txn_bound=flags["atomic_txn"],
                    local_volatile_key=flags["volatile_key"],
                    split_commit=flags["split_commit"],
                )
            )
        elif isinstance(node, ast.Call):
            op = _classify_call_op(_call_name(node), **flags)
            if op is not None:
                ops.append(op)
    if not ops:
        ops.append(EffectOp(name=fn.name, effect_class=EffectClass.PURE_READ))
    return tuple(ops)


def _op_is_safe(op: EffectOp) -> bool:
    if op.local_volatile_key or op.split_commit:
        return False
    if op.effect_class in (
        EffectClass.PURE_READ,
        EffectClass.IDEMPOTENT_PUT,
        EffectClass.MONOTONIC_CAS_UPSERT,
    ):
        return True
    return op.has_idempotency_key and op.has_cas_guard and op.atomic_txn_bound


def _verify_band_py(ops: tuple[EffectOp, ...], in_retry_scope: bool) -> dict[str, Any]:
    if not in_retry_scope:
        canonical = "WHITE_OUTSIDE_RETRY|s0=0|s1=0|s2=0|diverged=false"
        return {
            "ok": True,
            "verdict": "WHITE_OUTSIDE_RETRY",
            "idempotent": True,
            "failing_ops": [],
            "witness_trace": {"s0": "state=0", "s1": "state=0", "s2": "state=0", "diverged": False},
            "witness_sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
            "cas_lift_suggestion": "none",
        }
    unsafe = [op for op in ops if not _op_is_safe(op)]
    if not unsafe:
        canonical = "WHITE_BAND_SEMIGROUP|s0=1|s1=1|s2=1|diverged=false"
        return {
            "ok": True,
            "verdict": "WHITE_BAND_SEMIGROUP",
            "idempotent": True,
            "failing_ops": [],
            "witness_trace": {
                "s0": "applied_keys=1",
                "s1": "applied_keys=1",
                "s2": "applied_keys=1",
                "diverged": False,
            },
            "witness_sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
            "cas_lift_suggestion": "none",
        }
    if any(op.local_volatile_key for op in unsafe):
        verdict = "BLACK_VOLATILE_KEY"
    elif any(op.split_commit for op in unsafe):
        verdict = "BLACK_SPLIT_COMMIT"
    else:
        verdict = "BLACK_NON_IDEMPOTENT_DELTA"
    failing = [op.name for op in unsafe]
    failing_csv = ",".join(failing)
    s0 = "delta_count=0"
    s1 = f"delta_count=1;ops={failing_csv}"
    s2 = f"delta_count=2;ops={failing_csv}"
    canonical = f"{verdict}|s0={s0}|s1={s1}|s2={s2}|diverged=true"
    return {
        "ok": True,
        "verdict": verdict,
        "idempotent": False,
        "failing_ops": failing,
        "witness_trace": {"s0": s0, "s1": s1, "s2": s2, "diverged": True},
        "witness_sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        "cas_lift_suggestion": (
            f"Wrap [{failing_csv}] in an atomic transaction with deterministic "
            "idempotency_key + CAS/Outbox guard (INSERT ... ON CONFLICT (idempotency_key) DO NOTHING)."
        ),
    }


def verify_band_semigroup(
    ops: tuple[EffectOp, ...],
    *,
    in_retry_scope: bool = True,
    no_rust: bool = False,
) -> dict[str, Any]:
    """Verify f(f(s)) == f(s) band-semigroup idempotence over extracted EffectOps."""
    payload = {
        "cmd": "verify_band_semigroup",
        "in_retry_scope": in_retry_scope,
        "ops": [
            {
                "name": op.name,
                "kind": op.effect_class.value,
                "keyed": op.has_idempotency_key,
                "cas_guarded": op.has_cas_guard,
                "atomic_txn_bound": op.atomic_txn_bound,
                "local_volatile_key": op.local_volatile_key,
                "split_commit": op.split_commit,
            }
            for op in ops
        ],
    }
    rust_res = call_rust_worker(payload, no_rust=no_rust)
    if rust_res is not None:
        return rust_res
    return _verify_band_py(ops, in_retry_scope)


def scan_python_source_idemp(
    source: str,
    *,
    strict: bool = False,
    no_rust: bool = False,
) -> dict[str, Any]:
    """Scan Python source AST for retry-scope idempotence violations."""
    tree = ast.parse(source)
    handlers: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        in_retry = _has_retry_decorator(node) or _has_implicit_retry_loop(node)
        if not in_retry and not strict:
            continue
        ops = _extract_fn_ops(node)
        res = verify_band_semigroup(ops, in_retry_scope=in_retry or strict, no_rust=no_rust)
        handlers.append({"function": node.name, "in_retry_scope": in_retry, **res})
    any_black = any(not bool(h["idempotent"]) for h in handlers)
    return {
        "ok": True,
        "verdict": "BLACK_NON_IDEMPOTENT_HANDLER" if any_black else "WHITE_BAND_SEMIGROUP",
        "handler_count": len(handlers),
        "handlers": handlers,
    }
