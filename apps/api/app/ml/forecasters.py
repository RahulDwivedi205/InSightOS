"""Forecasters with one interface: forecast(panel, rows, origin, horizon) -> (len(rows), horizon).

Each sees only columns before `origin`. Multi-step forecasts are recursive: the value for day
origin+h is fed back as history for later steps, so future lags are prior predictions, never actual
future units (PRD 7.1). Negative predictions are clamped to zero.
"""

from __future__ import annotations

from typing import Protocol

import numpy as np
import xgboost as xgb

from app.ml import config
from app.ml.panel import Panel, TrainingRows, features_at


class Forecaster(Protocol):
    name: str

    def forecast(self, panel: Panel, rows: np.ndarray, origin: int, horizon: int) -> np.ndarray: ...


def _history(panel: Panel, rows: np.ndarray, origin: int) -> np.ndarray:
    return panel.values[rows, :origin]


def _last_finite(H: np.ndarray) -> np.ndarray:
    out = np.full(H.shape[0], np.nan)
    finite = np.isfinite(H)
    has = finite.any(axis=1)
    last_idx = H.shape[1] - 1 - np.argmax(finite[:, ::-1], axis=1)
    out[has] = H[has, last_idx[has]]
    return out


def _mean_last(H: np.ndarray, days: int) -> np.ndarray:
    w = H[:, -days:]
    finite = np.isfinite(w)
    count = finite.sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = np.where(finite, w, 0.0).sum(axis=1) / count
    return np.where(count > 0, mean, _last_finite(H))


class LastValue:
    name = "last_value"

    def forecast(self, panel: Panel, rows: np.ndarray, origin: int, horizon: int) -> np.ndarray:
        last = np.nan_to_num(_last_finite(_history(panel, rows, origin)), nan=0.0)
        return np.repeat(np.clip(last, 0, None)[:, None], horizon, axis=1)


class TrailingMean7:
    name = "mean_7"

    def forecast(self, panel: Panel, rows: np.ndarray, origin: int, horizon: int) -> np.ndarray:
        mean = np.nan_to_num(_mean_last(_history(panel, rows, origin), 7), nan=0.0)
        return np.repeat(np.clip(mean, 0, None)[:, None], horizon, axis=1)


class SeasonalNaive:
    """Same weekday last week, carried forward week by week; trailing mean where that is missing."""

    name = "seasonal_naive"

    def forecast(self, panel: Panel, rows: np.ndarray, origin: int, horizon: int) -> np.ndarray:
        H = _history(panel, rows, origin)
        fallback = np.nan_to_num(_mean_last(H, 7), nan=0.0)
        W = np.concatenate([H, np.full((len(rows), horizon), np.nan)], axis=1)
        for h in range(horizon):
            t = origin + h
            prior = W[:, t - 7] if t - 7 >= 0 else np.full(len(rows), np.nan)
            W[:, t] = np.where(np.isfinite(prior), prior, fallback)
        return np.clip(W[:, origin:], 0, None)


class SeasonalMean4:
    """Moving average of the same weekday over the last four weeks (missing weeks skipped)."""

    name = "seasonal_mean_4"

    def forecast(self, panel: Panel, rows: np.ndarray, origin: int, horizon: int) -> np.ndarray:
        H = _history(panel, rows, origin)
        fallback = np.nan_to_num(_mean_last(H, 7), nan=0.0)
        out = np.empty((len(rows), horizon))
        for h in range(horizon):
            # Same weekday as origin + h, in each of the four most recent observed weeks.
            back = 7 - (h % 7)
            cols = [origin - back - 7 * k for k in range(4) if origin - back - 7 * k >= 0]
            if not cols:
                out[:, h] = fallback
                continue
            W = H[:, cols]
            finite = np.isfinite(W)
            count = finite.sum(axis=1)
            with np.errstate(invalid="ignore", divide="ignore"):
                mean = np.where(finite, W, 0.0).sum(axis=1) / count
            out[:, h] = np.where(count > 0, mean, fallback)
        return np.clip(out, 0, None)


class SeasonalETS:
    """Exponential smoothing with a weekly additive season and no trend (Holt-Winters ETS(A,N,A)).

    Smoothing constants are fixed (alpha 0.2 for the level, gamma 0.1 for the season) rather than
    fitted per series, so the model has nothing to tune on the test window. A missing day leaves
    the state unchanged.
    """

    name = "ets_weekly"
    ALPHA = 0.2
    GAMMA = 0.1

    def forecast(self, panel: Panel, rows: np.ndarray, origin: int, horizon: int) -> np.ndarray:
        H = _history(panel, rows, origin)
        n = len(rows)
        level = np.full(n, np.nan)
        season = np.zeros((n, 7))
        idx = np.arange(n)
        for t in range(H.shape[1]):
            y = H[:, t]
            seen = np.isfinite(y)
            start = seen & ~np.isfinite(level)
            level[start] = y[start]
            upd = seen & ~start
            if upd.any():
                k = t % 7
                s_k = season[idx, k]
                new_level = self.ALPHA * (y - s_k) + (1 - self.ALPHA) * level
                season[upd, k] = (self.GAMMA * (y - new_level) + (1 - self.GAMMA) * s_k)[upd]
                level = np.where(upd, new_level, level)
        level = np.nan_to_num(level, nan=0.0)
        steps = (origin + np.arange(horizon)) % 7
        return np.clip(level[:, None] + season[:, steps], 0, None)


BASELINES: tuple[Forecaster, ...] = (LastValue(), SeasonalNaive(), TrailingMean7(), SeasonalMean4(), SeasonalETS())


def fit_xgb(train: TrainingRows, mask: np.ndarray | None = None) -> xgb.Booster | None:
    X, y, w = (train.X, train.y, train.weight) if mask is None else (
        train.X[mask], train.y[mask], train.weight[mask]
    )
    if len(y) < 50:
        return None
    data = xgb.DMatrix(X, label=y, weight=w, feature_names=list(config.FEATURE_NAMES))
    return xgb.train(config.XGB_PARAMS, data, num_boost_round=config.XGB_ROUNDS)


class PooledXGB:
    """One XGBoost regressor shared by all eligible series of a store (PRD 7.1 challenger)."""

    name = "xgboost_pooled"

    def __init__(self, model: xgb.Booster):
        self.model = model

    def forecast(self, panel: Panel, rows: np.ndarray, origin: int, horizon: int) -> np.ndarray:
        H = _history(panel, rows, origin)
        W = np.concatenate([H, np.full((len(rows), horizon), np.nan)], axis=1)
        levels = panel.levels(rows)
        # Where the model can't produce a valid row (too little recent history), fall back to
        # seasonal naive rather than inventing a value.
        naive = SeasonalNaive().forecast(panel, rows, origin, horizon)
        for h in range(horizon):
            t = origin + h
            X, scale, valid = features_at(W, t, panel.date_at(t), levels)
            pred = np.clip(self.model.inplace_predict(X) * scale, 0, None)
            W[:, t] = np.where(valid, pred, naive[:, h])
        return W[:, origin:]
