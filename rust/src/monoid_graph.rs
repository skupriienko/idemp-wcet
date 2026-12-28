#![forbid(unsafe_code)]

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum EffectClass {
    PureRead,
    IdempotentPut,
    MonotonicCasUpsert,
    NonIdempotentDelta,
}

impl EffectClass {
    pub fn from_str_name(s: &str) -> Self {
        match s {
            "pure_read" => EffectClass::PureRead,
            "idempotent_put" => EffectClass::IdempotentPut,
            "monotonic_cas_upsert" => EffectClass::MonotonicCasUpsert,
            _ => EffectClass::NonIdempotentDelta,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct EffectOp {
    pub name: String,
    pub kind: EffectClass,
    pub keyed: bool,
    pub cas_guarded: bool,
    pub atomic_txn_bound: bool,
    pub local_volatile_key: bool,
    pub split_commit: bool,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct BandVerification {
    pub verdict: String,
    pub idempotent: bool,
    pub failing_ops: Vec<String>,
    pub s0_state: String,
    pub s1_state: String,
    pub s2_state: String,
    pub diverged: bool,
    pub witness_sha256: String,
    pub cas_lift_suggestion: String,
}

fn op_is_safe(op: &EffectOp) -> bool {
    if op.local_volatile_key || op.split_commit {
        return false;
    }
    match op.kind {
        EffectClass::PureRead | EffectClass::IdempotentPut | EffectClass::MonotonicCasUpsert => {
            true
        }
        EffectClass::NonIdempotentDelta => op.keyed && op.cas_guarded && op.atomic_txn_bound,
    }
}

fn failure_verdict(ops: &[&EffectOp]) -> &'static str {
    for op in ops {
        if op.local_volatile_key {
            return "BLACK_VOLATILE_KEY";
        }
    }
    for op in ops {
        if op.split_commit {
            return "BLACK_SPLIT_COMMIT";
        }
    }
    "BLACK_NON_IDEMPOTENT_DELTA"
}

fn build_cas_suggestion(failing: &[String]) -> String {
    if failing.is_empty() {
        return "none".to_string();
    }
    let joined = failing.join(",");
    format!(
        "Wrap [{joined}] in an atomic transaction with deterministic idempotency_key + CAS/Outbox guard (INSERT ... ON CONFLICT (idempotency_key) DO NOTHING)."
    )
}

pub fn verify_band_semigroup(ops: &[EffectOp], in_retry_scope: bool) -> BandVerification {
    if !in_retry_scope {
        let canonical = "WHITE_OUTSIDE_RETRY|s0=0|s1=0|s2=0|diverged=false";
        return BandVerification {
            verdict: "WHITE_OUTSIDE_RETRY".to_string(),
            idempotent: true,
            failing_ops: Vec::new(),
            s0_state: "state=0".to_string(),
            s1_state: "state=0".to_string(),
            s2_state: "state=0".to_string(),
            diverged: false,
            witness_sha256: sha256_hex(canonical.as_bytes()),
            cas_lift_suggestion: "none".to_string(),
        };
    }

    let mut failing = Vec::new();
    let mut unsafe_ops = Vec::new();
    for op in ops {
        if !op_is_safe(op) {
            failing.push(op.name.clone());
            unsafe_ops.push(op);
        }
    }

    if failing.is_empty() {
        let canonical = "WHITE_BAND_SEMIGROUP|s0=1|s1=1|s2=1|diverged=false";
        return BandVerification {
            verdict: "WHITE_BAND_SEMIGROUP".to_string(),
            idempotent: true,
            failing_ops: failing,
            s0_state: "applied_keys=1".to_string(),
            s1_state: "applied_keys=1".to_string(),
            s2_state: "applied_keys=1".to_string(),
            diverged: false,
            witness_sha256: sha256_hex(canonical.as_bytes()),
            cas_lift_suggestion: "none".to_string(),
        };
    }

    let verdict = failure_verdict(&unsafe_ops).to_string();
    let failing_csv = failing.join(",");
    let s0 = "delta_count=0".to_string();
    let s1 = format!("delta_count=1;ops={failing_csv}");
    let s2 = format!("delta_count=2;ops={failing_csv}");
    let canonical = format!("{verdict}|s0={s0}|s1={s1}|s2={s2}|diverged=true");
    let suggestion = build_cas_suggestion(&failing);

    BandVerification {
        verdict,
        idempotent: false,
        failing_ops: failing,
        s0_state: s0,
        s1_state: s1,
        s2_state: s2,
        diverged: true,
        witness_sha256: sha256_hex(canonical.as_bytes()),
        cas_lift_suggestion: suggestion,
    }
}

const K256: [u32; 64] = [
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
];

fn sha256_compress(state: &mut [u32; 8], block: &[u8]) {
    let mut w = [0u32; 64];
    for (i, word) in w.iter_mut().enumerate().take(16) {
        let j = i * 4;
        *word = u32::from_be_bytes([block[j], block[j + 1], block[j + 2], block[j + 3]]);
    }
    for i in 16..64 {
        let s0 = w[i - 15].rotate_right(7) ^ w[i - 15].rotate_right(18) ^ (w[i - 15] >> 3);
        let s1 = w[i - 2].rotate_right(17) ^ w[i - 2].rotate_right(19) ^ (w[i - 2] >> 10);
        w[i] = w[i - 16].wrapping_add(s0).wrapping_add(w[i - 7]).wrapping_add(s1);
    }
    let [mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut h] = *state;
    for i in 0..64 {
        let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
        let ch = (e & f) ^ ((!e) & g);
        let t1 = h.wrapping_add(s1).wrapping_add(ch).wrapping_add(K256[i]).wrapping_add(w[i]);
        let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
        let maj = (a & b) ^ (a & c) ^ (b & c);
        let t2 = s0.wrapping_add(maj);
        h = g;
        g = f;
        f = e;
        e = d.wrapping_add(t1);
        d = c;
        c = b;
        b = a;
        a = t1.wrapping_add(t2);
    }
    let vals = [a, b, c, d, e, f, g, h];
    for (st, v) in state.iter_mut().zip(vals.iter()) {
        *st = st.wrapping_add(*v);
    }
}

pub fn sha256_hex(data: &[u8]) -> String {
    let mut state: [u32; 8] = [
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
        0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
    ];
    let mut msg = data.to_vec();
    let bit_len = (data.len() as u64).wrapping_mul(8);
    msg.push(0x80);
    while (msg.len() % 64) != 56 {
        msg.push(0);
    }
    msg.extend_from_slice(&bit_len.to_be_bytes());
    let (chunks, _) = msg.as_chunks::<64>();
    for chunk in chunks {
        sha256_compress(&mut state, chunk);
    }
    let mut out = String::with_capacity(64);
    for word in state {
        out.push_str(&format!("{word:08x}"));
    }
    out
}
