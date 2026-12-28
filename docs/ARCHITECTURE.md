# idemp-wcet Architecture & Formal Invariants

## 1. System Overview

`idemp-wcet` is structured as a dual-track static analyzer and bounded runtime guard with zero Python runtime dependencies (`pyproject.toml`: `dependencies = []`, `requires-python = ">=3.10"`). It isolates two orthogonal correctness domains behind a shared contract and execution pipeline:

- **`GREEN` (`idemp_check`)**: Static AST band-semigroup idempotence prover verifying `f(f(s)) = f(s)` across Python handler functions.
- **`BLUE` (`wcet_schmitt`)**: Thompson-NFA ReDoS analyzer (`MAX_NFA_STATES = 4096`), minimal pump-witness synthesizer, Richardson empirical growth profiler, and step-fuel Schmitt breaker `B(n) = c*n + b`.
- **Shared Core**: `contracts` (`@invariant_contract`, `@rule_contract`), `pipeline`, `mcp_server` (7 stdio MCP tools), `rust_bridge`, and the optional Pure Safe Rust binary `idemp-wcet-worker` (`#![forbid(unsafe_code)]`) packaged under `_bin/`.

```text
+-------------------------------------------------------------------+
| Entrypoints: idemp-wcet (CLI)  |  idemp-wcet-mcp (Stdio MCP)      |
| Wire guard: 4 MiB stdin limit  |  8,000-char MCP output ceiling   |
+---------------------------------+---------------------------------+
                                  |
                                  v
+-------------------------------------------------------------------+
| pipeline + contracts (@invariant_contract, @rule_contract)        |
+------------------+------------------------------+-----------------+
                   |                              |
                   v                              v
+----------------------------------+  +-----------------------------+
| GREEN: idemp_check               |  | BLUE: wcet_schmitt          |
| Python AST -> Effect Lattice     |  | Regex -> Thompson NFA       |
|  - PURE_READ                     |  |  - MAX_NFA_STATES = 4096    |
|  - IDEMPOTENT_PUT                |  |  - Reject backref/lookaround|
|  - MONOTONIC_CAS_UPSERT          |  |  - EDA / IDA detection      |
|  - NON_IDEMPOTENT_DELTA          |  |  - Pump synth (u * v^k * w) |
| Volatile key (uuid4()) check     |  |  - Richardson alpha_hat     |
| Split-commit detection           |  |  - Schmitt B(n) = c*n + b   |
| Verdict: f(f(s)) = f(s)          |  +--------------+--------------+
+------------------+---------------+                 |
                   |                                 |
                   +----------------+----------------+
                                    |
                                    v
+-------------------------------------------------------------------+
| rust_bridge: idemp-wcet-worker (Rust, #![forbid(unsafe_code)])    |
| Fallback: pure-Python execution when --no-rust or binary missing  |
+-------------------------------------------------------------------+
```

## 2. GREEN Subsystem (`idemp_check`): Band-Semigroup Effect Lattice

A band semigroup satisfies idempotence for every element:

```text
f(f(s)) = f(s)
```

`idemp_check` parses Python handler ASTs without executing untrusted handler code and classifies every observable state mutation into a 4-class effect lattice ordered from safest to most hazardous:

| Lattice Class | Meaning | Retry Safety |
| :--- | :--- | :--- |
| `PURE_READ` | No persistent state mutation or external side effect. | Safe under arbitrary retries. |
| `IDEMPOTENT_PUT` | Keyed overwrite converging to the same record on repeat writes. | Safe if the key is deterministic. |
| `MONOTONIC_CAS_UPSERT` | Compare-and-swap or monotonic state transition guarded by a precondition. | Safe under retries if key and guard hold. |
| `NON_IDEMPOTENT_DELTA` | Additive, append-only, or unkeyed mutation (`+=`, blind insert, external charge). | Unsafe; fails `f(f(s)) = f(s)`. |

In addition to lattice classification, `idemp_check` flags two common real-world idempotence violations:

1. **Volatile keys**: Generating fresh identifiers inside the handler body (for example `uuid4()`) breaks repeat-request deduplication even when the underlying write is an `IDEMPOTENT_PUT`.
2. **Split commits**: Performing two sequential writes or an external call followed by a local database commit creates a partial-failure window where a retry re-executes the first side effect.

## 3. BLUE Subsystem (`wcet_schmitt`): Thompson NFA & Schmitt Breaker

`wcet_schmitt` defends against both exponential-degree ambiguity (EDA) and polynomial/infinite-degree ambiguity (IDA) in regular expressions:

1. **Fail-Closed Parsing**: Backreferences and lookarounds are rejected up front rather than approximated, because they exit regular language semantics where Thompson-NFA linear-time bounds hold.
2. **State-Space Ceiling**: Compiled NFAs are bounded to `MAX_NFA_STATES = 4096`. Patterns exceeding this cap fail closed to prevent compile-time memory exhaustion.
3. **Ambiguity Detection & Pump Synthesis**: For vulnerable patterns, `wcet_schmitt` constructs a minimal adversarial pump witness of the form `u * v^k * w` demonstrating super-linear backtracking growth.
4. **Richardson Growth Profiling**: Empirically estimates the growth exponent `alpha_hat` across increasing input lengths to distinguish linear (`alpha_hat ~= 1.0`) from super-linear (`alpha_hat > 1.0`) matching behavior.
5. **Step-Fuel Schmitt Breaker**: Runtime matching via `match` and `idemp_wcet_thompson_guard` enforces a linear step budget:

```text
B(n) = c * n + b
```

where `n` is input length, `c` is the per-byte slope, and `b` is the fixed startup allowance. When step fuel is exhausted, evaluation terminates deterministically rather than stalling the process.

## 4. Shared Contracts, CLI & MCP Surface

- **`contracts`**: Exposes `@invariant_contract` and `@rule_contract` decorators used to state and enforce invariants across pipeline stages.
- **`pipeline`**: Composes `idemp_check` and `wcet_schmitt` for `audit-handler` and `idemp_wcet_audit_handler`.
- **CLI (`idemp-wcet`)**: `scan-regex`, `pump`, `match`, `scan-idemp`, `audit-handler`, `doctor`.
- **Stdio MCP (`idemp-wcet-mcp`)**: `idemp_wcet_analyze_regex`, `idemp_wcet_synthesize_pump`, `idemp_wcet_thompson_guard`, `idemp_wcet_richardson_profile`, `idemp_wcet_verify_semigroup`, `idemp_wcet_audit_handler`, `idemp_wcet_doctor`.

## 5. Rust-vs-Python Parity & Wire Bounds

- **`rust_bridge`** dispatches compute-heavy analysis and matching to `idemp-wcet-worker`, compiled with `#![forbid(unsafe_code)]`.
- If the binary is absent or `--no-rust` is passed, `idemp-wcet` falls back transparently to the pure-Python implementation with identical contract semantics.
- **Wire Bounds**:
  - **Stdin guard**: `4 MiB` maximum payload size to prevent unbounded memory allocation on CLI/MCP requests.
  - **MCP output cap**: `8,000` characters maximum per tool response to protect downstream agent context windows.
  - **NFA state cap**: `MAX_NFA_STATES = 4096`.

## 6. AIAG-VDA FMEA Table

| Failure Mode | Potential Effect | Severity (S) | Cause / Mechanism | Occurrence (O) | Detection / Control | Detection (D) | RPN (S*O*D) | Mitigation |
| :--- | :--- | :---: | :--- | :---: | :--- | :---: | :---: | :--- |
| Catastrophic backtracking (ReDoS) on untrusted input | CPU exhaustion and retry storm | 9 | Ambiguous quantifiers in backtracking regex | 6 | Thompson-NFA EDA/IDA check + `B(n) = c*n + b` Schmitt breaker | 2 | 108 | Reject or pump-test via `scan-regex` / `pump`; enforce `thompson_guard` at runtime |
| Non-idempotent retry side effect | Duplicate charges, double inserts, state drift | 9 | `NON_IDEMPOTENT_DELTA`, `uuid4()` volatile key, or split commit | 5 | `idemp_check` 4-class AST lattice prover | 3 | 135 | Fail CI on `NON_IDEMPOTENT_DELTA` and volatile keys; require deterministic idempotency keys |
| Unsupported PCRE construct silently downgraded | False negative on ReDoS safety | 8 | Backreference or lookaround bypassed during NFA compilation | 3 | Fail-closed parser gate in `wcet_schmitt` | 2 | 48 | Reject backreferences and lookarounds explicitly |
| State-explosion DoS during NFA compilation | Excessive memory use on crafted regex | 7 | Deeply nested bounded quantifiers exceeding `MAX_NFA_STATES = 4096` | 3 | Hard `MAX_NFA_STATES` cap | 2 | 42 | Abort compilation fail-closed above `4096` states |
| Oversized CLI/MCP payload or runaway response | Memory spike or truncated agent context | 6 | Unbounded stdin or large AST report serialization | 4 | `4 MiB` stdin guard and `8,000`-char MCP output cap | 2 | 48 | Enforce hard wire bounds in `mcp_server` and CLI entrypoints |
| Missing Rust worker binary in Python environment | Degraded throughput on large scans | 4 | Platform wheel without `_bin/idemp-wcet-worker` | 3 | `doctor` / `idemp_wcet_doctor` probe + `--no-rust` fallback | 1 | 12 | Automatic pure-Python fallback with parity semantics |

## 7. Operational Verification & CI Checklist

To verify both subsystems and the contract boundary in local development or CI:

1. **Unit & Contract Suite**: Run `pytest -q` to validate `idemp_check`, `wcet_schmitt`, `contracts`, `pipeline`, and `mcp_server` behavior.
2. **Rust Worker Probe**: Run `idemp-wcet doctor` (or invoke MCP `idemp_wcet_doctor`) to confirm whether `idemp-wcet-worker` is active or the `--no-rust` pure-Python fallback is in use.
3. **Regex Gate**: Run `idemp-wcet scan-regex "<pattern>"` and `idemp-wcet pump "<pattern>"` on any user-facing or newly introduced regex pattern.
4. **Handler Gate**: Run `idemp-wcet audit-handler path/to/handler.py` to verify no `NON_IDEMPOTENT_DELTA`, volatile `uuid4()` keys, or split commits are present alongside ambiguous regexes.
5. **Runtime Guard**: Wrap untrusted pattern matching in `idemp-wcet match` or `idemp_wcet_thompson_guard` so step fuel stays bounded by `B(n) = c * n + b`.

## 8. Non-Goals & Architectural Boundaries

- **No Dynamic Execution of Audited Handlers**: `idemp_check` operates strictly on Python ASTs and never imports or executes target handler code.
- **No Distributed State Store**: `idemp-wcet` verifies handler structure statically; it does not replace PostgreSQL, Redis, `Temporal`, or `Restate` for persisted `Idempotency-Key` records.
- **No PCRE Backreference Support**: Backreferences and lookarounds are rejected fail-closed rather than emulated with exponential backtracking.

