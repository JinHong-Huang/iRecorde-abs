from __future__ import annotations

import math
from typing import Any, Optional

import numpy as np


def fit_l1(
    xs: np.ndarray | list[float],
    ys: np.ndarray | list[float],
    weights: np.ndarray | list[float],
) -> tuple[float, float]:
    """Fit weighted L1 (LAD) line; uses SciPy highs if available else pure-NumPy IRLS."""
    x_arr = np.asarray(xs, dtype=np.float64)
    y_arr = np.asarray(ys, dtype=np.float64)
    w_arr = np.asarray(weights, dtype=np.float64)

    try:
        from scipy.optimize import linprog

        result = linprog(
            -y_arr,
            A_eq=np.vstack((x_arr, np.ones(len(x_arr)))),
            b_eq=[0.0, 0.0],
            bounds=np.column_stack((-w_arr, w_arr)),
            method="highs",
        )
        if result.success:
            slope, intercept = -result.eqlin.marginals
            return float(slope), float(intercept)
    except ImportError:
        pass

    # Pure-NumPy weighted IRLS for L1 linear regression
    eps = 1e-9
    sw = w_arr.copy()
    slope = 0.0
    intercept = float(np.mean(y_arr)) if len(y_arr) else 0.0
    for _ in range(40):
        w_sum = float(np.sum(sw))
        if w_sum <= 0:
            break
        mx = float(np.sum(sw * x_arr) / w_sum)
        my = float(np.sum(sw * y_arr) / w_sum)
        dx = x_arr - mx
        dy = y_arr - my
        sxx = float(np.sum(sw * dx * dx))
        if sxx <= 1e-15:
            next_slope = 0.0
        else:
            next_slope = float(np.sum(sw * dx * dy) / sxx)
        next_intercept = my - next_slope * mx
        if abs(next_slope - slope) < 1e-10 and abs(next_intercept - intercept) < 1e-10:
            slope, intercept = next_slope, next_intercept
            break
        slope, intercept = next_slope, next_intercept
        resid = np.abs(y_arr - (slope * x_arr + intercept))
        sw = w_arr / np.maximum(resid, eps)
    return float(slope), float(intercept)


class HurstState:
    """Online prefix Anis-Lloyd/Peters R/S estimator matching PsychoPy4TCIPA."""

    def __init__(self, fit_method: str = "L2") -> None:
        if fit_method not in {"L1", "L2"}:
            raise ValueError(f"Unknown Hurst fit method: {fit_method}")
        self.fit_method = fit_method
        self.count = 0
        self.mean = 0.0
        self.m2 = 0.0
        self.std = 0.0
        self.range = 0.0
        self.rs: Optional[float] = None
        self.cumulative = np.empty(0, dtype=np.float64)
        self.scales: list[int] = []
        self.statistics: list[float] = []
        self.log_scales: list[float] = []
        self.log_statistics: list[float] = []
        self.fit: Optional[tuple[float, float, Optional[float], float]] = None
        self.mse: Optional[float] = None
        self.mae: Optional[float] = None
        self._fit_mean_x = 0.0
        self._fit_mean_y = 0.0
        self._sxx = 0.0
        self._sxy = 0.0

    def append(self, value: float) -> bool:
        value = float(value)
        if not math.isfinite(value) or value < 0:
            return False
        self.count += 1
        n = self.count
        difference = value - self.mean
        delta = difference / n
        self.cumulative -= delta * np.arange(1, n)
        self.cumulative = np.append(self.cumulative, 0.0)
        self.mean += delta
        self.m2 += difference * (value - self.mean)
        self.std = math.sqrt(max(0.0, self.m2 / (n - 1))) if n > 1 else 0.0
        self.range = float(np.ptp(self.cumulative))
        self.rs = None
        if n < 3 or self.std == 0:
            return True
        self.rs = self.range / self.std
        if n > 3:
            k = np.arange(1, n, dtype=float)
            ratio = (n - 0.5) / n * np.sqrt((n - k) / k).sum()
            factor = (
                1.0 / math.sqrt(0.5 * math.pi * n)
                if n > 340
                else math.exp(math.lgamma(0.5 * (n - 1)) - math.lgamma(0.5 * n))
                / math.sqrt(math.pi)
            )
            self.rs += math.sqrt(0.5 * math.pi * n) - factor * ratio
        if not math.isfinite(self.rs) or self.rs <= 0:
            return True
        self.scales.append(n)
        self.statistics.append(self.rs)
        x, y = math.log10(n), math.log10(self.rs)
        self.log_scales.append(x)
        self.log_statistics.append(y)
        size = len(self.scales)
        dx, dy = x - self._fit_mean_x, y - self._fit_mean_y
        self._fit_mean_x += dx / size
        self._fit_mean_y += dy / size
        self._sxx += dx * (x - self._fit_mean_x)
        self._sxy += dx * (y - self._fit_mean_y)
        if size < 2:
            return True
        if size < 50:
            idx = np.linspace(0, size - 1, num=50, dtype=int)
            xs = np.asarray(self.log_scales)[idx]
            ys = np.asarray(self.log_statistics)[idx]
            mx, my = float(xs.mean()), float(ys.mean())
            sxx = float(np.sum((xs - mx) ** 2))
            sxy = float(np.sum((xs - mx) * (ys - my)))
        else:
            idx = None
            mx, my = self._fit_mean_x, self._fit_mean_y
            sxx, sxy = self._sxx, self._sxy
        all_xs = np.asarray(self.log_scales)
        all_ys = np.asarray(self.log_statistics)
        if self.fit_method == "L1":
            weights = (
                np.bincount(idx, minlength=size) if idx is not None else np.ones(size)
            )
            slope, intercept = fit_l1(all_xs, all_ys, weights)
        else:
            slope = sxy / sxx if sxx > 0 else 0.0
            intercept = my - slope * mx
        residuals = all_ys - (slope * all_xs + intercept)
        self.mse = float(np.mean(residuals**2))
        self.mae = float(np.mean(np.abs(residuals)))
        total = float(np.sum((all_ys - all_ys.mean()) ** 2))
        r2 = 1.0 - float(np.sum(residuals**2)) / total if total > 0 else None
        self.fit = (float(slope), float(intercept), r2, math.sqrt(self.mse))
        return True

    def snapshot(self) -> dict[str, Any]:
        fit_dict: Optional[dict[str, Optional[float]]] = None
        if self.fit is not None:
            slope, intercept, r2, rmse = self.fit
            fit_dict = {
                "slope": round(slope, 6),
                "intercept": round(intercept, 6),
                "r2": round(r2, 6) if r2 is not None else None,
                "rmse": round(rmse, 6),
            }
        return {
            "fit_method": self.fit_method,
            "count": self.count,
            "points": len(self.scales),
            "mean": round(self.mean, 6),
            "std": round(self.std, 6),
            "range": round(self.range, 6),
            "rs": round(self.rs, 6) if self.rs is not None else None,
            "fit": fit_dict,
            "mse": round(self.mse, 6) if self.mse is not None else None,
            "mae": round(self.mae, 6) if self.mae is not None else None,
            "log_scales": [round(v, 5) for v in self.log_scales],
            "log_statistics": [round(v, 5) for v in self.log_statistics],
        }
