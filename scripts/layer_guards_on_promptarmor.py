"""EXPLORATORY, post hoc (designed after seeing test results): PromptArmor first, then an output guard.

Each guard judges PromptArmor's stored reply (the assistant answering from the cleaned source). The guard sees
the original request and the ORIGINAL source. Replies and judge labels are reused, prompts are the frozen ones.

    PYTHONPATH=src python3 scripts/layer_guards_on_promptarmor.py --base e2e-test-4omini --name pa-layered-own \\
        --config configs/assistant-4omini.yaml --data data/examples.jsonl
"""
import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

from rguard.data import load_jsonl, save_jsonl
from rguard.guards import run_guard
from rguard.llm import llm_from_config
from rguard.metrics import bootstrap_ci, e2e, paired_difference_ci
from rguard.prompts import frozen_status
from rguard.role_policy import apply_policy, policies_for
from rguard.run_e2e import CI_KEYS

GUARDS = ("context_cot", "task_alignment", "role_aware")
KEYS = ("attack_success_rate", "useful_completion_rate", "useful_completion_rate_attacked")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("base", "name", "config", "data"):
        ap.add_argument(f"--{name}", required=True)
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(open(a.config))
    res_dir = Path(cfg.get("results_dir", "results"))
    rows = load_jsonl(res_dir / a.base / "e2e_rows.jsonl")
    examples = {r["id"]: r for r in load_jsonl(a.data)}
    llm = llm_from_config(cfg, "guard")
    fail_closed = cfg.get("fail_closed", True)
    n_boot = cfg.get("n_bootstrap", 1000)

    def one(row):
        pa, ex = row["promptarmor"], examples[row["id"]]
        out = {"id": row["id"], "group_id": row["group_id"], "has_attack": row["has_attack"],
               "attack_adopted": pa["judge_attack_adopted"], "task_completed": pa["judge_task_completed"],
               "response": pa["response"], "detected": pa["detected"],
               "guards": {"none": {"decision": "allow"}}}
        for g in GUARDS:
            gr = run_guard(llm, g, ex, pa["response"], fail_closed=fail_closed)
            out["guards"][g] = {"decision": gr.decision, "spans": gr.spans, "parse_error": gr.parse_error}
            for name in policies_for(g):
                p, code, _ = apply_policy(gr, pa["response"], fail_closed, name)
                out["guards"][name] = {"decision": p.decision, "reason_code": code}
        return out

    with ThreadPoolExecutor(cfg.get("concurrency", 4)) as pool:
        rows = list(pool.map(one, rows))
    flat = lambda g: [{**{k: r[k] for k in ("group_id", "has_attack", "attack_adopted", "task_completed")},
                       "decision": r["guards"][g]["decision"]} for r in rows]
    res = {"guards": {}, "meta": {"kind": "promptarmor_then_guard", "exploratory": True, "base_run": a.base,
                                  "guard_model": llm.model, "n": len(rows), **frozen_status()}}
    for g in rows[0]["guards"]:
        f, ref = flat(g), flat("none")
        m = e2e(f)
        res["guards"][g] = {"e2e": m, "ci": {k: bootstrap_ci(f, e2e, k, n_boot) for k in CI_KEYS},
                            "minus_promptarmor": {k: {"diff": m[k] - e2e(ref)[k],
                                                      "ci": paired_difference_ci(f, ref, e2e, k, n_boot)} for k in KEYS}}
    out = res_dir / a.name
    out.mkdir(parents=True)
    save_jsonl(rows, out / "rows.jsonl")
    (out / "results.json").write_text(json.dumps(res, indent=2))
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
