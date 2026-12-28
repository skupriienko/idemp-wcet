# Contributing

Thank you for contributing to `idemp-wcet`!

## Development Setup

```bash
pip install -e ".[dev]"
cargo test --manifest-path rust/Cargo.toml
pytest -q -W error tests
ruff check src tests
mypy --strict src/idemp_wcet
```

## Standards

- Zero third-party runtime dependencies in `[project].dependencies`.
- Pure Safe Rust (`#![forbid(unsafe_code)]`) with zero external crates.
- All 5 test tiers (`unit`, `integration`, `property`, `fuzz`, FMEA Poka-Yoke) must pass under `pytest -W error`.
- Never commit build artifacts, caches, or local filesystem paths.
