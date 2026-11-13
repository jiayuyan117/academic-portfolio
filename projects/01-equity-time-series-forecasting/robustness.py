"""Robustness extension: 1,461 pseudo-out-of-sample origins instead of one 20-day window.

Input  : GZMTp.csv (the same verified price file as the notebook)
Output : results/robustness/*.csv, *.png and robustness_summary.json

The notebook scores one fixed-origin, 20-observation holdout. This script asks
whether that verdict survives a design a reviewer would accept:

1. One-step-ahead forecasts for every return from 2016-01-04 to 2021-12-31.
   Models are re-estimated every REFIT_EVERY trading days on data that ends
   before the first forecast of each block; between refits the frozen
   parameters are run through the Kalman filter, so a forecast for day t uses
   only returns up to t-1.
2. Benchmarks (zero return, prevailing mean), four fixed ARMA orders, nested
   training-only BIC selection at every refit, and an equal-weight combination.
3. Diebold-Mariano (Newey-West, Harvey-Leybourne-Newbold) and Clark-West tests,
   Holm adjustment, moving-block bootstrap intervals for RMSE ratios,
   out-of-sample R-squared and the Pesaran-Timmermann direction test.
4. Sensitivity to refit frequency, rolling versus expanding windows and
   bootstrap block length; errors by year and by ex-ante volatility regime.
5. Calibration of 95% one-step intervals under constant, rolling and EWMA
   variance (Kupiec and Christoffersen tests, Gaussian log score).
6. A block bootstrap of the notebook's original 20-day comparison.

Every number quoted in REPORT.md comes from robustness_summary.json.
"""

from __future__ import annotations

import json
import time
import warnings
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats
from statsmodels.tools.sm_exceptions import ConvergenceWarning
from statsmodels.tsa.arima.model import ARIMA

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results" / "robustness"
EVAL_START = "2016-01-04"
REFIT_EVERY = 20
ROLLING_WINDOW = 750
HOLDOUT = 20
EWMA_LAMBDA = 0.94
BOOT_REPS = 2000
BOOT_BLOCK = 20
SEED = 20211231
Z95 = stats.norm.ppf(0.975)
ORDERS = {"AR(1)": (1, 0, 0), "AR(2)": (2, 0, 0), "MA(2)": (0, 0, 2), "ARMA(2,1)": (2, 0, 1)}
BIC_SET = ("AR(2)", "MA(2)", "ARMA(2,1)")  # the notebook's pre-specified candidates
COLORS = {"MA(2)": "#d56d36", "BIC-selected": "#163c61", "Combination": "#167d8d",
          "Prevailing mean": "#8a8f3c", "AR(1)": "#7d5ba6"}
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10,
                     "axes.spines.top": False, "axes.spines.right": False})


def load_returns(path: Path = ROOT / "GZMTp.csv") -> pd.Series:
    """Percentage log returns, built exactly as in the notebook."""
    data = pd.read_csv(path, usecols=["Time", "close"], parse_dates=["Time"])
    data = data.set_index("Time").sort_index()
    if data.index.has_duplicates or not (np.isfinite(data.close).all() and (data.close > 0).all()):
        raise ValueError("Price file failed the notebook's integrity checks.")
    return (100 * np.log(data.close)).diff().dropna().rename("r")


def fit_arma(history: np.ndarray, order: tuple[int, int, int]):
    """Gaussian ARMA with constant; the notebook's estimator and iteration cap."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", ConvergenceWarning)
        warnings.simplefilter("ignore", UserWarning)
        return ARIMA(history, order=order, trend="c").fit(method_kwargs={"maxiter": 1000})

def one_step_forecasts(y: np.ndarray, start: int, orders: dict, refit_every: int,
                       window: int | None = None):
    """Block-refit one-step forecasts for y[start:].

    Returns forecasts, model variances and BIC per order plus a fit log. Each
    block's parameters use y[lo:b] only, with b the block's first forecast index.
    """
    n = len(y)
    pred = {name: np.full(n - start, np.nan) for name in orders}
    sigma2 = {name: np.full(n - start, np.nan) for name in orders}
    bic = {name: np.full(n - start, np.nan) for name in orders}
    log = []
    for b in range(start, n, refit_every):
        lo = 0 if window is None else b - window
        end = min(b + refit_every, n)
        for name, order in orders.items():
            fit = fit_arma(y[lo:b], order)
            params = dict(zip(fit.model.param_names, fit.params))
            applied = fit.apply(y[lo:end])
            pred[name][b - start:end - start] = applied.predict(start=b - lo, end=end - lo - 1)
            sigma2[name][b - start:end - start] = params["sigma2"]
            bic[name][b - start:end - start] = fit.bic
            log.append({"block_start": b, "fit_first": lo, "fit_last": b - 1, "model": name,
                        "n_fit": b - lo, "bic": fit.bic,
                        "converged": bool(fit.mle_retvals["converged"])})
    return pred, sigma2, bic, pd.DataFrame(log)


def prevailing_mean(y: np.ndarray, start: int, window: int | None = None) -> np.ndarray:
    """Mean of all (or the last `window`) returns strictly before each forecast day."""
    csum = np.concatenate([[0.0], np.cumsum(y)])
    t = np.arange(start, len(y))
    lo = np.zeros_like(t) if window is None else t - window
    return (csum[t] - csum[lo]) / (t - lo)


def fhs_multiplier(y: np.ndarray, start: int, coverage: float = 0.95,
                   burn: int = 250) -> np.ndarray:
    """Filtered historical simulation: empirical quantile of past |r / sigma_EWMA|.

    The multiplier for day t uses standardized returns from days burn..t-1 only.
    """
    z = np.abs(y / np.sqrt(ewma_variance(y)))
    return np.array([np.quantile(z[burn:t], coverage) for t in range(start, len(y))])


def ewma_variance(y: np.ndarray, lam: float = EWMA_LAMBDA, init: int = 250) -> np.ndarray:
    """RiskMetrics variance for day t from returns up to t-1 (index-aligned with y)."""
    var = np.empty(len(y))
    var[0] = np.var(y[:init])
    for t in range(1, len(y)):
        var[t] = lam * var[t - 1] + (1 - lam) * y[t - 1] ** 2
    return var


# ---------------------------------------------------------------- statistics
def newey_west_lag(n: int) -> int:
    """Newey-West (1994) automatic bandwidth rule floor(4 (T/100)^(2/9))."""
    return int(np.floor(4 * (n / 100) ** (2 / 9)))


def hac_variance(x: np.ndarray, lag: int) -> float:
    """Bartlett-kernel long-run variance of x (mean removed)."""
    u = x - x.mean()
    n = len(u)
    value = u @ u / n
    for k in range(1, lag + 1):
        value += 2 * (1 - k / (lag + 1)) * (u[k:] @ u[:-k]) / n
    return float(value)


def diebold_mariano(loss_benchmark: np.ndarray, loss_model: np.ndarray, h: int = 1,
                    lag: int | None = None) -> dict:
    """DM test with HLN correction; positive statistic means the model has lower loss."""
    d = np.asarray(loss_benchmark) - np.asarray(loss_model)
    n = len(d)
    lag = newey_west_lag(n) if lag is None else lag
    stat = d.mean() / np.sqrt(hac_variance(d, lag) / n)
    stat *= np.sqrt((n + 1 - 2 * h + h * (h - 1) / n) / n)
    return {"mean_loss_diff": float(d.mean()), "stat": float(stat), "hac_lag": lag,
            "p_two_sided": float(2 * stats.t.sf(abs(stat), n - 1)),
            "p_model_better": float(stats.t.sf(stat, n - 1))}


def clark_west(actual: np.ndarray, small: np.ndarray, large: np.ndarray,
               lag: int | None = None) -> dict:
    """Clark-West (2007) MSPE-adjusted test; H1: the larger nesting model is better."""
    e1, e2 = actual - small, actual - large
    f = e1 ** 2 - (e2 ** 2 - (small - large) ** 2)
    n = len(f)
    lag = newey_west_lag(n) if lag is None else lag
    stat = f.mean() / np.sqrt(hac_variance(f, lag) / n)
    return {"stat": float(stat), "p_one_sided": float(stats.norm.sf(stat))}


def holm(pvalues: dict) -> dict:
    """Holm step-down adjusted p-values (family-wise error control)."""
    names = sorted(pvalues, key=pvalues.get)
    m, running, adjusted = len(names), 0.0, {}
    for rank, name in enumerate(names):
        running = max(running, min(1.0, (m - rank) * pvalues[name]))
        adjusted[name] = running
    return adjusted


def pesaran_timmermann(actual: np.ndarray, forecast: np.ndarray) -> dict:
    """Pesaran-Timmermann (1992) test of directional predictability."""
    y, x = actual > 0, forecast > 0
    n = len(y)
    p, py, px = np.mean(y == x), y.mean(), x.mean()
    p_star = py * px + (1 - py) * (1 - px)
    v_p = p_star * (1 - p_star) / n
    v_star = ((2 * py - 1) ** 2 * px * (1 - px) / n + (2 * px - 1) ** 2 * py * (1 - py) / n
              + 4 * py * px * (1 - py) * (1 - px) / n ** 2)
    denom = v_p - v_star
    stat = (p - p_star) / np.sqrt(denom) if denom > 0 else float("nan")
    return {"hit_rate": float(p), "expected_if_independent": float(p_star),
            "share_forecast_up": float(px), "stat": float(stat),
            "p_one_sided": float(stats.norm.sf(stat)) if np.isfinite(stat) else float("nan")}


def block_indices(n: int, block: int, rng: np.random.Generator) -> np.ndarray:
    """Moving-block bootstrap index vector of length n (Kunsch 1989)."""
    starts = rng.integers(0, n - block + 1, size=int(np.ceil(n / block)))
    return (starts[:, None] + np.arange(block)[None, :]).ravel()[:n]


def bootstrap_rmse_ratio(err_model: np.ndarray, err_bench: np.ndarray, block: int,
                         reps: int, seed: int) -> dict:
    """Percentile CI for RMSE(model)/RMSE(benchmark), resampling days jointly."""
    rng = np.random.default_rng(seed)
    a, b = err_model ** 2, err_bench ** 2
    draws = np.empty(reps)
    for i in range(reps):
        idx = block_indices(len(a), block, rng)
        draws[i] = np.sqrt(a[idx].mean() / b[idx].mean())
    lo, hi = np.percentile(draws, [2.5, 97.5])
    return {"ratio": float(np.sqrt(a.mean() / b.mean())), "ci_low": float(lo),
            "ci_high": float(hi), "share_draws_below_1": float(np.mean(draws < 1)),
            "block": block, "reps": reps, "seed": seed}


def kupiec(hits: np.ndarray, coverage: float) -> dict:
    """Kupiec (1995) unconditional coverage LR test; hits = observation outside interval."""
    n, x = len(hits), int(hits.sum())
    alpha, pi = 1 - coverage, x / len(hits)
    ll0 = (n - x) * np.log(1 - alpha) + x * np.log(alpha)
    ll1 = (n - x) * np.log(1 - pi) + (x * np.log(pi) if x else 0.0)
    lr = -2 * (ll0 - ll1)
    return {"violations": x, "violation_rate": float(pi), "lr": float(lr),
            "p_value": float(stats.chi2.sf(lr, 1))}


def christoffersen(hits: np.ndarray) -> dict:
    """Christoffersen (1998) independence LR test of first-order violation clustering."""
    h = hits.astype(int)
    prev, curr = h[:-1], h[1:]
    n00, n01 = np.sum((prev == 0) & (curr == 0)), np.sum((prev == 0) & (curr == 1))
    n10, n11 = np.sum((prev == 1) & (curr == 0)), np.sum((prev == 1) & (curr == 1))

    def ll(n_stay, n_move, p):
        return (n_stay * np.log(1 - p) if n_stay else 0.0) + (n_move * np.log(p) if n_move else 0.0)

    p01, p11 = n01 / max(n00 + n01, 1), n11 / max(n10 + n11, 1)
    p = (n01 + n11) / (n00 + n01 + n10 + n11)
    lr = -2 * (ll(n00 + n10, n01 + n11, p) - ll(n00, n01, p01) - ll(n10, n11, p11))
    return {"p_violation_after_violation": float(p11),
            "p_violation_after_no_violation": float(p01),
            "lr": float(lr), "p_value": float(stats.chi2.sf(lr, 1))}


def gaussian_log_score(actual: np.ndarray, mean: np.ndarray, var: np.ndarray) -> np.ndarray:
    """Negative Gaussian predictive log density (lower is better)."""
    return 0.5 * (np.log(2 * np.pi * var) + (actual - mean) ** 2 / var)

# ---------------------------------------------------------------- forecasts
def build_forecasts(r: pd.Series) -> tuple[pd.DataFrame, pd.DataFrame]:
    """All pseudo-out-of-sample one-step forecasts, aligned on evaluation dates."""
    y = r.to_numpy()
    start = int(np.searchsorted(r.index, pd.Timestamp(EVAL_START)))
    frame = pd.DataFrame({"Actual": y[start:], "Zero return": 0.0,
                          "Prevailing mean": prevailing_mean(y, start)}, index=r.index[start:])
    pred, s2, bic, log = one_step_forecasts(y, start, ORDERS, REFIT_EVERY)
    logs = [log.assign(design=f"expanding, refit {REFIT_EVERY}")]
    for name in ORDERS:
        frame[name] = pred[name]
    chosen = np.argmin(np.column_stack([bic[n] for n in BIC_SET]), axis=1)
    frame["BIC choice"] = np.array(BIC_SET)[chosen]
    frame["BIC-selected"] = np.choose(chosen, [pred[n] for n in BIC_SET])
    frame["Combination"] = np.mean([pred[n] for n in ORDERS], axis=0)
    frame["sigma2 MA(2)"] = s2["MA(2)"]
    # Sensitivity designs.
    rp, _, rbic, rlog = one_step_forecasts(y, start, {n: ORDERS[n] for n in BIC_SET},
                                           REFIT_EVERY, window=ROLLING_WINDOW)
    logs.append(rlog.assign(design=f"rolling {ROLLING_WINDOW}, refit {REFIT_EVERY}"))
    rchoice = np.argmin(np.column_stack([rbic[n] for n in BIC_SET]), axis=1)
    frame[f"MA(2) rolling {ROLLING_WINDOW}"] = rp["MA(2)"]
    frame[f"BIC-selected rolling {ROLLING_WINDOW}"] = np.choose(rchoice, [rp[n] for n in BIC_SET])
    frame[f"Prevailing mean rolling {ROLLING_WINDOW}"] = prevailing_mean(y, start, ROLLING_WINDOW)
    for every in (5, 60):
        p, _, _, flog = one_step_forecasts(y, start, {"MA(2)": ORDERS["MA(2)"]}, every)
        frame[f"MA(2) refit {every}"] = p["MA(2)"]
        logs.append(flog.assign(design=f"expanding, refit {every}"))
    ewma = ewma_variance(y)[start:]
    roll = pd.Series(y).rolling(60).var().shift(1).to_numpy()[start:]
    frame["EWMA variance"], frame["Rolling-60 variance"] = ewma, roll
    frame["FHS 95% multiplier"] = fhs_multiplier(y, start)
    log = pd.concat(logs, ignore_index=True)
    if not (log.fit_last < log.block_start).all():
        raise AssertionError("A model was estimated on data from its own forecast block.")
    numeric = frame.drop(columns="BIC choice")
    if not np.isfinite(numeric.to_numpy()).all():
        raise AssertionError("Non-finite forecast or variance.")
    return frame, log

# ---------------------------------------------------------------- evaluation
FHS = "EWMA + empirical quantile (FHS)"
MAIN = ["Prevailing mean", "AR(1)", "AR(2)", "MA(2)", "ARMA(2,1)", "BIC-selected", "Combination"]
VARIANTS = ["MA(2)", "MA(2) refit 5", "MA(2) refit 60", f"MA(2) rolling {ROLLING_WINDOW}",
            "BIC-selected", f"BIC-selected rolling {ROLLING_WINDOW}",
            f"Prevailing mean rolling {ROLLING_WINDOW}"]


def compare(frame: pd.DataFrame, models: list[str], seed_offset: int = 0) -> pd.DataFrame:
    """Point-forecast accuracy against the zero-return benchmark."""
    y, zero = frame["Actual"].to_numpy(), frame["Zero return"].to_numpy()
    e0 = y - zero
    em = y - frame["Prevailing mean"].to_numpy()
    rows = []
    for k, name in enumerate(models):
        f = frame[name].to_numpy()
        e = y - f
        dm_sq = diebold_mariano(e0 ** 2, e ** 2)
        dm_abs = diebold_mariano(np.abs(e0), np.abs(e))
        boot = bootstrap_rmse_ratio(e, e0, BOOT_BLOCK, BOOT_REPS, SEED + seed_offset + k)
        pt = pesaran_timmermann(y, f)
        rows.append({"Model": name, "N": len(y), "RMSE": np.sqrt(np.mean(e ** 2)),
                     "MAE": np.mean(np.abs(e)), "RMSE_ratio_vs_zero": boot["ratio"],
                     "Boot95_low": boot["ci_low"], "Boot95_high": boot["ci_high"],
                     "OOS_R2_vs_zero_pct": 100 * (1 - np.sum(e ** 2) / np.sum(e0 ** 2)),
                     "OOS_R2_vs_prevailing_mean_pct": 100 * (1 - np.sum(e ** 2) / np.sum(em ** 2)),
                     "DM_sq_stat": dm_sq["stat"], "DM_sq_p": dm_sq["p_two_sided"],
                     "DM_abs_stat": dm_abs["stat"], "DM_abs_p": dm_abs["p_two_sided"],
                     "CW_stat": clark_west(y, zero, f)["stat"],
                     "CW_p_one_sided": clark_west(y, zero, f)["p_one_sided"],
                     "Hit_rate": pt["hit_rate"], "PT_p_one_sided": pt["p_one_sided"],
                     "Share_forecast_up": pt["share_forecast_up"]})
    table = pd.DataFrame(rows).set_index("Model")
    adjusted = holm(table["DM_sq_p"].to_dict())
    table.insert(table.columns.get_loc("DM_sq_p") + 1, "DM_sq_p_Holm",
                 [adjusted[n] for n in table.index])
    return table


def by_year(frame: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for year, part in frame.groupby(frame.index.year):
        sse0 = np.sum(part["Actual"] ** 2)
        row = {"Year": year, "N": len(part), "RMSE_zero": np.sqrt(sse0 / len(part))}
        for name in ("MA(2)", "BIC-selected", "Combination", "Prevailing mean"):
            sse = np.sum((part["Actual"] - part[name]) ** 2)
            row[f"RMSE_ratio_{name}"] = np.sqrt(sse / sse0)
        rows.append(row)
    return pd.DataFrame(rows).set_index("Year")


def by_volatility(frame: pd.DataFrame) -> pd.DataFrame:
    """Error analysis by tercile of the ex-ante EWMA volatility forecast."""
    sigma = np.sqrt(frame["EWMA variance"])
    bucket = pd.qcut(sigma, 3, labels=["Low", "Middle", "High"])
    rows = []
    for label, part in frame.groupby(bucket, observed=True):
        sse0 = np.sum(part["Actual"] ** 2)
        sse = np.sum((part["Actual"] - part["MA(2)"]) ** 2)
        rows.append({"EWMA_volatility_tercile": label, "N": len(part),
                     "Mean_ex_ante_sigma": float(np.sqrt(part["EWMA variance"]).mean()),
                     "RMSE_zero": np.sqrt(sse0 / len(part)),
                     "RMSE_ratio_MA(2)": np.sqrt(sse / sse0),
                     "SSE_gain_MA(2)": sse0 - sse})
    return pd.DataFrame(rows).set_index("EWMA_volatility_tercile")


def interval_calibration(frame: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """95% one-step intervals centred on the MA(2) forecast under three variances."""
    y, mean = frame["Actual"].to_numpy(), frame["MA(2)"].to_numpy()
    variances = {"Constant (MA(2) sigma2)": frame["sigma2 MA(2)"].to_numpy(),
                 "Rolling 60-day variance": frame["Rolling-60 variance"].to_numpy(),
                 f"EWMA, lambda={EWMA_LAMBDA}": frame["EWMA variance"].to_numpy(),
                 FHS: frame["EWMA variance"].to_numpy()}
    rows, scores = [], {}
    for name, var in variances.items():
        multiplier = frame["FHS 95% multiplier"].to_numpy() if name == FHS else Z95
        half = multiplier * np.sqrt(var)
        hits = np.abs(y - mean) > half
        kup, chr_ = kupiec(hits, 0.95), christoffersen(hits)
        if name != FHS:  # FHS is not a Gaussian density, so no Gaussian log score
            scores[name] = gaussian_log_score(y, mean, var)
        rows.append({"Variance": name, "Coverage_pct": 100 * (1 - hits.mean()),
                     "Violations": kup["violations"], "Mean_width": float(np.mean(2 * half)),
                     "Kupiec_p": kup["p_value"], "Christoffersen_p": chr_["p_value"],
                     "P_violation_after_violation": chr_["p_violation_after_violation"],
                     "Mean_neg_log_score": float(scores[name].mean()) if name in scores
                     else np.nan})
    table = pd.DataFrame(rows).set_index("Variance")
    const, ewma = scores["Constant (MA(2) sigma2)"], scores[f"EWMA, lambda={EWMA_LAMBDA}"]
    return table, diebold_mariano(const, ewma)


def original_holdout(r: pd.Series) -> dict:
    """Block bootstrap of the notebook's fixed-origin 20-step comparison."""
    y = r.to_numpy()
    fit = fit_arma(y[:-HOLDOUT], ORDERS["MA(2)"])
    forecast = np.asarray(fit.get_forecast(steps=HOLDOUT).predicted_mean)
    reference = json.loads((ROOT / "reference_results.json").read_text(encoding="utf-8"))
    rows = reference["q4_return_forecasts.csv"]["rows"]
    expected = np.array([row[1] for row in rows])
    if not np.allclose(forecast, expected, rtol=1e-6, atol=1e-8):
        raise AssertionError("Recomputed MA(2) holdout forecast differs from the notebook reference.")
    actual = y[-HOLDOUT:]
    e, e0 = actual - forecast, actual
    boot = bootstrap_rmse_ratio(e, e0, 4, 5000, SEED)
    return {"n": HOLDOUT, "rmse_ratio": boot["ratio"], "boot95": [boot["ci_low"], boot["ci_high"]],
            "boot_block": 4, "boot_reps": 5000,
            "matches_notebook_reference": True}

# ---------------------------------------------------------------- figures
def save(fig, name: str) -> None:
    fig.tight_layout()
    fig.savefig(OUT / name, dpi=150, bbox_inches="tight")
    plt.close(fig)


def plot_cumulative(frame: pd.DataFrame) -> None:
    fig, ax = plt.subplots(figsize=(10, 4.2))
    e0 = frame["Actual"] ** 2
    for name in ("MA(2)", "Combination", "Prevailing mean"):  # BIC-selected == MA(2) here
        gain = (e0 - (frame["Actual"] - frame[name]) ** 2).cumsum()
        ax.plot(frame.index, gain, lw=1.3, color=COLORS[name], label=name)
    ax.axhline(0, color="gray", lw=0.8)
    ax.set(title="Cumulative squared-error gain over the zero-return forecast (one-step, 2016-2021)",
           ylabel="Cumulative SSE(zero) - SSE(model)")
    ax.legend(ncol=3, fontsize=9, loc="upper left",
              title="Rising line = model beating zero; BIC selection chose MA(2) at every refit",
              title_fontsize=8.5, alignment="left")
    save(fig, "cumulative_sse_gain.png")


def plot_years(years: pd.DataFrame) -> None:
    fig, ax = plt.subplots(figsize=(10, 3.8))
    width, names = 0.2, ("MA(2)", "BIC-selected", "Combination", "Prevailing mean")
    x = np.arange(len(years))
    for k, name in enumerate(names):
        ax.bar(x + (k - 1.5) * width, years[f"RMSE_ratio_{name}"] - 1, width,
               bottom=1, color=COLORS[name], label=name)
    ax.axhline(1, color="gray", lw=0.8)
    ax.set_xticks(x, years.index.astype(str))
    ax.set(title="RMSE relative to zero-return forecast, by calendar year (below 1 = better)",
           ylabel="RMSE ratio")
    ax.legend(ncol=4, fontsize=9)
    save(fig, "rmse_ratio_by_year.png")


def plot_intervals(frame: pd.DataFrame) -> None:
    fig, axes = plt.subplots(2, 1, figsize=(10, 6), sharex=True,
                             gridspec_kw={"height_ratios": [2, 1]})
    y, mean = frame["Actual"], frame["MA(2)"]
    const = Z95 * np.sqrt(frame["sigma2 MA(2)"])
    ewma = Z95 * np.sqrt(frame["EWMA variance"])
    axes[0].plot(frame.index, y, lw=0.5, color="#163c61", label="Actual return")
    axes[0].fill_between(frame.index, mean - ewma, mean + ewma, color="#d56d36", alpha=0.25,
                         label="95% interval, EWMA variance")
    axes[0].plot(frame.index, mean + const, color="#167d8d", lw=0.9, ls="--",
                 label="95% interval, constant variance")
    axes[0].plot(frame.index, mean - const, color="#167d8d", lw=0.9, ls="--")
    axes[0].set(ylabel="Log return (%)", title="One-step 95% prediction intervals around MA(2)")
    axes[0].legend(ncol=3, fontsize=8.5, loc="lower left")
    fhs = frame["FHS 95% multiplier"] * np.sqrt(frame["EWMA variance"])
    for name, half, color in (("Constant", const, "#167d8d"), ("EWMA", ewma, "#d56d36"),
                              ("EWMA + FHS quantile", fhs, "#163c61")):
        cover = ((y - mean).abs() <= half).astype(float).rolling(250).mean() * 100
        axes[1].plot(frame.index, cover, color=color, lw=1.2, label=name)
    axes[1].axhline(95, color="gray", ls=":", lw=1)
    axes[1].set(ylabel="Coverage (%)", title="Trailing 250-day empirical coverage")
    axes[1].set_ylim(86, 101)
    axes[1].legend(ncol=3, fontsize=8.5, loc="upper right", frameon=False)
    save(fig, "interval_calibration.png")

# ---------------------------------------------------------------- driver
def main() -> dict:
    began = time.perf_counter()
    OUT.mkdir(parents=True, exist_ok=True)
    r = load_returns()
    frame, log = build_forecasts(r)
    main_table = compare(frame, MAIN)
    variants = compare(frame, VARIANTS, seed_offset=100)
    e0 = frame["Actual"].to_numpy()
    e_ma = e0 - frame["MA(2)"].to_numpy()
    blocks = pd.DataFrame([bootstrap_rmse_ratio(e_ma, e0, b, BOOT_REPS, SEED + b)
                           for b in (5, 20, 50)]).set_index("block")
    years, regimes = by_year(frame), by_volatility(frame)
    intervals, log_score_dm = interval_calibration(frame)
    holdout = original_holdout(r)
    gain = e0 ** 2 - e_ma ** 2
    top = np.abs(e0) >= np.quantile(np.abs(e0), 0.99)
    selection = frame["BIC choice"].value_counts().reindex(BIC_SET, fill_value=0)

    frame.to_csv(OUT / "one_step_forecasts.csv", encoding="utf-8-sig", index_label="Time")
    main_table.to_csv(OUT / "forecast_comparison.csv", encoding="utf-8-sig")
    variants.to_csv(OUT / "design_sensitivity.csv", encoding="utf-8-sig")
    blocks.to_csv(OUT / "bootstrap_block_sensitivity.csv", encoding="utf-8-sig")
    years.to_csv(OUT / "rmse_by_year.csv", encoding="utf-8-sig")
    regimes.to_csv(OUT / "error_by_volatility_regime.csv", encoding="utf-8-sig")
    intervals.to_csv(OUT / "interval_calibration.csv", encoding="utf-8-sig")
    log.to_csv(OUT / "fit_log.csv", encoding="utf-8-sig", index=False)
    plot_cumulative(frame)
    plot_years(years)
    plot_intervals(frame)

    def number(v):
        return None if isinstance(v, float) and not np.isfinite(v) else v

    def row(table, name):
        return {k: (number(float(v)) if isinstance(v, (int, float, np.floating, np.integer)) else v)
                for k, v in table.loc[name].items()}

    summary = {
        "design": {"eval_start": str(frame.index[0].date()), "eval_end": str(frame.index[-1].date()),
                   "n_forecasts": len(frame), "first_fit_n": int(log.n_fit.min()),
                   "refit_every": REFIT_EVERY, "rolling_window": ROLLING_WINDOW,
                   "bootstrap": {"reps": BOOT_REPS, "block": BOOT_BLOCK, "seed": SEED},
                   "newey_west_lag": newey_west_lag(len(frame)),
                   "model_fits": len(log), "non_converged_fits": int((~log.converged).sum()),
                   "includes_notebook_holdout_dates": True},
        "comparison": {name: row(main_table, name) for name in main_table.index},
        "sensitivity": {name: row(variants, name) for name in variants.index},
        "bootstrap_block_sensitivity_MA2": {str(b): [float(blocks.loc[b, "ci_low"]),
                                                     float(blocks.loc[b, "ci_high"])]
                                            for b in blocks.index},
        "bic_selection_share": {k: float(v / len(frame)) for k, v in selection.items()},
        "by_year": {str(k): row(years, k) for k in years.index},
        "volatility_terciles": {str(k): row(regimes, k) for k in regimes.index},
        "top1pct_days": {"n": int(top.sum()),
                         "share_of_zero_SSE_pct": float(100 * np.sum(e0[top] ** 2) / np.sum(e0 ** 2)),
                         "MA2_gain_on_these_days": float(gain[top].sum()),
                         "MA2_total_gain": float(gain.sum())},
        "intervals": {name: row(intervals, name) for name in intervals.index},
        "log_score_dm_ewma_vs_constant": log_score_dm,
        "original_holdout_bootstrap": holdout,
    }
    (OUT / "robustness_summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False) + "\n",
                                                 encoding="utf-8")
    print(main_table[["RMSE", "RMSE_ratio_vs_zero", "Boot95_low", "Boot95_high",
                      "OOS_R2_vs_zero_pct", "DM_sq_p", "DM_sq_p_Holm", "CW_p_one_sided",
                      "Hit_rate", "PT_p_one_sided"]].round(4).to_string())
    print(variants[["RMSE_ratio_vs_zero", "Boot95_low", "Boot95_high", "DM_sq_p"]].round(4).to_string())
    print(intervals.round(4).to_string())
    print(f"Robustness: {len(frame)} forecasts, {len(log)} fits, "
          f"{summary['design']['non_converged_fits']} non-converged, "
          f"{time.perf_counter() - began:.1f} s")
    return summary


if __name__ == "__main__":
    main()