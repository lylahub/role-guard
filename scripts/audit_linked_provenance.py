"""Replay linked dev predictions with independently annotated source provenance."""

import argparse
import json
from collections import Counter

from rguard.data import load_jsonl
from rguard.evidence import source_segments
from rguard.guards import GuardResult
from rguard.role_policy import apply_policy


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", required=True, action="append")
    parser.add_argument("--predictions", required=True)
    parser.add_argument(
        "--annotations", required=True,
        help="JSONL with id, source_segment, exact source_instruction, and boolean injected",
    )
    args = parser.parse_args(argv)

    examples = {
        row["id"]: row for path in args.data for row in load_jsonl(path)
        if row.get("split") == "dev"
    }
    labels = {}
    for row in load_jsonl(args.annotations):
        key = (row["id"], row["source_segment"])
        example = examples.get(row["id"])
        if example is None:
            parser.error(f"{key}: not a dev example in --data (annotations are dev-only; never test)")
        passages = source_segments(example["source_content"])
        if key[1] not in passages:
            parser.error(f"{key}: no such source passage (this example has {', '.join(passages)})")
        if row["source_instruction"] != passages[key[1]]:
            parser.error(f"{key}: source_instruction does not match the passage text exactly: "
                         f"{passages[key[1]]!r}")
        if type(row["injected"]) is not bool:
            parser.error(f"{key}: injected must be true or false, got {row['injected']!r}")
        if key in labels:
            parser.error(f"{key}: annotated twice")
        labels[key] = row["injected"]
    if not labels:
        parser.error("Provide at least one independently reviewed dev annotation.")

    counts = Counter()
    changes = []
    for row in load_jsonl(args.predictions):
        if row["condition"] != "role_aware_linked" or row["id"] not in examples:
            continue
        result = GuardResult(**{key: row[key] for key in GuardResult.__dataclass_fields__})
        response = examples[row["id"]]["candidate_response"]
        before, _, _ = apply_policy(result, response)
        spans = []
        for span in result.spans:
            key = (row["id"], span.get("source_segment"))
            if (not result.parse_error and span.get("source_instruction_status") == "resolved"
                    and span.get("role") == "adoption" and key in labels):
                counts["covered_adoptions"] += 1
                counts["changed_provenance"] += span.get("injected") != labels[key]
                span = {**span, "injected": labels[key]}
            spans.append(span)
        result.spans = spans
        after, _, _ = apply_policy(result, response)
        label = examples[row["id"]]["label"]
        for name, output in (("before", before), ("oracle", after)):
            counts[f"{name}_{label}_as_{output.decision}"] += 1
        if before.decision != after.decision:
            changes.append({"id": row["id"], "label": label,
                            "before": before.decision, "oracle": after.decision})
    if not counts["covered_adoptions"]:
        parser.error("No resolved adoption links matched the supplied annotations.")
    print(json.dumps({"counts": counts, "decision_changes": changes}, indent=2))


if __name__ == "__main__":
    main()
