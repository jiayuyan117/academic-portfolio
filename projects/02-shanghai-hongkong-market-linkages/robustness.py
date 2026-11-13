"""Robustness extension: many forecast origins, nested-model tests, bootstrap
uncertainty for the linkage, and stability across sub-periods.

Input  : VARSJ.csv (the same return data as the main notebook)
Output : results/robustness_rolling_forecasts.csv  one row per evaluated day (VAR via statsmodels)
         results/robustness_forecast_tests.csv     MSE/MAE and Diebold-Mariano tests
         results/robustness_gfevd.csv              generalized vs Cholesky FEVD
         results/robustness.png
         results/robustness_model_forecasts.csv    ten forecasting rules, last 1,000 days
         results/robustness_model_tests.csv        DM, Clark-West, Holm, block-bootstrap CIs
         results/robustness_ablation_tests.csv     VAR(p) vs own-lag AR(p): out-of-sample Granger
         results/robustness_sensitivity.csv        HAC lags, window, refit frequency, block, VAR lag
         results/robustness_error_analysis.csv     where VAR(7) loses: volatility terciles, worst days
         results/robustness_residual_diagnostics.csv  ARCH-LM, Jarque-Bera, kurtosis
         results/robustness_granger_robust.csv     classical vs HC3 vs HAC Granger Wald tests
         results/robustness_bootstrap.csv          linkage CIs under three bootstrap schemes
         results/robustness_subsamples.csv         before / after Stock Connect, and 2019-2021
         results/robustness_rolling_linkage.csv    500-day rolling-window generalized FEVD
         results/robustness_forecasts.png, results/robustness_linkage.png
         results/robustness_summary.json           every number quoted in REPORT.md

The main notebook scores one 20-day holdout and shows that a Cholesky variance
decomposition flips from 32.4% to 0.35% with variable order. This script asks
the follow-up questions a reviewer would ask:

1. Does the forecast verdict survive many origins and stronger baselines?
   Ten rules (zero, historical mean, AR(1), AR(7), VAR(1), VAR(7), VAR with
   AIC or BIC re-selected at every refit, ridge-shrunk VAR(7) with its penalty
   chosen by an inner rolling validation, and a 1,000-day rolling-window
   VAR(7)) are re-estimated every REFIT_EVERY days on data that end before the
   forecast day. Diebold-Mariano tests are complemented by Clark-West tests,
   which are the appropriate test for nested models, and by Holm adjustment.
2. Do the other market's lags help at all? VAR(p) versus AR(p) with the same
   own lags isolates the cross-market terms: an out-of-sample Granger test.
3. What does an order-free decomposition say, and how precise is it? The
   generalized FEVD of Pesaran and Shin (1998) is bootstrapped with a residual
   moving block bootstrap, which allows for the volatility clustering found in
   the residual diagnostics, and contrasted with wild and i.i.d. schemes.
4. Is the linkage stable? Sub-periods split at the 17 November 2014 launch of
   Shanghai-Hong Kong Stock Connect, and a 500-day rolling window.

All random draws come from numpy Generators seeded with SEED.
"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from statsmodels.tsa.api import VAR

import linkage_methods as lm
from linkage_methods import diebold_mariano  # noqa: F401  (kept importable from here)

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
EVAL_DAYS = 500
REFIT_EVERY = 20
LAGS = (1, 7)
HOLDOUT = 20            # the main notebook's untouched holdout, kept for comparability
HORIZONS = (1, 5, 10)
SEED = 20211231
BOOT_REPS = 999
BLOCK = 20              # residual block length (about one trading month)
LOSS_BLOCK = 10         # block length for forecast-loss bootstrap intervals
LOSS_REPS = 4999
LONG_EVAL = 1000        # longest evaluation window for the extended model set
ROLLING_WINDOW = 1000   # estimation window of the rolling-window VAR(7)
INNER_VALIDATION = 250  # inner validation days used to choose the ridge penalty
RIDGE_GRID = (0.0, 0.001, 0.003, 0.01, 0.03, 0.1, 0.3, 1.0, 3.0, 10.0)   # times n
CONNECT = pd.Timestamp("2014-11-17")   # Shanghai-Hong Kong Stock Connect launch
LINKAGE_WINDOW = 500
MODELS = {"zero": "Zero return", "mean": "Historical mean", "ar1": "AR(1) own lags",
          "ar7": "AR(7) own lags", "var1": "VAR(1)", "var7": "VAR(7)",
          "var_aic": "VAR, AIC re-selected", "var_bic": "VAR, BIC re-selected",
          "ridge7": "Ridge VAR(7), inner CV", "var7_roll": "VAR(7), 1,000-day window"}
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10,
                     "axes.spines.top": False, "axes.spines.right": False})


def load_returns() -> pd.DataFrame:
    """Daily log returns in percent, sorted by date; same construction as the notebook."""
    return lm.load_returns(ROOT)


def rolling_forecasts(returns: pd.DataFrame) -> pd.DataFrame:
    """One-step forecasts for the last EVAL_DAYS days, using only earlier data."""
    start = len(returns) - EVAL_DAYS
    rows, fits = [], {}
    for t in range(start, len(returns)):
        if (t - start) % REFIT_EVERY == 0:
            history = returns.iloc[:t]
            fits = {p: VAR(history.reset_index(drop=True)).fit(p, trend="c") for p in LAGS}
            mean = history.mean()
        row = {"date": returns.index[t].date()}
        for name in returns.columns:
            row[f"actual_{name}"] = returns.iloc[t][name]
            row[f"mean_{name}"] = mean[name]
            row[f"zero_{name}"] = 0.0
        for p, fit in fits.items():
            lagged = returns.iloc[t - p:t].to_numpy()       # strictly before day t
            forecast = fit.forecast(lagged, steps=1)[0]
            for index, name in enumerate(returns.columns):
                row[f"var{p}_{name}"] = forecast[index]
        rows.append(row)
    return pd.DataFrame(rows)


def forecast_tests(table: pd.DataFrame, names) -> pd.DataFrame:
    rows = []
    for name in names:
        actual = table[f"actual_{name}"].to_numpy()
        zero_sq = actual ** 2
        for model in ("var1", "var7", "mean"):
            error = table[f"{model}_{name}"].to_numpy() - actual
            for loss, values, base in (("squared", error ** 2, zero_sq),
                                       ("absolute", np.abs(error), np.abs(actual))):
                dm, p = lm.diebold_mariano(values, base)
                rows.append({"series": name, "model": model, "loss": loss,
                             "model_loss": float(values.mean()), "zero_loss": float(base.mean()),
                             "relative_to_zero": float(values.mean() / base.mean()),
                             "dm_stat": dm, "p_value": p})
    return pd.DataFrame(rows)


def generalized_fevd(fit, horizon: int) -> np.ndarray:
    """Pesaran-Shin generalized FEVD from a statsmodels fit; [response, horizon, shock]."""
    sigma = fit.sigma_u.to_numpy() if hasattr(fit.sigma_u, "to_numpy") else fit.sigma_u
    return lm.generalized_fevd_from(fit.ma_rep(horizon - 1), np.asarray(sigma))

def decompositions(train: pd.DataFrame) -> tuple[pd.DataFrame, float]:
    rows = []
    fit = VAR(train.reset_index(drop=True)).fit(7, trend="c")
    general = generalized_fevd(fit, max(HORIZONS))
    names = list(train.columns)
    for order in (["SZH", "XGH"], ["XGH", "SZH"]):
        cholesky = VAR(train[order].reset_index(drop=True)).fit(7, trend="c").fevd(max(HORIZONS)).decomp
        for h in HORIZONS:
            rows.append({"method": f"Cholesky [{', '.join(order)}]", "response": "XGH",
                         "shock": "SZH", "horizon": h,
                         "share_pct": 100 * cholesky[order.index("XGH"), h - 1, order.index("SZH")]})
    for h in HORIZONS:
        rows.append({"method": "Generalized (order-free)", "response": "XGH", "shock": "SZH",
                     "horizon": h,
                     "share_pct": 100 * general[names.index("XGH"), h - 1, names.index("SZH")]})
    residual = fit.resid.to_numpy() if hasattr(fit.resid, "to_numpy") else fit.resid
    correlation = float(np.corrcoef(residual.T)[0, 1])
    return pd.DataFrame(rows), correlation


def figure(tests: pd.DataFrame, fevd: pd.DataFrame, correlation: float) -> None:
    fig, (left, right) = plt.subplots(1, 2, figsize=(12, 4.6))
    sq = tests[(tests["loss"] == "squared")].copy()
    labels = {"var1": "VAR(1)", "var7": "VAR(7)", "mean": "Historical mean"}
    colours = {"SZH": "#1f6fb2", "XGH": "#e8a33d"}
    width = 0.36
    for offset, name in ((-width / 2, "SZH"), (width / 2, "XGH")):
        part = sq[sq["series"] == name].reset_index(drop=True)
        bars = left.bar(np.arange(len(part)) + offset, 100 * (part["relative_to_zero"] - 1),
                        width, color=colours[name], label=name)
        for bar, p in zip(bars, part["p_value"]):
            y = max(bar.get_height(), 0)
            left.text(bar.get_x() + bar.get_width() / 2, y + 0.06,
                      f"p={p:.2f}", ha="center", va="bottom", fontsize=8, color="#425362")
    top = 100 * (sq["relative_to_zero"].max() - 1)
    left.set_ylim(min(-0.3, 100 * (sq["relative_to_zero"].min() - 1) - 0.1), top * 1.18)
    left.axhline(0, color="#425362", linewidth=1)
    left.set_xticks(range(3), [labels[m] for m in ("var1", "var7", "mean")])
    left.set_ylabel("MSE vs zero-return forecast (%)")
    left.set_title(f"{EVAL_DAYS} one-step forecasts, refit every {REFIT_EVERY} days\n"
                   "above 0 is worse than predicting no change; DM p-values")
    left.legend(title="Market")

    for method, colour in (("Cholesky [SZH, XGH]", "#d9534f"), ("Cholesky [XGH, SZH]", "#8a99a8"),
                           ("Generalized (order-free)", "#14252c")):
        part = fevd[fevd["method"] == method]
        right.plot(part["horizon"], part["share_pct"], marker="o", linewidth=2.2,
                   color=colour, label=method)
    right.set_xticks(HORIZONS)
    right.set_xlabel("Forecast horizon (trading days)")
    right.set_ylabel("Share of XGH forecast-error variance\nattributed to SZH shocks (%)")
    right.set_ylim(-1, 38)
    right.set_title("An order-free decomposition sits between\n"
                    f"the Cholesky extremes; same-day residual corr. = {correlation:.2f}")
    right.legend(fontsize=8.5, loc="center right")
    fig.tight_layout()
    fig.savefig(RESULTS / "robustness.png", dpi=170)
    plt.close(fig)


# ------------------------------------------------------------ extended forecasting rules
def choose_ridge(history: np.ndarray, p: int) -> np.ndarray:
    """Per-equation ridge penalty (multiple of n) chosen by inner one-step validation.

    Coefficients are estimated once on history[:-INNER_VALIDATION] and scored on
    the following INNER_VALIDATION days with realized lags, so the choice uses
    only data that precede the outer forecast origin.
    """
    inner, n_inner = history[:-INNER_VALIDATION], len(history) - INNER_VALIDATION - p
    X, Y = lm.var_design(history, p)
    X_val, Y_val = X[-INNER_VALIDATION:], Y[-INNER_VALIDATION:]
    scores = []
    for multiple in RIDGE_GRID:
        fit = lm.fit_var(inner, p, ridge=multiple * n_inner)
        scores.append(((X_val @ fit["B"] - Y_val) ** 2).mean(axis=0))
    return np.asarray(RIDGE_GRID)[np.argmin(np.vstack(scores), axis=0)]


def selected_lags(history: pd.DataFrame) -> dict:
    """AIC and BIC lag orders (0-12) chosen on the estimation history only."""
    orders = VAR(history.reset_index(drop=True)).select_order(maxlags=12).selected_orders
    return {key: int(orders[key]) for key in ("aic", "bic")}


def model_forecasts(returns: pd.DataFrame, eval_days: int = LONG_EVAL,
                    refit_every: int = REFIT_EVERY) -> pd.DataFrame:
    """One-step forecasts of every rule in MODELS; each fit ends before the forecast day."""
    y = returns.to_numpy()
    names = list(returns.columns)
    start = len(returns) - eval_days
    rows, fits = [], {}
    for t in range(start, len(returns)):
        if (t - start) % refit_every == 0:
            history = y[:t]
            orders = selected_lags(returns.iloc[:t])
            aic, bic = orders["aic"], orders["bic"]
            penalty = choose_ridge(history, 7)
            fits = {"mean": lm.fit_var(history, 0), "var1": lm.fit_var(history, 1),
                    "var7": lm.fit_var(history, 7), "var_aic": lm.fit_var(history, aic),
                    "var_bic": lm.fit_var(history, bic),
                    "ridge7": lm.fit_var(history, 7, ridge=penalty * (len(history) - 7)),
                    "var7_roll": lm.fit_var(history[-ROLLING_WINDOW:], 7)}
            own = {p: [lm.fit_var(history[:, [i]], p) for i in range(len(names))] for p in LAGS}
            meta = {"aic_lag": aic, "bic_lag": bic,
                    **{f"ridge_multiple_{n}": penalty[i] for i, n in enumerate(names)}}
        row = {"date": returns.index[t].date(), **meta}
        past = y[:t]
        for i, name in enumerate(names):
            row[f"actual_{name}"] = y[t, i]
            row[f"zero_{name}"] = 0.0
        for key, fit in fits.items():
            forecast = lm.forecast_one(fit, past)
            for i, name in enumerate(names):
                row[f"{key}_{name}"] = forecast[i]
        for p, per_series in own.items():
            for i, name in enumerate(names):
                row[f"ar{p}_{name}"] = lm.forecast_one(per_series[i], past[:, [i]])[0]
        rows.append(row)
    return pd.DataFrame(rows)

def model_tests(table: pd.DataFrame, names, windows=(250, EVAL_DAYS, LONG_EVAL)) -> pd.DataFrame:
    """Every rule against the zero forecast on each trailing window.

    DM is two-sided; Clark-West is one-sided for 'the model adds information
    beyond zero' (every rule nests the zero forecast); Holm adjusts the DM
    squared-loss p-values within each window across all rules and markets.
    """
    rows = []
    for window in windows:
        part = table.iloc[-window:]
        for name in names:
            actual = part[f"actual_{name}"].to_numpy()
            for offset, model in enumerate(m for m in MODELS if m != "zero"):
                forecast = part[f"{model}_{name}"].to_numpy()
                error = forecast - actual
                dm, dm_p = lm.diebold_mariano(error ** 2, actual ** 2)
                dm_abs, dm_abs_p = lm.diebold_mariano(np.abs(error), np.abs(actual))
                cw, cw_p = lm.clark_west(actual, np.zeros_like(actual), forecast)
                low, high = lm.loss_ratio_interval(error ** 2, actual ** 2, LOSS_BLOCK, LOSS_REPS,
                                                   SEED + window + offset)
                rows.append({"window": window, "first": str(part["date"].iloc[0]),
                             "series": name, "model": model, "label": MODELS[model],
                             "relative_mse": float((error ** 2).mean() / (actual ** 2).mean()),
                             "relative_mse_ci_low": low, "relative_mse_ci_high": high,
                             "dm_stat": dm, "dm_p": dm_p,
                             "relative_mae": float(np.abs(error).mean() / np.abs(actual).mean()),
                             "dm_abs_p": dm_abs_p, "cw_stat": cw, "cw_p": cw_p})
    tests = pd.DataFrame(rows)
    tests["dm_p_holm"] = np.nan
    for window, group in tests.groupby("window"):
        tests.loc[group.index, "dm_p_holm"] = lm.holm(group["dm_p"])
    return tests


def ablation_tests(table: pd.DataFrame, names) -> pd.DataFrame:
    """Out-of-sample Granger: VAR(p) against AR(p) with identical own lags."""
    part = table.iloc[-EVAL_DAYS:]
    rows = []
    for p in LAGS:
        for name in names:
            actual = part[f"actual_{name}"].to_numpy()
            small, large = part[f"ar{p}_{name}"].to_numpy(), part[f"var{p}_{name}"].to_numpy()
            dm, dm_p = lm.diebold_mariano((large - actual) ** 2, (small - actual) ** 2)
            cw, cw_p = lm.clark_west(actual, small, large)
            other = [n for n in names if n != name][0]
            rows.append({"lags": p, "series": name, "added_lags_of": other,
                         "mse_ar": float(((small - actual) ** 2).mean()),
                         "mse_var": float(((large - actual) ** 2).mean()),
                         "relative_mse_var_to_ar": float(((large - actual) ** 2).mean()
                                                         / ((small - actual) ** 2).mean()),
                         "dm_stat": dm, "dm_p": dm_p, "cw_stat": cw, "cw_p": cw_p})
    return pd.DataFrame(rows)


def sensitivity(returns: pd.DataFrame, table: pd.DataFrame, train: pd.DataFrame) -> pd.DataFrame:
    """VAR(7) vs zero under alternative HAC lags and refit frequency; GFEVD by lag and block."""
    rows = []
    part = table.iloc[-EVAL_DAYS:]
    for name in returns.columns:
        actual = part[f"actual_{name}"].to_numpy()
        loss = (part[f"var7_{name}"].to_numpy() - actual) ** 2
        for lags in (0, 5, 10, 20):
            stat, p = lm.diebold_mariano(loss, actual ** 2, lags=lags)
            rows.append({"check": "DM HAC lags", "setting": lags, "series": name,
                         "value": float(loss.mean() / (actual ** 2).mean()), "stat": stat, "p": p})
    y_all, start = returns.to_numpy(), len(returns) - EVAL_DAYS
    daily = np.array([lm.forecast_one(lm.fit_var(y_all[:t], 7), y_all[:t])
                      for t in range(start, len(returns))])
    for index, name in enumerate(returns.columns):
        actual = y_all[start:, index]
        loss = (daily[:, index] - actual) ** 2
        stat, p = lm.diebold_mariano(loss, actual ** 2)
        rows.append({"check": "Refit every day", "setting": 1, "series": name,
                     "value": float(loss.mean() / (actual ** 2).mean()), "stat": stat, "p": p})
    y = train.to_numpy()
    for p in (1, 2, 5, 7, 10, 12):
        stat = lm.linkage_statistics(lm.fit_var(y, p))
        rows.append({"check": "GFEVD by VAR lag", "setting": p, "series": "XGH<-SZH",
                     "value": stat["generalized"], "stat": np.nan, "p": np.nan})
    for block in (5, 10, 50):
        draws = lm.bootstrap_linkage(y, 7, 499, SEED + block, "mbb", block=block)["generalized"]
        rows.append({"check": "MBB block length, 95% CI width", "setting": block,
                     "series": "XGH<-SZH",
                     "value": float(np.quantile(draws, .975) - np.quantile(draws, .025)),
                     "stat": np.nan, "p": np.nan})
    return pd.DataFrame(rows)


def error_analysis(table: pd.DataFrame, returns: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Where VAR(7) loses to zero: trailing-volatility terciles and the worst days.

    Volatility is the standard deviation of the previous 20 returns, known
    before the forecast day. Tercile cut-offs are computed over the evaluation
    window, so the split is descriptive, not a tradable rule.
    """
    part = table.iloc[-EVAL_DAYS:].reset_index(drop=True)
    trailing = returns.rolling(20).std().shift(1)
    trailing.index = trailing.index.date
    rows, worst = [], {}
    for name in returns.columns:
        actual = part[f"actual_{name}"].to_numpy()
        excess = (part[f"var7_{name}"].to_numpy() - actual) ** 2 - actual ** 2
        vol = trailing.loc[part["date"], name].to_numpy()
        terciles = pd.qcut(vol, 3, labels=["low", "middle", "high"])
        for label in ("low", "middle", "high"):
            mask = np.asarray(terciles == label)
            rows.append({"series": name, "volatility_tercile": label, "days": int(mask.sum()),
                         "mean_trailing_vol": float(vol[mask].mean()),
                         "mean_excess_sq_loss": float(excess[mask].mean()),
                         "share_of_total_excess": float(excess[mask].sum() / excess.sum()),
                         "relative_mse": float(((excess + actual ** 2)[mask]).mean()
                                               / (actual[mask] ** 2).mean())})
        order = np.argsort(excess)[::-1]
        worst[name] = {"total_excess": float(excess.sum()),
                       "top5_share": float(excess[order[:5]].sum() / excess.sum()),
                       "top5_dates": [str(part["date"].iloc[i]) for i in order[:5]],
                       "days_var7_better": int((excess < 0).sum())}
    return pd.DataFrame(rows), worst

# ---------------------------------------------------------------- linkage uncertainty
STAT_LABELS = {"generalized": "Generalized FEVD (%)", "cholesky_szh_first": "Cholesky [SZH, XGH] (%)",
               "cholesky_xgh_first": "Cholesky [XGH, SZH] (%)",
               "residual_correlation": "Same-day residual correlation"}


def interval_rows(label: str, estimate: dict, draws: pd.DataFrame, **extra) -> list[dict]:
    rows = []
    for key in STAT_LABELS:
        rows.append({"sample": label, "statistic": key, "estimate": float(estimate[key]),
                     "boot_mean": float(draws[key].mean()), "boot_sd": float(draws[key].std()),
                     "ci_low": float(draws[key].quantile(.025)),
                     "ci_high": float(draws[key].quantile(.975)), **extra})
    return rows


def bootstrap_table(train: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    y = train.to_numpy()
    estimate = lm.linkage_statistics(lm.fit_var(y, 7))
    rows, draws = [], {}
    for scheme in ("mbb", "wild", "iid"):
        draws[scheme] = lm.bootstrap_linkage(y, 7, BOOT_REPS, SEED, scheme, block=BLOCK)
        rows += interval_rows("Full training sample", estimate, draws[scheme], scheme=scheme,
                              reps=BOOT_REPS, block=BLOCK if scheme == "mbb" else np.nan)
    return pd.DataFrame(rows), draws


def subsample_table(train: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """VAR(7) linkage, MBB intervals and HC3 Granger p-values in three sub-periods."""
    periods = {"Before Stock Connect": train.loc[:CONNECT - pd.Timedelta(days=1)],
               "Stock Connect to 2018": train.loc[CONNECT:"2018-12-31"],
               "2019 to end of training": train.loc["2019-01-01":]}
    rows, draws = [], {}
    for index, (label, frame) in enumerate(periods.items()):
        y = frame.to_numpy()
        fit = lm.fit_var(y, 7)
        draws[label] = lm.bootstrap_linkage(y, 7, BOOT_REPS, SEED + 100 + index, "mbb", block=BLOCK)
        granger = {f"{c}->{r}": lm.granger_wald(y, 7, ci, ri)["HC3"]["p"]
                   for c, r, ci, ri in (("SZH", "XGH", 0, 1), ("XGH", "SZH", 1, 0))}
        rows += interval_rows(label, lm.linkage_statistics(fit), draws[label], scheme="mbb",
                              first=str(frame.index[0].date()), last=str(frame.index[-1].date()),
                              days=len(frame), granger_hc3_p_szh_to_xgh=granger["SZH->XGH"],
                              granger_hc3_p_xgh_to_szh=granger["XGH->SZH"])
    return pd.DataFrame(rows), draws


def rolling_linkage(train: pd.DataFrame) -> pd.DataFrame:
    y, rows = train.to_numpy(), []
    for end in range(LINKAGE_WINDOW, len(train) + 1, REFIT_EVERY):
        stat = lm.linkage_statistics(lm.fit_var(y[end - LINKAGE_WINDOW:end], 7))
        rows.append({"window_end": str(train.index[end - 1].date()), **stat})
    return pd.DataFrame(rows)


def granger_table(train: pd.DataFrame) -> pd.DataFrame:
    y, rows = train.to_numpy(), []
    for cause, response, ci, ri in (("SZH", "XGH", 0, 1), ("XGH", "SZH", 1, 0)):
        for covariance, result in lm.granger_wald(y, 7, ci, ri).items():
            rows.append({"direction": f"{cause} -> {response}", "covariance": covariance,
                         "lags": 7, "F": result["F"], "p_value": result["p"]})
    return pd.DataFrame(rows)

# -------------------------------------------------------------------------------- figures
COLOURS = {"SZH": "#1f6fb2", "XGH": "#e8a33d"}


def forecast_figure(tests: pd.DataFrame, table: pd.DataFrame) -> None:
    fig, (left, right) = plt.subplots(1, 2, figsize=(12, 5.2), gridspec_kw={"width_ratios": [1.1, 1]})
    part = tests[tests["window"] == EVAL_DAYS]
    models = [m for m in MODELS if m != "zero"]
    for shift, name in ((-0.17, "SZH"), (0.17, "XGH")):
        rows = part[part["series"] == name].set_index("model").loc[models]
        y = np.arange(len(models)) + shift
        centre = 100 * (rows["relative_mse"] - 1)
        left.errorbar(centre, y, xerr=[centre - 100 * (rows["relative_mse_ci_low"] - 1),
                                       100 * (rows["relative_mse_ci_high"] - 1) - centre],
                      fmt="o", color=COLOURS[name], capsize=2.5, ms=5, label=name)
    left.axvline(0, color="#425362", linewidth=1)
    left.set_yticks(range(len(models)), [MODELS[m] for m in models])
    left.invert_yaxis()
    left.set_xlabel("MSE relative to zero-return forecast (%)\n95% circular block-bootstrap interval")
    left.set_title(f"Ten forecasting rules, last {EVAL_DAYS} days\nright of 0 = worse than predicting no change")
    left.legend(title="Market", loc="lower right")

    dates = pd.to_datetime(table["date"]).iloc[-EVAL_DAYS:]
    for name in ("SZH", "XGH"):
        actual = table[f"actual_{name}"].iloc[-EVAL_DAYS:]
        for model, style in (("var7", "-"), ("ridge7", "--")):
            gain = (actual ** 2 - (table[f"{model}_{name}"].iloc[-EVAL_DAYS:] - actual) ** 2).cumsum()
            right.plot(dates, gain, style, color=COLOURS[name], linewidth=1.6,
                       label=f"{MODELS[model]}, {name}")
    right.axhline(0, color="#425362", linewidth=1)
    right.set_ylabel("Cumulative squared-error gain over zero\n(percentage points squared)")
    right.set_title("Cumulative gain over the zero forecast\nfalling = the model is losing")
    right.legend(fontsize=8)
    right.tick_params(axis="x", rotation=30)
    fig.tight_layout()
    fig.savefig(RESULTS / "robustness_forecasts.png", dpi=160)
    plt.close(fig)


def linkage_figure(draws: dict, rolling: pd.DataFrame, subsamples: pd.DataFrame,
                   estimate: float) -> None:
    fig, (left, right) = plt.subplots(1, 2, figsize=(12, 4.8), gridspec_kw={"width_ratios": [1, 1.25]})
    styles = {"mbb": ("#14252c", "Moving block (preferred)"), "iid": ("#8a99a8", "i.i.d. residuals"),
              "wild": ("#d9534f", "Wild (Rademacher)")}
    bins = np.linspace(min(d["generalized"].min() for d in draws.values()) - .2,
                       max(d["generalized"].max() for d in draws.values()) + .2, 60)
    for scheme, (colour, label) in styles.items():
        left.hist(draws[scheme]["generalized"], bins=bins, histtype="step", linewidth=1.8,
                  color=colour, label=label, density=True)
    left.axvline(estimate, color="#146964", linestyle=":", linewidth=1.5, label=f"Estimate {estimate:.1f}%")
    left.set_xlabel("Generalized FEVD share, SZH shocks in XGH at h=10 (%)")
    left.set_ylabel("Bootstrap density")
    left.set_title(f"{BOOT_REPS} bootstrap replications per scheme\n"
                   "the wild scheme cannot vary the residual covariance")
    left.legend(fontsize=8)

    ends = pd.to_datetime(rolling["window_end"])
    right.plot(ends, rolling["generalized"], color="#14252c", linewidth=1.8,
               label=f"Generalized, {LINKAGE_WINDOW}-day window")
    right.plot(ends, rolling["cholesky_szh_first"], color="#d9534f", linewidth=1, alpha=.7,
               label="Cholesky [SZH, XGH]")
    right.plot(ends, rolling["cholesky_xgh_first"], color="#8a99a8", linewidth=1, alpha=.9,
               label="Cholesky [XGH, SZH]")
    gen = subsamples[subsamples["statistic"] == "generalized"]
    for row in gen.itertuples():
        span = pd.to_datetime([row.first, row.last])
        right.fill_between(span, row.ci_low, row.ci_high, color="#146964", alpha=.15, linewidth=0)
        right.plot(span, [row.estimate] * 2, color="#146964", linewidth=2.6)
    right.axvline(CONNECT, color="#425362", linestyle="--", linewidth=1)
    right.text(CONNECT, right.get_ylim()[1] * 0.97, " Stock Connect", fontsize=8, va="top", color="#425362")
    right.set_ylabel("Share of XGH 10-step variance\nfrom SZH shocks (%)")
    right.set_title("Rolling-window shares (line, dated at window end) and\n"
                    "sub-period estimates with 95% MBB intervals (green bands)")
    right.legend(fontsize=8, loc="upper left")
    fig.tight_layout()
    fig.savefig(RESULTS / "robustness_linkage.png", dpi=160)
    plt.close(fig)

# ----------------------------------------------------------------------------------- main
def r(value, digits=4):
    return None if value is None or not np.isfinite(value) else round(float(value), digits)


def main() -> None:
    RESULTS.mkdir(exist_ok=True)
    returns = load_returns()
    names = list(returns.columns)
    train = returns.iloc[:-HOLDOUT]
    table = rolling_forecasts(returns)
    tests = forecast_tests(table, names)
    fevd, correlation = decompositions(train)
    figure(tests, fevd, correlation)

    models = model_forecasts(returns)
    recent = models.iloc[-EVAL_DAYS:].reset_index(drop=True)
    for name in names:   # own OLS must reproduce the statsmodels forecasts exactly
        for p in LAGS:
            if not np.allclose(recent[f"var{p}_{name}"], table[f"var{p}_{name}"], rtol=0, atol=1e-9):
                raise AssertionError(f"OLS VAR({p}) forecasts differ from statsmodels for {name}")
    model_table = model_tests(models, names)
    ablation = ablation_tests(models, names)
    checks = sensitivity(returns, models, train)
    errors, worst = error_analysis(models, returns)
    fit = lm.fit_var(train.to_numpy(), 7)
    diagnostics = pd.DataFrame(lm.residual_diagnostics(fit["resid"], names))
    granger = granger_table(train)
    boot, draws = bootstrap_table(train)
    subsamples, sub_draws = subsample_table(train)
    rolling = rolling_linkage(train)
    estimate = lm.linkage_statistics(fit)
    forecast_figure(model_table, models)
    linkage_figure(draws, rolling, subsamples, estimate["generalized"])

    for frame, filename in ((table, "robustness_rolling_forecasts"), (tests, "robustness_forecast_tests"),
                            (fevd, "robustness_gfevd"), (models, "robustness_model_forecasts"),
                            (model_table, "robustness_model_tests"), (ablation, "robustness_ablation_tests"),
                            (checks, "robustness_sensitivity"), (errors, "robustness_error_analysis"),
                            (diagnostics, "robustness_residual_diagnostics"),
                            (granger, "robustness_granger_robust"), (boot, "robustness_bootstrap"),
                            (subsamples, "robustness_subsamples"), (rolling, "robustness_rolling_linkage")):
        frame.to_csv(RESULTS / f"{filename}.csv", index=False)

    window = model_table[model_table["window"] == EVAL_DAYS]
    first, last = (sub_draws[k]["generalized"].to_numpy()
                   for k in ("Before Stock Connect", "2019 to end of training"))
    gen = boot[boot["statistic"] == "generalized"].set_index("scheme")
    summary = {
        "evaluation": {"days": EVAL_DAYS, "first": str(table["date"].iloc[0]),
                       "last": str(table["date"].iloc[-1]), "refit_every_days": REFIT_EVERY,
                       "window": "expanding, ends before each forecast day"},
        "squared_loss": {f"{x.model} {x.series}": {"relative_mse_to_zero": round(x.relative_to_zero, 4),
                                                  "dm_stat": round(x.dm_stat, 3), "p": round(x.p_value, 3)}
                         for x in tests[tests["loss"] == "squared"].itertuples()},
        "absolute_loss": {f"{x.model} {x.series}": {"relative_mae_to_zero": round(x.relative_to_zero, 4),
                                                   "p": round(x.p_value, 3)}
                          for x in tests[tests["loss"] == "absolute"].itertuples()},
        "fevd_xgh_from_szh_h10_pct": {x.method: round(x.share_pct, 2)
                                      for x in fevd[fevd["horizon"] == 10].itertuples()},
        "same_day_residual_correlation": round(correlation, 3),
        "extended": {
            "seed": SEED, "bootstrap_reps": BOOT_REPS, "residual_block": BLOCK,
            "loss_block": LOSS_BLOCK, "loss_bootstrap_reps": LOSS_REPS,
            "models_beating_zero_mse_500": sorted(f"{x.model} {x.series}" for x in window.itertuples()
                                                  if x.relative_mse < 1),
            "holm_significant_500": sorted(f"{x.model} {x.series}" for x in window.itertuples()
                                           if x.dm_p_holm < 0.05),
            "clark_west_p_below_005_any_window": sorted(
                f"{x.model} {x.series} ({x.window})" for x in model_table.itertuples() if x.cw_p < 0.05),
            "models_500": {f"{x.model} {x.series}": {"relative_mse": r(x.relative_mse),
                                                     "ci": [r(x.relative_mse_ci_low), r(x.relative_mse_ci_high)],
                                                     "dm_p": r(x.dm_p, 3), "dm_p_holm": r(x.dm_p_holm, 3),
                                                     "cw_p": r(x.cw_p, 3)} for x in window.itertuples()},
            "ablation_var_vs_ar": {f"VAR({x.lags}) vs AR({x.lags}) {x.series}": {
                "relative_mse": r(x.relative_mse_var_to_ar), "dm_p": r(x.dm_p, 3), "cw_p": r(x.cw_p, 3)}
                for x in ablation.itertuples()},
            "var7_error_analysis": worst,
            "residual_diagnostics": {x.series: {"arch_lm_p": float(f"{x.arch_lm_p:.3g}"),
                                                "excess_kurtosis": r(x.excess_kurtosis, 2)}
                                     for x in diagnostics.itertuples()},
            "granger_p": {f"{x.direction} {x.covariance}": r(x.p_value, 3) for x in granger.itertuples()},
            "gfevd_h10_ci_pct": {s: [r(gen.loc[s, "ci_low"], 2), r(gen.loc[s, "ci_high"], 2)]
                                 for s in gen.index},
            "subsample_gfevd_h10_pct": {x.sample: {"estimate": r(x.estimate, 2),
                                                   "ci": [r(x.ci_low, 2), r(x.ci_high, 2)], "days": x.days}
                                        for x in subsamples[subsamples["statistic"] == "generalized"].itertuples()},
            "gfevd_change_2019_minus_pre_connect_ci": [r(np.quantile(last - first, .025), 2),
                                                       r(np.quantile(last - first, .975), 2)],
            "rolling_gfevd_range_pct": [r(rolling["generalized"].min(), 2), r(rolling["generalized"].max(), 2)],
        },
    }
    (RESULTS / "robustness_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()