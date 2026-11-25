import os
import json
import time
from typing import List, Dict, Any
from app.config import BACKEND_DIR
from app.rag.retriever import retrieve_detailed

EVAL_FILE = os.path.join(BACKEND_DIR, "tests", "rag_eval.json")

def evaluate_rag():
    with open(EVAL_FILE, "r", encoding="utf-8") as f:
        cases: List[Dict[str, Any]] = json.load(f)

    total_answerable = 0
    total_hits = 0

    hinglish_answerable = 0
    hinglish_hits = 0

    unanswerable_total = 0
    unanswerable_flagged = 0

    latencies = []
    results = []

    print("=" * 115)
    print(f"{'ID':<10} | {'Lang':<8} | {'Hit?':<5} | {'Ans?':<5} | {'Score':<6} | {'Expected Doc':<30} | {'Top Retrieved Doc':<30}")
    print("-" * 115)

    for tc in cases:
        t0 = time.perf_counter()
        res = retrieve_detailed(tc["question"], k=4)
        t1 = time.perf_counter()
        latencies.append((t1 - t0) * 1000)

        lang = res["detected_language"]
        top_score = res["top_score"]
        is_answerable = res["answerable"]
        citations = res["citations"]
        top_doc = citations[0].file_name if citations else "None"

        hit = False
        if tc["expected_answerable"]:
            total_answerable += 1
            if lang == "hinglish" or tc["id"].startswith("TC-HI"):
                hinglish_answerable += 1

            exp = tc["expected_doc"]
            for c in citations:
                if exp == "manual" and (c.file_name == "manual" or c.article_id.startswith("KB-0")):
                    hit = True
                    break
                elif exp and (exp.lower() in c.file_name.lower() or c.file_name.lower() in exp.lower()):
                    hit = True
                    break

            if hit:
                total_hits += 1
                if lang == "hinglish" or tc["id"].startswith("TC-HI"):
                    hinglish_hits += 1
        else:
            unanswerable_total += 1
            if not is_answerable:
                unanswerable_flagged += 1
            hit = not is_answerable

        hit_str = "YES" if hit else "NO"
        ans_str = "YES" if is_answerable else "NO"
        exp_doc_str = tc["expected_doc"] or "UNANSWERABLE"
        print(f"{tc['id']:<10} | {lang:<8} | {hit_str:<5} | {ans_str:<5} | {top_score:<6.3f} | {exp_doc_str[:30]:<30} | {top_doc[:30]:<30}")

    print("=" * 115)
    overall_hit_rate = (total_hits / total_answerable * 100) if total_answerable else 0
    hinglish_hit_rate = (hinglish_hits / hinglish_answerable * 100) if hinglish_answerable else 0
    avg_latency = sum(latencies) / len(latencies) if latencies else 0

    print(f"\n--- EVALUATION SUMMARY ---")
    print(f"Total Test Cases:                {len(cases)}")
    print(f"Overall Top-4 Hit Rate:          {total_hits}/{total_answerable} ({overall_hit_rate:.1f}%) [Target: >= 85%]")
    print(f"Hinglish Top-4 Hit Rate:         {hinglish_hits}/{hinglish_answerable} ({hinglish_hit_rate:.1f}%) [Target: >= 75%]")
    print(f"Unanswerable Correctly Flagged:  {unanswerable_flagged}/{unanswerable_total} [Target: 3/3]")
    print(f"Average Latency:                 {avg_latency:.1f} ms\n")

    assert overall_hit_rate >= 85.0, f"Overall hit rate {overall_hit_rate}% < 85%"
    assert hinglish_hit_rate >= 75.0, f"Hinglish hit rate {hinglish_hit_rate}% < 75%"
    assert unanswerable_flagged == unanswerable_total, f"Unanswerable flagged {unanswerable_flagged} != {unanswerable_total}"
    print("ALL EVALUATION TARGETS MET!")

if __name__ == "__main__":
    evaluate_rag()
