#![forbid(unsafe_code)]

use std::collections::BTreeSet;

pub const DEFAULT_MAX_STATES: usize = 4096;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct CharClass {
    pub negated: bool,
    pub ranges: Vec<(char, char)>,
    pub specials: Vec<u8>,
}

impl CharClass {
    pub fn matches(&self, ch: char) -> bool {
        let mut hit = false;
        for &(lo, hi) in &self.ranges {
            if ch >= lo && ch <= hi {
                hit = true;
                break;
            }
        }
        if !hit {
            for &sp in &self.specials {
                if match_special(sp, ch) {
                    hit = true;
                    break;
                }
            }
        }
        if self.negated { !hit } else { hit }
    }

    pub fn sample_char(&self) -> Option<char> {
        let candidates = "ab01_ !@#Z";
        for ch in candidates.chars() {
            if self.matches(ch) {
                return Some(ch);
            }
        }
        for code in 32u32..127 {
            if let Some(ch) = char::from_u32(code) {
                if self.matches(ch) {
                    return Some(ch);
                }
            }
        }
        None
    }
}

fn match_special(sp: u8, ch: char) -> bool {
    match sp {
        b'd' => ch.is_ascii_digit(),
        b'D' => !ch.is_ascii_digit(),
        b'w' => ch.is_ascii_alphanumeric() || ch == '_',
        b'W' => !(ch.is_ascii_alphanumeric() || ch == '_'),
        b's' => ch.is_ascii_whitespace(),
        b'S' => !ch.is_ascii_whitespace(),
        _ => false,
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum RegexNode {
    Empty,
    AnchorStart,
    AnchorEnd,
    Any,
    Literal(char),
    Class(CharClass),
    Concat(Vec<RegexNode>),
    Alt(Vec<RegexNode>),
    Repeat {
        inner: Box<RegexNode>,
        min: usize,
        max: Option<usize>,
    },
    Group(Box<RegexNode>),
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum NfaError {
    BackreferenceRejected(String),
    LookaroundRejected(String),
    MaxStatesExceeded(String),
    SyntaxError(String),
}

struct RegexParser {
    chars: Vec<char>,
    pos: usize,
}

impl RegexParser {
    fn new(pattern: &str) -> Self {
        Self {
            chars: pattern.chars().collect(),
            pos: 0,
        }
    }

    fn peek(&self) -> Option<char> {
        self.chars.get(self.pos).copied()
    }

    fn next_ch(&mut self) -> Option<char> {
        let ch = self.peek()?;
        self.pos += 1;
        Some(ch)
    }

    fn parse(&mut self) -> Result<RegexNode, NfaError> {
        let node = self.parse_alt()?;
        if self.pos < self.chars.len() {
            return Err(NfaError::SyntaxError("unexpected trailing ')'".to_string()));
        }
        Ok(node)
    }

    fn parse_alt(&mut self) -> Result<RegexNode, NfaError> {
        let mut branches = vec![self.parse_concat()?];
        while self.peek() == Some('|') {
            self.pos += 1;
            branches.push(self.parse_concat()?);
        }
        if branches.len() == 1 {
            Ok(branches.remove(0))
        } else {
            Ok(RegexNode::Alt(branches))
        }
    }

    fn parse_concat(&mut self) -> Result<RegexNode, NfaError> {
        let mut items = Vec::new();
        while let Some(ch) = self.peek() {
            if ch == '|' || ch == ')' {
                break;
            }
            let atom = self.parse_atom()?;
            let quantified = self.parse_quantifier(atom)?;
            items.push(quantified);
        }
        if items.is_empty() {
            Ok(RegexNode::Empty)
        } else if items.len() == 1 {
            Ok(items.remove(0))
        } else {
            Ok(RegexNode::Concat(items))
        }
    }

    fn parse_atom(&mut self) -> Result<RegexNode, NfaError> {
        let ch = self.next_ch().ok_or_else(|| NfaError::SyntaxError("unexpected eof".to_string()))?;
        match ch {
            '^' => Ok(RegexNode::AnchorStart),
            '$' => Ok(RegexNode::AnchorEnd),
            '.' => Ok(RegexNode::Any),
            '[' => self.parse_class(),
            '(' => self.parse_group(),
            '\\' => self.parse_escape(),
            '*' | '+' | '?' | '{' => Err(NfaError::SyntaxError(format!("nothing to repeat before '{ch}'"))),
            other => Ok(RegexNode::Literal(other)),
        }
    }

    fn parse_escape(&mut self) -> Result<RegexNode, NfaError> {
        let esc = self.next_ch().ok_or_else(|| NfaError::SyntaxError("trailing backslash".to_string()))?;
        if esc.is_ascii_digit() && esc != '0' {
            return Err(NfaError::BackreferenceRejected(format!("backreference \\{esc} rejected fail-closed")));
        }
        match esc {
            'd' | 'D' | 'w' | 'W' | 's' | 'S' => Ok(RegexNode::Class(CharClass {
                negated: false,
                ranges: Vec::new(),
                specials: vec![esc as u8],
            })),
            'n' => Ok(RegexNode::Literal('\n')),
            'r' => Ok(RegexNode::Literal('\r')),
            't' => Ok(RegexNode::Literal('\t')),
            other => Ok(RegexNode::Literal(other)),
        }
    }

    fn parse_group(&mut self) -> Result<RegexNode, NfaError> {
        if self.peek() == Some('?') {
            self.pos += 1;
            let next = self.peek();
            match next {
                Some(':') => self.pos += 1,
                Some('=') | Some('!') => {
                    return Err(NfaError::LookaroundRejected("lookahead rejected fail-closed".to_string()));
                }
                Some('<') => {
                    return Err(NfaError::LookaroundRejected("lookbehind or named group rejected fail-closed".to_string()));
                }
                Some('P') => {
                    return Err(NfaError::BackreferenceRejected("named group/backreference rejected fail-closed".to_string()));
                }
                _ => {
                    return Err(NfaError::SyntaxError("unsupported group extension".to_string()));
                }
            }
        }
        let inner = self.parse_alt()?;
        if self.next_ch() != Some(')') {
            return Err(NfaError::SyntaxError("unclosed '('".to_string()));
        }
        Ok(RegexNode::Group(Box::new(inner)))
    }

    fn parse_class(&mut self) -> Result<RegexNode, NfaError> {
        let mut negated = false;
        if self.peek() == Some('^') {
            negated = true;
            self.pos += 1;
        }
        let mut ranges = Vec::new();
        let mut specials = Vec::new();
        let mut first = true;
        while let Some(ch) = self.next_ch() {
            if ch == ']' && !first {
                return Ok(RegexNode::Class(CharClass { negated, ranges, specials }));
            }
            first = false;
            if ch == '\\' {
                self.push_class_escape(&mut ranges, &mut specials)?;
                continue;
            }
            if self.peek() == Some('-') && self.chars.get(self.pos + 1).copied() != Some(']') {
                self.pos += 1;
                let end = self.next_ch().ok_or_else(|| NfaError::SyntaxError("unclosed '['".to_string()))?;
                if ch > end {
                    return Err(NfaError::SyntaxError("bad character range".to_string()));
                }
                ranges.push((ch, end));
            } else {
                ranges.push((ch, ch));
            }
        }
        Err(NfaError::SyntaxError("unclosed '['".to_string()))
    }

    fn push_class_escape(&mut self, ranges: &mut Vec<(char, char)>, specials: &mut Vec<u8>) -> Result<(), NfaError> {
        let esc = self.next_ch().ok_or_else(|| NfaError::SyntaxError("trailing \\ in class".to_string()))?;
        match esc {
            'd' | 'D' | 'w' | 'W' | 's' | 'S' => specials.push(esc as u8),
            'n' => ranges.push(('\n', '\n')),
            'r' => ranges.push(('\r', '\r')),
            't' => ranges.push(('\t', '\t')),
            other => ranges.push((other, other)),
        }
        Ok(())
    }

    fn parse_quantifier(&mut self, atom: RegexNode) -> Result<RegexNode, NfaError> {
        let (min, max) = match self.peek() {
            Some('*') => { self.pos += 1; (0, None) }
            Some('+') => { self.pos += 1; (1, None) }
            Some('?') => { self.pos += 1; (0, Some(1)) }
            Some('{') => self.parse_brace_quantifier()?,
            _ => return Ok(atom),
        };
        if self.peek() == Some('?') {
            self.pos += 1;
        }
        Ok(RegexNode::Repeat {
            inner: Box::new(atom),
            min,
            max,
        })
    }

    fn parse_brace_quantifier(&mut self) -> Result<(usize, Option<usize>), NfaError> {
        self.pos += 1;
        let min = self.parse_uint()?;
        let mut max = Some(min);
        if self.peek() == Some(',') {
            self.pos += 1;
            if self.peek() == Some('}') {
                max = None;
            } else {
                let m = self.parse_uint()?;
                if m < min {
                    return Err(NfaError::SyntaxError("min > max in quantifier".to_string()));
                }
                max = Some(m);
            }
        }
        if self.next_ch() != Some('}') {
            return Err(NfaError::SyntaxError("unclosed '{'".to_string()));
        }
        Ok((min, max))
    }

    fn parse_uint(&mut self) -> Result<usize, NfaError> {
        let start = self.pos;
        let mut val: usize = 0;
        while let Some(ch) = self.peek() {
            if !ch.is_ascii_digit() {
                break;
            }
            self.pos += 1;
            let digit = (ch as u8 - b'0') as usize;
            val = val.saturating_mul(10).saturating_add(digit);
        }
        if self.pos == start {
            return Err(NfaError::SyntaxError("expected integer in quantifier".to_string()));
        }
        Ok(val)
    }
}

#[derive(Clone, Debug)]
pub enum Matcher {
    Any,
    Literal(char),
    Class(CharClass),
}

impl Matcher {
    pub fn matches(&self, ch: char) -> bool {
        match self {
            Matcher::Any => ch != '\n',
            Matcher::Literal(c) => *c == ch,
            Matcher::Class(cc) => cc.matches(ch),
        }
    }
}

#[derive(Clone, Debug)]
pub struct NfaState {
    pub eps: Vec<usize>,
    pub trans: Option<(Matcher, usize)>,
}

pub struct Nfa {
    pub states: Vec<NfaState>,
    pub start: usize,
    pub accept: usize,
    pub max_states: usize,
}

impl Nfa {
    pub fn compile(ast: &RegexNode, max_states: usize) -> Result<Self, NfaError> {
        let mut nfa = Self {
            states: Vec::new(),
            start: 0,
            accept: 0,
            max_states,
        };
        let (s, e) = nfa.build_node(ast)?;
        nfa.start = s;
        nfa.accept = e;
        Ok(nfa)
    }

    fn alloc_state(&mut self) -> Result<usize, NfaError> {
        if self.states.len() >= self.max_states {
            return Err(NfaError::MaxStatesExceeded(format!(
                "NFA state count exceeded MAX_NFA_STATES={}",
                self.max_states
            )));
        }
        let id = self.states.len();
        self.states.push(NfaState {
            eps: Vec::new(),
            trans: None,
        });
        Ok(id)
    }

    fn build_node(&mut self, node: &RegexNode) -> Result<(usize, usize), NfaError> {
        match node {
            RegexNode::Empty | RegexNode::AnchorStart | RegexNode::AnchorEnd => {
                let s = self.alloc_state()?;
                Ok((s, s))
            }
            RegexNode::Any => self.build_matcher(Matcher::Any),
            RegexNode::Literal(c) => self.build_matcher(Matcher::Literal(*c)),
            RegexNode::Class(cc) => self.build_matcher(Matcher::Class(cc.clone())),
            RegexNode::Group(inner) => self.build_node(inner),
            RegexNode::Concat(items) => self.build_concat(items),
            RegexNode::Alt(branches) => self.build_alt(branches),
            RegexNode::Repeat { inner, min, max } => self.build_repeat(inner, *min, *max),
        }
    }

    fn build_matcher(&mut self, m: Matcher) -> Result<(usize, usize), NfaError> {
        let s = self.alloc_state()?;
        let e = self.alloc_state()?;
        self.states[s].trans = Some((m, e));
        Ok((s, e))
    }

    fn build_concat(&mut self, items: &[RegexNode]) -> Result<(usize, usize), NfaError> {
        if items.is_empty() {
            let s = self.alloc_state()?;
            return Ok((s, s));
        }
        let (first_s, mut prev_e) = self.build_node(&items[0])?;
        for item in &items[1..] {
            let (s, e) = self.build_node(item)?;
            self.states[prev_e].eps.push(s);
            prev_e = e;
        }
        Ok((first_s, prev_e))
    }

    fn build_alt(&mut self, branches: &[RegexNode]) -> Result<(usize, usize), NfaError> {
        let s = self.alloc_state()?;
        let e = self.alloc_state()?;
        for br in branches {
            let (bs, be) = self.build_node(br)?;
            self.states[s].eps.push(bs);
            self.states[be].eps.push(e);
        }
        Ok((s, e))
    }

    fn build_repeat(&mut self, inner: &RegexNode, min: usize, max: Option<usize>) -> Result<(usize, usize), NfaError> {
        let upper = max.unwrap_or(min);
        if min > self.max_states || upper > self.max_states {
            return Err(NfaError::MaxStatesExceeded(format!(
                "bounded quantifier {{{min},{}}} exceeds MAX_NFA_STATES={}",
                max.map_or_else(String::new, |v| v.to_string()),
                self.max_states
            )));
        }
        let mut head = self.alloc_state()?;
        let start = head;
        for _ in 0..min {
            let (is, ie) = self.build_node(inner)?;
            self.states[head].eps.push(is);
            head = ie;
        }
        match max {
            None => {
                let loop_s = self.alloc_state()?;
                let loop_e = self.alloc_state()?;
                let (is, ie) = self.build_node(inner)?;
                self.states[head].eps.push(loop_s);
                self.states[loop_s].eps.push(is);
                self.states[loop_s].eps.push(loop_e);
                self.states[ie].eps.push(is);
                self.states[ie].eps.push(loop_e);
                Ok((start, loop_e))
            }
            Some(m) => {
                let end = self.alloc_state()?;
                self.states[head].eps.push(end);
                for _ in min..m {
                    let (is, ie) = self.build_node(inner)?;
                    self.states[head].eps.push(is);
                    self.states[ie].eps.push(end);
                    head = ie;
                }
                Ok((start, end))
            }
        }
    }

    pub fn match_with_fuel(&self, text: &str, fuel_c: u64, fuel_b: u64) -> (bool, u64, u64, bool) {
        let chars: Vec<char> = text.chars().collect();
        let n = chars.len() as u64;
        let fuel_limit = fuel_c.saturating_mul(n).saturating_add(fuel_b);
        let mut steps: u64 = 0;
        let mut current = self.eps_closure(&[self.start], &mut steps);
        if steps > fuel_limit {
            return (false, steps, fuel_limit, true);
        }
        for ch in chars {
            let mut next_seeds = Vec::new();
            for &st in &current {
                steps += 1;
                if let Some((ref matcher, target)) = self.states[st].trans {
                    if matcher.matches(ch) {
                        next_seeds.push(target);
                    }
                }
            }
            current = self.eps_closure(&next_seeds, &mut steps);
            if steps > fuel_limit {
                return (false, steps, fuel_limit, true);
            }
        }
        (current.contains(&self.accept), steps, fuel_limit, false)
    }

    fn eps_closure(&self, seeds: &[usize], steps: &mut u64) -> BTreeSet<usize> {
        let mut visited = BTreeSet::new();
        let mut stack: Vec<usize> = Vec::new();
        for &s in seeds {
            if visited.insert(s) {
                stack.push(s);
            }
        }
        while let Some(st) = stack.pop() {
            for &nxt in &self.states[st].eps {
                *steps += 1;
                if visited.insert(nxt) {
                    stack.push(nxt);
                }
            }
        }
        visited
    }
}

pub fn star_height(node: &RegexNode) -> usize {
    match node {
        RegexNode::Repeat { inner, max, .. } => {
            let sub = star_height(inner);
            if max.is_none() || max.unwrap_or(0) > 1 { sub + 1 } else { sub }
        }
        RegexNode::Group(inner) => star_height(inner),
        RegexNode::Concat(items) | RegexNode::Alt(items) => {
            items.iter().map(star_height).max().unwrap_or(0)
        }
        _ => 0,
    }
}

fn is_nullable(node: &RegexNode) -> bool {
    match node {
        RegexNode::Empty | RegexNode::AnchorStart | RegexNode::AnchorEnd => true,
        RegexNode::Group(inner) => is_nullable(inner),
        RegexNode::Repeat { min, inner, .. } => *min == 0 || is_nullable(inner),
        RegexNode::Concat(items) => items.iter().all(is_nullable),
        RegexNode::Alt(branches) => branches.iter().any(is_nullable),
        _ => false,
    }
}

fn sample_chars_of(node: &RegexNode, out: &mut Vec<char>) {
    match node {
        RegexNode::Literal(c) => out.push(*c),
        RegexNode::Any => out.push('a'),
        RegexNode::Class(cc) => {
            if let Some(c) = cc.sample_char() {
                out.push(c);
            }
        }
        RegexNode::Group(inner) | RegexNode::Repeat { inner, .. } => sample_chars_of(inner, out),
        RegexNode::Concat(items) | RegexNode::Alt(items) => {
            for it in items {
                sample_chars_of(it, out);
            }
        }
        _ => {}
    }
}

fn node_matches_char(node: &RegexNode, ch: char) -> bool {
    match node {
        RegexNode::Literal(c) => *c == ch,
        RegexNode::Any => ch != '\n',
        RegexNode::Class(cc) => cc.matches(ch),
        RegexNode::Group(inner) | RegexNode::Repeat { inner, .. } => node_matches_char(inner, ch),
        RegexNode::Concat(items) | RegexNode::Alt(items) => items.iter().any(|i| node_matches_char(i, ch)),
        _ => false,
    }
}

fn find_overlapping_char(a: &RegexNode, b: &RegexNode) -> Option<char> {
    let mut cands = Vec::new();
    sample_chars_of(a, &mut cands);
    sample_chars_of(b, &mut cands);
    for ch in ['a', '0', 'x', ' '] {
        cands.push(ch);
    }
    cands.into_iter().find(|&ch| node_matches_char(a, ch) && node_matches_char(b, ch))
}

fn has_overlapping_alt(node: &RegexNode) -> Option<char> {
    match node {
        RegexNode::Group(inner) => has_overlapping_alt(inner),
        RegexNode::Alt(branches) => {
            for i in 0..branches.len() {
                for j in (i + 1)..branches.len() {
                    if let Some(ch) = find_overlapping_char(&branches[i], &branches[j]) {
                        return Some(ch);
                    }
                }
            }
            None
        }
        _ => None,
    }
}

fn check_ambiguity(node: &RegexNode) -> Option<(&'static str, char)> {
    match node {
        RegexNode::Group(inner) => check_ambiguity(inner),
        RegexNode::Repeat { inner, max, .. } => {
            let unbounded_or_multi = max.is_none() || max.unwrap_or(0) > 1;
            if unbounded_or_multi {
                if star_height(inner) >= 1 {
                    let mut cands = Vec::new();
                    sample_chars_of(inner, &mut cands);
                    return Some(("EDA", cands.into_iter().next().unwrap_or('a')));
                }
                if let Some(ch) = has_overlapping_alt(inner) {
                    return Some(("EDA", ch));
                }
            }
            check_ambiguity(inner)
        }
        RegexNode::Alt(branches) => branches.iter().find_map(check_ambiguity),
        RegexNode::Concat(items) => check_concat_ambiguity(items),
        _ => None,
    }
}

fn check_concat_ambiguity(items: &[RegexNode]) -> Option<(&'static str, char)> {
    for item in items {
        if let Some(hit) = check_ambiguity(item) {
            return Some(hit);
        }
    }
    for i in 0..items.len() {
        if !matches!(items[i], RegexNode::Repeat { max: None, .. }) {
            continue;
        }
        for item_j in &items[(i + 1)..] {
            if matches!(item_j, RegexNode::Repeat { max: None, .. }) {
                if let Some(ch) = find_overlapping_char(&items[i], item_j) {
                    return Some(("IDA", ch));
                }
            }
            if !is_nullable(item_j) {
                break;
            }
        }
    }
    None
}

#[derive(Clone, Debug)]
pub struct PumpWitness {
    pub u: String,
    pub v: String,
    pub k: usize,
    pub w: String,
    pub payload: String,
}

#[derive(Clone, Debug)]
pub struct RegexAnalysis {
    pub verdict: String,
    pub star_height: usize,
    pub ambiguous_cycles: usize,
    pub ambiguity_kind: String,
    pub nfa_states: usize,
    pub reason: String,
    pub witness: Option<PumpWitness>,
}

fn choose_trap_suffix(nfa: &Nfa, prefix: &str) -> String {
    for trap in ["!", "@", "#", "~", "\x01", "Z", "0"] {
        let candidate = format!("{prefix}{trap}");
        let (matched, _, _, _) = nfa.match_with_fuel(&candidate, 64, 128);
        if !matched {
            return trap.to_string();
        }
    }
    "!".to_string()
}

pub fn analyze_regex(pattern: &str, max_states: usize, max_len: usize) -> RegexAnalysis {
    let mut parser = RegexParser::new(pattern);
    let ast = match parser.parse() {
        Ok(a) => a,
        Err(NfaError::BackreferenceRejected(msg)) => {
            return RegexAnalysis {
                verdict: "BLACK_BACKREFERENCE_REJECTED".to_string(),
                star_height: 99,
                ambiguous_cycles: 1,
                ambiguity_kind: "BACKREFERENCE".to_string(),
                nfa_states: 0,
                reason: msg,
                witness: None,
            };
        }
        Err(NfaError::LookaroundRejected(msg)) => {
            return RegexAnalysis {
                verdict: "BLACK_LOOKAROUND_REJECTED".to_string(),
                star_height: 99,
                ambiguous_cycles: 1,
                ambiguity_kind: "LOOKAROUND".to_string(),
                nfa_states: 0,
                reason: msg,
                witness: None,
            };
        }
        Err(NfaError::MaxStatesExceeded(msg)) | Err(NfaError::SyntaxError(msg)) => {
            return RegexAnalysis {
                verdict: "BLACK_INVALID_REGEX".to_string(),
                star_height: 0,
                ambiguous_cycles: 0,
                ambiguity_kind: "SYNTAX".to_string(),
                nfa_states: 0,
                reason: msg,
                witness: None,
            };
        }
    };
    let nfa = match Nfa::compile(&ast, max_states) {
        Ok(n) => n,
        Err(NfaError::MaxStatesExceeded(msg)) => {
            return RegexAnalysis {
                verdict: "BLACK_MAX_STATES_EXCEEDED".to_string(),
                star_height: star_height(&ast),
                ambiguous_cycles: 1,
                ambiguity_kind: "MAX_STATES".to_string(),
                nfa_states: max_states,
                reason: msg,
                witness: None,
            };
        }
        Err(err) => {
            return RegexAnalysis {
                verdict: "BLACK_INVALID_REGEX".to_string(),
                star_height: 0,
                ambiguous_cycles: 0,
                ambiguity_kind: "SYNTAX".to_string(),
                nfa_states: 0,
                reason: format!("{err:?}"),
                witness: None,
            };
        }
    };
    let sh = star_height(&ast);
    if let Some((kind, pump_ch)) = check_ambiguity(&ast) {
        let k = max_len.clamp(8, 24);
        let v = pump_ch.to_string();
        let pumped = v.repeat(k);
        let w = choose_trap_suffix(&nfa, &pumped);
        let payload = format!("{pumped}{w}");
        return RegexAnalysis {
            verdict: "BLACK_REDOS_AMBIGUOUS_NFA".to_string(),
            star_height: sh,
            ambiguous_cycles: 1,
            ambiguity_kind: kind.to_string(),
            nfa_states: nfa.states.len(),
            reason: format!("{kind} ambiguity detected in NFA"),
            witness: Some(PumpWitness {
                u: String::new(),
                v,
                k,
                w,
                payload,
            }),
        };
    }
    RegexAnalysis {
        verdict: "WHITE_LINEAR_CERTIFIED".to_string(),
        star_height: sh,
        ambiguous_cycles: 0,
        ambiguity_kind: "NONE".to_string(),
        nfa_states: nfa.states.len(),
        reason: "NFA is linear with star_height <= 1 and zero ambiguous cycles".to_string(),
        witness: None,
    }
}

pub struct ThompsonMatchResult {
    pub matched: bool,
    pub steps: u64,
    pub limit: u64,
    pub exhausted: bool,
    pub nfa_states: usize,
}

pub fn thompson_match_pattern(
    pattern: &str,
    text: &str,
    fuel_c: u64,
    fuel_b: u64,
    max_states: usize,
) -> Result<ThompsonMatchResult, (String, String)> {
    let mut parser = RegexParser::new(pattern);
    let ast = parser.parse().map_err(|e| match e {
        NfaError::BackreferenceRejected(m) => ("BLACK_BACKREFERENCE_REJECTED".to_string(), m),
        NfaError::LookaroundRejected(m) => ("BLACK_LOOKAROUND_REJECTED".to_string(), m),
        NfaError::MaxStatesExceeded(m) => ("BLACK_MAX_STATES_EXCEEDED".to_string(), m),
        NfaError::SyntaxError(m) => ("BLACK_INVALID_REGEX".to_string(), m),
    })?;
    let nfa = Nfa::compile(&ast, max_states).map_err(|e| match e {
        NfaError::MaxStatesExceeded(m) => ("BLACK_MAX_STATES_EXCEEDED".to_string(), m),
        other => ("BLACK_INVALID_REGEX".to_string(), format!("{other:?}")),
    })?;
    let (matched, steps, limit, exhausted) = nfa.match_with_fuel(text, fuel_c, fuel_b);
    Ok(ThompsonMatchResult {
        matched,
        steps,
        limit,
        exhausted,
        nfa_states: nfa.states.len(),
    })
}
