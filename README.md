# idemp-wcet

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](https://opensource.org/licenses/Apache-2.0)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![Rust: #!forbid(unsafe_code)](https://img.shields.io/badge/rust-forbid(unsafe__code)-orange.svg)](https://doc.rust-lang.org/nomicon/meet-safe-and-unsafe.html)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-0-brightgreen.svg)](pyproject.toml)

## About

`idemp-wcet` is a zero-dependency Python 3.10+ and Pure Safe Rust (`#![forbid(unsafe_code)]`) static and runtime verifier for retryable handler safety and linear-time regular expression execution.

- **Mathematical Invariants**: Band-semigroup idempotence `f(f(s)) = f(s)` across a 4-class effect lattice (`PURE_READ`, `IDEMPOTENT_PUT`, `MONOTONIC_CAS_UPSERT`, `NON_IDEMPOTENT_DELTA`) and linear `O(m*n)` Thompson-NFA matching bounded by step-fuel ceiling `B(n) = c*n + b`.
- **Core Modules**:
  - `GREEN` (`idemp_check`): Static AST band-semigroup idempotence prover with volatile-key and split-commit detection.
  - `BLUE` (`wcet_schmitt`): Thompson-NFA ReDoS analyzer (`MAX_NFA_STATES = 4096`), minimal pump-witness synthesizer, Richardson growth profiler, and step-fuel Schmitt breaker.
  - **Shared Infrastructure**: `contracts` (`@invariant_contract`, `@rule_contract`), `pipeline`, `mcp_server` (7-tool Stdio MCP), `rust_bridge`, and `idemp-wcet-worker` (Pure Safe Rust).
- **Topics**: `deterministic`, `formal-verification`, `static-analysis`, `idempotence`, `redos`, `wcet`, `thompson-nfa`, `python`, `rust`, `zero-dependency`, `mcp`, `model-context-protocol`.

`idemp-wcet` is a zero-dependency Python and Pure Safe Rust static analyzer and runtime guard for two coupled backend failure modes: **non-idempotent retry handlers** (checked via band-semigroup AST effect lattices, `f(f(s)) = f(s)`) and **catastrophic regex backtracking / ReDoS** (checked via Thompson-NFA ambiguity analysis, minimal pump-witness synthesis, Richardson growth profiling, and a step-fuel Schmitt breaker `B(n) = c*n + b`).

## The Problem

Retry loops and user-supplied regular expressions frequently collide in the same request handler. When a payment, webhook, or ingestion endpoint crashes or times out on a ReDoS payload, the client retries; if the handler is not idempotent, every retry multiplies side effects instead of converging on the same state.

```text
Incoming Request (payload + optional Idempotency-Key)
  |
  +--> [BLUE: wcet_schmitt]
  |      Regex AST -> Thompson NFA (<= 4096 states) -> EDA / IDA check
  |      -> Fail-closed reject backreferences/lookarounds
  |      -> Pump witness (u * v^k * w) + step-fuel Schmitt breaker B(n) = c*n + b
  |
  +--> [GREEN: idemp_check]
  |      Handler AST -> 4-class effect lattice:
  |      PURE_READ | IDEMPOTENT_PUT | MONOTONIC_CAS_UPSERT | NON_IDEMPOTENT_DELTA
  |      -> Volatile-key (uuid4()) & split-commit detection -> f(f(s)) = f(s)
  |
  +--> [Shared Core]
         contracts (@invariant_contract / @rule_contract)
         pipeline -> idemp-wcet-worker (Rust) or Python fallback (--no-rust)
         -> Bounded JSON (4 MiB stdin guard, 8,000-char MCP output cap)
```

## Quickstart

Run a regex ReDoS check, synthesize a minimal pump witness, and audit a Python handler from the command line:

```bash
# Analyze a regex for exponential/polynomial ambiguity (EDA/IDA)
idemp-wcet scan-regex "(a+)+$"

# Synthesize a minimal pump witness u * v^k * w
idemp-wcet pump "(a+)+$"

# Match input under a step-fuel Schmitt breaker B(n) = c*n + b
idemp-wcet match "^[a-z0-9-]+$" "order-1042"

# Audit a handler file for non-idempotent effects (f(f(s)) = f(s))
idemp-wcet scan-idemp path/to/handler.py

# Run combined GREEN + BLUE audit on a handler file
idemp-wcet audit-handler path/to/handler.py

# Check Rust worker availability and Python fallback health
idemp-wcet doctor
```

You can also enforce contracts directly in Python code using `@invariant_contract` and `@rule_contract`:

```python
from idemp_wcet.contracts import invariant_contract, rule_contract

@invariant_contract
def check_semigroup_idempotence(state_fn, sample_state):
    once = state_fn(sample_state)
    twice = state_fn(once)
    return once == twice

@rule_contract
def enforce_linear_budget(n: int, c: int = 8, b: int = 64) -> int:
    return c * n + b
```

## Installation

Install `idemp-wcet` with Python 3.10+ (zero runtime dependencies):

```bash
pip install -e .
```

The package bundles the `idemp-wcet-worker` Pure Safe Rust binary (`#![forbid(unsafe_code)]`) under `_bin/` when built with the Rust worker. Pass `--no-rust` on CLI invocations to force the pure-Python fallback path.

## CLI & Stdio MCP Reference

### CLI Subcommands (`idemp-wcet`)

| Subcommand | Purpose |
| :--- | :--- |
| `scan-regex` | Parse a regex into a Thompson NFA (`MAX_NFA_STATES = 4096`), reject backreferences/lookarounds fail-closed, and report EDA/IDA ambiguity. |
| `pump` | Synthesize a minimal adversarial pump witness `u * v^k * w` for an ambiguous regex. |
| `match` | Execute a regex match guarded by the step-fuel Schmitt breaker `B(n) = c*n + b`. |
| `scan-idemp` | Statically analyze Python handler ASTs across the 4-class effect lattice (`PURE_READ`, `IDEMPOTENT_PUT`, `MONOTONIC_CAS_UPSERT`, `NON_IDEMPOTENT_DELTA`) and flag volatile keys (`uuid4()`) and split commits. |
| `audit-handler` | Run the unified `GREEN` (`idemp_check`) + `BLUE` (`wcet_schmitt`) pipeline on a handler file or directory. |
| `doctor` | Report CLI/MCP runtime health, `idemp-wcet-worker` Rust binary status, and fallback readiness. |

### Stdio MCP Server (`idemp-wcet-mcp`)

All MCP responses are strictly bounded to an `8,000`-char output ceiling and guarded by a `4 MiB` stdin limit.

| MCP Tool | Purpose |
| :--- | :--- |
| `idemp_wcet_analyze_regex` | Static Thompson-NFA ReDoS analysis for a regex pattern. |
| `idemp_wcet_synthesize_pump` | Generate a minimal `u * v^k * w` ReDoS witness string. |
| `idemp_wcet_thompson_guard` | Evaluate a regex match under the `B(n) = c*n + b` step-fuel Schmitt breaker. |
| `idemp_wcet_richardson_profile` | Estimate empirical growth exponent `alpha_hat` via Richardson profiling. |
| `idemp_wcet_verify_semigroup` | Verify band-semigroup idempotence `f(f(s)) = f(s)` over a Python handler AST. |
| `idemp_wcet_audit_handler` | Run the combined `GREEN` + `BLUE` handler audit. |
| `idemp_wcet_doctor` | Return diagnostic status for the Rust worker, contracts, and MCP wire bounds. |

## Competitive Comparison Matrix

| Tool | Primary Focus | Linear-Time Guarantee / ReDoS Defense | Static AST Idempotence Proving | Pump Witness Synthesis | Runtime / Zero-Dep |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`idemp-wcet`** | Unified regex WCET + retry idempotence | Thompson NFA (`<= 4096` states) + Schmitt breaker `B(n) = c*n + b` | Yes (4-class effect lattice, `f(f(s)) = f(s)`) | Yes (`u * v^k * w`) | Python 3.10+ (0 deps) + Safe Rust worker |
| **`google/re2`** | Linear-time regex engine | Yes (Thompson NFA / DFA, no backreferences) | No | No | C++ library + bindings |
| **`rust-lang/regex`** | Linear-time Rust regex engine | Yes (NFA/DFA/PikeVM, no backreferences) | No | No | Rust crate |
| **`rxxr2`** | Static ReDoS vulnerability checker | Detects exponential backtracking (EDA) | No | Yes (attack string generation) | OCaml CLI |
| **`regexploit`** | Static ReDoS exploit finder | Detects exponential & polynomial ReDoS | No | Yes (worst-case pump strings) | Python CLI |
| **`Temporal`** | Durable workflow orchestration | No (runtime execution engine) | Runtime (`WorkflowId` + `WorkflowIdReusePolicy`) | No | Go server + multi-lang SDKs |
| **`Restate`** | Durable execution & virtual objects | No (runtime execution engine) | Runtime (execution journal + Virtual Objects) | No | Rust server + SDKs |

## When NOT to Use idemp-wcet

- **You need a drop-in replacement regex engine for full PCRE features (backreferences, lookarounds).** `idemp-wcet` intentionally rejects backreferences and lookarounds fail-closed because they leave regular language linear-time guarantees.
- **You need distributed runtime idempotency storage or exactly-once workflow replay.** Use `Temporal`, `Restate`, or an HTTP `Idempotency-Key` store backed by a durable database; `idemp-wcet` statically audits handler ASTs rather than persisting request state.
- **You are only executing trusted, compile-time regex literals in C++ or Rust.** Embed `google/re2` or `rust-lang/regex` directly for raw throughput without Python/MCP orchestration.

## Architecture & Verification

- [Architecture & Invariants (`docs/ARCHITECTURE.md`)](docs/ARCHITECTURE.md) — `GREEN`/`BLUE` subsystem design, `idemp-wcet-worker` Rust-vs-Python parity, wire bounds (`4 MiB` stdin, `8,000`-char MCP cap), and AIAG-VDA FMEA table.
- [Competitive Research (`docs/COMPETITIVE_RESEARCH.md`)](docs/COMPETITIVE_RESEARCH.md) — Literature review, competitor profiles, comparison matrix, and when competitors are strictly superior.

Run the test suite locally with:

```bash
pytest -q
```

## License

Licensed under the [Apache License 2.0](LICENSE).
