# Changelog

All notable changes to this project will be documented in this file.

## [0.1.0] - 2026-12-28

### Added
- Initial release of `idemp-wcet` with Pure Safe Rust (`#![forbid(unsafe_code)]`) worker and 1:1 zero-dependency Python 3.10+ fallback.
- Static Glushkov/Thompson NFA ambiguity oracle (EDA + IDA), `MAX_NFA_STATES=4096` fail-closed fuse, pump witness synthesis (`u*v^k*w`), Richardson step-doubling estimator, and linear Thompson-NFA step-fuel matcher.
- Algebraic band-semigroup retry-idempotence prover (`f(f(s)) = f(s)`), duplicate-delivery witness generator, and CAS/Outbox lift advisor.
- Unified `audit-handler` pipeline, CLI (`idemp-wcet`), and 7-tool Stdio MCP server (`idemp-wcet-mcp`).
