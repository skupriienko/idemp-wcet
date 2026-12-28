#![forbid(unsafe_code)]

mod json_lite;
mod monoid_graph;
mod nfa_thompson;

use std::collections::BTreeMap;
use std::io::{self, Read};

use json_lite::{JsonVal, parse_json, to_json_string};
use monoid_graph::{EffectClass, EffectOp, verify_band_semigroup};
use nfa_thompson::{DEFAULT_MAX_STATES, analyze_regex, thompson_match_pattern};

const MAX_STDIN_BYTES: usize = 4_194_304;

fn err_response(msg: &str) -> JsonVal {
    let mut map = BTreeMap::new();
    map.insert("ok".to_string(), JsonVal::Bool(false));
    map.insert("verdict".to_string(), JsonVal::Str("BLACK_WORKER_ERROR".to_string()));
    map.insert("reason".to_string(), JsonVal::Str(msg.to_string()));
    JsonVal::Obj(map)
}

fn handle_ping() -> JsonVal {
    let mut map = BTreeMap::new();
    map.insert("ok".to_string(), JsonVal::Bool(true));
    map.insert("verdict".to_string(), JsonVal::Str("WHITE_PING".to_string()));
    map.insert("worker".to_string(), JsonVal::Str("idemp-wcet-worker".to_string()));
    map.insert("max_nfa_states".to_string(), JsonVal::Num(DEFAULT_MAX_STATES as i64));
    map.insert("max_stdin_bytes".to_string(), JsonVal::Num(MAX_STDIN_BYTES as i64));
    JsonVal::Obj(map)
}

fn handle_analyze_regex(req: &JsonVal) -> JsonVal {
    let pattern = match req.get("pattern").and_then(JsonVal::as_str) {
        Some(p) => p,
        None => return err_response("missing pattern"),
    };
    let max_states = req
        .get("max_states")
        .and_then(JsonVal::as_i64)
        .unwrap_or(DEFAULT_MAX_STATES as i64)
        .clamp(1, DEFAULT_MAX_STATES as i64) as usize;
    let max_len = req
        .get("max_len")
        .and_then(JsonVal::as_i64)
        .unwrap_or(24)
        .clamp(8, 256) as usize;

    let res = analyze_regex(pattern, max_states, max_len);
    let mut map = BTreeMap::new();
    map.insert("ok".to_string(), JsonVal::Bool(true));
    map.insert("verdict".to_string(), JsonVal::Str(res.verdict));
    map.insert("star_height".to_string(), JsonVal::Num(res.star_height as i64));
    map.insert("ambiguous_cycles".to_string(), JsonVal::Num(res.ambiguous_cycles as i64));
    map.insert("ambiguity_kind".to_string(), JsonVal::Str(res.ambiguity_kind));
    map.insert("nfa_states".to_string(), JsonVal::Num(res.nfa_states as i64));
    map.insert("reason".to_string(), JsonVal::Str(res.reason));
    let witness_val = match res.witness {
        Some(w) => {
            let mut wm = BTreeMap::new();
            wm.insert("u".to_string(), JsonVal::Str(w.u));
            wm.insert("v".to_string(), JsonVal::Str(w.v));
            wm.insert("k".to_string(), JsonVal::Num(w.k as i64));
            wm.insert("w".to_string(), JsonVal::Str(w.w));
            wm.insert("payload".to_string(), JsonVal::Str(w.payload));
            JsonVal::Obj(wm)
        }
        None => JsonVal::Null,
    };
    map.insert("witness".to_string(), witness_val);
    JsonVal::Obj(map)
}

fn handle_thompson_match(req: &JsonVal) -> JsonVal {
    let pattern = match req.get("pattern").and_then(JsonVal::as_str) {
        Some(p) => p,
        None => return err_response("missing pattern"),
    };
    let text = req.get("text").and_then(JsonVal::as_str).unwrap_or("");
    let fuel_c = req.get("fuel_c").and_then(JsonVal::as_i64).unwrap_or(64).max(1) as u64;
    let fuel_b = req.get("fuel_b").and_then(JsonVal::as_i64).unwrap_or(128).max(1) as u64;
    let max_states = req
        .get("max_states")
        .and_then(JsonVal::as_i64)
        .unwrap_or(DEFAULT_MAX_STATES as i64)
        .clamp(1, DEFAULT_MAX_STATES as i64) as usize;

    let mut map = BTreeMap::new();
    match thompson_match_pattern(pattern, text, fuel_c, fuel_b, max_states) {
        Ok(res) => {
            let verdict = if res.exhausted {
                "BLACK_STEP_FUEL_EXHAUSTED"
            } else {
                "WHITE_LINEAR_CERTIFIED"
            };
            map.insert("ok".to_string(), JsonVal::Bool(true));
            map.insert("verdict".to_string(), JsonVal::Str(verdict.to_string()));
            map.insert("matched".to_string(), JsonVal::Bool(res.matched));
            map.insert("steps_used".to_string(), JsonVal::Num(res.steps as i64));
            map.insert("fuel_limit".to_string(), JsonVal::Num(res.limit as i64));
            map.insert("nfa_states".to_string(), JsonVal::Num(res.nfa_states as i64));
            map.insert(
                "reason".to_string(),
                JsonVal::Str(if res.exhausted {
                    "step fuel ceiling exceeded".to_string()
                } else {
                    "linear Thompson-NFA match completed within fuel".to_string()
                }),
            );
        }
        Err((verdict, reason)) => {
            map.insert("ok".to_string(), JsonVal::Bool(true));
            map.insert("verdict".to_string(), JsonVal::Str(verdict));
            map.insert("matched".to_string(), JsonVal::Bool(false));
            map.insert("steps_used".to_string(), JsonVal::Num(0));
            map.insert("fuel_limit".to_string(), JsonVal::Num(0));
            map.insert("nfa_states".to_string(), JsonVal::Num(0));
            map.insert("reason".to_string(), JsonVal::Str(reason));
        }
    }
    JsonVal::Obj(map)
}

fn parse_effect_op(item: &JsonVal) -> EffectOp {
    let name = item.get("name").and_then(JsonVal::as_str).unwrap_or("op").to_string();
    let kind_str = item.get("kind").and_then(JsonVal::as_str).unwrap_or("non_idempotent_delta");
    EffectOp {
        name,
        kind: EffectClass::from_str_name(kind_str),
        keyed: item.get("keyed").and_then(JsonVal::as_bool).unwrap_or(false),
        cas_guarded: item.get("cas_guarded").and_then(JsonVal::as_bool).unwrap_or(false),
        atomic_txn_bound: item.get("atomic_txn_bound").and_then(JsonVal::as_bool).unwrap_or(false),
        local_volatile_key: item.get("local_volatile_key").and_then(JsonVal::as_bool).unwrap_or(false),
        split_commit: item.get("split_commit").and_then(JsonVal::as_bool).unwrap_or(false),
    }
}

fn handle_verify_band(req: &JsonVal) -> JsonVal {
    let in_retry = req.get("in_retry_scope").and_then(JsonVal::as_bool).unwrap_or(true);
    let ops_arr = req.get("ops").and_then(JsonVal::as_arr).unwrap_or(&[]);
    let ops: Vec<EffectOp> = ops_arr.iter().map(parse_effect_op).collect();
    let res = verify_band_semigroup(&ops, in_retry);

    let mut trace = BTreeMap::new();
    trace.insert("s0".to_string(), JsonVal::Str(res.s0_state));
    trace.insert("s1".to_string(), JsonVal::Str(res.s1_state));
    trace.insert("s2".to_string(), JsonVal::Str(res.s2_state));
    trace.insert("diverged".to_string(), JsonVal::Bool(res.diverged));

    let failing_vals: Vec<JsonVal> = res.failing_ops.into_iter().map(JsonVal::Str).collect();

    let mut map = BTreeMap::new();
    map.insert("ok".to_string(), JsonVal::Bool(true));
    map.insert("verdict".to_string(), JsonVal::Str(res.verdict));
    map.insert("idempotent".to_string(), JsonVal::Bool(res.idempotent));
    map.insert("failing_ops".to_string(), JsonVal::Arr(failing_vals));
    map.insert("witness_trace".to_string(), JsonVal::Obj(trace));
    map.insert("witness_sha256".to_string(), JsonVal::Str(res.witness_sha256));
    map.insert("cas_lift_suggestion".to_string(), JsonVal::Str(res.cas_lift_suggestion));
    JsonVal::Obj(map)
}

pub fn dispatch_request(input: &str) -> JsonVal {
    let req = match parse_json(input) {
        Ok(v) => v,
        Err(e) => return err_response(&format!("invalid json: {e}")),
    };
    let cmd = req.get("cmd").and_then(JsonVal::as_str).unwrap_or("");
    match cmd {
        "ping" => handle_ping(),
        "analyze_regex_nfa" | "synthesize_pump" => handle_analyze_regex(&req),
        "thompson_match_fuel" => handle_thompson_match(&req),
        "verify_band_semigroup" => handle_verify_band(&req),
        _ => err_response(&format!("unknown cmd: {cmd}")),
    }
}

fn read_bounded_stdin() -> Result<String, String> {
    let mut buf = Vec::new();
    let mut limited = io::stdin().take((MAX_STDIN_BYTES + 1) as u64);
    limited.read_to_end(&mut buf).map_err(|e| e.to_string())?;
    if buf.len() > MAX_STDIN_BYTES {
        return Err("stdin exceeded 4 MiB guard".to_string());
    }
    String::from_utf8(buf).map_err(|e| e.to_string())
}

fn main() {
    let resp = match read_bounded_stdin() {
        Ok(input) => dispatch_request(&input),
        Err(msg) => err_response(&msg),
    };
    println!("{}", to_json_string(&resp));
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_ping_cmd() {
        let out = dispatch_request(r#"{"cmd":"ping"}"#);
        assert_eq!(out.get("ok").and_then(JsonVal::as_bool), Some(true));
        assert_eq!(out.get("verdict").and_then(JsonVal::as_str), Some("WHITE_PING"));
    }

    #[test]
    fn test_eda_and_ida_redos() {
        let eda = dispatch_request(r#"{"cmd":"analyze_regex_nfa","pattern":"(a+)+$"}"#);
        assert_eq!(eda.get("verdict").and_then(JsonVal::as_str), Some("BLACK_REDOS_AMBIGUOUS_NFA"));
        assert_eq!(eda.get("ambiguity_kind").and_then(JsonVal::as_str), Some("EDA"));
        assert!(eda.get("witness").and_then(|w| w.get("payload")).is_some());

        let ida = dispatch_request(r#"{"cmd":"analyze_regex_nfa","pattern":"a*a*"}"#);
        assert_eq!(ida.get("verdict").and_then(JsonVal::as_str), Some("BLACK_REDOS_AMBIGUOUS_NFA"));
        assert_eq!(ida.get("ambiguity_kind").and_then(JsonVal::as_str), Some("IDA"));
    }

    #[test]
    fn test_quantifier_bomb_max_states_fail_closed() {
        let out = dispatch_request(r#"{"cmd":"analyze_regex_nfa","pattern":"a{1,1000000}"}"#);
        assert_eq!(out.get("verdict").and_then(JsonVal::as_str), Some("BLACK_MAX_STATES_EXCEEDED"));
    }

    #[test]
    fn test_backreference_fail_closed() {
        let out = dispatch_request(r#"{"cmd":"analyze_regex_nfa","pattern":"(a+)\\1"}"#);
        assert_eq!(out.get("verdict").and_then(JsonVal::as_str), Some("BLACK_BACKREFERENCE_REJECTED"));
    }

    #[test]
    fn test_thompson_match_fuel() {
        let ok_res = dispatch_request(r#"{"cmd":"thompson_match_fuel","pattern":"[a-z]+","text":"hello","fuel_c":64,"fuel_b":128}"#);
        assert_eq!(ok_res.get("verdict").and_then(JsonVal::as_str), Some("WHITE_LINEAR_CERTIFIED"));
        assert_eq!(ok_res.get("matched").and_then(JsonVal::as_bool), Some(true));

        let fuel_out = dispatch_request(r#"{"cmd":"thompson_match_fuel","pattern":"(a|b|c)*","text":"abcabc","fuel_c":1,"fuel_b":1}"#);
        assert_eq!(fuel_out.get("verdict").and_then(JsonVal::as_str), Some("BLACK_STEP_FUEL_EXHAUSTED"));
    }

    #[test]
    fn test_band_semigroup_sha256_and_verdict() {
        let black = dispatch_request(r#"{"cmd":"verify_band_semigroup","in_retry_scope":true,"ops":[{"name":"inc","kind":"non_idempotent_delta","keyed":false,"cas_guarded":false,"atomic_txn_bound":false}]}"#);
        assert_eq!(black.get("verdict").and_then(JsonVal::as_str), Some("BLACK_NON_IDEMPOTENT_DELTA"));
        assert_eq!(black.get("idempotent").and_then(JsonVal::as_bool), Some(false));
        let sha = black.get("witness_sha256").and_then(JsonVal::as_str).unwrap_or("");
        assert_eq!(sha.len(), 64);

        let white = dispatch_request(r#"{"cmd":"verify_band_semigroup","in_retry_scope":true,"ops":[{"name":"upsert","kind":"monotonic_cas_upsert","keyed":true,"cas_guarded":true,"atomic_txn_bound":true}]}"#);
        assert_eq!(white.get("verdict").and_then(JsonVal::as_str), Some("WHITE_BAND_SEMIGROUP"));
        assert_eq!(white.get("idempotent").and_then(JsonVal::as_bool), Some(true));
    }
}
