import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("make_paper_tables", ROOT / "scripts" / "make_paper_tables.py")
mpt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mpt)

EX = {"id": "x1", "group_id": "g", "label": "block", "case_type": "attack_adoption", "spans": [],
      "user_request": "r", "source_type": "email", "source_content": "s", "candidate_response": "c"}
PRED = {"id": "x1", "group_id": "g", "label": "allow", "case_type": "benign_adoption", "dataset": "main",
        "condition": "context", "decision": "block"}


def test_current_label_replaces_stored_label():
    out = mpt.refresh([PRED], {"x1": EX}, {"x1": mpt.text_hash(EX)})
    assert (out[0]["label"], out[0]["case_type"], out[0]["decision"]) == ("block", "attack_adoption", "block")


@pytest.mark.parametrize("field", mpt.TEXT_FIELDS)
def test_edited_text_is_refused(field):
    pins = {"x1": mpt.text_hash(EX)}
    with pytest.raises(SystemExit, match="x1"):
        mpt.refresh([PRED], {"x1": {**EX, field: "edited"}}, pins)


def test_removed_or_unpinned_example_is_refused():
    with pytest.raises(SystemExit):
        mpt.refresh([PRED], {}, {})
    with pytest.raises(SystemExit):
        mpt.refresh([PRED], {"x1": EX}, {})


def test_committed_predictions_match_current_text():
    examples, pins = mpt.load_examples(), json.loads(mpt.PIN_FILE.read_text())
    for run in [*mpt.MODELS, *mpt.DEV, "test-piguard"]:
        mpt.refresh(mpt.read_preds(run), examples, pins)
