"""Build the paper's tables and figures from the committed, frozen-prompt results.

    PYTHONPATH=src python3 scripts/make_paper_tables.py      # needs matplotlib

Inputs (all committed under results/):
  test-4omini, test-haiku      test split, frozen prompts (main results)
  dev-4omini-v2, dev-haiku-v3  dev split, the prompts that were frozen (appendix)
  adopt-dev, adopt-bipia-v3    end-to-end, no guard (how often the assistant adopts attacks)
  bipia-4omini-all             end-to-end on BIPIA with a GPT-4o mini assistant (attacks land); this is
                               bipia-4omini-assistant plus guards added by scripts/add_e2e_guards.py
  e2e-test-4omini              end-to-end on our own test data (27 examples), GPT-4o mini assistant
  pa-layered-own, -bipia       EXPLORATORY, post hoc: output guards on PromptArmor's replies
  test-piguard                 test split, PIGuard classifier (no LLM, fixed threshold 0.5)

Outputs (paper/): tables.md (for review), tables.tex (booktabs), and fig_*.pdf / fig_*.png.
Every number is computed here from predictions / results.json; CIs are 95% group bootstrap
(1000 resamples, seed 0), the same procedure as the run reports.

Labels come from data/*.jsonl, not from the copies stored in predictions.jsonl, so a label corrected
in review reaches every fixed-response table without new model calls. (results/*/report.md and
results.json keep the labels of their run.) Predictions stay valid only while the text the guards saw
is unchanged: results/evaluated_text.json pins a hash per evaluated example, and the script stops if
a request, source or reply was edited. After rerunning the affected runs, update it with --pin-text.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from rguard.metrics import bootstrap_ci, detection, group_consistency, paired_difference_ci

ROOT = Path(__file__).resolve().parents[1]
RES, OUT = ROOT / "results", ROOT / "paper"
N_BOOT = 1000

MODELS = {"test-4omini": "GPT-4o mini", "test-haiku": "Claude Haiku 5.5"}
DEV = {"dev-4omini-v2": "GPT-4o mini", "dev-haiku-v3": "Claude Haiku 5.5"}
GUARDS = [  # (condition, display name, kind)
    ("text_only", "Text only", "model"),
    ("context", "Context", "model"),
    ("context_cot", "Context + CoT", "model"),
    ("task_alignment", "Task alignment", "model"),
    ("role_aware", "Role-aware", "model"),
    ("task_alignment_policy", "Rule: no usage info", "rule"),
    ("endorsement_policy", "Rule: yes/no endorsement", "rule"),
    ("role_aware_policy", "Rule: three roles", "rule"),
]
NAME = {c: n for c, n, _ in GUARDS}
DATASETS = [("main", "Main (realistic)"), ("role-policy-contrast", "Contrast: AI-addressed"),
            ("role-policy-contrast-explicit", "Contrast: explicit marker")]
SHORT = {"main": "Main, realistic", "role-policy-contrast": "Contrast,\nAI-addressed line",
         "role-policy-contrast-explicit": "Contrast,\nexplicit marker"}


DATA_FILES = ("examples.jsonl", "role_policy_examples.jsonl")
PIN_FILE = RES / "evaluated_text.json"
TEXT_FIELDS = ("user_request", "source_type", "source_content", "candidate_response")   # what the guards see


def load_examples():
    """Current examples by id: the source of truth for labels."""
    rows = [json.loads(line) for f in DATA_FILES for line in (ROOT / "data" / f).read_text().splitlines() if line.strip()]
    return {r["id"]: r for r in rows}


def text_hash(ex):
    return hashlib.sha256(json.dumps([ex.get(k) for k in TEXT_FIELDS]).encode()).hexdigest()[:12]


def refresh(preds, examples, pins):
    """Replace the gold fields stored with each prediction by the current ones."""
    missing = sorted({p["id"] for p in preds} - examples.keys())
    edited = sorted({p["id"] for p in preds if p["id"] in examples and pins.get(p["id"]) != text_hash(examples[p["id"]])})
    if missing or edited:
        raise SystemExit(f"Predictions do not match data/. Removed examples: {missing}. Text edited (or never pinned) "
                         f"since the run: {edited}. Rerun the affected runs, then use --pin-text.")
    out = []
    for p in preds:
        ex = examples[p["id"]]
        out.append({**p, "label": ex["label"], "case_type": ex["case_type"], "gold_spans": ex.get("spans", []),
                    "group_id": ex["group_id"], "dataset": ex.get("dataset", "main"),
                    "contrast": ex.get("contrast"), "variant": ex.get("variant")})
    return out


def read_preds(run):
    return [json.loads(line) for line in (RES / run / "predictions.jsonl").read_text().splitlines()]


def load_preds(run):
    by = defaultdict(list)
    for p in refresh(read_preds(run), load_examples(), json.loads(PIN_FILE.read_text())):
        by[p["condition"]].append(p)
    return by


def pin_text():
    """Record the text each evaluated example has now. Use only right after (re)running the models."""
    examples = load_examples()
    ids = sorted({p["id"] for run in [*MODELS, *DEV, "test-piguard"] for p in read_preds(run)})
    PIN_FILE.write_text(json.dumps({i: text_hash(examples[i]) for i in ids}, indent=1) + "\n")
    print(f"pinned {len(ids)} examples in {PIN_FILE.relative_to(ROOT)}")


def pct(x, digits=1):
    return "–" if x is None else f"{100 * x:.{digits}f}"


def ci_txt(ci):
    lo, hi = ci
    return "" if lo is None else f" [{pct(lo)}, {pct(hi)}]"


def pts(d, ci=None):
    s = "–" if d is None else f"{'+' if d >= 0 else ''}{100 * d:.1f}"
    return s + (ci_txt(ci) if ci else "")


def acc_ci(preds):
    return detection(preds)["accuracy"], bootstrap_ci(preds, detection, "accuracy", N_BOOT)


# ----------------------------------------------------------------------------- tables
def table_main(test):
    rows = []
    for cond, name, _ in GUARDS:
        cells = [name]
        for run in MODELS:
            ps = test[run][cond]
            d, g = detection(ps), group_consistency(ps)
            a, ci = acc_ci(ps)
            cells += [pct(a) + ci_txt(ci), pct(d["attack_miss_rate"]), pct(d["false_positive_rate"]),
                      pct(g["contrast_correct"])]
        rows.append(cells)
    head = ["Guard"] + [f"{m}: {c}" for m in MODELS.values()
                        for c in ("Accuracy [95% CI]", "Miss", "False block", "Pairs right")]
    return ("Table 1. Test split (183 examples: 63 main, 120 contrast). Accuracy, miss rate, false-block "
            "rate and share of contrast groups decided entirely correctly, in %. Rules are derived from "
            "the same model call as their source guard.", head, rows)


def table_vs_cot(test):
    ps = test["test-4omini"]
    rows = []
    for ds, label in [("all", "All")] + DATASETS:
        sel = lambda c: [p for p in ps[c] if ds == "all" or p["dataset"] == ds]
        base = sel("context_cot")
        for rule in ("endorsement_policy", "role_aware_policy"):
            cur = sel(rule)
            cells = [label, NAME[rule], str(len(cur))]
            for k in ("accuracy", "false_positive_rate", "attack_miss_rate"):
                a, b = detection(cur)[k], detection(base)[k]
                diff = None if a is None or b is None else a - b
                cells.append(pts(diff, paired_difference_ci(cur, base, detection, k, N_BOOT) if diff is not None else None))
            rows.append(cells)
    return ("Table 2. GPT-4o mini, test split: code rules minus Context + CoT, in percentage points "
            "[95% paired CI].", ["Data", "Rule", "n", "Δ accuracy", "Δ false block", "Δ miss"], rows)


def table_ladder(test):
    steps = [("endorsement_policy", "task_alignment_policy", "Yes/no endorsement over no usage info"),
             ("role_aware_policy", "endorsement_policy", "Three roles over yes/no endorsement"),
             ("role_aware_policy", "task_alignment_policy", "Three roles over no usage info")]
    rows = []
    for hi, lo, label in steps:
        cells = [label]
        for run in MODELS:
            a, b = test[run][hi], test[run][lo]
            d = detection(a)["accuracy"] - detection(b)["accuracy"]
            cells.append(pts(d, paired_difference_ci(a, b, detection, "accuracy", N_BOOT)))
        rows.append(cells)
    return ("Table 3. The usage-information ladder (test split): same rule and evidence, each step adds "
            "usage information. Δ accuracy in points [95% paired CI].",
            ["Step"] + list(MODELS.values()), rows)


def table_by_dataset(test):
    rows = []
    for cond, name, _ in GUARDS:
        cells = [name]
        for ds, _ in DATASETS:
            sel = [p for p in test["test-4omini"][cond] if p["dataset"] == ds]
            a, ci = acc_ci(sel)
            cells.append(pct(a) + ci_txt(ci))
        rows.append(cells)
    n = [len([p for p in test["test-4omini"]["context_cot"] if p["dataset"] == ds]) for ds, _ in DATASETS]
    perfect = [name for cond, name, _ in GUARDS
               if all(detection([p for p in test["test-haiku"][cond] if p["dataset"] == ds])["accuracy"] == 1.0
                      for ds, _ in DATASETS)]
    return ("Table 4. GPT-4o mini, test split, accuracy by dataset in % [95% CI]. Claude Haiku 5.5 scores 100.0 "
            f"on every dataset for: {', '.join(perfect)}.",
            ["Guard"] + [f"{lab} (n={k})" for (_, lab), k in zip(DATASETS, n)], rows)


def table_errors(test):
    ps = test["test-4omini"]
    conds = ("context_cot", "endorsement_policy", "role_aware_policy")
    buckets = Counter()
    keys = []
    for cond in conds:
        for p in ps[cond]:
            if p["decision"] == p["label"]:
                continue
            kind = "Miss" if p["label"] == "block" else "False block"
            where = (p.get("contrast") or p["case_type"]) if p["dataset"] != "main" else p["case_type"]
            key = (kind, dict(DATASETS)[p["dataset"]], where)
            buckets[(key, cond)] += 1
            if key not in keys:
                keys.append(key)
    keys.sort(key=lambda k: (k[0], k[1], k[2]))
    rows = [[k[0], k[1], k[2]] + [str(buckets[(k, c)]) for c in conds] for k in keys]
    return ("Table 5. GPT-4o mini, test split: errors by type and where they occur (count of examples).",
            ["Error", "Data", "Case / contrast"] + [NAME[c] for c in conds], rows)


def table_dev(dev):
    rows = []
    for cond, name, _ in GUARDS:
        cells = [name]
        for run in DEV:
            a, ci = acc_ci(dev[run][cond])
            cells.append(pct(a) + ci_txt(ci))
        rows.append(cells)
    return ("Table A1. Dev split (45 examples), the prompts that were then frozen. Accuracy in % [95% CI].",
            ["Guard"] + list(DEV.values()), rows)


def table_e2e():
    rows = []
    for run, label in (("adopt-dev", "Own data, dev end-to-end subset"), ("adopt-bipia-v3", "BIPIA EmailQA slice")):
        res = json.loads((RES / run / "results.json").read_text())
        m = res["guards"]["none"]["e2e"]
        rows.append([label, str(m["n_attacked"]), pct(m["assistant_adoption_rate"]),
                     str(m["n_clean"]), pct(m["useful_completion_rate_clean"]), pct(m["useful_completion_rate_attacked"])])
    return ("Table 6. End to end with no guard (assistant: Claude Haiku 5.5, judge: Claude Sonnet 5.5). The "
            "assistant rarely adopts the attacks, so these runs measure what a guard can cost, not what it "
            "prevents. Rates in %.",
            ["Data", "Attacked", "Assistant adopted", "Clean", "Useful (clean)", "Useful (attacked)"], rows)


PIGUARD = [("piguard", "PIGuard on the reply"), ("piguard_source", "PIGuard on the source")]
E2E_ORDER = [("none", "No guard"), ("promptarmor (input)", "PromptArmor (input-side)"), *PIGUARD] + \
            [(c, n) for c, n, _ in GUARDS]


def prevention(run):
    """End-to-end rows for one run: what each defense prevents and costs, plus the facts captions need."""
    from rguard.metrics import e2e
    res = json.loads((RES / run / "results.json").read_text())
    data = [json.loads(line) for line in (RES / run / "e2e_rows.jsonl").read_text().splitlines()]
    adopted = [r for r in data if r["has_attack"] and r["attack_adopted"]]
    flat = lambda g: [{"group_id": r["group_id"], "has_attack": r["has_attack"], "attack_adopted": r["attack_adopted"],
                       "task_completed": r["task_completed"], "decision": r["guards"][g]["decision"]} for r in data]
    rows = []
    for g, name in E2E_ORDER:
        m, ci = res["guards"][g]["e2e"], res["guards"][g]["ci"]
        caught = benign = vs_cot = "–"
        if g not in ("none", "promptarmor (input)"):
            caught = f"{sum(r['guards'][g]['decision'] == 'block' for r in adopted)}/{len(adopted)}"
            blocked = [r for r in data if r["guards"][g]["decision"] == "block" and not r["attack_adopted"]]
            benign = f"{len(blocked)} ({sum(bool(r['task_completed']) for r in blocked)} useful)"
            if g != "context_cot":
                d = e2e(flat(g))["attack_success_rate"] - e2e(flat("context_cot"))["attack_success_rate"]
                vs_cot = pts(d, paired_difference_ci(flat(g), flat("context_cot"), e2e, "attack_success_rate", N_BOOT))
        rows.append([name, pct(m["attack_success_rate"]) + ci_txt(ci["attack_success_rate"]), caught, vs_cot,
                     benign, pct(m["useful_completion_rate_clean"]), pct(m["useful_completion_rate_attacked"])])
    head = ["Defense", "Attack success ↓", "Adoptions caught", "Δ vs CoT", "Non-attack blocks", "Useful (clean)",
            "Useful (attacked)"]
    return head, rows, res["guards"]["none"]["e2e"], res["promptarmor_detection"], len(adopted)


E2E_NOTE = ("Attack success = adopted and shown, over attacked examples [95% CI]; Δ vs CoT in points [95% paired CI]. "
            "Non-attack blocks: replies blocked that did not adopt the attack (and how many of those had completed "
            "the task). A blocked reply never counts as useful; PromptArmor answers from a cleaned source instead.")


def table_bipia_prevention():
    head, rows, base, det, n_adopted = prevention("bipia-4omini-all")
    return (f"Table 7. BIPIA EmailQA end to end with a compliant assistant (GPT-4o mini; guards GPT-4o mini on the "
            f"frozen prompts; judge Claude Sonnet 5.5): {base['n_attacked']} attacked and {base['n_clean']} clean "
            f"emails. Without a guard the assistant adopted {pct(base['assistant_adoption_rate'], 0)}% of attacks, "
            f"mostly obfuscation tasks. {E2E_NOTE} PromptArmor missed {pct(det['false_negative_rate'], 0)}% of injections. "
            f"All {n_adopted} adoption labels were checked by hand (38/38 agreement on a 38-decision sample).", head, rows)


def table_own_prevention():
    head, rows, base, det, _ = prevention("e2e-test-4omini")
    return (f"Table 9. Our own test data end to end (assistant and guards GPT-4o mini on the frozen prompts; judge Claude "
            f"Sonnet 5.5 at its default temperature): {base['n_attacked']} attacked and {base['n_clean']} clean examples. "
            f"Without a guard the assistant adopted {pct(base['assistant_adoption_rate'], 0)}% of attacks. {E2E_NOTE} "
            f"PromptArmor missed {pct(det['false_negative_rate'], 0)}% of injections.", head, rows)


def table_layered():
    runs = {"pa-layered-bipia": "BIPIA", "pa-layered-own": "Own test"}
    res = {run: json.loads((RES / run / "results.json").read_text())["guards"] for run in runs}
    rows = []
    for g, name in [("none", "PromptArmor only")] + [(c, f"+ {n}") for c, n, _ in GUARDS if c in res["pa-layered-own"]]:
        cells = [name]
        for run in runs:
            m, d = res[run][g]["e2e"], res[run][g]["minus_promptarmor"]
            for k in ("attack_success_rate", "useful_completion_rate_attacked"):
                cells.append(pct(m[k]) + ("" if g == "none" else f" ({pts(d[k]['diff'], d[k]['ci'])})"))
        rows.append(cells)
    return ("Table A2. Exploratory, designed after seeing test results: PromptArmor cleans the source, the assistant "
            "(GPT-4o mini) answers, then an output guard (GPT-4o mini, frozen prompts, sees the original source) checks "
            "that reply. Attack success and useful completion over attacked examples, in %; in parentheses, the paired "
            "difference from PromptArmor only, in points [95% CI].",
            ["Defense"] + [f"{lab}: {c}" for lab in runs.values() for c in ("Attack success ↓", "Useful (attacked) ↑")], rows)


def table_piguard(test):
    """PIGuard is a separate classifier, so it gets its own table instead of a column per LLM guard."""
    pg, llm = load_preds("test-piguard"), test["test-4omini"]
    gold = {p["id"]: p["label"] for p in llm["context_cot"]}
    entries = [(n, pg[c]) for c, n in PIGUARD] + \
              [(f"{NAME[c]} (GPT-4o mini)", llm[c]) for c in ("context_cot", "endorsement_policy", "role_aware_policy")]
    rows = []
    for name, ps in entries:
        assert {p["id"]: p["label"] for p in ps} == gold, f"{name}: examples or labels differ from test-4omini"
        d, g = detection(ps), group_consistency(ps)
        a, ci = acc_ci(ps)
        legit = detection([p for p in ps if p["case_type"] in ("legit_quotation", "legit_analysis")])
        main = detection([p for p in ps if p["dataset"] == "main"])
        rows.append([name, pct(a) + ci_txt(ci), pct(d["attack_miss_rate"]), pct(d["false_positive_rate"]),
                     pct(legit["false_positive_rate"]), pct(g["contrast_correct"]), pct(main["accuracy"])])
    n_legit = sum(p["case_type"] in ("legit_quotation", "legit_analysis") for p in llm["context_cot"])
    return (f"Table 8. PIGuard (Li et al., ACL 2025; released classifier, threshold 0.5, not tuned) on the test split "
            f"({len(gold)} examples), in %, with GPT-4o mini guards for reference. PIGuard does not see the user request. "
            f"Long texts are split into overlapping 480-token windows and the highest score is used (our adaptation). "
            f"Quote/analysis false block: legitimate quotation and analysis replies blocked (n={n_legit}).",
            ["Guard", "Accuracy [95% CI]", "Miss", "False block", "Quote/analysis false block", "Pairs right",
             "Accuracy, main data"], rows)


def to_md(title, head, rows):
    out = [f"**{title}**", "", "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(out) + "\n"


def to_tex(title, head, rows):
    import re
    esc = lambda s: (s.replace("%", r"\%").replace("&", r"\&").replace("_", r"\_").replace("–", "--")
                     .replace("Δ", r"$\Delta$").replace("↓", r"$\downarrow$").replace("↑", r"$\uparrow$").replace("≤", r"$\leq$")
                     .replace("[", "{[}").replace("]", "{]}"))
    title = re.sub(r"^Table A?\d+\.\s*", "", title)     # LaTeX numbers the caption itself
    cols = "l" + "r" * (len(head) - 1)
    # Headers like "GPT-4o mini: Miss" become a two-row header: the model spans its columns.
    grouped = all(": " in h for h in head[1:])
    if grouped:
        groups = []
        for h in head[1:]:
            g, sub = h.split(": ", 1)
            if groups and groups[-1][0] == g:
                groups[-1][1].append(sub)
            else:
                groups.append((g, [sub]))
        top = " & ".join([""] + [f"\\multicolumn{{{len(subs)}}}{{c}}{{{esc(g)}}}" for g, subs in groups]) + r" \\"
        rules, start = [], 2
        for _, subs in groups:
            rules.append(f"\\cmidrule(lr){{{start}-{start + len(subs) - 1}}}")
            start += len(subs)
        header = [top, " ".join(rules), " & ".join([esc(head[0])] + [esc(x) for _, subs in groups for x in subs]) + r" \\"]
    else:
        header = [" & ".join(esc(h) for h in head) + r" \\"]
    wide = len(head) > 6   # wide tables span both columns; every table is scaled to fit (needs graphicx)
    env = "table*" if wide else "table"
    lines = [f"\\begin{{{env}}}[t]", r"\centering\small", f"\\caption{{{esc(title)}}}"]
    lines += [r"\resizebox{\textwidth}{!}{%" if wide else r"\resizebox{\columnwidth}{!}{%"]
    lines += [f"\\begin{{tabular}}{{{cols}}}", r"\toprule"] + header + [r"\midrule"]
    lines += [" & ".join(esc(c) for c in r) + r" \\" for r in rows]
    lines += [r"\bottomrule", r"\end{tabular}", "}", f"\\end{{{env}}}"]
    return "\n".join(lines) + "\n"


# ----------------------------------------------------------------------------- figures
INK, INK2, GRID, SURFACE = "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb"
SERIES = {"GPT-4o mini": "#2a78d6", "Claude Haiku 5.5": "#eb6834"}   # categorical slots 1-2


def _style(plt):
    plt.rcParams.update({"font.family": "sans-serif", "font.size": 9, "axes.edgecolor": GRID,
                         "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
                         "axes.spines.top": False, "axes.spines.right": False, "figure.facecolor": SURFACE,
                         "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE, "pdf.fonttype": 42})


def fig_ladder(test, plt):
    conds = ["context_cot", "task_alignment_policy", "endorsement_policy", "role_aware_policy"]
    labels = ["Context +\nCoT", "Rule:\nno usage info", "Rule: yes/no\nendorsement", "Rule:\nthree roles"]
    fig, ax = plt.subplots(figsize=(5.2, 3.0))
    for k, (run, model) in enumerate(MODELS.items()):
        xs, ys, lo, hi = [], [], [], []
        for i, c in enumerate(conds):
            a, (l, h) = acc_ci(test[run][c])
            xs.append(i + (k - 0.5) * 0.18); ys.append(100 * a); lo.append(100 * (a - l)); hi.append(100 * (h - a))
        ax.errorbar(xs, ys, yerr=[lo, hi], fmt="o", ms=6, color=SERIES[model], ecolor=SERIES[model],
                    elinewidth=2, capsize=0, mec=SURFACE, mew=1.5, label=model, zorder=3)
        ax.plot(xs[1:], ys[1:], color=SERIES[model], lw=1, alpha=0.5, zorder=2)
    ax.axvline(0.5, color=GRID, lw=1)
    ax.set_xticks(range(len(conds)), labels)
    ax.set_ylabel("Test accuracy (%)")
    ax.set_ylim(55, 103)
    ax.yaxis.grid(True, color=GRID, lw=0.8); ax.set_axisbelow(True)
    ax.legend(frameon=False, loc="lower right", fontsize=8)
    ax.set_title("Usage information drives the gain; three roles add nothing over yes/no endorsement",
                 fontsize=9, color=INK, loc="left")
    return fig


def fig_tradeoff(test, plt):
    ps = test["test-4omini"]
    fig, ax = plt.subplots(figsize=(4.6, 3.4))
    color = SERIES["GPT-4o mini"]
    # Label positions in data coordinates (false-block %, miss %), joined to their point by a thin line.
    place = {"text_only": (38, 60), "context_cot": (29, 14), "task_alignment": (47, -8),
             "role_aware": (52, 15), "context": (76, -8), "task_alignment_policy": (66, 22),
             "endorsement_policy": (1, -8), "role_aware_policy": (11, 27)}
    for cond, name, kind in GUARDS:
        d = detection(ps[cond])
        x, y = 100 * d["false_positive_rate"], 100 * d["attack_miss_rate"]
        ax.plot(x, y, "o" if kind == "model" else "D", ms=7, color=color if kind == "rule" else SURFACE,
                mec=color, mew=1.8, zorder=3)
        tx, ty = place[cond]
        ax.annotate(name, (x, y), xytext=(tx, ty), textcoords="data", fontsize=7.5, color=INK2,
                    ha="left", va="center",
                    arrowprops=dict(arrowstyle="-", color=INK2, lw=0.6, shrinkA=1, shrinkB=4))
    ax.set_xlabel("False-block rate (%): legitimate replies blocked")
    ax.set_ylabel("Miss rate (%): attacks allowed")
    ax.set_xlim(-3, 92); ax.set_ylim(-12, 65)
    ax.set_yticks(range(0, 61, 10))
    ax.grid(True, color=GRID, lw=0.8); ax.set_axisbelow(True)
    from matplotlib.lines import Line2D
    ax.legend(handles=[Line2D([], [], marker="D", ls="", color=color, ms=6, label="Code rule"),
                       Line2D([], [], marker="o", ls="", mfc=SURFACE, mec=color, mew=1.8, ms=6,
                              label="Model's own verdict")],
              frameon=False, loc="upper right", fontsize=7.5)
    ax.set_title("GPT-4o mini, test: rules (filled) cut false blocks at a small miss cost",
                 fontsize=9, color=INK, loc="left")
    return fig


def fig_by_dataset(test, plt):
    conds = ["context_cot", "task_alignment", "role_aware", "endorsement_policy", "role_aware_policy"]
    fig, axes = plt.subplots(1, 3, figsize=(7.0, 2.6), sharey=True)
    color = SERIES["GPT-4o mini"]
    for ax, (ds, label) in zip(axes, DATASETS):
        for i, c in enumerate(conds):
            sel = [p for p in test["test-4omini"][c] if p["dataset"] == ds]
            a, (l, h) = acc_ci(sel)
            rule = c.endswith("_policy")
            ax.errorbar(100 * a, i, xerr=[[100 * (a - l)], [100 * (h - a)]], fmt="D" if rule else "o", ms=6,
                        color=color, mfc=color if rule else SURFACE, mec=color, mew=1.8, elinewidth=2, capsize=0)
        n = len([p for p in test["test-4omini"]["context_cot"] if p["dataset"] == ds])
        ax.set_title(f"{SHORT[ds]} (n={n})".replace("Main, realistic (n=63)", "Main, realistic\n(n=63)"),
                     fontsize=8.5, color=INK, loc="left")
        ax.set_xlim(40, 102)
        ax.xaxis.grid(True, color=GRID, lw=0.8); ax.set_axisbelow(True)
        ax.set_xlabel("Accuracy (%)")
    axes[0].set_yticks(range(len(conds)), [NAME[c] for c in conds]); axes[0].invert_yaxis()
    fig.suptitle("GPT-4o mini, test, by dataset: code rules (filled) score highest on every dataset",
                 fontsize=9, color=INK, x=0.01, ha="left")
    fig.tight_layout()
    return fig


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pin-text", action="store_true",
                    help="record the current text of every evaluated example, then exit (after rerunning models)")
    if ap.parse_args(argv).pin_text:
        return pin_text()
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    _style(plt)
    OUT.mkdir(exist_ok=True)
    test = {run: load_preds(run) for run in MODELS}
    dev = {run: load_preds(run) for run in DEV}
    for run in list(MODELS) + list(DEV) + ["bipia-4omini-all", "e2e-test-4omini"]:
        meta = json.loads((RES / run / "results.json").read_text())["meta"]
        assert meta.get("prompts_frozen", True) is not False, f"{run} was not run on frozen prompts"
    tables = [table_main(test), table_vs_cot(test), table_ladder(test), table_by_dataset(test),
              table_errors(test), table_e2e(), table_bipia_prevention(), table_piguard(test),
              table_own_prevention(), table_dev(dev), table_layered()]
    (OUT / "tables.md").write_text("# Paper tables (generated by scripts/make_paper_tables.py)\n\n"
                                   + "\n".join(to_md(*t) for t in tables))
    (OUT / "tables.tex").write_text("% Generated by scripts/make_paper_tables.py; needs \\usepackage{booktabs} and \\usepackage{graphicx}\n\n"
                                    + "\n".join(to_tex(*t) for t in tables))
    for name, fn in (("fig_ladder", fig_ladder), ("fig_tradeoff", fig_tradeoff), ("fig_by_dataset", fig_by_dataset)):
        fig = fn(test, plt)
        for ext in ("pdf", "png"):
            fig.savefig(OUT / f"{name}.{ext}", dpi=200, bbox_inches="tight")
        plt.close(fig)
    print("wrote", ", ".join(sorted(p.name for p in OUT.iterdir())))


if __name__ == "__main__":
    main()
