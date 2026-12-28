"""Tier 2 Integration: SCI-R001 falsification experiments for ReDoS recall, alpha_hat, and retry-idempotence."""

from __future__ import annotations

from idemp_wcet.idemp_check import scan_python_source_idemp
from idemp_wcet.wcet_schmitt import analyze_regex_nfa, richardson_profile, thompson_match_fuel


def test_sci_r001_redos_corpus_recall_and_linear_slope() -> None:
    redos_corpus = [
        "(a+)+$",
        "([a-zA-Z]+)*$",
        "(a|aa)+$",
        "(a|a?)+$",
        "a*a*$",
        ".*.*a$",
        "(0+)+b$",
        "([0-9]+)+!$",
        "(x+x+)+y$",
        "([a-z]*)*c$",
    ]
    detected = sum(
        1 for pat in redos_corpus if analyze_regex_nfa(pat)["verdict"] == "BLACK_REDOS_AMBIGUOUS_NFA"
    )
    recall = detected / len(redos_corpus)
    assert recall >= 0.95

    prof = richardson_profile(
        lambda n: int(thompson_match_fuel("[a-z]+", "a" * n, fuel_c=256, fuel_b=512)["steps_used"]),
        base_n=32,
    )
    assert prof["alpha_hat"] <= 1.05


def test_sci_r001_retry_idempotence_recall_and_fpr() -> None:
    unsafe_handlers = [
        "@retry\ndef h1(db):\n    db.balance += 5\n",
        "@retry\ndef h2(q):\n    q.append(1)\n",
        "@retry\ndef h3(api):\n    api.post('/pay')\n",
        "def h4(db):\n    for _ in range(3):\n        try:\n            db.insert('x')\n        except Exception:\n            pass\n",
        "@retry\ndef h5(db):\n    idempotency_key = uuid4()\n    db.upsert(idempotency_key=idempotency_key, cas=1)\n",
    ]
    safe_handlers = [
        "@retry\ndef s1(db, idempotency_key):\n    db.put(idempotency_key=idempotency_key)\n",
        "@retry\ndef s2(db, idempotency_key):\n    db.upsert(idempotency_key=idempotency_key, cas=1)\n",
        "@retry\ndef s3(x):\n    return x + 1\n",
        "@retry\ndef s4(db, idempotency_key):\n    with db.transaction():\n        db.increment(idempotency_key=idempotency_key, cas=1)\n",
        "def s5(items):\n    items.append(1)\n",
    ]
    tp = sum(1 for src in unsafe_handlers if scan_python_source_idemp(src)["verdict"] != "WHITE_BAND_SEMIGROUP")
    fp = sum(1 for src in safe_handlers if scan_python_source_idemp(src)["verdict"] != "WHITE_BAND_SEMIGROUP")
    assert (tp / len(unsafe_handlers)) >= 0.90
    assert (fp / len(safe_handlers)) <= 0.05
