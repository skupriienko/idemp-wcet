# Security Policy

## Reporting a Vulnerability

Please do not open public issues for security vulnerabilities.
Report privately via GitHub Security Advisories for this repository.

## Security Guarantees

- Zero third-party Python runtime dependencies (`dependencies = []`).
- Pure Safe Rust (`#![forbid(unsafe_code)]`) with zero external crates.
- Bounded 4 MiB stdin/payload guard (`4,194,304` bytes), `shell=False` subprocess invocation, and `MAX_NFA_STATES = 4096` fail-closed fuse.
