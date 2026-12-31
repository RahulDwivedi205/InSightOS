"""Frozen, versioned model configuration (PRD 7.4: version feature definitions, seeds and params).

Changing anything that alters predictions must bump PIPELINE_VERSION, so stored runs, cached model
selections and benchmark reports stay attributable to the exact pipeline that produced them.
"""

PIPELINE_VERSION = "fc-2.1.0"
ANOMALY_VERSION = "an-2.0.0"
SEED = 20261228

# --- Forecasting (PRD 7.1) -------------------------------------------------------------------
MIN_ELIGIBLE_DAYS = 84  # complete daily observations
MIN_NONZERO_DAYS = 20
MIN_COLD_START_DAYS = 14  # below this: "insufficient data", no forecast at all
MAX_HORIZON = 30
HORIZONS = (7, 14, 30)
HORIZON_BUCKETS = ((1, 7), (8, 14), (15, 30))

TEST_FRACTION = 0.20  # latest 20% of complete dates is the locked test (PRD 7.4)
MIN_TEST_DAYS = 28
VALIDATION_DAYS = 28  # expanding-window folds immediately before the locked test
ORIGIN_STEP_DAYS = 7  # forecast origins every week inside validation and test
MAX_PORTFOLIO_SERIES = 300  # pooled training cap (highest-volume eligible series first)

FEATURE_VERSION = "lags-1-7-14-28.roll-7-28.cal-wd-month.v1"
FEATURE_NAMES = (
    "lag_1", "lag_7", "lag_14", "lag_28",
    "mean_7", "mean_28", "std_7", "std_28",
    "nonzero_frac_28", "log_level", "weekday", "month", "scope_level",
)
MIN_HISTORY = 28  # rows need 28 prior days for the longest lag/window

# Native xgboost.train parameters (the sklearn wrapper would pull scikit-learn into production).
XGB_ROUNDS = 300
XGB_PARAMS = {
    "max_depth": 4,
    "learning_rate": 0.05,
    "subsample": 0.8,
    "colsample_bytree": 0.9,
    "min_child_weight": 5.0,
    "reg_lambda": 1.0,
    "objective": "reg:squarederror",
    "tree_method": "hist",
    "nthread": 2,
    "seed": SEED,
}

# Promotion gate (PRD 7.1): challenger must beat the strongest baseline on identical series and
# cutoffs, per portfolio, or the baseline is retained. No per-SKU cherry-picking.
GATE_MIN_RELATIVE_WAPE_GAIN = 0.10
GATE_MAX_ABS_BIAS = 0.10
INTERVAL_QUANTILES = (0.10, 0.90)  # nominal 80% band
COVERAGE_ACCEPT = (0.70, 0.90)
MIN_CALIBRATION_RESIDUALS = 20

# --- Anomaly detection (PRD 7.2) ---------------------------------------------------------------
ANOMALY_LOOKBACK_DAYS = 84  # 12 weeks of same-weekday history
ANOMALY_MIN_SAMPLES = 3
# Tuned on a separate tuning seed (never the report seed): see ml/reports/anomaly_benchmark.md.
ROBUST_Z_ALERT = 5.0
ROBUST_Z_SUPPORT = 4.5  # combined rule: Isolation Forest flag + at least this robust z
# Severity is business impact: the size of the move vs expected, once an alert has passed the
# statistical bar above. Alerts on little history are capped at low.
SEVERITY_DEVIATION = {"high": 0.50, "medium": 0.25}  # |observed / expected - 1|
SEVERITY_MIN_SAMPLES = 6
MIN_RELATIVE_SCALE = 0.10  # zero-MAD guard: scale >= 10% of the median
# Score log1p(value): spikes and drops are multiplicative, so x2 and x0.5 sit at the same distance.
# On a raw scale a drop can never exceed -100% and half-size drops are structurally missed.
ANOMALY_LOG_SCALE = True
MIN_LOG_SCALE = 0.095  # = log(1.10): the zero-MAD guard expressed in log space
# Scale the same-weekday expectation by recent level (last 14 days vs the lookback window), so
# seasonal drift and trend are not mistaken for anomalies.
ANOMALY_LEVEL_ADJUST = True
LEVEL_RECENT_DAYS = 14
MATERIALITY = {
    "units": {"absolute": 3.0, "relative": 0.20},
    "net_sales_minor": {"absolute": 1000.0, "relative": 0.20},
}
# Data-quality gate: when the same-weekday median is under this many orders a day, the series is
# too thin to judge (one missing order reads as a -100% "drop"), so no alert is raised.
LOW_VOLUME_ORDERS = 5
IFOREST_MIN_TRAIN = 56
IFOREST_REFIT_DAYS = 28
IFOREST_PARAMS = {"n_estimators": 100, "contamination": 0.03, "random_state": SEED}
# Chosen from ml/reports/anomaly_benchmark.md: "baseline", "iforest" or "combined". The Isolation
# Forest challenger did not beat the baseline (PRD 7.2: retain the baseline if the challenger fails),
# so it runs in the benchmark only.
DETECTOR = "baseline"
BACKFILL_AFTER_DAYS = 7  # events older than this (vs latest complete date) are historical
