# Anomaly detection benchmark

Synthetic holdout: 20 stores × 365 days (`synthetic-1.0.0`, seed 7202, sha256 `81c70bde2781b71c…`). Labeled spikes/drops are injected into the latest 20% of days only; unlabeled promotions are left in as realistic noise. Synthetic results are a sanity gate, not evidence of real-world alert quality (PRD 7.2).

| Detector | Precision | Recall | F1 | False alerts / store / week | Mean time to detect (days) |
|---|---|---|---|---|---|
| baseline (deployed) | 0.773 | 0.816 | 0.794 | 0.163 | 0.01 |
| iforest | 0.192 | 0.854 | 0.313 | 2.632 | 0.0 |
| combined | 0.674 | 0.825 | 0.742 | 0.273 | 0.01 |

Targets: F1 ≥ 0.8, ≤ 2.0 false alerts per store per week.
Deployed detector `baseline`: **does not meet** the synthetic targets.
Best F1 on this benchmark: `baseline`.

Events: 103 (84 detected by the deployed detector); recall by kind: {'spike': 0.7551, 'drop': 0.8704}.

Of the deployed detector's 34 false alerts, 4 fall on unlabeled promotion days: real unusual sales the generator deliberately leaves unlabeled. They count against precision here; a merchant would annotate them (PRD 7.2: seek merchant annotations).

Runtime: 120.9 s. Regenerate with `PYTHONPATH=apps/api:. python -m ml.anomaly_benchmark`.
