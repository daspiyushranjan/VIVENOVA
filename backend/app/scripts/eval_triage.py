import os
import sys
import json
import time
from typing import List, Dict, Any

from app.config import BACKEND_DIR
from app.services.triage import triage_ticket_content, PRIORITY_RANKS

EVAL_FILE = os.path.join(BACKEND_DIR, "tests", "triage_eval.json")

def evaluate_triage():
    if not os.path.exists(EVAL_FILE):
        print(f"Eval file not found: {EVAL_FILE}")
        return False

    with open(EVAL_FILE, "r", encoding="utf-8") as f:
        cases: List[Dict[str, Any]] = json.load(f)

    total = len(cases)
    topic_matches = 0
    priority_exact_matches = 0
    priority_within_one_matches = 0
    sentiment_matches = 0

    latencies: List[float] = []

    print("=" * 115)
    print("DESKPILOT AI SUPPORT TRIAGE & SENTIMENT EVALUATION (LOOP 4)")
    print("=" * 115)
    print(f"{'ID':<10} | {'Lang':<8} | {'Exp Topic':<18} | {'Pred Topic':<18} | {'P_Exp':<5} | {'P_Pred':<6} | {'Sent_Exp':<10} | {'Sent_Pred':<10}")
    print("-" * 115)

    for tc in cases:
        tc_id = tc["id"]
        lang = tc.get("lang", "en")
        exp_topic = tc["expected_topic"]
        exp_p = tc["expected_priority"]
        exp_sent = tc["expected_sentiment_label"]

        t0 = time.perf_counter()
        res = triage_ticket_content(
            subject=tc["subject"],
            messages_text=tc["message"],
            current_priority="P3"
        )
        t1 = time.perf_counter()
        latencies.append((t1 - t0) * 1000)

        pred_topic = res["topic"]
        pred_p = res["priority"]
        pred_sent = res["sentimentLabel"]

        # 1. Topic Match
        t_ok = pred_topic.lower() == exp_topic.lower()
        if t_ok:
            topic_matches += 1

        # 2. Priority Exact
        p_exact = pred_p == exp_p
        if p_exact:
            priority_exact_matches += 1

        # 3. Priority Within One Level (e.g. P1 and P2 differ by 1)
        rank_exp = PRIORITY_RANKS.get(exp_p, 3)
        rank_pred = PRIORITY_RANKS.get(pred_p, 3)
        p_within_one = abs(rank_exp - rank_pred) <= 1
        if p_within_one:
            priority_within_one_matches += 1

        # 4. Sentiment Match
        s_ok = pred_sent.lower() == exp_sent.lower()
        if s_ok:
            sentiment_matches += 1

        print(f"{tc_id:<10} | {lang:<8} | {exp_topic:<18} | {pred_topic:<18} | {exp_p:<5} | {pred_p:<6} | {exp_sent:<10} | {pred_sent:<10}")

    topic_acc = (topic_matches / total) * 100
    p_exact_acc = (priority_exact_matches / total) * 100
    p_within_one_acc = (priority_within_one_matches / total) * 100
    sent_acc = (sentiment_matches / total) * 100
    avg_lat = sum(latencies) / len(latencies) if latencies else 0

    print("=" * 115)
    print("EVALUATION METRICS SUMMARY:")
    print(f"Total Test Cases:            {total} (12 English, 8 Hinglish)")
    print(f"Topic Accuracy:              {topic_matches}/{total} ({topic_acc:.1f}%) [Target >= 85.0%]")
    print(f"Priority Exact Match:        {priority_exact_matches}/{total} ({p_exact_acc:.1f}%) [Target >= 80.0%]")
    print(f"Priority Within 1 Level:     {priority_within_one_matches}/{total} ({p_within_one_acc:.1f}%) [Target >= 95.0%]")
    print(f"Sentiment Label Accuracy:    {sentiment_matches}/{total} ({sent_acc:.1f}%) [Target >= 75.0%]")
    print(f"Average Latency:             {avg_lat:.1f} ms")
    print("=" * 115)

    success = (topic_acc >= 85.0) and (p_exact_acc >= 80.0) and (p_within_one_acc >= 95.0) and (sent_acc >= 75.0)
    return success

if __name__ == "__main__":
    ok = evaluate_triage()
    sys.exit(0 if ok else 1)
