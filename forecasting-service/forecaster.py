"""
forecasting-service/forecaster.py
===================================
Core forecasting logic for the Cost/Carbon-Aware Kubernetes Autoscaler.

Purpose:
  Predict near-future workload demand (e.g., request rate) N minutes ahead
  using Simple Exponential Smoothing (SES) from statsmodels. SES was chosen
  because it is interpretable, requires no training data beyond a short history
  window, and performs well for short-horizon forecasts without seasonal patterns.

Key inputs/outputs:
  - Input: list of (timestamp, value) observations (float pairs)
  - Output: ForecastResult with predicted value, confidence interval, MAE/RMSE
            if evaluation data provided, and data_source label

Non-obvious logic:
  - When fewer than MIN_HISTORY_POINTS samples are available, falls back to
    returning the mean of available samples (or 0.0 if no data at all).
    This ensures the controller always gets a valid number even on startup.
  - SES alpha parameter (smoothing factor) is auto-optimized by statsmodels.
  - The confidence interval is estimated as ±1.96 * residual std from in-sample
    fit (approximate 95% CI assuming Gaussian residuals).
"""

import math
from dataclasses import dataclass

try:
    from statsmodels.tsa.holtwinters import SimpleExpSmoothing
    STATSMODELS_AVAILABLE = True
except ImportError:
    STATSMODELS_AVAILABLE = False

# Minimum number of data points required for SES fitting.
# Below this threshold the fallback (mean) is used.
MIN_HISTORY_POINTS = 5


@dataclass
class ForecastResult:
    """Result of a single forecast call."""
    predicted_value: float
    lower_bound: float
    upper_bound: float
    data_points_used: int
    method: str  # "ses" | "mean_fallback" | "zero_fallback"
    data_source: str = "prometheus"
    mae: float | None = None   # Set when evaluate=True
    rmse: float | None = None  # Set when evaluate=True
    warning: str | None = None


def forecast(
    observations: list[float],
    horizon_steps: int = 1,
    evaluate: bool = False,
    holdout_fraction: float = 0.2,
) -> ForecastResult:
    """
    Produce a point forecast for `horizon_steps` steps ahead.

    Parameters
    ----------
    observations:
        Ordered list of numeric values (e.g., request-rate samples).
        Each sample is assumed to be equally spaced in time.
    horizon_steps:
        Number of steps ahead to forecast (default 1 step = 1 scrape interval).
    evaluate:
        If True, hold out the last `holdout_fraction` of data, fit on the
        remainder, and compute MAE/RMSE on the held-out portion.
    holdout_fraction:
        Fraction of data to use as evaluation hold-out (only used when
        evaluate=True). Clamped to [0.1, 0.5].

    Returns
    -------
    ForecastResult
    """
    n = len(observations)

    # ── Zero/empty fallback ──────────────────────────────────────────────────
    if n == 0:
        return ForecastResult(
            predicted_value=0.0,
            lower_bound=0.0,
            upper_bound=0.0,
            data_points_used=0,
            method="zero_fallback",
            warning="No observations provided; returning 0.0",
        )

    # ── Mean fallback (insufficient history for SES) ─────────────────────────
    if n < MIN_HISTORY_POINTS or not STATSMODELS_AVAILABLE:
        mean_val = sum(observations) / n
        std_val = _std(observations, mean_val)
        reason = (
            "insufficient history"
            if n < MIN_HISTORY_POINTS
            else "statsmodels not available"
        )
        return ForecastResult(
            predicted_value=mean_val,
            lower_bound=max(0.0, mean_val - 1.96 * std_val),
            upper_bound=mean_val + 1.96 * std_val,
            data_points_used=n,
            method="mean_fallback",
            warning=f"Using mean fallback ({reason}); need >= {MIN_HISTORY_POINTS} points for SES",
        )

    # ── Simple Exponential Smoothing ─────────────────────────────────────────
    mae: float | None = None
    rmse: float | None = None

    if evaluate and n >= 10:
        holdout_fraction = max(0.1, min(0.5, holdout_fraction))
        split = max(MIN_HISTORY_POINTS, int(n * (1 - holdout_fraction)))
        train_obs = observations[:split]
        test_obs = observations[split:]
        mae, rmse = _evaluate_ses(train_obs, test_obs)

    try:
        model = SimpleExpSmoothing(observations, initialization_method="estimated")
        fit = model.fit(optimized=True)
        # Multi-step forecast: use forecast() for horizon > 1
        predicted = float(fit.forecast(horizon_steps)[-1])

        # Confidence interval from residual std
        residuals = list(fit.resid)
        res_std = _std(residuals, 0.0)
        ci_half = 1.96 * res_std * math.sqrt(horizon_steps)

        return ForecastResult(
            predicted_value=max(0.0, predicted),
            lower_bound=max(0.0, predicted - ci_half),
            upper_bound=predicted + ci_half,
            data_points_used=n,
            method="ses",
            mae=mae,
            rmse=rmse,
        )
    except Exception as exc:  # noqa: BLE001
        # Graceful fallback if SES fitting fails (e.g., constant series)
        mean_val = sum(observations) / n
        return ForecastResult(
            predicted_value=mean_val,
            lower_bound=max(0.0, mean_val * 0.8),
            upper_bound=mean_val * 1.2,
            data_points_used=n,
            method="mean_fallback",
            warning=f"SES fitting failed ({exc}); using mean fallback",
        )


def _std(values: list[float], mean: float) -> float:
    """Population standard deviation."""
    if len(values) < 2:
        return 0.0
    variance = sum((v - mean) ** 2 for v in values) / len(values)
    return math.sqrt(variance)


def _evaluate_ses(train: list[float], test: list[float]) -> tuple[float, float]:
    """
    Fit SES on `train`, forecast one step at a time for each point in `test`,
    and return (MAE, RMSE).

    Uses a rolling one-step-ahead approach: after each prediction the model
    is NOT updated (simple holdout evaluation).
    """
    model = SimpleExpSmoothing(train, initialization_method="estimated")
    fit = model.fit(optimized=True)
    n_test = len(test)
    forecasts = [float(fit.forecast(i + 1)[-1]) for i in range(n_test)]

    errors = [abs(forecasts[i] - test[i]) for i in range(n_test)]
    mae = sum(errors) / n_test
    rmse = math.sqrt(sum(e**2 for e in errors) / n_test)
    return mae, rmse


def compute_accuracy(
    actuals: list[float],
    predictions: list[float],
) -> dict[str, float]:
    """
    Compute MAE and RMSE given parallel lists of actuals and predictions.
    Useful for offline accuracy evaluation scripts.
    """
    if len(actuals) != len(predictions) or len(actuals) == 0:
        raise ValueError("actuals and predictions must be non-empty and same length")
    n = len(actuals)
    errors = [abs(a - p) for a, p in zip(actuals, predictions, strict=False)]
    sq_errors = [(a - p) ** 2 for a, p in zip(actuals, predictions, strict=False)]
    return {
        "mae": sum(errors) / n,
        "rmse": math.sqrt(sum(sq_errors) / n),
        "n": float(n),
        "mean_actual": sum(actuals) / n,
        "mean_predicted": sum(predictions) / n,
    }
