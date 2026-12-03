from __future__ import annotations

import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

import scienceplots
plt.style.use(['science', 'ieee'])

from fgn import fgn


ROOT = Path(__file__).resolve().parents[1]
FIGURE_DIR = ROOT / "figures"
RESULT_DIR = Path(__file__).resolve().parent / "results"

VALIDATION_H = 0.70
SERIES_LENGTH = 10000
INITIAL_LENGTH = 3
HURST_VALUES = [0.50, 0.60, 0.70, 0.80, 0.90]
MONTE_CARLO_TRIALS = 40
RANDOM_SEED = 20260312

ERS = np.load("code/ERS.npy")
ERS_AL = np.load("code/ERS_AL.npy") 

def mean_iter(mean_prev: float, x_new: float, n: int) -> float:
    return ((n - 1) * mean_prev + x_new) / n


def std_iter(std_prev: float, mean_prev: float, x_new: float, n: int, ddof: int = 0) -> float:
    t = n - ddof
    return np.sqrt(((t - 1) * std_prev**2 + (n - 1) * (x_new - mean_prev) ** 2 / n) / t)


def fit_curve(scales: np.ndarray, statistics: np.ndarray) -> tuple[float, float]:
    idx = np.linspace(0, len(scales) - 1, num=max(50, len(scales)), dtype=int)
    x = np.log10(np.asarray(scales[idx], dtype=float))
    y = np.log10(np.asarray(statistics[idx], dtype=float))
    A = np.vstack([x, np.ones_like(x)]).T
    slope, intercept = np.linalg.lstsq(A, y, rcond=None)[0]
    return float(slope), float(intercept)


def iterative_prefix_statistics(x: np.ndarray, n0: int = INITIAL_LENGTH) -> dict[str, np.ndarray]:
    n = len(x)
    mean_value = float(np.mean(x[:n0]))
    centered = x[:n0] - mean_value
    cumulative = np.zeros(n, dtype=float)
    cumulative[:n0] = np.cumsum(centered)
    std_value = float(np.std(x[:n0], ddof=1))
    range_value = float(np.max(cumulative[:n0]) - np.min(cumulative[:n0]))

    scales = [n0]
    means = [mean_value]
    stds = [std_value]
    ranges = [range_value]
    rs_values = [range_value / std_value]

    for idx in range(n0, n):
        delta = (float(x[idx]) - mean_value) / (idx + 1)
        cumulative[:idx] -= delta * np.arange(1, idx + 1)
        cumulative[idx] = 0.0
        range_value = float(np.max(cumulative[: idx + 1]) - np.min(cumulative[: idx + 1]))
        std_value = float(std_iter(std_value, mean_value, float(x[idx]), idx + 1, ddof=1))
        mean_value = float(mean_iter(mean_value, float(x[idx]), idx + 1))
        scales.append(idx + 1)
        means.append(mean_value)
        stds.append(std_value)
        ranges.append(range_value)
        rs_values.append(range_value / std_value - ERS_AL[idx] + ERS[idx])

    return {
        "scales": np.asarray(scales, dtype=int),
        "means": np.asarray(means, dtype=float),
        "stds": np.asarray(stds, dtype=float),
        "ranges": np.asarray(ranges, dtype=float),
        "rs": np.asarray(rs_values, dtype=float),
    }


def estimate_hurst_iterative(x: np.ndarray, n0: int = INITIAL_LENGTH) -> tuple[float, np.ndarray, np.ndarray]:
    stats = iterative_prefix_statistics(x, n0=n0)
    slope, _ = fit_curve(stats["scales"], stats["rs"])
    return slope, stats["scales"], stats["rs"]


def monte_carlo_hurst(
    hurst_values: list[float] = HURST_VALUES,
    n: int = SERIES_LENGTH,
    trials: int = MONTE_CARLO_TRIALS,
    seed: int = RANDOM_SEED,
) -> tuple[list[dict[str, float]], dict[str, list[float]]]:
    np.random.seed(seed)
    summary = []
    samples: dict[str, list[float]] = {}
    for h_true in hurst_values:
        estimates = []
        for _ in range(trials):
            series = fgn(n, float(h_true))
            h_hat, _, _ = estimate_hurst_iterative(series, n0=INITIAL_LENGTH)
            estimates.append(h_hat)
        estimate_array = np.asarray(estimates, dtype=float)
        key = f"{h_true:.2f}"
        samples[key] = estimate_array.tolist()
        summary.append(
            {
                "H_true": float(h_true),
                "H_mean": float(np.mean(estimate_array)),
                "H_median": float(np.median(estimate_array)),
                "H_std": float(np.std(estimate_array, ddof=1)),
                "H_min": float(np.min(estimate_array)),
                "H_max": float(np.max(estimate_array)),
                "MAE": float(np.mean(np.abs(estimate_array - h_true))),
            }
        )
    return summary, samples


def make_single_run_figure(
    scales: np.ndarray,
    rs_values: np.ndarray,
    slope: float,
    intercept: float,
    output_path: Path,
) -> None:
    log_scales = np.log10(scales)
    log_rs = np.log10(rs_values)
    fitted = slope * log_scales + intercept

    plt.figure()
    plt.plot(log_scales, log_rs, color="#2458A6", linewidth=1.8, label="Iterative R/S")
    plt.plot(log_scales, fitted, color="#C44E52", linewidth=1.4, label=fr"Fitted slope={slope:.4f}")
    plt.xlabel(r"$\log_{10} m$")
    plt.ylabel(r"$\log_{10}(R/S)$")
    plt.grid(alpha=0.3)
    plt.legend()
    plt.tight_layout()
    plt.show()
    plt.savefig(output_path, bbox_inches="tight")
    plt.close()


def make_boxplot_figure(samples: dict[str, list[float]], output_path: Path) -> None:
    labels = list(samples.keys())
    values = [samples[label] for label in labels]
    positions = np.arange(1, len(labels) + 1)
    target_values = np.asarray([float(label) for label in labels], dtype=float)

    plt.figure()
    box = plt.boxplot(
        values,
        tick_labels=labels,
        patch_artist=True,
        widths=0.55,
        showmeans=True,
        meanline=False,
    )
    colors = ["#6AAED6", "#9FD356", "#F4A259", "#D1495B"]
    for patch, color in zip(box["boxes"], colors):
        patch.set(facecolor=color, alpha=0.8)
    for median in box["medians"]:
        median.set(color="#1F1F1F", linewidth=1.5)
    plt.scatter(positions, target_values, color="#1F1F1F", marker="D", s=35, label="True H")
    plt.xlabel("True Hurst exponent")
    plt.ylabel(r"Estimated $\hat{H}$")
    plt.ylim(0.15, 1.05)
    plt.grid(axis="y", alpha=0.3)
    plt.legend()
    plt.tight_layout()
    plt.savefig(output_path, bbox_inches="tight")
    plt.close()


def main() -> None:
    FIGURE_DIR.mkdir(parents=True, exist_ok=True)
    RESULT_DIR.mkdir(parents=True, exist_ok=True)

    np.random.seed(RANDOM_SEED)
    validation_series = fgn(SERIES_LENGTH, float(VALIDATION_H))
    # 拼接一段0.6的FGN序列和一段0.8的FGN序列，形成一个具有明显H变化的序列
    validation_series = np.concatenate(
        [
            fgn(SERIES_LENGTH, 0.85),
            fgn(SERIES_LENGTH, 0.65),
        ]
    )
    h_hat, scales, rs_values = estimate_hurst_iterative(validation_series, n0=INITIAL_LENGTH)
    slope, intercept = fit_curve(scales, rs_values)
    make_single_run_figure(
        scales,
        rs_values,
        slope,
        intercept,
        FIGURE_DIR / "hurst_iter_single_run.png",
    )

    monte_carlo_summary, monte_carlo_samples = monte_carlo_hurst()
    make_boxplot_figure(monte_carlo_samples, FIGURE_DIR / "hurst_iter_boxplot.png")

    summary = {
        "experiment_setup": {
            "N": SERIES_LENGTH,
            "n0": INITIAL_LENGTH,
            "hurst_values": HURST_VALUES,
            "trials_per_hurst": MONTE_CARLO_TRIALS,
            "seed": RANDOM_SEED,
        },
        "single_run": {
            "H_true": VALIDATION_H,
            "H_hat": h_hat,
            "figure": "figures/hurst_iter_single_run.png",
        },
        "monte_carlo_summary": monte_carlo_summary,
        "monte_carlo_samples": monte_carlo_samples,
    }

    (RESULT_DIR / "hurst_iter_results.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    lines = [
        "H_true,H_mean,H_median,H_std,H_min,H_max,MAE",
        *[
            f"{item['H_true']:.2f},{item['H_mean']:.6f},{item['H_median']:.6f},{item['H_std']:.6f},{item['H_min']:.6f},{item['H_max']:.6f},{item['MAE']:.6f}"
            for item in monte_carlo_summary
        ],
    ]
    (RESULT_DIR / "hurst_iter_monte_carlo.csv").write_text("\n".join(lines), encoding="utf-8")

    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
