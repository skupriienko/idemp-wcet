# idemp-wcet Competitive Research

## 1. Executive Summary

`idemp-wcet` occupies the intersection of two traditionally separate disciplines: **static worst-case execution time (WCET) / ReDoS defense for regular expressions** and **static idempotence verification for retryable backend handlers**. Existing tools solve either linear-time regex matching (`google/re2`, `rust-lang/regex`), offline ReDoS vulnerability detection (`rxxr2`, `regexploit`), or distributed runtime idempotency (`Temporal`, `Restate`, Stripe-style `Idempotency-Key` middleware). None of them pair a Thompson-NFA ReDoS analyzer and step-fuel Schmitt breaker with a static AST band-semigroup idempotence prover in a single zero-dependency Python + Safe Rust package with built-in stdio MCP tools.

## 2. Key Research Findings

1. **Backtracking regex engines exhibit exponential worst-case time while Thompson NFAs run in `O(n*m)` linear time.** Russ Cox's 2007 analysis ([Regular Expression Matching Can Be Simple And Fast](https://swtch.com/~rsc/regexp/regexp1.html)) demonstrated that simulating an NFA with the Thompson construction avoids exponential blowup altogether, which directly underpins `google/re2`, `rust-lang/regex`, and `idemp-wcet`'s `wcet_schmitt` subsystem.
2. **ReDoS vulnerabilities are widespread in real-world production ecosystems.** Empirical studies of JavaScript and Python regexes (Davis et al., ESEC/FSE 2018, "The Impact of Regular Expression Denial of Service (ReDoS) in Practice", [doi:10.1145/3236024.3236027](https://doi.org/10.1145/3236024.3236027)) found super-linear regexes deployed in major libraries and web frameworks, motivating static pre-deployment detection rather than relying solely on runtime timeouts.
3. **Exponential-degree ambiguity (EDA) and polynomial/infinite-degree ambiguity (IDA) require distinct witnesses.** Tools like `rxxr2` and `regexploit` showed that minimal pump witnesses of the form `u * v^k * w` let engineers reproduce super-linear backtracking deterministically in unit tests without guessing adversarial payloads.
4. **Backreferences and lookarounds break regular-language linear-time guarantees.** Allowing arbitrary backreferences turns regex matching NP-complete in the general case. Both `google/re2` and `rust-lang/regex` omit backreferences for this reason, and `idemp-wcet` adopts the same fail-closed stance during NFA compilation (`MAX_NFA_STATES = 4096`).
5. **HTTP API idempotency is converging on explicit client keys and payload verification.** The IETF `Idempotency-Key` HTTP header draft ([draft-ietf-httpapi-idempotency-key-header](https://datatracker.ietf.org/doc/draft-ietf-httpapi-idempotency-key-header/)) standardizes passing a client-generated idempotency key on non-safe methods (`POST`/`PATCH`), preventing duplicate execution when network timeouts trigger client retries.
6. **Runtime durable execution engines solve retry safety operationally rather than statically.** Systems such as `Temporal` (`WorkflowId` + `WorkflowIdReusePolicy`) and `Restate` (Virtual Objects + execution journal) guarantee exactly-once effect semantics at runtime through persisted state machines, but they cannot flag a volatile `uuid4()` key or a split-commit anti-pattern inside a plain Python handler before deployment.
7. **Coupled retry + ReDoS failures amplify outage blast radius.** When a ReDoS payload triggers a request timeout, clients and load balancers automatically retry; if the handler contains a `NON_IDEMPOTENT_DELTA` effect or split commit, a CPU exhaustion bug escalates into duplicate writes or financial side effects. Analyzing both properties together inside a single `audit-handler` pipeline closes that gap.
8. **AI coding agents require bounded, deterministic tool interfaces.** Exposing static analyzers over stdio MCP with explicit wire limits (`4 MiB` stdin guard, `8,000`-char output ceiling) prevents malformed inputs or verbose diagnostics from exhausting agent context windows.

## 3. Competitor Profiles

### 3.1 `google/re2`
- **Repository:** [https://github.com/google/re2](https://github.com/google/re2)
- **Language & License:** C++ (BSD-3-Clause), with bindings across Python (`pyre2`), Go (stdlib `regexp` lineage), and Node.js.
- **Core Technique:** Compiles regular expressions to Thompson NFAs and lazy DFAs with deterministic linear-time `O(n*m)` matching bounds.
- **Strengths:** Battle-tested C++ library with guaranteed linear-time matching. Intentionally omits backreferences and lookarounds to preserve regular-language guarantees.
- **Limitations:** Pure regex execution engine; provides no pump-witness synthesis, no static Python AST idempotence analysis, no Richardson `alpha_hat` profiling, and no MCP server surface.
- **Best Fit:** Services that control their own regex engine and need maximum compiled throughput without backtracking.

### 3.2 `rust-lang/regex`
- **Repository:** [https://github.com/rust-lang/regex](https://github.com/rust-lang/regex)
- **Language & License:** Rust (MIT / Apache-2.0).
- **Core Technique:** Multi-engine architecture combining PikeVM, bounded backtracker (for tiny inputs), one-pass NFA, and lazy DFA while preserving linear-time worst-case guarantees.
- **Strengths:** High-performance, memory-safe Rust crate widely adopted in Rust services and Python tooling. Rejects backreferences and lookarounds fail-closed.
- **Limitations:** Focused exclusively on regex compilation and matching; does not audit backend handler idempotence or emit adversarial pump witnesses for existing backtracking regexes.
- **Best Fit:** Rust applications or native extensions needing safe, fast, linear-time regular expression matching.

### 3.3 `rxxr2`
- **Focus:** Academic static ReDoS analyzer (University of Cambridge / Rathnayake & Thielecke) written in OCaml.
- **Core Technique:** Static ambiguity analysis over NFA/regex structures to detect exponential backtracking paths.
- **Strengths:** Formally detects exponential backtracking (EDA) and constructs concrete attack strings demonstrating exponential runtime.
- **Limitations:** Research-oriented OCaml CLI without polynomial/IDA growth profiling, Python AST idempotence checks, runtime step-fuel breakers, or MCP integration.
- **Best Fit:** Security researchers studying formal exponential backtracking in isolated regex corpora.

### 3.4 `regexploit`
- **Focus:** Python-based static ReDoS scanner targeting exponential and polynomial backtracking in real-world regular expressions.
- **Core Technique:** Parses Python regex syntax trees to locate vulnerable quantifier patterns and emit worst-case input sequences.
- **Strengths:** Produces worst-case pump strings and integrates directly into Python developer workflows.
- **Limitations:** Does not verify handler idempotence (`f(f(s)) = f(s)`), does not provide a Pure Safe Rust worker, and does not enforce a runtime `B(n) = c*n + b` Schmitt breaker.
- **Best Fit:** Python developers auditing standalone regex lists for ReDoS exposure.

### 3.5 `Temporal`
- **Focus:** Distributed durable execution platform ([https://temporal.io](https://temporal.io)).
- **Core Technique:** Persists workflow event histories and enforces uniqueness via `WorkflowId` and `WorkflowIdReusePolicy`.
- **Strengths:** Industry-standard runtime retry safety with automatic retries, timers, signals, and sagas across multi-language SDKs.
- **Limitations:** Requires deploying a dedicated cluster/service and adopting workflow SDK abstractions; does not perform static ReDoS or Python AST effect-lattice analysis.
- **Best Fit:** Multi-step, long-running distributed workflows where runtime crash recovery and persisted state are required.

### 3.6 `Restate`
- **Focus:** Lightweight durable execution runtime written in Rust ([https://restate.dev](https://restate.dev)).
- **Core Technique:** Virtual Objects and an append-only execution journal that records completed steps and replays results on retry.
- **Strengths:** Minimal operational footprint compared to full workflow clusters, giving services deterministic recovery and exactly-once invocation semantics.
- **Limitations:** Operational runtime solution rather than a zero-dependency static CI/MCP linter; does not analyze regex ambiguity or synthesize ReDoS witnesses.
- **Best Fit:** Event-driven microservices and RPC handlers needing durable runtime deduplication.

## 4. Competitive Comparison Matrix

| Capability | `idemp-wcet` | `google/re2` | `rust-lang/regex` | `rxxr2` | `regexploit` | `Temporal` | `Restate` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Linear-time regex bound / guard | Yes (`B(n) = c*n + b`) | Yes (NFA/DFA) | Yes (NFA/DFA) | No (offline only) | No (offline only) | No | No |
| Rejects backreferences / lookarounds | Yes (fail-closed) | Yes | Yes | Partial | Partial | N/A | N/A |
| EDA exponential ReDoS detection | Yes | Eliminated by engine | Eliminated by engine | Yes | Yes | No | No |
| IDA / polynomial ambiguity profiling | Yes (`alpha_hat`) | Eliminated by engine | Eliminated by engine | No | Yes | No | No |
| Minimal pump witness (`u * v^k * w`) | Yes | No | No | Yes | Yes | No | No |
| Runtime step-fuel breaker | Yes | No (linear by design) | No (linear by design) | No | No | No | No |
| Static AST idempotence lattice | Yes (4-class) | No | No | No | No | No | No |
| Volatile-key (`uuid4()`) detection | Yes | No | No | No | No | No | No |
| Split-commit static detection | Yes | No | No | No | No | No | No |
| Runtime durable replay / journal | No | No | No | No | No | Yes | Yes |
| Stdio MCP server (bounded output) | Yes (7 tools, 8k cap) | No | No | No | No | No | No |
| Zero Python runtime dependencies | Yes (`idemp-wcet-worker` optional) | C++ native | Rust native | OCaml native | Python deps | Cluster + SDKs | Server + SDKs |

## 5. When Competitors Are Strictly Superior

- **Choose `google/re2` or `rust-lang/regex`** when you control the regex engine inside a high-throughput C++ or Rust service and want guaranteed linear-time execution without any separate static audit step.
- **Choose `Temporal` or `Restate`** when you need production distributed durability, crash recovery, sagas, timers, or persisted `Idempotency-Key` replay across multiple microservices.
- **Choose `rxxr2` or `regexploit`** when you only need a standalone ReDoS attack-string researcher for legacy PCRE/Python regex corpora and have no interest in handler idempotence or MCP tooling.

## 6. Evaluation & Positioning Summary

### 6.1 Where `idemp-wcet` Fits in CI & Agent Workflows
- **Pre-merge CI Gate**: Run `idemp-wcet audit-handler` alongside `pytest -q` to catch newly introduced `NON_IDEMPOTENT_DELTA` mutations, volatile `uuid4()` keys, split commits, and ambiguous regex patterns before they reach production.
- **Agentic Code Review (Stdio MCP)**: Expose `idemp-wcet-mcp` to coding agents so every pattern and handler check stays strictly bounded within the `4 MiB` stdin limit and `8,000`-char output ceiling.
- **Defense in Depth**: Pair `idemp-wcet` static verification with runtime durability (`Temporal`, `Restate`, or HTTP `Idempotency-Key` storage backed by a transactional database) and linear-time regex engines (`google/re2` or `rust-lang/regex`) where available.

### 6.2 Key Limitations to Acknowledge
- **Static vs. Dynamic Scope**: `idemp_check` inspects Python ASTs statically and cannot prove properties of opaque third-party C extensions, dynamic `eval()`, or remote HTTP services whose semantics are external to the handler.
- **State-Space Ceiling**: `wcet_schmitt` fails closed above `MAX_NFA_STATES = 4096`, which prevents denial-of-service during analysis but means unusually large generated regexes must be decomposed before scanning.
- **Single-Language AST Front-End**: The `GREEN` subsystem targets Python handler ASTs; non-Python services can still use the `BLUE` regex and pump-witness tooling (`scan-regex`, `pump`, `match`) directly.

### 6.3 Threat-Model Mapping Across Tools

| Threat Scenario | Primary Risk | `idemp-wcet` Mitigation | Alternative / Companion Tool |
| :--- | :--- | :--- | :--- |
| Untrusted user regex causes CPU stall | Exponential backtracking (EDA) | `scan-regex`, `pump`, `MAX_NFA_STATES = 4096` fail-closed | `google/re2`, `rust-lang/regex`, `rxxr2` |
| Unanchored `.*` chain causes quadratic slowdown | Polynomial ambiguity (IDA) | Richardson `alpha_hat` profiler + `B(n) = c*n + b` breaker | `regexploit` |
| Payment endpoint retried after timeout | Double charge / duplicate write | `scan-idemp` flags `NON_IDEMPOTENT_DELTA` & split commits | `Temporal`, `Restate` |
| Handler generates `uuid4()` per attempt | Broken `Idempotency-Key` deduplication | AST volatile-key detection in `idemp_check` | IETF `Idempotency-Key` middleware |
| Agentic MCP scan overflows context window | Unbounded diagnostic output | `4 MiB` stdin guard & `8,000`-char MCP output cap | Custom wrapper around CLI tools |
| Crafted regex exhausts analyzer memory | Compile-time NFA state explosion | Hard `MAX_NFA_STATES = 4096` limit | Engine-level size limits in `re2` / `regex` |

### 6.4 Migration & Adoption Path

1. **Baseline Regex Audit**: Run `idemp-wcet scan-regex` across existing validation patterns and generate regression tests with `idemp-wcet pump`.
2. **Handler Effect Audit**: Run `idemp-wcet scan-idemp` on webhook, payment, and ingestion handlers to eliminate `NON_IDEMPOTENT_DELTA` paths and volatile `uuid4()` keys.
3. **Combined CI Gate**: Switch to `idemp-wcet audit-handler` so both `GREEN` and `BLUE` checks run in one pass under `contracts` (`@invariant_contract`, `@rule_contract`).
4. **Runtime Hardening**: Wrap remaining untrusted regex matching with `idemp-wcet match` or `idemp_wcet_thompson_guard` to enforce `B(n) = c * n + b`.
5. **Distributed Durability (Optional)**: For multi-service workflows that require persisted replay across crashes, adopt `Temporal`, `Restate`, or a transactional `Idempotency-Key` store alongside `idemp-wcet`.

### 6.5 Operational Cost & Footprint Comparison

- **Deployment Footprint**: `idemp-wcet` requires Python 3.10+ with zero external Python dependencies (`idemp-wcet-worker` is bundled under `_bin/` as a single Pure Safe Rust binary).
- **CI Runtime Overhead**: Static AST parsing and Thompson-NFA checking run locally in milliseconds without external databases, message brokers, or cloud services.
- **Maintenance Boundary**: Teams adopting `Temporal` or `Restate` gain durable runtime orchestration at the cost of operating a distributed backend; teams adopting `idemp-wcet` gain static pre-deployment checks and bounded MCP tooling with zero infrastructure overhead.

### 6.6 References
- Russ Cox (2007), *Regular Expression Matching Can Be Simple And Fast*: [https://swtch.com/~rsc/regexp/regexp1.html](https://swtch.com/~rsc/regexp/regexp1.html)
- Davis, Coghlan, Servant, Lee (ESEC/FSE 2018), *The Impact of Regular Expression Denial of Service (ReDoS) in Practice*: [https://doi.org/10.1145/3236024.3236027](https://doi.org/10.1145/3236024.3236027)
- IETF HTTPAPI Working Group, *The Idempotency-Key HTTP Header Field*: [https://datatracker.ietf.org/doc/draft-ietf-httpapi-idempotency-key-header/](https://datatracker.ietf.org/doc/draft-ietf-httpapi-idempotency-key-header/)
- `google/re2`: [https://github.com/google/re2](https://github.com/google/re2)
- `rust-lang/regex`: [https://github.com/rust-lang/regex](https://github.com/rust-lang/regex)
- `Temporal`: [https://temporal.io](https://temporal.io)
- `Restate`: [https://restate.dev](https://restate.dev)
