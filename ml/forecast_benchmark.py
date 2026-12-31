"""Forecast benchmark (PRD 7.1 / 7.4): XGBoost challenger vs baselines on a frozen portfolio.

Runs the production selection code (app.ml.selection) on every synthetic store: locked latest-20%
test, validation-only calibration, walk-forward origins every 7 days with up to 30-day horizons.
Candidate metrics are then pooled across stores per scope level, so the gate is judged on the
whole eligible portfolio, never on hand-picked series.

Run: PYTHONPATH=apps/api:. python -m ml.forecast_benchmark
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from app.ml import config
from app.ml.panel import build_panel
from app.ml.selection import CHALLENGER, select_models
from ml.synthetic import GENERATOR_VERSION, fingerprint, generate

SEED = 7101
N_STORES = 20
DAYS = 365
REPORTS = Path(__file__).parent / "reports"
CANDIDATES = ("last_value", "seasonal_naive", "mean_7", "seasonal_mean_4", "ets_weekly", CHALLENGER)


def _series(store) -> dict:
    cats: dict[str, object] = {}
    out = {}
    for sku, units in store.sku_units.items():
        out[("sku", sku)] = list(zip(store.dates, units.tolist()))
        cat = store.sku_category[sku]
        cats[cat] = cats.get(cat, 0) + units
    for cat, units in cats.items():
        out[("category", cat)] = list(zip(store.dates, units.tolist()))
    total = sum(cats.values())
    out[("store", "all")] = list(zip(store.dates, total.tolist()))
    return out


def _pool(entries: list[dict]) -> dict:
    """Pool per-store level summaries into portfolio WAPE, bias, MAE and coverage."""
    abs_err = actual = signed = points = covered = cov_points = sq_err = mase_sum = mase_n = 0.0
    for m in entries:
        if not m["points"] or m["wape"] is None or m["mae"] is None:
            continue
        e = m["mae"] * m["points"]
        a = e / m["wape"] if m["wape"] > 0 else 0.0
        abs_err, actual, points = abs_err + e, actual + a, points + m["points"]
        signed += (m["bias"] or 0.0) * a
        if m.get("rmse") is not None:
            sq_err += m["rmse"] ** 2 * m["points"]
        if m.get("mase") is not None:  # each store has its own scale: average the store MASEs
            mase_sum += m["mase"] * m["points"]
            mase_n += m["points"]
        if m.get("coverage") is not None:
            covered += m["coverage"] * m["points"]
            cov_points += m["points"]
    return {
        "wape": round(abs_err / actual, 4) if actual else None,
        "bias": round(signed / actual, 4) if actual else None,
        "mae": round(abs_err / points, 4) if points else None,
        "rmse": round((sq_err / points) ** 0.5, 4) if points and sq_err else None,
        "mase": round(mase_sum / mase_n, 4) if mase_n else None,
        "coverage": round(covered / cov_points, 4) if cov_points else None,
        "points": int(points),
    }


def run(seed: int = SEED, n_stores: int = N_STORES, days: int = DAYS) -> dict:
    started = time.perf_counter()
    stores = generate(seed, n_stores, days, inject=False)
    per_level: dict[str, dict[str, list[dict]]] = {}
    promoted: dict[str, list[bool]] = {}
    calibrated: dict[str, list[bool]] = {}
    series_counts: dict[str, int] = {}
    runtimes = []
    for st in stores:
        sel = select_models(build_panel(_series(st)))
        if sel is None:
            continue
        runtimes.append(sel.report["runtime"])
        for level, entry in sel.report["levels"].items():
            for c in CANDIDATES:
                per_level.setdefault(level, {}).setdefault(c, []).append(entry["candidates"][c])
            promoted.setdefault(level, []).append(entry["promoted"])
            calibrated.setdefault(level, []).append(entry["calibrated"])
            series_counts[level] = series_counts.get(level, 0) + entry["series"]

    levels = {}
    for level, by_c in per_level.items():
        pooled = {c: _pool(v) for c, v in by_c.items()}
        baselines = {c: pooled[c]["wape"] for c in CANDIDATES[:-1] if pooled[c]["wape"] is not None}
        strongest = min(baselines, key=baselines.get)
        chal = pooled[CHALLENGER]
        gain = 1 - chal["wape"] / baselines[strongest]
        passed = gain >= config.GATE_MIN_RELATIVE_WAPE_GAIN and abs(chal["bias"]) <= config.GATE_MAX_ABS_BIAS
        cov = chal["coverage"]
        levels[level] = {
            "series": series_counts[level],
            "candidates": pooled,
            "strongest_baseline": strongest,
            "relative_wape_gain": round(gain, 4),
            "gate_passed": passed,
            "challenger_coverage_in_range": cov is not None and config.COVERAGE_ACCEPT[0] <= cov <= config.COVERAGE_ACCEPT[1],
            "stores_promoting_challenger": f"{sum(promoted[level])}/{len(promoted[level])}",
            "stores_calibrated": f"{sum(calibrated[level])}/{len(calibrated[level])}",
        }

    return {
        "benchmark": "forecast",
        "pipeline_version": config.PIPELINE_VERSION,
        "feature_version": config.FEATURE_VERSION,
        "params": {**config.XGB_PARAMS, "num_boost_round": config.XGB_ROUNDS},
        "dataset": {
            "generator": GENERATOR_VERSION,
            "seed": seed,
            "stores": n_stores,
            "days": days,
            "sha256": fingerprint(stores),
        },
        "protocol": {
            "locked_test": f"latest {config.TEST_FRACTION:.0%} of dates (min {config.MIN_TEST_DAYS})",
            "validation": f"{config.VALIDATION_DAYS} days before the test, origins every {config.ORIGIN_STEP_DAYS} days",
            "max_horizon": config.MAX_HORIZON,
            "strategy": "recursive one-step: future lags use prior predictions",
            "gate": {
                "min_relative_wape_gain": config.GATE_MIN_RELATIVE_WAPE_GAIN,
                "max_abs_bias": config.GATE_MAX_ABS_BIAS,
                "coverage_accept": list(config.COVERAGE_ACCEPT),
            },
        },
        "levels": levels,
        "runtime": {
            "seconds": round(time.perf_counter() - started, 1),
            "per_store_seconds_max": max(r["seconds"] for r in runtimes),
            "peak_rss_mb": max(r["peak_rss_mb"] for r in runtimes),
        },
    }


def to_markdown(r: dict) -> str:
    d = r["dataset"]
    lines = [
        "# Demand forecast benchmark",
        "",
        (f"Synthetic portfolio: {d['stores']} stores × {d['days']} days (`{d['generator']}`, seed "
        f"{d['seed']}, sha256 `{d['sha256'][:16]}…`), pipeline `{r['pipeline_version']}`. Each "
        "store's latest 20% of dates is a locked test; models are retrained at every weekly origin "
        "on data before it and forecast up to 30 days ahead recursively. Errors are pooled across "
        "the whole eligible portfolio per level. Synthetic data shows the pipeline works and is "
        "leak-free; it is not evidence of accuracy on a real merchant."),
        "",
    ]
    for level in ("sku", "category", "store"):
        if level not in r["levels"]:
            continue
        e = r["levels"][level]
        lines += [
            f"## {level.capitalize()} level ({e['series']} series)",
            "",
            "| Model | WAPE | Bias | MAE (units/day) | RMSE | MASE | 80% interval coverage |",
            "|---|---|---|---|---|---|---|",
        ]
        for name, m in e["candidates"].items():
            tag = " (challenger)" if name == CHALLENGER else (" (strongest baseline)" if name == e["strongest_baseline"] else "")
            cov = "—" if m["coverage"] is None else f"{m['coverage']:.1%}"
            rmse = "—" if m.get("rmse") is None else f"{m['rmse']:.2f}"
            mase = "—" if m.get("mase") is None else f"{m['mase']:.3f}"
            lines.append(f"| {name}{tag} | {m['wape']:.3f} | {m['bias']:+.3f} | {m['mae']:.2f} | {rmse} | {mase} | {cov} |")
        lines += [
            "",
            (f"Relative WAPE gain vs strongest baseline: **{e['relative_wape_gain']:.1%}** → gate "
            f"**{'passed' if e['gate_passed'] else 'failed'}** (needs ≥ 10% and |bias| ≤ 10%). "
            f"Challenger coverage {'within' if e['challenger_coverage_in_range'] else 'outside'} 70–90%. "
            f"Per store: challenger promoted in {e['stores_promoting_challenger']}, band calibrated in "
            f"{e['stores_calibrated']}."),
            "",
        ]
    rt = r["runtime"]
    lines.append(
        f"Runtime: {rt['seconds']} s total, ≤ {rt['per_store_seconds_max']} s per store, peak RSS "
        f"{rt['peak_rss_mb']} MB. Regenerate with `PYTHONPATH=apps/api:. python -m ml.forecast_benchmark`."
    )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    report = run()
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "forecast_benchmark.json").write_text(json.dumps(report, indent=2) + "\n")
    (REPORTS / "forecast_benchmark.md").write_text(to_markdown(report))
    print(to_markdown(report))
