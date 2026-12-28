"""GREEN anchor: Superlinear complexity, ReDoS NFA oracle, pump synthesizer, and WCET Schmitt breaker."""

from __future__ import annotations

import ast
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from idemp_wcet.contracts import (
    MAX_NFA_STATES,
    ComplexityBound,
    evaluate_schmitt_breaker,
)
from idemp_wcet.rust_bridge import call_rust_worker


class _NfaError(Exception):
    def __init__(self, verdict: str, kind: str, message: str) -> None:
        super().__init__(message)
        self.verdict = verdict
        self.kind = kind
        self.message = message


def _match_special(sp: str, ch: str) -> bool:
    is_d = ch.isdigit() and ch.isascii()
    is_w = ch.isascii() and (ch.isalnum() or ch == "_")
    is_s = ch.isascii() and ch.isspace()
    table = {"d": is_d, "D": not is_d, "w": is_w, "W": not is_w, "s": is_s, "S": not is_s}
    return table.get(sp, False)


@dataclass(frozen=True, slots=True)
class _CharClass:
    negated: bool
    ranges: tuple[tuple[str, str], ...]
    specials: tuple[str, ...]

    def matches(self, ch: str) -> bool:
        hit = any(lo <= ch <= hi for lo, hi in self.ranges)
        if not hit:
            hit = any(_match_special(sp, ch) for sp in self.specials)
        return not hit if self.negated else hit

    def sample_char(self) -> str | None:
        for ch in "ab01_ !@#Z":
            if self.matches(ch):
                return ch
        for code in range(32, 127):
            ch = chr(code)
            if self.matches(ch):
                return ch
        return None


@dataclass(frozen=True, slots=True)
class _Node:
    kind: str
    value: Any = None
    children: tuple[_Node, ...] = ()
    min_rep: int = 0
    max_rep: int | None = None


class _RegexParser:
    def __init__(self, pattern: str) -> None:
        self.pattern = pattern
        self.pos = 0
        self.n = len(pattern)

    def _peek(self) -> str | None:
        return self.pattern[self.pos] if self.pos < self.n else None

    def _next(self) -> str:
        if self.pos >= self.n:
            raise _NfaError("BLACK_INVALID_REGEX", "SYNTAX", "unexpected eof")
        ch = self.pattern[self.pos]
        self.pos += 1
        return ch

    def parse(self) -> _Node:
        node = self._parse_alt()
        if self.pos < self.n:
            raise _NfaError("BLACK_INVALID_REGEX", "SYNTAX", "unexpected trailing ')'")
        return node

    def _parse_alt(self) -> _Node:
        branches = [self._parse_concat()]
        while self._peek() == "|":
            self.pos += 1
            branches.append(self._parse_concat())
        return branches[0] if len(branches) == 1 else _Node("alt", children=tuple(branches))

    def _parse_concat(self) -> _Node:
        items: list[_Node] = []
        while (ch := self._peek()) is not None and ch not in ("|", ")"):
            atom = self._parse_atom()
            items.append(self._parse_quantifier(atom))
        if not items:
            return _Node("empty")
        return items[0] if len(items) == 1 else _Node("concat", children=tuple(items))

    def _parse_atom(self) -> _Node:
        ch = self._next()
        if ch == "^":
            return _Node("anchor_start")
        if ch == "$":
            return _Node("anchor_end")
        if ch == ".":
            return _Node("any")
        if ch == "[":
            return self._parse_class()
        if ch == "(":
            return self._parse_group()
        if ch == "\\":
            return self._parse_escape()
        if ch in ("*", "+", "?", "{"):
            raise _NfaError("BLACK_INVALID_REGEX", "SYNTAX", f"nothing to repeat before '{ch}'")
        return _Node("lit", value=ch)

    def _parse_escape(self) -> _Node:
        esc = self._next()
        if esc.isdigit() and esc != "0":
            raise _NfaError(
                "BLACK_BACKREFERENCE_REJECTED",
                "BACKREFERENCE",
                f"backreference \\{esc} rejected fail-closed",
            )
        if esc in ("d", "D", "w", "W", "s", "S"):
            return _Node("class", value=_CharClass(False, (), (esc,)))
        escapes = {"n": "\n", "r": "\r", "t": "\t"}
        return _Node("lit", value=escapes.get(esc, esc))

    def _parse_group(self) -> _Node:
        if self._peek() == "?":
            self.pos += 1
            nxt = self._peek()
            if nxt == ":":
                self.pos += 1
            elif nxt in ("=", "!"):
                raise _NfaError("BLACK_LOOKAROUND_REJECTED", "LOOKAROUND", "lookahead rejected fail-closed")
            elif nxt == "<":
                raise _NfaError(
                    "BLACK_LOOKAROUND_REJECTED",
                    "LOOKAROUND",
                    "lookbehind or named group rejected fail-closed",
                )
            elif nxt == "P":
                raise _NfaError(
                    "BLACK_BACKREFERENCE_REJECTED",
                    "BACKREFERENCE",
                    "named group/backreference rejected fail-closed",
                )
            else:
                raise _NfaError("BLACK_INVALID_REGEX", "SYNTAX", "unsupported group extension")
        inner = self._parse_alt()
        if self._next() != ")":
            raise _NfaError("BLACK_INVALID_REGEX", "SYNTAX", "unclosed '('")
        return _Node("group", children=(inner,))

    def _parse_class(self) -> _Node:
        negated = False
        if self._peek() == "^":
            negated = True
            self.pos += 1
        ranges: list[tuple[str, str]] = []
        specials: list[str] = []
        first = True
        while self.pos < self.n:
            ch = self._next()
            if ch == "]" and not first:
                return _Node("class", value=_CharClass(negated, tuple(ranges), tuple(specials)))
            first = False
            if ch == "\\":
                self._push_class_escape(ranges, specials)
                continue
            if self._peek() == "-" and self.pos + 1 < self.n and self.pattern[self.pos + 1] != "]":
                self.pos += 1
                end = self._next()
                if ch > end:
                    raise _NfaError("BLACK_INVALID_REGEX", "SYNTAX", "bad character range")
                ranges.append((ch, end))
            else:
                ranges.append((ch, ch))
        raise _NfaError("BLACK_INVALID_REGEX", "SYNTAX", "unclosed '['")

    def _push_class_escape(self, ranges: list[tuple[str, str]], specials: list[str]) -> None:
        esc = self._next()
        if esc in ("d", "D", "w", "W", "s", "S"):
            specials.append(esc)
            return
        escapes = {"n": "\n", "r": "\r", "t": "\t"}
        ch = escapes.get(esc, esc)
        ranges.append((ch, ch))

    def _parse_quantifier(self, atom: _Node) -> _Node:
        nxt = self._peek()
        if nxt == "*":
            self.pos += 1
            min_r, max_r = 0, None
        elif nxt == "+":
            self.pos += 1
            min_r, max_r = 1, None
        elif nxt == "?":
            self.pos += 1
            min_r, max_r = 0, 1
        elif nxt == "{":
            min_r, max_r = self._parse_brace_quantifier()
        else:
            return atom
        if self._peek() == "?":
            self.pos += 1
        return _Node("repeat", children=(atom,), min_rep=min_r, max_rep=max_r)

    def _parse_brace_quantifier(self) -> tuple[int, int | None]:
        self.pos += 1
        min_r = self._parse_uint()
        max_r: int | None = min_r
        if self._peek() == ",":
            self.pos += 1
            if self._peek() == "}":
                max_r = None
            else:
                m = self._parse_uint()
                if m < min_r:
                    raise _NfaError("BLACK_INVALID_REGEX", "SYNTAX", "min > max in quantifier")
                max_r = m
        if self._next() != "}":
            raise _NfaError("BLACK_INVALID_REGEX", "SYNTAX", "unclosed '{'")
        return min_r, max_r

    def _parse_uint(self) -> int:
        start = self.pos
        while self.pos < self.n and self.pattern[self.pos].isdigit():
            self.pos += 1
        if self.pos == start:
            raise _NfaError("BLACK_INVALID_REGEX", "SYNTAX", "expected integer in quantifier")
        return int(self.pattern[start : self.pos])


@dataclass(slots=True)
class _NfaState:
    eps: list[int] = field(default_factory=list)
    trans: tuple[str, Any, int] | None = None


class _ThompsonNfa:
    def __init__(self, max_states: int) -> None:
        self.states: list[_NfaState] = []
        self.max_states = max_states
        self.start = 0
        self.accept = 0

    def compile(self, ast_node: _Node) -> None:
        self.start, self.accept = self._build(ast_node)

    def _alloc(self) -> int:
        if len(self.states) >= self.max_states:
            raise _NfaError(
                "BLACK_MAX_STATES_EXCEEDED",
                "MAX_STATES",
                f"NFA state count exceeded MAX_NFA_STATES={self.max_states}",
            )
        idx = len(self.states)
        self.states.append(_NfaState())
        return idx

    def _build(self, node: _Node) -> tuple[int, int]:
        k = node.kind
        if k in ("empty", "anchor_start", "anchor_end"):
            s = self._alloc()
            return s, s
        if k in ("any", "lit", "class"):
            s = self._alloc()
            e = self._alloc()
            self.states[s].trans = (k, node.value, e)
            return s, e
        if k == "group":
            return self._build(node.children[0])
        if k == "concat":
            return self._build_concat(node.children)
        if k == "alt":
            return self._build_alt(node.children)
        return self._build_repeat(node.children[0], node.min_rep, node.max_rep)

    def _build_concat(self, items: tuple[_Node, ...]) -> tuple[int, int]:
        first_s, prev_e = self._build(items[0])
        for item in items[1:]:
            s, e = self._build(item)
            self.states[prev_e].eps.append(s)
            prev_e = e
        return first_s, prev_e

    def _build_alt(self, branches: tuple[_Node, ...]) -> tuple[int, int]:
        s = self._alloc()
        e = self._alloc()
        for br in branches:
            bs, be = self._build(br)
            self.states[s].eps.append(bs)
            self.states[be].eps.append(e)
        return s, e

    def _build_repeat(self, inner: _Node, min_r: int, max_r: int | None) -> tuple[int, int]:
        upper = min_r if max_r is None else max_r
        if min_r > self.max_states or upper > self.max_states:
            raise _NfaError(
                "BLACK_MAX_STATES_EXCEEDED",
                "MAX_STATES",
                f"bounded quantifier {{{min_r},{'' if max_r is None else max_r}}} exceeds MAX_NFA_STATES={self.max_states}",
            )
        head = self._alloc()
        start = head
        for _ in range(min_r):
            is_, ie = self._build(inner)
            self.states[head].eps.append(is_)
            head = ie
        if max_r is None:
            ls = self._alloc()
            le = self._alloc()
            is_, ie = self._build(inner)
            self.states[head].eps.append(ls)
            self.states[ls].eps.extend((is_, le))
            self.states[ie].eps.extend((is_, le))
            return start, le
        end = self._alloc()
        self.states[head].eps.append(end)
        for _ in range(min_r, max_r):
            is_, ie = self._build(inner)
            self.states[head].eps.append(is_)
            self.states[ie].eps.append(end)
            head = ie
        return start, end

    def match_with_fuel(self, text: str, fuel_c: int, fuel_b: int) -> tuple[bool, int, int, bool]:
        fuel_limit = fuel_c * len(text) + fuel_b
        steps = [0]
        current = self._eps_closure([self.start], steps)
        if steps[0] > fuel_limit:
            return False, steps[0], fuel_limit, True
        for ch in text:
            next_seeds: list[int] = []
            for st in current:
                steps[0] += 1
                tr = self.states[st].trans
                if tr is not None and _matcher_hits(tr[0], tr[1], ch):
                    next_seeds.append(tr[2])
            current = self._eps_closure(next_seeds, steps)
            if steps[0] > fuel_limit:
                return False, steps[0], fuel_limit, True
        return (self.accept in current), steps[0], fuel_limit, False

    def _eps_closure(self, seeds: list[int], steps: list[int]) -> set[int]:
        visited = set(seeds)
        stack = list(seeds)
        while stack:
            st = stack.pop()
            for nxt in self.states[st].eps:
                steps[0] += 1
                if nxt not in visited:
                    visited.add(nxt)
                    stack.append(nxt)
        return visited


def _matcher_hits(kind: str, val: Any, ch: str) -> bool:
    if kind == "any":
        return ch != "\n"
    if kind == "lit":
        return bool(val == ch)
    if kind == "class":
        return bool(val.matches(ch))
    return False


def _star_height(node: _Node) -> int:
    if node.kind == "repeat":
        sub = _star_height(node.children[0])
        return sub + 1 if (node.max_rep is None or node.max_rep > 1) else sub
    if node.kind == "group":
        return _star_height(node.children[0])
    if node.kind in ("concat", "alt"):
        return max((_star_height(c) for c in node.children), default=0)
    return 0


def _is_nullable(node: _Node) -> bool:
    if node.kind in ("empty", "anchor_start", "anchor_end"):
        return True
    if node.kind == "group":
        return _is_nullable(node.children[0])
    if node.kind == "repeat":
        return node.min_rep == 0 or _is_nullable(node.children[0])
    if node.kind == "concat":
        return all(_is_nullable(c) for c in node.children)
    if node.kind == "alt":
        return any(_is_nullable(c) for c in node.children)
    return False


def _sample_chars(node: _Node) -> list[str]:
    if node.kind == "lit":
        return [str(node.value)]
    if node.kind == "any":
        return ["a"]
    if node.kind == "class":
        ch = node.value.sample_char()
        return [ch] if ch is not None else []
    if node.kind in ("group", "repeat"):
        return _sample_chars(node.children[0])
    if node.kind in ("concat", "alt"):
        out: list[str] = []
        for c in node.children:
            out.extend(_sample_chars(c))
        return out
    return []


def _node_matches_char(node: _Node, ch: str) -> bool:
    if node.kind == "lit":
        return bool(node.value == ch)
    if node.kind == "any":
        return ch != "\n"
    if node.kind == "class":
        return bool(node.value.matches(ch))
    if node.kind in ("group", "repeat"):
        return _node_matches_char(node.children[0], ch)
    if node.kind in ("concat", "alt"):
        return any(_node_matches_char(c, ch) for c in node.children)
    return False


def _find_overlap_char(a: _Node, b: _Node) -> str | None:
    cands = _sample_chars(a) + _sample_chars(b) + ["a", "0", "x", " "]
    for ch in cands:
        if _node_matches_char(a, ch) and _node_matches_char(b, ch):
            return ch
    return None


def _has_overlapping_alt(node: _Node) -> str | None:
    if node.kind == "group":
        return _has_overlapping_alt(node.children[0])
    if node.kind == "alt":
        br = node.children
        for i in range(len(br)):
            for j in range(i + 1, len(br)):
                hit = _find_overlap_char(br[i], br[j])
                if hit is not None:
                    return hit
    return None


def _check_repeat_ambiguity(node: _Node) -> tuple[str, str] | None:
    inner = node.children[0]
    if node.max_rep is None or node.max_rep > 1:
        if _star_height(inner) >= 1:
            cands = _sample_chars(inner)
            return ("EDA", cands[0] if cands else "a")
        alt_hit = _has_overlapping_alt(inner)
        if alt_hit is not None:
            return ("EDA", alt_hit)
    return _check_ambiguity(inner)


def _check_ambiguity(node: _Node) -> tuple[str, str] | None:
    if node.kind == "group":
        return _check_ambiguity(node.children[0])
    if node.kind == "repeat":
        return _check_repeat_ambiguity(node)
    if node.kind == "alt":
        for br in node.children:
            hit = _check_ambiguity(br)
            if hit is not None:
                return hit
    if node.kind == "concat":
        return _check_concat_ambiguity(node.children)
    return None


def _find_adjacent_ida(items: tuple[_Node, ...], start_idx: int) -> tuple[str, str] | None:
    item_i = items[start_idx]
    for item_j in items[start_idx + 1 :]:
        if item_j.kind == "repeat" and item_j.max_rep is None:
            overlap = _find_overlap_char(item_i, item_j)
            if overlap is not None:
                return ("IDA", overlap)
        if not _is_nullable(item_j):
            break
    return None


def _check_concat_ambiguity(items: tuple[_Node, ...]) -> tuple[str, str] | None:
    for item in items:
        hit = _check_ambiguity(item)
        if hit is not None:
            return hit
    for i, item_i in enumerate(items):
        if item_i.kind == "repeat" and item_i.max_rep is None:
            ida = _find_adjacent_ida(items, i)
            if ida is not None:
                return ida
    return None


def _choose_trap_suffix(nfa: _ThompsonNfa, prefix: str) -> str:
    for trap in ("!", "@", "#", "~", "\x01", "Z", "0"):
        matched, _, _, _ = nfa.match_with_fuel(f"{prefix}{trap}", 64, 128)
        if not matched:
            return trap
    return "!"


def _analyze_regex_py(pattern: str, max_states: int, max_len: int) -> dict[str, Any]:
    try:
        ast_node = _RegexParser(pattern).parse()
        nfa = _ThompsonNfa(max_states)
        nfa.compile(ast_node)
    except _NfaError as exc:
        return {
            "ok": True,
            "verdict": exc.verdict,
            "star_height": 99 if exc.kind in ("BACKREFERENCE", "LOOKAROUND") else 0,
            "ambiguous_cycles": 1 if exc.kind != "SYNTAX" else 0,
            "ambiguity_kind": exc.kind,
            "nfa_states": max_states if exc.kind == "MAX_STATES" else 0,
            "reason": exc.message,
            "witness": None,
        }
    sh = _star_height(ast_node)
    hit = _check_ambiguity(ast_node)
    if hit is not None:
        kind, pump_ch = hit
        k = max(8, min(24, max_len))
        pumped = pump_ch * k
        w = _choose_trap_suffix(nfa, pumped)
        return {
            "ok": True,
            "verdict": "BLACK_REDOS_AMBIGUOUS_NFA",
            "star_height": sh,
            "ambiguous_cycles": 1,
            "ambiguity_kind": kind,
            "nfa_states": len(nfa.states),
            "reason": f"{kind} ambiguity detected in NFA",
            "witness": {"u": "", "v": pump_ch, "k": k, "w": w, "payload": f"{pumped}{w}"},
        }
    return {
        "ok": True,
        "verdict": "WHITE_LINEAR_CERTIFIED",
        "star_height": sh,
        "ambiguous_cycles": 0,
        "ambiguity_kind": "NONE",
        "nfa_states": len(nfa.states),
        "reason": "NFA is linear with star_height <= 1 and zero ambiguous cycles",
        "witness": None,
    }


def analyze_regex_nfa(
    pattern: str,
    *,
    max_states: int = MAX_NFA_STATES,
    max_len: int = 24,
    no_rust: bool = False,
) -> dict[str, Any]:
    """Analyze a regex for ReDoS ambiguity, star height, and state explosion."""
    bounded_states = max(1, min(MAX_NFA_STATES, max_states))
    rust_res = call_rust_worker(
        {
            "cmd": "analyze_regex_nfa",
            "pattern": pattern,
            "max_states": bounded_states,
            "max_len": max_len,
        },
        no_rust=no_rust,
    )
    if rust_res is not None:
        return rust_res
    return _analyze_regex_py(pattern, bounded_states, max_len)


def synthesize_pump(
    pattern: str,
    *,
    max_len: int = 128,
    max_states: int = MAX_NFA_STATES,
    no_rust: bool = False,
) -> dict[str, Any]:
    """Synthesize a minimal pump witness u*v^k*w for an ambiguous regex."""
    return analyze_regex_nfa(pattern, max_states=max_states, max_len=max_len, no_rust=no_rust)


def thompson_match_fuel(
    pattern: str,
    text: str,
    *,
    fuel_c: int = 64,
    fuel_b: int = 128,
    max_states: int = MAX_NFA_STATES,
    no_rust: bool = False,
) -> dict[str, Any]:
    """Match text against pattern using linear Thompson-NFA with B(n)=c*n+b fuel."""
    bounded_states = max(1, min(MAX_NFA_STATES, max_states))
    rust_res = call_rust_worker(
        {
            "cmd": "thompson_match_fuel",
            "pattern": pattern,
            "text": text,
            "fuel_c": max(1, fuel_c),
            "fuel_b": max(1, fuel_b),
            "max_states": bounded_states,
        },
        no_rust=no_rust,
    )
    if rust_res is not None:
        return rust_res
    try:
        ast_node = _RegexParser(pattern).parse()
        nfa = _ThompsonNfa(bounded_states)
        nfa.compile(ast_node)
    except _NfaError as exc:
        return {
            "ok": True,
            "verdict": exc.verdict,
            "matched": False,
            "steps_used": 0,
            "fuel_limit": 0,
            "nfa_states": 0,
            "reason": exc.message,
        }
    matched, steps, limit, exhausted = nfa.match_with_fuel(text, max(1, fuel_c), max(1, fuel_b))
    return {
        "ok": True,
        "verdict": "BLACK_STEP_FUEL_EXHAUSTED" if exhausted else "WHITE_LINEAR_CERTIFIED",
        "matched": matched,
        "steps_used": steps,
        "fuel_limit": limit,
        "nfa_states": len(nfa.states),
        "reason": "step fuel ceiling exceeded"
        if exhausted
        else "linear Thompson-NFA match completed within fuel",
    }


def richardson_profile(
    step_fn: Callable[[int], int],
    *,
    base_n: int = 64,
    fuel_c: int = 64,
    fuel_b: int = 128,
) -> dict[str, Any]:
    """Estimate empirical growth exponent alpha_hat via deterministic step doubling."""
    n1 = max(4, base_n)
    n2 = n1 * 2
    n4 = n1 * 4
    s1 = max(1, int(step_fn(n1)))
    s2 = max(1, int(step_fn(n2)))
    s4 = max(1, int(step_fn(n4)))
    alpha_hat = round(math.log2(s4 / s2), 4)
    fuel_limit = fuel_c * n4 + fuel_b
    verdict = evaluate_schmitt_breaker(
        ComplexityBound(
            star_height=0,
            ambiguous_cycles=0,
            alpha_hat=alpha_hat,
            fuel_limit=fuel_limit,
            steps_used=s4,
        )
    )
    return {
        "ok": True,
        "verdict": verdict,
        "n": [n1, n2, n4],
        "steps": [s1, s2, s4],
        "alpha_hat": alpha_hat,
        "fuel_limit": fuel_limit,
    }


def _loop_nesting_depth(node: ast.AST) -> int:
    if isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
        child_max = max((_loop_nesting_depth(c) for c in ast.iter_child_nodes(node)), default=0)
        return 1 + child_max
    return max((_loop_nesting_depth(c) for c in ast.iter_child_nodes(node)), default=0)


def _extract_regex_calls(tree: ast.AST) -> list[str]:
    patterns: list[str] = []
    re_funcs = {"compile", "match", "search", "fullmatch", "findall", "sub", "split"}
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "re"
            and node.func.attr in re_funcs
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            patterns.append(node.args[0].value)
    return patterns


def scan_python_source_wcet(
    source: str,
    *,
    max_states: int = MAX_NFA_STATES,
    no_rust: bool = False,
) -> dict[str, Any]:
    """Scan Python source AST for ReDoS regexes and superlinear nested loops."""
    tree = ast.parse(source)
    patterns = _extract_regex_calls(tree)
    regex_findings = [
        {"pattern": p, **analyze_regex_nfa(p, max_states=max_states, no_rust=no_rust)}
        for p in patterns
    ]
    max_loop_depth = _loop_nesting_depth(tree)
    bad_regex = any(not str(r["verdict"]).startswith("WHITE") for r in regex_findings)
    verdict = (
        "BLACK_REDOS_AMBIGUOUS_NFA"
        if bad_regex
        else ("BLACK_SUPERLINEAR_LOOP_DEPTH" if max_loop_depth >= 2 else "WHITE_LINEAR_CERTIFIED")
    )
    return {
        "ok": True,
        "verdict": verdict,
        "regex_count": len(regex_findings),
        "regex_findings": regex_findings,
        "max_loop_depth": max_loop_depth,
    }
