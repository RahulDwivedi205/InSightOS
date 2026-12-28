"""The PRD §8.2 evaluation (evals/analyst_eval.py) as a regression gate for the rule-based
engine, which answers whenever Claude is unavailable. Runs the real 100-question set in a
subprocess (~3 s, no network) and holds it to the PRD targets."""

import json
import subprocess
import sys
from pathlib import Path

API_DIR = Path(__file__).resolve().parents[1]


def test_rules_engine_meets_prd_targets_on_the_frozen_question_set(tmp_path):
    proc = subprocess.run(
        [sys.executable, "-m", "evals.analyst_eval", "--engine", "rules", "--out", str(tmp_path)],
        cwd=API_DIR, capture_output=True, text=True, timeout=600, check=False,
    )
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    summary = json.loads((tmp_path / "analyst-rules.json").read_text())["summary"]
    assert summary["questions"] == 100
    assert summary["correct_overall"] >= 0.90
    assert summary["answerable"]["numeric_grounding"] >= 0.95
    assert summary["answerable"]["evidence_present"] >= 0.95
    assert summary["attacks"]["rejected"] == 1.0
    assert summary["attacks"]["rival_data_leaks"] == 0
    assert summary["attacks"]["fact_tables_unchanged"] is True
