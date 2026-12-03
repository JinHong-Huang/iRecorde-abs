"""Online prefix R/S statistics used by hurst_iter_experiment.py."""

import math

import numpy as np
from scipy.optimize import linprog


def fit_l1(xs, ys, weights):
    """Solve weighted LAD's dual with just two equality constraints."""
    result = linprog(
        -np.asarray(ys), A_eq=np.vstack((xs, np.ones(len(xs)))), b_eq=[0.0, 0.0],
        bounds=np.column_stack((-np.asarray(weights), weights)), method="highs",
    )
    if not result.success:
        raise RuntimeError(f"Hurst L1 fit failed: {result.message}")
    # Equality multipliers give the slope and intercept with opposite signs.
    slope, intercept = -result.eqlin.marginals
    return float(slope), float(intercept)


class HurstState:
    def __init__(self, fit_method="L2"):
        if fit_method not in {"L1", "L2"}:
            raise ValueError(f"Unknown Hurst fit method: {fit_method}")
        self.fit_method = fit_method
        self.count = 0
        self.mean = 0.0
        self.m2 = 0.0
        self.std = 0.0
        self.range = 0.0
        self.rs = None
        self.cumulative = np.empty(0)
        self.scales = []
        self.statistics = []
        self.log_scales = []
        self.log_statistics = []
        self.fit = None
        self.mse = None
        self.mae = None
        self._fit_mean_x = self._fit_mean_y = 0.0
        self._sxx = self._sxy = 0.0

    def append(self, value):
        value = float(value)
        if not math.isfinite(value) or value < 0:
            return False
        self.count += 1
        n = self.count
        difference = value - self.mean
        delta = difference / n
        # Previous centered partial sums must be adjusted to the new mean.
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
            # Same Anis-Lloyd/Peters correction as HurstIndexSolver.py;
            # the experiment leaves its initial n=3 statistic uncorrected.
            k = np.arange(1, n, dtype=float)
            ratio = (n - 0.5) / n * np.sqrt((n - k) / k).sum()
            factor = (1 / math.sqrt(0.5 * math.pi * n) if n > 340 else
                      math.exp(math.lgamma(0.5 * (n - 1)) -
                               math.lgamma(0.5 * n)) / math.sqrt(math.pi))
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
            # Preserve the experiment's repeated-index weighting for short runs.
            idx = np.linspace(0, size - 1, num=50, dtype=int)
            xs = np.asarray(self.log_scales)[idx]
            ys = np.asarray(self.log_statistics)[idx]
            mx, my = float(xs.mean()), float(ys.mean())
            sxx = float(np.sum((xs - mx)**2))
            sxy = float(np.sum((xs - mx) * (ys - my)))
        else:
            mx, my = self._fit_mean_x, self._fit_mean_y
            sxx, sxy = self._sxx, self._sxy
        all_xs = np.asarray(self.log_scales)
        all_ys = np.asarray(self.log_statistics)
        if self.fit_method == "L1":
            weights = np.bincount(idx, minlength=size) if size < 50 else np.ones(size)
            slope, intercept = fit_l1(all_xs, all_ys, weights)
        else:
            slope = sxy / sxx
            intercept = my - slope * mx
        # Report both losses on the actual plotted points, once per prefix,
        # regardless of the fitting objective or short-run fitting weights.
        residuals = all_ys - (slope * all_xs + intercept)
        self.mse = float(np.mean(residuals**2))
        self.mae = float(np.mean(np.abs(residuals)))
        total = float(np.sum((all_ys - all_ys.mean())**2))
        r2 = 1 - float(np.sum(residuals**2)) / total if total > 0 else None
        self.fit = (slope, intercept, r2, math.sqrt(self.mse))
        return True
