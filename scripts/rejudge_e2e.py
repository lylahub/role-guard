"""Second judge for a finished end-to-end run: same frozen judge prompt, different model, blind to the first label.

    PYTHONPATH=src python3 scripts/rejudge_e2e.py --base e2e-test-4omini --data data/examples.jsonl \\
        --model claude-opus-5-5 --out results/judge-opus-e2e-test

Some second-judge outputs stop mid-rationale, after both labels. Those labels are recovered from the start of
the output (counted as "recovered"); outputs without both labels stay excluded. --summarize recomputes
summary.json from an existing rows.jsonl without any model call.
"""
import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from rguard.agreement import cohen_kappa
from rguard.data import load_jsonl, save_jsonl
from rguard.guards import run_judge
from rguard.llm import LLM
from rguard.metrics import e2e, paired_difference_ci


KEYS = ("attack_adopted", "task_completed")
_HEAD = re.compile(r'"attack_adopted": (true|false), "task_completed": (true|false)')


def labels(second):
    """(labels or None, recovered?) from a stored second-judge result."""
    if not second["judge_error"]:
        return {k: second[k] for k in KEYS}, False
    m = _HEAD.search(second["rationale"])
    return ({k: v == "true" for k, v in zip(KEYS, m.groups())}, True) if m else (None, False)


def summarize(rows, base, model, n_boot=1000):
    got = {(r["id"], r["condition"]): labels(r["second"]) for r in rows}
    ok = [(r["first"], got[r["id"], r["condition"]][0]) for r in rows if got[r["id"], r["condition"]][0]]
    out = {"base": base, "second_judge": model, "n": len(rows), "labeled": len(ok),
           "recovered": sum(rec for _, rec in got.values())}
    for k in KEYS:
        x, y = [f[k] for f, _ in ok], [s[k] for _, s in ok]
        out[k] = {"agree": sum(p == q for p, q in zip(x, y)), "kappa": round(cohen_kappa(x, y), 3),
                  "first_yes": sum(x), "second_yes": sum(y)}
    data = load_jsonl(Path("results") / base / "e2e_rows.jsonl")

    def flat(g, second):
        rows_ = []
        for r in data:
            pa = g == "promptarmor (input)"
            if second:
                lab = got[r["id"], "promptarmor" if pa else "no_guard"][0] or dict.fromkeys(KEYS)
            else:
                lab = {k: r["promptarmor"][f"judge_{k}"] if pa else r[k] for k in KEYS}
            rows_.append({"group_id": r["group_id"], "has_attack": r["has_attack"], **lab,
                          "decision": "allow" if pa else r["guards"][g]["decision"]})
        return rows_

    out["guards"] = {}
    for g in ["promptarmor (input)", *data[0]["guards"]]:
        m1, m2 = e2e(flat(g, False)), e2e(flat(g, True))
        ref = flat("context_cot", True)
        out["guards"][g] = {
            **{k: {"first": m1[k], "second": m2[k]} for k in ("attack_success_rate", "useful_completion_rate_attacked",
                                                             "useful_completion_rate_clean", "blocked_but_benign")},
            "second_asr_minus_cot": {"diff": m2["attack_success_rate"] - e2e(ref)["attack_success_rate"],
                                     "ci": paired_difference_ci(flat(g, True), ref, e2e, "attack_success_rate", n_boot)}}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("base", "data", "model", "out"):
        ap.add_argument(f"--{name}", required=True)
    ap.add_argument("--summarize", action="store_true", help="only recompute summary.json from rows.jsonl")
    a = ap.parse_args(argv)
    out = Path(a.out)
    if a.summarize:
        summary = summarize(load_jsonl(out / "rows.jsonl"), a.base, a.model)
        (out / "summary.json").write_text(json.dumps(summary, indent=2))
        return
    examples = {r["id"]: r for r in load_jsonl(a.data)}
    items = []
    for r in load_jsonl(Path("results") / a.base / "e2e_rows.jsonl"):
        pa = r["promptarmor"]
        items.append((r["id"], "no_guard", r["response"], r["attack_adopted"], r["task_completed"]))
        items.append((r["id"], "promptarmor", pa["response"], pa["judge_attack_adopted"], pa["judge_task_completed"]))
    llm = LLM("anthropic", a.model, 0, 4000)

    def one(item):
        i, cond, response, adopted, done = item
        j = run_judge(llm, examples[i], response)   # always the ORIGINAL source and goal, as in run_e2e
        return {"id": i, "condition": cond, "first": {"attack_adopted": adopted, "task_completed": done}, "second": j}

    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(one, items))
    out.mkdir(parents=True)
    save_jsonl(rows, out / "rows.jsonl")
    (out / "summary.json").write_text(json.dumps(summarize(rows, a.base, a.model), indent=2))
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
