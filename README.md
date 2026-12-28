# idemp-wcet

**Algebraic Retry Idempotence Prover & Linear-Time ReDoS/WCET Schmitt Breaker**

## About

`idemp-wcet` is a zero-dependency Python 3.10+ and Pure Safe Rust (`#![forbid(unsafe_code)]`) static and runtime verifier for retryable handler safety and linear-time regular expression execution.

- **Mathematical Invariants**: Band-semigroup idempotence `f(f(s)) = f(s)` across a 4-class effect lattice (`PURE_READ`, `IDEMPOTENT_PUT`, `MONOTONIC_CAS_UPSERT`, `NON_IDEMPOTENT_DELTA`) and linear `O(m*n)` Thompson-NFA matching bounded by step-fuel ceiling `B(n) = c*n + b`.
- **Core Modules**:
  - `GREEN` (`idemp_check`): Static AST band-semigroup idempotence prover with volatile-key and split-commit detection.
  - `BLUE` (`wcet_schmitt`): Thompson-NFA ReDoS analyzer (`MAX_NFA_STATES = 4096`), minimal pump-witness synthesizer, Richardson growth profiler, and step-fuel Schmitt breaker.
  - **Shared Infrastructure**: `contracts` (`@invariant_contract`, `@rule_contract`), `pipeline`, `mcp_server` (7-tool Stdio MCP), `rust_bridge`, and `idemp-wcet-worker` (Pure Safe Rust).
- **Topics**: `deterministic`, `formal-verification`, `static-analysis`, `idempotence`, `redos`, `wcet`, `thompson-nfa`, `python`, `rust`, `zero-dependency`, `mcp`, `model-context-protocol`.

`idemp-wcet` is a zero-dependency Python 3.10+ and Pure Safe Rust (`#![forbid(unsafe_code)]`) static and runtime verifier that unites:

1. **Static Band-Semigroup Idempotence Proving (`f(f(s)) = f(s)`)**: Extracts side-effect monoids from Python AST retry scopes (both explicit `@retry` decorators and implicit `while`/`try` retry loops), classifies operations across a 4-class effect lattice (`PURE_READ`, `IDEMPOTENT_PUT`, `MONOTONIC_CAS_UPSERT`, `NON_IDEMPOTENT_DELTA`), rejects volatile keys (`uuid4()` inside retry bodies) and split-commits, and emits deterministic duplicate-delivery witnesses with CAS/Outbox lift suggestions.
2. **Linear-Time ReDoS & WCET Schmitt Breaker**: Compiles regular expressions into Thompson NFAs with a fail-closed `MAX_NFA_STATES = 4096` fuse, rejects NP-complete backreferences and lookarounds fail-closed, detects both exponential (EDA) and polynomial (IDA) ambiguity, synthesizes minimal executable pump witnesses (`u * v^k * w`), estimates empirical growth exponents (`alpha_hat`) via deterministic Richardson step doubling, and executes matches in linear `O(m*n)` Thompson-NFA time under a strict step-fuel ceiling `B(n) = c*n + b`.
3. **Contract Decorators**: Exposes `@invariant_contract` and `@rule_contract` for binding idempotence and linear complexity invariants to retryable handlers.

## Installation

```bash
pip install -e .
```

Optional Rust worker build (compiled automatically into `src/idemp_wcet/_bin/` when present; Python fallback provides 1:1 parity under `--no-rust`):

```bash
cargo build --release --manifest-path rust/Cargo.toml
```

## CLI Usage

```bash
idemp-wcet scan-regex "(a+)+$" --json
idemp-wcet pump "a*a*" --json
idemp-wcet match "[a-z]+" "hello" --fuel-c 64 --fuel-b 128 --json
idemp-wcet scan-idemp handler.py --json
idemp-wcet audit-handler handler.py --json
idemp-wcet doctor --json
```

## Stdio MCP Server

`idemp-wcet-mcp` implements JSON-RPC 2.0 over stdio with 7 tools (`idemp_wcet_analyze_regex`, `idemp_wcet_synthesize_pump`, `idemp_wcet_thompson_guard`, `idemp_wcet_richardson_profile`, `idemp_wcet_verify_semigroup`, `idemp_wcet_audit_handler`, `idemp_wcet_doctor`), a 4 MiB stdin guard, and an 8,000-character wire ceiling.

```bash
idemp-wcet-mcp --self-test
```

## License

Apache-2.0
