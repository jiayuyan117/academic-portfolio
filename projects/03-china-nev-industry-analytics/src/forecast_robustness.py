"""Robustness layer for the market-sizing backtest; run by market_backtest.py.

Input  : data/01_*.csv through market_backtest.load_share()
Output : results/robustness/*.csv, *.png, robustness_findings.json
         results/manifest.json   SHA-256 of every results file and both inputs

market_backtest.py asks whether a 2020-2024 analyst could have forecast the NEV
share. This module asks how far those answers can be trusted.

1. Stronger and different baselines on the same rolling origins: random walk
   with drift, a logit-scale trend, a Gompertz curve (asymmetric S-curve), and
   an equal-weight combination of the four data-fitted models. The combination
   rule was written after the original six-model results were known, so it is
   not a pre-registered forecast.
2. Uncertainty with five origins. Forecasts from one origin share a fit, so the
   origin is the resampling unit. All 5^5 = 3125 origin resamples are
   enumerated (no random seed), and exact sign-flip tests use all 2^5 sign
   patterns. With five origins the smallest attainable two-sided p is 0.0625.
3. Ceiling identification. A profile least-squares curve over fixed ceilings,
   with an approximate 95% set from the F-based threshold
   SSE <= SSE_min * (1 + F(0.95; 1, n-3) / (n-3)), plus leave-one-year-out
   refits of the fitted ceiling. Both assume roughly i.i.d. fit errors, which
   an 11-point annual series cannot verify.
4. Ablation of the trend window (2-5 years, linear and logit scale).
5. 2026-2028 scenarios from the full 2015-2025 sample. These are unvalidated
   projections, kept separate from the backtest.
"""

from __future__ import annotations

import hashlib
import itertools
import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.optimize import curve_fit
from scipy.stats import f as f_dist

import market_backtest as mb

OUT = mb.RESULTS / "robustness"
ORIGINS = mb.ORIGINS
REFERENCE = "Linear trend, last 3 years"
COMBINED = "Combination of data-fitted models"
DATA_FITTED = ["Linear trend, last 3 years", "Logit trend, last 3 years",
               "S-curve, fitted ceiling", "Gompertz, fitted ceiling"]
ORIGINAL = ["Naive (last value)", "Linear trend, last 3 years", "S-curve, fitted ceiling",
            *[f"S-curve, ceiling {c}%" for c in mb.FIXED_CEILINGS]]
SCENARIO_YEARS = [2026, 2027, 2028]
plt.rcParams.update({"font.family": "DejaVu Sans", "axes.titleweight": "bold"})


def gompertz(t, ceiling, rate, midpoint):
    return ceiling * np.exp(-np.exp(-rate * (t - midpoint)))


def fit_gompertz(years: np.ndarray, share: np.ndarray) -> np.ndarray:
    """Least-squares Gompertz curve with the same bounds as the logistic fit."""
    params, _ = curve_fit(gompertz, years, share,
                          p0=[max(60, share.max() + 1), 0.3, years[-1]],
                          bounds=([share.max(), 0.01, 2010], [100, 3, 2045]),
                          maxfev=20000)
    return params


def linear_trend(years, values, targets, window: int) -> np.ndarray:
    slope, intercept = np.polyfit(years[-window:], values[-window:], 1)
    return np.clip(intercept + slope * targets, 0, 100)


def logit_trend(years, values, targets, window: int) -> np.ndarray:
    """Straight line on log(p / (100 - p)); stays inside 0-100 by construction."""
    z = np.log(values[-window:] / (100 - values[-window:]))
    slope, intercept = np.polyfit(years[-window:], z, 1)
    return 100 / (1 + np.exp(-(intercept + slope * targets)))


def model_forecasts(seen: pd.Series, targets: np.ndarray) -> dict[str, np.ndarray]:
    """Every model's forecast for `targets`, fitted on `seen` (data to the origin) only."""
    years, values = seen.index.to_numpy(float), seen.to_numpy()
    targets = np.asarray(targets, float)
    drift = (values[-1] - values[0]) / (len(values) - 1)
    out = {
        "Naive (last value)": np.full(len(targets), values[-1]),
        "Drift (mean annual change)": np.clip(values[-1] + drift * (targets - years[-1]), 0, 100),
        "Linear trend, last 3 years": linear_trend(years, values, targets, 3),
        "Logit trend, last 3 years": logit_trend(years, values, targets, 3),
        "S-curve, fitted ceiling": mb.logistic(targets, *mb.fit_logistic(years, values, None)),
        "Gompertz, fitted ceiling": gompertz(targets, *fit_gompertz(years, values)),
    }
    for ceiling in mb.FIXED_CEILINGS:
        out[f"S-curve, ceiling {ceiling}%"] = mb.logistic(
            targets, *mb.fit_logistic(years, values, ceiling))
    out[COMBINED] = np.mean([out[name] for name in DATA_FITTED], axis=0)
    return out


def extended_forecasts(share: pd.Series, origins=ORIGINS) -> pd.DataFrame:
    rows = []
    for origin in origins:
        targets = np.arange(origin + 1, mb.LAST_YEAR + 1)
        for name, prediction in model_forecasts(share.loc[:origin], targets).items():
            for target, value in zip(targets, prediction):
                rows.append({"origin": origin, "model": name, "target_year": int(target),
                             "horizon": int(target - origin), "forecast": float(value),
                             "actual": float(share[target]),
                             "error": float(value - share[target])})
    return pd.DataFrame(rows)


def sign_flip_p(values) -> float:
    """Exact two-sided sign-flip p-value for a zero mean, over all 2^n sign patterns."""
    values = np.asarray(values, float)
    signs = np.array(list(itertools.product([1, -1], repeat=len(values))))
    observed = abs(values.mean())
    return float(np.mean(np.abs((signs * values).mean(axis=1)) >= observed - 1e-12))


def origin_resamples(count: int) -> np.ndarray:
    """All count^count ordered origin resamples with replacement (exact bootstrap)."""
    return np.array(list(itertools.product(range(count), repeat=count)))


def origin_bootstrap(table: pd.DataFrame, models: list[str]) -> dict[str, np.ndarray]:
    """Pooled MAE of each model under every origin resample."""
    origins = sorted(table["origin"].unique())
    absolute = table.assign(abs_error=table["error"].abs())
    sums = absolute.pivot_table(index="model", columns="origin", values="abs_error",
                                aggfunc="sum").loc[models, origins].to_numpy()
    counts = (table[table["model"] == models[0]].groupby("origin").size()
              .loc[origins].to_numpy())
    index = origin_resamples(len(origins))
    total = counts[index].sum(axis=1)
    return {name: sums[i][index].sum(axis=1) / total for i, name in enumerate(models)}


def per_origin(table: pd.DataFrame, column: str, horizon: int | None = None) -> pd.DataFrame:
    """Origin x model mean of |error| ('abs') or signed error ('error')."""
    part = table if horizon is None else table[table["horizon"] == horizon]
    values = part["error"].abs() if column == "abs" else part["error"]
    return part.assign(value=values).pivot_table(index="origin", columns="model",
                                                 values="value", aggfunc="mean")


def model_summary(table: pd.DataFrame) -> pd.DataFrame:
    models = list(dict.fromkeys(table["model"]))
    boot = origin_bootstrap(table, models)
    loss, loss_h1 = per_origin(table, "abs"), per_origin(table, "abs", horizon=1)
    bias = per_origin(table, "error")
    reference_mae = table.loc[table["model"] == REFERENCE, "error"].abs().mean()
    rows = []
    for name in models:
        part = table[table["model"] == name]
        diff = boot[name] - boot[REFERENCE]
        rows.append({
            "model": name,
            "mae_pp": part["error"].abs().mean(),
            "mae_ci95_low": np.percentile(boot[name], 2.5),
            "mae_ci95_high": np.percentile(boot[name], 97.5),
            "rmse_pp": np.sqrt((part["error"] ** 2).mean()),
            "mae_h1_pp": part.loc[part["horizon"] == 1, "error"].abs().mean(),
            "mean_error_pp": part["error"].mean(),
            "share_under_forecast": (part["error"] < 0).mean(),
            "origins_with_negative_mean_error": int((bias[name] < 0).sum()),
            "bias_signflip_p": sign_flip_p(bias[name]),
            "mae_minus_reference_pp": part["error"].abs().mean() - reference_mae,
            "diff_ci95_low": np.percentile(diff, 2.5),
            "diff_ci95_high": np.percentile(diff, 97.5),
            "share_resamples_better_than_reference": float(np.mean(diff < -1e-12)),
            "signflip_p_vs_reference": sign_flip_p(loss[name] - loss[REFERENCE]),
            "signflip_p_vs_reference_h1": sign_flip_p(loss_h1[name] - loss_h1[REFERENCE]),
        })
    return pd.DataFrame(rows).sort_values("mae_pp", kind="stable").reset_index(drop=True)


def ceiling_profile(share: pd.Series, origins) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Profile SSE over fixed ceilings, and the approximate 95% ceiling set per origin."""
    curves, sets = [], []
    for origin in origins:
        seen = share.loc[:origin]
        years, values = seen.index.to_numpy(float), seen.to_numpy()
        n = len(values)
        free = mb.fit_logistic(years, values, None)
        sse_free = float(np.sum((mb.logistic(years, *free) - values) ** 2))
        grid = np.arange(np.floor(values.max() * 2) / 2 + 0.5, 100.0001, 0.5)
        sse = np.array([float(np.sum((mb.logistic(years, *mb.fit_logistic(
            years, values, float(c))) - values) ** 2)) for c in grid])
        sse_min = min(sse_free, float(sse.min()))
        threshold = sse_min * (1 + f_dist.ppf(0.95, 1, n - 3) / (n - 3))
        accepted = grid[sse <= threshold]
        curves += [{"origin": origin, "ceiling": float(c), "sse": float(s),
                    "relative_sse": float(s / sse_min)} for c, s in zip(grid, sse)]
        sets.append({"origin": origin, "points": n, "fitted_ceiling": float(free[0]),
                     "sse_min": sse_min, "threshold_ratio": float(threshold / sse_min),
                     "set_low": float(accepted.min()), "set_high": float(accepted.max()),
                     "set_reaches_100": bool(accepted.max() >= 100),
                     "sse_ratio_at_100": float(sse[-1] / sse_min)})
    return pd.DataFrame(curves), pd.DataFrame(sets)


def ceiling_jackknife(share: pd.Series, origins) -> pd.DataFrame:
    """Refit the free ceiling with each pre-origin year left out in turn."""
    rows = []
    for origin in origins:
        seen = share.loc[:origin]
        for dropped in seen.index:
            kept = seen.drop(dropped)
            fitted = mb.fit_logistic(kept.index.to_numpy(float), kept.to_numpy(), None)
            rows.append({"origin": origin, "dropped_year": int(dropped),
                         "fitted_ceiling": float(fitted[0])})
    return pd.DataFrame(rows)


def window_ablation(share: pd.Series) -> pd.DataFrame:
    rows = []
    for kind, function in (("linear", linear_trend), ("logit", logit_trend)):
        for window in (2, 3, 4, 5):
            errors = []
            for origin in ORIGINS:
                seen = share.loc[:origin]
                targets = np.arange(origin + 1, mb.LAST_YEAR + 1, dtype=float)
                prediction = function(seen.index.to_numpy(float), seen.to_numpy(), targets, window)
                errors += [(int(t - origin), p - share[int(t)]) for t, p in zip(targets, prediction)]
            frame = pd.DataFrame(errors, columns=["horizon", "error"])
            rows.append({"trend_scale": kind, "window_years": window,
                         "mae_pp": frame["error"].abs().mean(),
                         "mae_h1_pp": frame.loc[frame["horizon"] == 1, "error"].abs().mean(),
                         "mean_error_pp": frame["error"].mean()})
    return pd.DataFrame(rows)


def scenarios(share: pd.Series, ceiling_set: pd.Series) -> pd.DataFrame:
    """2026-2028 projections from the full sample; unvalidated, for scenario framing only."""
    years, values = share.index.to_numpy(float), share.to_numpy()
    targets = np.array(SCENARIO_YEARS, float)
    out = model_forecasts(share, targets)
    for label in ("set_low", "set_high"):
        ceiling = float(ceiling_set[label])
        out[f"S-curve, ceiling {ceiling:g}% (profile-set {label[4:]})"] = mb.logistic(
            targets, *mb.fit_logistic(years, values, ceiling))
    return pd.DataFrame([{"model": name, **{str(int(t)): float(v) for t, v in zip(targets, p)}}
                         for name, p in out.items()])


def figure_ceiling(curves: pd.DataFrame, sets: pd.DataFrame, jack: pd.DataFrame) -> None:
    colours = dict(zip(sets["origin"], ["#b8c4cf", "#8a99a8", "#5d7f99", "#1f6fb2",
                                        "#e8a33d", "#d9534f"]))
    fig, (left, right) = plt.subplots(1, 2, figsize=(12.5, 4.9))
    for row in sets.itertuples():
        part = curves[curves["origin"] == row.origin]
        left.plot(part["ceiling"], part["relative_sse"], color=colours[row.origin],
                  linewidth=2, label=f"data to {row.origin} (n={row.points})")
        left.plot([part["ceiling"].min(), 100], [row.threshold_ratio] * 2,
                  color=colours[row.origin], linewidth=0.8, linestyle=":")
    left.set_yscale("log")
    left.set_ylim(0.9, 6)
    left.set_xlabel("Fixed S-curve ceiling (% of all-vehicle sales)")
    left.set_ylabel("SSE relative to best fit (log scale)")
    left.set_title("Profile fit: flat curves mean the data\ncannot tell ceilings apart")
    left.legend(fontsize=8, loc="upper right")
    y = np.arange(len(sets))
    right.hlines(y, sets["set_low"], sets["set_high"], color="#1f6fb2", linewidth=6,
                 alpha=0.35, label="approx. 95% profile set")
    spread = jack.groupby("origin")["fitted_ceiling"].agg(["min", "max"]).loc[sets["origin"]]
    right.hlines(y + 0.22, spread["min"], spread["max"], color="#e8a33d", linewidth=2,
                 label="leave-one-year-out range")
    right.plot(sets["fitted_ceiling"], y, "o", color="#14252c", label="free fit")
    right.set_yticks(y, [str(o) for o in sets["origin"]])
    right.set_xlim(0, 103)
    right.invert_yaxis()
    right.set_xlabel("S-curve ceiling (%)")
    right.set_ylabel("Forecast origin (data up to)")
    right.set_title("Which ceilings fit the data at each origin")
    right.legend(fontsize=8, loc="lower left")
    fig.text(0.01, -0.03, "Profile set: ceilings with SSE <= SSE_min x (1 + F(0.95;1,n-3)/(n-3)); "
             "an approximation that assumes i.i.d. errors. Ceilings below the last observed "
             "share are excluded by construction.", fontsize=8, color="#7a8a99", ha="left", va="top")
    fig.savefig(OUT / "10_ceiling_identification.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


def figure_models(summary: pd.DataFrame, table: pd.DataFrame) -> None:
    fig, (left, right) = plt.subplots(1, 2, figsize=(12.5, 5.4),
                                      gridspec_kw={"width_ratios": [1, 1.15]})
    order = summary["model"].tolist()
    y = np.arange(len(order))
    new = [name not in ORIGINAL for name in order]
    left.errorbar(summary["mae_pp"], y,
                  xerr=[summary["mae_pp"] - summary["mae_ci95_low"],
                        summary["mae_ci95_high"] - summary["mae_pp"]],
                  fmt="none", ecolor="#b8c4cf", elinewidth=5)
    left.scatter(summary["mae_pp"], y, c=["#e8a33d" if n else "#1f6fb2" for n in new],
                 zorder=3, s=36)
    left.set_yticks(y, order, fontsize=8.5)
    left.invert_yaxis()
    left.set_xlabel("MAE, all horizons (pp); bar = 95% origin-bootstrap interval")
    left.set_title("Ranking is not stable: intervals overlap\n(blue = original, orange = added)")
    bias = per_origin(table, "error").loc[:, order].T
    image = right.imshow(bias.to_numpy(), cmap="RdBu", vmin=-30, vmax=30, aspect="auto")
    right.set_yticks(y, order, fontsize=8.5)
    right.set_xticks(range(bias.shape[1]), [str(o) for o in bias.columns])
    for (i, j), value in np.ndenumerate(bias.to_numpy()):
        right.text(j, i, f"{value:+.1f}", ha="center", va="center", fontsize=7.5,
                   color="white" if abs(value) > 18 else "#14252c")
    right.set_xlabel("Forecast origin")
    right.set_title("Mean signed error by origin (pp)\nred = under-forecast, blue = over-forecast")
    fig.colorbar(image, ax=right, fraction=0.04, pad=0.02)
    fig.tight_layout()
    fig.text(0.01, -0.02, "Origin T contributes 2025-T forecasts (5 from 2020, 1 from 2024). "
             "Exact bootstrap over all 3125 origin resamples; no random seed.",
             fontsize=8, color="#7a8a99", ha="left", va="top")
    fig.savefig(OUT / "11_model_comparison.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


def write_manifest() -> dict:
    """SHA-256 of both inputs and every file under results/, excluding the manifest."""
    files = sorted(p for p in mb.RESULTS.rglob("*") if p.is_file() and p.name != "manifest.json")
    manifest = {
        "generated_by": ["src/market_backtest.py", "src/forecast_robustness.py"],
        "inputs": {p.relative_to(mb.ROOT).as_posix(): sha256(p)
                   for p in (next(mb.DATA.glob("01_*.csv")), next(mb.DATA.glob("06_*.csv")))},
        "results": {p.relative_to(mb.RESULTS).as_posix(): sha256(p) for p in files},
    }
    (mb.RESULTS / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


def sha256(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rounded(value, digits: int = 2):
    return round(float(value), digits)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    share = mb.load_share()
    table = extended_forecasts(share)
    original, _ = mb.forecasts(share)
    merged = table.merge(original, on=["origin", "model", "target_year"], suffixes=("", "_original"))
    reproduced = len(merged) == len(original) and bool(
        np.allclose(merged["forecast"], merged["forecast_original"], rtol=0, atol=1e-9))
    if not reproduced:
        raise AssertionError("Extended backtest does not reproduce market_backtest.py")

    summary = model_summary(table)
    bias = per_origin(table, "error")
    all_origins = [*ORIGINS, mb.LAST_YEAR]
    curves, sets = ceiling_profile(share, all_origins)
    jack = ceiling_jackknife(share, all_origins)
    ablation = window_ablation(share)
    full_set = sets.set_index("origin").loc[mb.LAST_YEAR]
    scenario = scenarios(share, full_set)

    outputs = {"extended_forecasts.csv": table, "model_summary.csv": summary,
               "mean_error_by_origin.csv": bias.reset_index(),
               "ceiling_profile.csv": curves, "ceiling_sets.csv": sets,
               "ceiling_jackknife.csv": jack, "window_ablation.csv": ablation,
               "scenarios_2026_2028.csv": scenario}
    for name, frame in outputs.items():
        frame.round(6).to_csv(OUT / name, index=False)
    figure_ceiling(curves, sets, jack)
    figure_models(summary, table)

    by_model = summary.set_index("model")
    spread = jack.groupby("origin")["fitted_ceiling"].agg(["min", "max"])
    findings = {
        "status": "backtest diagnostics on 11 annual observations; not a general accuracy claim",
        "reference_model": REFERENCE,
        "combination_members": DATA_FITTED,
        "combination_rule_pre_registered": False,
        "original_six_models_reproduced": reproduced,
        "origins": ORIGINS,
        "forecasts_per_model": int(len(table) / table["model"].nunique()),
        "origin_resamples": int(len(origin_resamples(len(ORIGINS)))),
        "min_attainable_two_sided_signflip_p": rounded(2 / 2 ** len(ORIGINS), 4),
        "models": {
            name: {
                "mae_pp": rounded(r.mae_pp),
                "mae_ci95_pp": [rounded(r.mae_ci95_low), rounded(r.mae_ci95_high)],
                "mae_h1_pp": rounded(r.mae_h1_pp),
                "mean_error_pp": rounded(r.mean_error_pp),
                "origins_with_negative_mean_error": int(r.origins_with_negative_mean_error),
                "bias_signflip_p": rounded(r.bias_signflip_p, 4),
                "mae_minus_reference_ci95_pp": [rounded(r.diff_ci95_low), rounded(r.diff_ci95_high)],
                "share_resamples_better_than_reference": rounded(
                    r.share_resamples_better_than_reference, 3),
                "signflip_p_vs_reference": rounded(r.signflip_p_vs_reference, 4),
            } for name, r in by_model.iterrows()},
        "lowest_mae_model": summary["model"].iloc[0],
        "mean_error_by_origin_pp": {name: {int(o): rounded(v) for o, v in bias[name].items()}
                                    for name in ORIGINAL},
        "ceiling_profile_set_pct": {int(r.origin): [rounded(r.set_low, 1), rounded(r.set_high, 1)]
                                    for r in sets.itertuples()},
        "ceiling_free_fit_pct": {int(r.origin): rounded(r.fitted_ceiling, 1) for r in sets.itertuples()},
        "ceiling_jackknife_range_pct": {int(o): [rounded(r["min"], 1), rounded(r["max"], 1)]
                                        for o, r in spread.iterrows()},
        "window_ablation_mae_pp": {f"{r.trend_scale}, {r.window_years} years":
                                   [rounded(r.mae_pp), rounded(r.mae_h1_pp)]
                                   for r in ablation.itertuples()},
        "scenario_2028_range_pct": [rounded(scenario["2028"].min(), 1),
                                    rounded(scenario["2028"].max(), 1)],
        "scenario_status": "unvalidated projections from the 2015-2025 fit; not forecasts of record",
    }
    (OUT / "robustness_findings.json").write_text(
        json.dumps(findings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    write_manifest()
    print(json.dumps(findings, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
