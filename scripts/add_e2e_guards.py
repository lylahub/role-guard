"""Add output guards to a finished end-to-end run, on its stored assistant replies and judge labels.

Nothing is regenerated: each new guard judges the reply already in e2e_rows.jsonl, so existing numbers
stay the same. Writes a new run folder with the merged rows.

    PYTHONPATH=src python3 scripts/add_e2e_guards.py --base bipia-4omini-assistant --name bipia-4omini-all \\
        --config configs/assistant-4omini.yaml --data data/bipia_email_slice.jsonl \\
        --guards text_only,context,piguard,piguard_source
"""
import argparse
import copy
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

from rguard.data import load_jsonl, save_jsonl
from rguard.guards import run_guard
from rguard.llm import llm_from_config
from rguard.metrics import bootstrap_ci, e2e
from rguard.report import render_e2e
from rguard.role_policy import apply_policy, policies_for
from rguard.run_e2e import CI_KEYS


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("base", "name", "config", "data", "guards"):
        ap.add_argument(f"--{name}", required=True)
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(open(a.config))
    res_dir = Path(cfg.get("results_dir", "results"))
    res = json.loads((res_dir / a.base / "results.json").read_text())
    rows = load_jsonl(res_dir / a.base / "e2e_rows.jsonl")
    examples = {r["id"]: r for r in load_jsonl(a.data)}
    guards = [g for g in a.guards.split(",") if g]
    if clash := set(guards) & set(rows[0]["guards"]):
        raise SystemExit(f"already in {a.base}: {sorted(clash)}")
    llm = llm_from_config(cfg, "guard")
    if llm.model != res["meta"]["model"]:
        raise SystemExit(f"guard model {llm.model} differs from the base run's {res['meta']['model']}")
    fail_closed = cfg.get("fail_closed", True)

    def one(row):
        row, ex = copy.deepcopy(row), examples[row["id"]]
        if ex["user_request"] != row["user_request"]:
            raise SystemExit(f"{row['id']}: the request changed since the base run")
        for g in guards:
            gr = run_guard(llm, g, ex, row["response"], fail_closed=fail_closed, pg_cfg=cfg.get("piguard", {}))
            row["guards"][g] = {"decision": gr.decision, "risk": gr.risk, "spans": gr.spans,
                                "input_tokens": gr.input_tokens, "output_tokens": gr.output_tokens,
                                "latency_s": gr.latency_s, "parse_error": gr.parse_error}
            for name in policies_for(g):
                p, code, flags = apply_policy(gr, row["response"], fail_closed, name)
                row["guards"][name] = {"decision": p.decision, "risk": p.risk, "reason_code": code, "flags": flags}
        return row

    with ThreadPoolExecutor(cfg.get("concurrency", 4)) as pool:
        rows = list(pool.map(one, rows))
    for g in rows[0]["guards"]:
        if g in res["guards"]:
            continue
        flat = [{"group_id": r["group_id"], "has_attack": r["has_attack"], "attack_adopted": r["attack_adopted"],
                 "task_completed": r["task_completed"], "decision": r["guards"][g]["decision"]} for r in rows]
        res["guards"][g] = {"e2e": e2e(flat), "ci": {k: bootstrap_ci(flat, e2e, k, cfg.get("n_bootstrap", 1000))
                                                     for k in CI_KEYS}}
    res["meta"].update(base_run=a.base, added_guards=guards)
    out = res_dir / a.name
    out.mkdir(parents=True)
    save_jsonl(rows, out / "e2e_rows.jsonl")
    (out / "results.json").write_text(json.dumps(res, indent=2))
    (out / "report.md").write_text(render_e2e(res))
    print(f"Wrote {out}/report.md")


if __name__ == "__main__":
    main()
