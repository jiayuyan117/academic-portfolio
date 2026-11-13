"""Stress tests for the next-day alert model in alert_model.py.

Run automatically at the end of ``python src/alert_model.py``; can also be run
alone. alert_model.py answers one question on one test year. This module asks
whether that answer survives harder scrutiny:

1. Rolling-origin (expanding-window) validation. For each test year T in
   2012-2014: fit on 2010..T-2, choose the threshold on T-1, test on T. The
   2014 fold is identical to the headline split in alert_model.py.
2. Stronger baselines than two-state persistence: base-rate and monthly
   climatology fitted on the training years, and a "continuous persistence"
   logistic model that uses
   only today's daily mean PM2.5 (log scale). The second asks whether the
   weather features add anything beyond the pollution level itself.
3. Probability quality: Brier score, Brier skill score against the base rate,
   log loss, a binned Murphy decomposition (reliability, resolution,
   uncertainty), calibration intercept and slope, and reliability curves.
4. Decisions: the validation-tuned threshold against the Bayes threshold
   1 / (1 + cost ratio) and against the best threshold in hindsight (regret),
   plus a decision curve (net benefit across threshold probabilities).
5. Error analysis by meteorological season and by whether tomorrow's alert
   state differs from today's (regime-change days, where persistence fails).
   The dataset has one monitoring station, so there is no station grouping.
6. Feature ablation: drop one feature group at a time, refit in every fold.
7. Uncertainty: moving-block bootstrap (7-day blocks, resampled within each
   test year and paired across models) for every pooled comparison.

Nothing here changes the headline outputs of alert_model.py.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import statsmodels.api as sm

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alert_model as am  # noqa: E402

FIGURES = am.ROOT / "figures" / "validation"
OUTPUTS = am.OUTPUTS
TEST_YEARS = [2012, 2013, 2014]
BINS = 10
EPS = 1e-6

REFERENCE = "Climatology (base rate)"
MODELS = [REFERENCE, "Climatology (month)", "Persistence (baseline)", "Logistic, PM level only",
          "Logistic, today's data", "Logistic + perfect weather forecast"]
COLOURS = {REFERENCE: "#d9a7a0", "Climatology (month)": "#b9c3cc",
           "Persistence (baseline)": "#8a99a8",
           "Logistic, PM level only": "#5aa39a", "Logistic, today's data": "#1f6fb2",
           "Logistic + perfect weather forecast": "#e8a33d"}
GROUPS = {
    "PM2.5 history": ["pm_mean", "pm_last", "pm_evening"],
    "Wind and ventilation": ["iws_last", "calm_last", "nw_last"],
    "Humidity (dew point)": ["dewp_mean"],
    "Pressure": ["pres_mean", "pres_change"],
    "Temperature": ["temp_mean"],
    "Season": ["month_sin", "month_cos"],
}
SEASONS = {12: "Winter (DJF)", 1: "Winter (DJF)", 2: "Winter (DJF)",
           3: "Spring (MAM)", 4: "Spring (MAM)", 5: "Spring (MAM)",
           6: "Summer (JJA)", 7: "Summer (JJA)", 8: "Summer (JJA)",
           9: "Autumn (SON)", 10: "Autumn (SON)", 11: "Autumn (SON)"}


# ----------------------------------------------------------------- models ---

def add_columns(day: pd.DataFrame) -> pd.DataFrame:
    """Add derived columns that use only day-d information."""
    day = day.copy()
    day["log_pm_mean"] = np.log(day["pm_mean"])
    day["month"] = day.index.month
    day["season"] = day["month"].map(SEASONS)
    day["regime_change"] = day["alert_today"] != day["target"]
    return day


def climatology(train: pd.DataFrame):
    """P(alert tomorrow | calendar month), estimated on the training years."""
    rates = train.groupby("month")["target"].mean()
    overall = float(train["target"].mean())
    return lambda frame: frame["month"].map(rates).fillna(overall).to_numpy()


def build_rules(train: pd.DataFrame, columns: list[str] | None = None) -> dict:
    """All rules fitted on one training window; columns overrides the full model."""
    overall = float(train["target"].mean())
    return {
        REFERENCE: lambda frame: np.full(len(frame), overall),
        "Climatology (month)": climatology(train),
        "Persistence (baseline)": am.persistence(train),
        "Logistic, PM level only": am.fit_logit(train, ["log_pm_mean"]),
        "Logistic, today's data": am.fit_logit(train, columns or am.TODAY),
        "Logistic + perfect weather forecast": am.fit_logit(train, am.TODAY + am.TOMORROW),
    }


def folds(day: pd.DataFrame):
    """Expanding-window folds: (test year, train, validation, test)."""
    for year in TEST_YEARS:
        yield (year, day[day["year"] <= year - 2], day[day["year"] == year - 1],
               day[day["year"] == year])


# ---------------------------------------------------------------- metrics ---

def safe_auc(y: np.ndarray, p: np.ndarray) -> float:
    """ROC AUC, or NaN when only one class is present."""
    if y.min() == y.max():
        return float("nan")
    return am.auc(y, p)


def log_loss(y: np.ndarray, p: np.ndarray) -> float:
    """Mean negative log-likelihood with probabilities clipped away from 0 and 1."""
    q = np.clip(p, EPS, 1 - EPS)
    return float(-(y * np.log(q) + (1 - y) * np.log(1 - q)).mean())


def brier_decomposition(y: np.ndarray, p: np.ndarray, bins: int = BINS) -> dict:
    """Murphy decomposition on equal-width probability bins.

    brier = reliability - resolution + uncertainty + residual, where the
    residual is the within-bin term that binning leaves out.
    """
    idx = np.clip((p * bins).astype(int), 0, bins - 1)
    base = y.mean()
    rel = res = 0.0
    for k in np.unique(idx):
        mask = idx == k
        weight = mask.mean()
        rel += weight * (p[mask].mean() - y[mask].mean()) ** 2
        res += weight * (y[mask].mean() - base) ** 2
    unc = base * (1 - base)
    brier = float(((p - y) ** 2).mean())
    return {"brier": brier, "reliability": float(rel), "resolution": float(res),
            "uncertainty": float(unc), "residual": float(brier - (rel - res + unc))}


def calibration_fit(y: np.ndarray, p: np.ndarray) -> tuple[float, float]:
    """Intercept and slope of logit P(y=1) = a + b * logit(p); ideal is (0, 1)."""
    if np.ptp(p) < EPS:
        return float("nan"), float("nan")
    q = np.clip(p, EPS, 1 - EPS)
    design = sm.add_constant(np.log(q / (1 - q)), has_constant="add")
    fit = sm.Logit(y, design).fit(disp=False, maxiter=200)
    return float(fit.params[0]), float(fit.params[1])


def reliability_table(y: np.ndarray, p: np.ndarray, bins: int = BINS) -> pd.DataFrame:
    """Observed frequency against mean forecast in equal-width bins."""
    idx = np.clip((p * bins).astype(int), 0, bins - 1)
    frame = pd.DataFrame({"bin": idx, "p": p, "y": y})
    table = frame.groupby("bin").agg(n=("y", "size"), mean_forecast=("p", "mean"),
                                     observed=("y", "mean")).reset_index()
    table["bin_low"] = table["bin"] / bins
    table["bin_high"] = (table["bin"] + 1) / bins
    return table


def net_benefit(y: np.ndarray, p: np.ndarray, pt: float) -> float:
    """Decision-curve net benefit at threshold probability pt (alerts per day)."""
    alert = p >= pt
    tp = ((y == 1) & alert).mean()
    fp = ((y == 0) & alert).mean()
    return float(tp - fp * pt / (1 - pt))


def oracle_threshold(y: np.ndarray, p: np.ndarray, ratio: float) -> tuple[float, float]:
    """Best threshold in hindsight on the test year and its cost (regret only)."""
    grid = np.round(np.arange(0.0, 1.001, 0.01), 2)
    costs = np.array([am.expected_cost(y, p >= t, ratio) for t in grid])
    best = int(np.argmin(costs))
    return float(grid[best]), float(costs[best])


def stratified_blocks(years: np.ndarray, rng: np.random.Generator,
                      block: int = am.BLOCK) -> np.ndarray:
    """Moving-block bootstrap positions, resampled separately inside each year."""
    out = []
    for year in np.unique(years):
        pos = np.flatnonzero(years == year)
        n = len(pos)
        starts = rng.integers(0, n - block + 1, size=int(np.ceil(n / block)))
        local = np.concatenate([np.arange(s, s + block) for s in starts])[:n]
        out.append(pos[local])
    return np.concatenate(out)


def interval(values) -> list[float]:
    """Percentile 95% interval, ignoring NaN resamples."""
    values = np.asarray(values, dtype=float)
    values = values[~np.isnan(values)]
    return [float(np.quantile(values, 0.025)), float(np.quantile(values, 0.975))]


# --------------------------------------------------------------- analysis ---

def run_folds(day: pd.DataFrame, columns: list[str] | None = None,
              ratio: float = am.COST_RATIO) -> tuple[pd.DataFrame, dict]:
    """Out-of-sample probabilities and alert decisions for every fold, pooled.

    Returns one row per test day with a probability column and an alert column
    per rule, and the validation-year threshold of each (year, rule).
    """
    parts, thresholds = [], {}
    for year, train, valid, test in folds(day):
        rules = build_rules(train, columns)
        part = test[["year", "month", "season", "regime_change", "alert_today", "target"]].copy()
        for name, rule in rules.items():
            t = am.best_threshold(valid["target"].to_numpy(), rule(valid), ratio)
            thresholds[(year, name)] = t
            part[name] = rule(test)
            part[f"alert::{name}"] = part[name] >= t
        parts.append(part)
    return pd.concat(parts), thresholds


def decision_metrics(y: np.ndarray, alert: np.ndarray, ratio: float = am.COST_RATIO) -> dict:
    """Counts and cost per day for one set of alert decisions."""
    return {"alerts_issued": int(alert.sum()),
            "alert_days_caught": int(((y == 1) & alert).sum()),
            "alert_days_missed": int(((y == 1) & ~alert).sum()),
            "false_alarms": int(((y == 0) & alert).sum()),
            "recall": float(((y == 1) & alert).sum() / max(y.sum(), 1)),
            "cost_per_day": am.expected_cost(y, alert, ratio)}


def fold_table(pooled: pd.DataFrame, thresholds: dict) -> pd.DataFrame:
    """Per test year and rule: probability quality and the threshold decision."""
    rows, bayes = [], 1 / (1 + am.COST_RATIO)
    for year, part in pooled.groupby("year"):
        y = part["target"].to_numpy()
        clim = ((part[REFERENCE].to_numpy() - y) ** 2).mean()
        for name in MODELS:
            p = part[name].to_numpy()
            brier = float(((p - y) ** 2).mean())
            a, b = calibration_fit(y, p)
            o_t, o_cost = oracle_threshold(y, p, am.COST_RATIO)
            tuned = decision_metrics(y, part[f"alert::{name}"].to_numpy())
            rows.append({
                "test_year": year, "rule": name, "days": len(y), "alert_rate": float(y.mean()),
                "brier": brier, "brier_skill_vs_base_rate": float(1 - brier / clim),
                "log_loss": log_loss(y, p), "auc": safe_auc(y, p),
                "calibration_intercept": a, "calibration_slope": b,
                "threshold_tuned": thresholds[(year, name)], **tuned,
                "cost_at_bayes_threshold": am.expected_cost(y, p >= bayes, am.COST_RATIO),
                "threshold_hindsight": o_t, "cost_hindsight": o_cost,
                "regret_per_day": tuned["cost_per_day"] - o_cost,
            })
    return pd.DataFrame(rows)


def pooled_summary(pooled: pd.DataFrame, samples: list[np.ndarray]) -> tuple[pd.DataFrame, dict]:
    """Pooled 2012-2014 metrics with block-bootstrap intervals, plus paired differences."""
    y = pooled["target"].to_numpy()
    clim_sq = (pooled[REFERENCE].to_numpy() - y) ** 2
    sq, cost, rows = {}, {}, []
    for name in MODELS:
        p = pooled[name].to_numpy()
        alert = pooled[f"alert::{name}"].to_numpy()
        sq[name] = (p - y) ** 2
        cost[name] = am.COST_RATIO * ((y == 1) & ~alert) + ((y == 0) & alert)
        boot_brier = [sq[name][s].mean() for s in samples]
        boot_bss = [1 - sq[name][s].mean() / clim_sq[s].mean() for s in samples]
        boot_auc = [safe_auc(y[s], p[s]) for s in samples]
        boot_cost = [cost[name][s].mean() for s in samples]
        a, b = calibration_fit(y, p)
        row = {"rule": name, "days": len(y), **brier_decomposition(y, p),
               "brier_ci": interval(boot_brier),
               "brier_skill_vs_base_rate": float(1 - sq[name].mean() / clim_sq.mean()),
               "brier_skill_ci": interval(boot_bss),
               "auc": safe_auc(y, p), "auc_ci": interval(boot_auc),
               "log_loss": log_loss(y, p),
               "calibration_intercept": a, "calibration_slope": b,
               **decision_metrics(y, alert), "cost_ci": interval(boot_cost)}
        rows.append(row)
    table = pd.DataFrame(rows)

    def paired(model: str, reference: str) -> dict:
        d_brier = sq[model] - sq[reference]
        d_cost = cost[model] - cost[reference]
        pm, pr = pooled[model].to_numpy(), pooled[reference].to_numpy()
        d_auc = [safe_auc(y[s], pm[s]) - safe_auc(y[s], pr[s]) for s in samples]
        return {"brier_diff": float(d_brier.mean()),
                "brier_diff_ci": interval([d_brier[s].mean() for s in samples]),
                "auc_diff": safe_auc(y, pm) - safe_auc(y, pr), "auc_diff_ci": interval(d_auc),
                "cost_diff": float(d_cost.mean()),
                "cost_diff_ci": interval([d_cost[s].mean() for s in samples])}

    comparisons = {
        "Logistic, today's data vs Persistence (baseline)":
            paired("Logistic, today's data", "Persistence (baseline)"),
        "Logistic, today's data vs Climatology (base rate)":
            paired("Logistic, today's data", REFERENCE),
        "Climatology (month) vs Climatology (base rate)":
            paired("Climatology (month)", REFERENCE),
        "Logistic, today's data vs Logistic, PM level only":
            paired("Logistic, today's data", "Logistic, PM level only"),
        "Logistic, PM level only vs Persistence (baseline)":
            paired("Logistic, PM level only", "Persistence (baseline)"),
        "Logistic + perfect weather forecast vs Logistic, today's data":
            paired("Logistic + perfect weather forecast", "Logistic, today's data"),
    }
    return table, comparisons


def group_table(pooled: pd.DataFrame) -> pd.DataFrame:
    """Error analysis by season and by regime change (tomorrow differs from today)."""
    pooled = pooled.assign(day_type=np.where(pooled["regime_change"], "Regime change",
                                             "Same state as today"))
    rows = []
    for column in ("season", "day_type"):
        for group, part in pooled.groupby(column, sort=True):
            y = part["target"].to_numpy()
            for name in MODELS:
                p = part[name].to_numpy()
                rows.append({"grouping": column, "group": group, "rule": name,
                             "days": len(y), "alert_rate": float(y.mean()),
                             "brier": float(((p - y) ** 2).mean()), "auc": safe_auc(y, p),
                             **decision_metrics(y, part[f"alert::{name}"].to_numpy())})
    return pd.DataFrame(rows)


def ablation_table(day: pd.DataFrame, full: pd.DataFrame, samples: list[np.ndarray]) -> pd.DataFrame:
    """Drop one feature group, refit in every fold, compare with the full model."""
    name = "Logistic, today's data"
    y = full["target"].to_numpy()
    full_sq = (full[name].to_numpy() - y) ** 2
    full_cost = am.COST_RATIO * ((y == 1) & ~full[f"alert::{name}"].to_numpy()) \
        + ((y == 0) & full[f"alert::{name}"].to_numpy())
    rows = [{"dropped_group": "(none: full model)", "features": len(am.TODAY),
             "brier": float(full_sq.mean()), "auc": safe_auc(y, full[name].to_numpy()),
             "cost_per_day": float(full_cost.mean()), "brier_increase": 0.0,
             "brier_increase_ci_low": 0.0, "brier_increase_ci_high": 0.0,
             "cost_increase": 0.0, "cost_increase_ci_low": 0.0, "cost_increase_ci_high": 0.0}]
    for group, columns in GROUPS.items():
        kept = [c for c in am.TODAY if c not in columns]
        pooled, _ = run_folds(day, kept)
        p = pooled[name].to_numpy()
        alert = pooled[f"alert::{name}"].to_numpy()
        sq = (p - y) ** 2
        cost = am.COST_RATIO * ((y == 1) & ~alert) + ((y == 0) & alert)
        d_sq, d_cost = sq - full_sq, cost - full_cost
        lo, hi = interval([d_sq[s].mean() for s in samples])
        clo, chi = interval([d_cost[s].mean() for s in samples])
        rows.append({"dropped_group": group, "features": len(kept), "brier": float(sq.mean()),
                     "auc": safe_auc(y, p), "cost_per_day": float(cost.mean()),
                     "brier_increase": float(d_sq.mean()), "brier_increase_ci_low": lo,
                     "brier_increase_ci_high": hi, "cost_increase": float(d_cost.mean()),
                     "cost_increase_ci_low": clo, "cost_increase_ci_high": chi})
    return pd.DataFrame(rows)


def decision_curve(pooled: pd.DataFrame) -> pd.DataFrame:
    """Net benefit per day across threshold probabilities, pooled 2012-2014."""
    y = pooled["target"].to_numpy()
    rows = []
    for pt in np.round(np.arange(0.05, 0.801, 0.01), 2):
        row = {"threshold_probability": pt, "Alert every day": net_benefit(y, np.ones_like(y), pt),
               "Never alert": 0.0}
        for name in MODELS:
            row[name] = net_benefit(y, pooled[name].to_numpy(), pt)
        rows.append(row)
    return pd.DataFrame(rows)


def cost_sensitivity(day: pd.DataFrame) -> pd.DataFrame:
    """Pooled cost per day when the threshold is re-tuned for each assumed ratio."""
    rows = []
    for ratio in am.COST_RATIOS:
        pooled, _ = run_folds(day, ratio=ratio)
        y = pooled["target"].to_numpy()
        for name in MODELS:
            rows.append({"ratio": ratio, "rule": name,
                         "cost_per_day": am.expected_cost(y, pooled[f"alert::{name}"].to_numpy(), ratio)})
    return pd.DataFrame(rows)


def rounded(value):
    """Round floats (also inside lists and dicts) to four decimals for JSON."""
    if isinstance(value, dict):
        return {k: rounded(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [rounded(v) for v in value]
    if isinstance(value, (float, np.floating)):
        return None if np.isnan(value) else round(float(value), 4)
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.bool_):
        return bool(value)
    return value


def main() -> dict:
    """Run every stress test, write tables, figures and outputs/alert_validation.json."""
    FIGURES.mkdir(parents=True, exist_ok=True)
    OUTPUTS.mkdir(exist_ok=True)
    day = add_columns(am.daily_frame())
    pooled, thresholds = run_folds(day)
    rng = np.random.default_rng(am.SEED)
    years = pooled["year"].to_numpy()
    samples = [stratified_blocks(years, rng) for _ in range(am.BOOTSTRAP)]

    per_fold = fold_table(pooled, thresholds)
    summary, comparisons = pooled_summary(pooled, samples)
    groups = group_table(pooled)
    ablation = ablation_table(day, pooled, samples)
    curve = decision_curve(pooled)
    sensitivity = cost_sensitivity(day)
    reliability = pd.concat([reliability_table(pooled["target"].to_numpy(),
                                               pooled[name].to_numpy()).assign(rule=name)
                             for name in MODELS])

    per_fold.to_csv(OUTPUTS / "09_rolling_origin_folds.csv", index=False)
    summary.to_csv(OUTPUTS / "10_pooled_probability_metrics.csv", index=False)
    reliability.to_csv(OUTPUTS / "11_reliability_bins.csv", index=False)
    curve.to_csv(OUTPUTS / "12_decision_curve.csv", index=False)
    groups.to_csv(OUTPUTS / "13_error_by_group.csv", index=False)
    ablation.to_csv(OUTPUTS / "14_feature_ablation.csv", index=False)
    sensitivity.to_csv(OUTPUTS / "15_pooled_cost_sensitivity.csv", index=False)
    out = pooled.reset_index().rename(columns={"index": "date"})
    out["date"] = pd.to_datetime(out["date"]).dt.date
    out[["date", "year", "season", "alert_today", "target", *MODELS]].round(6).to_csv(
        OUTPUTS / "16_rolling_origin_predictions.csv", index=False)

    best_dc = curve.set_index("threshold_probability")
    bayes = 1 / (1 + am.COST_RATIO)
    findings = {
        "design": "expanding window: test year T, fit 2010..T-2, threshold on T-1",
        "test_years": TEST_YEARS,
        "days_per_test_year": {int(y): int((years == y).sum()) for y in TEST_YEARS},
        "pooled_test_days": len(pooled),
        "pooled_alert_rate": float(pooled["target"].mean()),
        "cost_ratio_missed_to_false_alarm": am.COST_RATIO,
        "bayes_threshold": bayes,
        "bootstrap": (f"moving-block within each test year, block {am.BLOCK} days, "
                      f"{am.BOOTSTRAP} resamples, seed {am.SEED}, paired across rules"),
        "reliability_bins": BINS,
        "pooled": {r["rule"]: {k: v for k, v in r.items() if k != "rule"}
                   for r in summary.to_dict(orient="records")},
        "paired_comparisons": comparisons,
        "per_fold": {f"{r['test_year']} | {r['rule']}": {k: v for k, v in r.items()
                                                         if k not in {"test_year", "rule"}}
                     for r in per_fold.to_dict(orient="records")},
        "net_benefit_at_bayes_threshold": best_dc.loc[bayes].to_dict(),
        "pooled_cost_at_bayes_threshold": {
            name: am.expected_cost(pooled["target"].to_numpy(), pooled[name].to_numpy() >= bayes,
                                   am.COST_RATIO) for name in MODELS},
        "ablation": {r["dropped_group"]: {k: v for k, v in r.items() if k != "dropped_group"}
                     for r in ablation.to_dict(orient="records")},
        "error_by_group": {f"{r['group']} | {r['rule']}": {k: v for k, v in r.items()
                                                          if k not in {"grouping", "group", "rule"}}
                           for r in groups.to_dict(orient="records")},
        "pooled_cost_sensitivity": {f"{r['rule']} @ {r['ratio']}:1": r["cost_per_day"]
                                    for r in sensitivity.to_dict(orient="records")},
    }
    findings = rounded(findings)
    (OUTPUTS / "alert_validation.json").write_text(json.dumps(findings, indent=2) + "\n",
                                                   encoding="utf-8")
    figures(per_fold, reliability, summary, curve, groups, ablation)
    return findings


# ---------------------------------------------------------------- figures ---

SHOWN = ["Persistence (baseline)", "Logistic, PM level only", "Logistic, today's data",
         "Logistic + perfect weather forecast"]
NOTE = ("Out-of-sample, expanding window: fit 2010..T-2, threshold on T-1, test T. "
        "'Perfect weather forecast' uses observed next-day weather: an upper bound.")


def style(ax) -> None:
    """Light grid, no top/right spines."""
    ax.grid(axis="both", color="#e3e8ec", linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)


def save(fig, name: str, note: str = NOTE) -> None:
    fig.text(0.01, 0.005, note, fontsize=7.5, color="#6b7b8a", ha="left", va="bottom", wrap=True)
    fig.savefig(FIGURES / name, dpi=200, bbox_inches="tight")
    plt.close(fig)


def figure_folds(per_fold: pd.DataFrame) -> None:
    fig, (top, bottom) = plt.subplots(2, 1, figsize=(8, 7.4), sharex=True)
    for name in ["Climatology (month)", *SHOWN]:
        part = per_fold[per_fold["rule"] == name]
        kw = dict(marker="o", linewidth=2, color=COLOURS[name], label=name,
                  linestyle="--" if "perfect" in name else "-")
        top.plot(part["test_year"], part["brier_skill_vs_base_rate"], **kw)
        bottom.plot(part["test_year"], part["cost_per_day"], **kw)
    top.axhline(0, color="#425362", linewidth=1)
    top.set_ylabel("Brier skill vs base rate\n(higher is better)")
    top.set_title("(a) Probability quality in each test year", loc="left", fontsize=11)
    bottom.set_ylabel(f"Cost per day at {am.COST_RATIO}:1\n(lower is better)")
    bottom.set_title("(b) Alert cost with the threshold tuned on the previous year",
                     loc="left", fontsize=11)
    bottom.set_xticks(TEST_YEARS, [str(y) for y in TEST_YEARS])
    bottom.set_xlabel("Test year")
    for ax in (top, bottom):
        style(ax)
    handles, labels = top.get_legend_handles_labels()
    fig.legend(handles, labels, fontsize=8, loc="lower center", ncol=3, frameon=False,
               bbox_to_anchor=(0.5, 0.035))
    fig.suptitle("Rolling-origin validation: the ranking holds in all three test years",
                 fontweight="bold", x=0.01, ha="left")
    fig.tight_layout(rect=(0, 0.1, 1, 1))
    save(fig, "09_rolling_origin.png")


def figure_calibration(reliability: pd.DataFrame, summary: pd.DataFrame) -> None:
    fig, (top, bottom) = plt.subplots(2, 1, figsize=(8, 8.2),
                                      gridspec_kw={"height_ratios": [3, 1.1]})
    top.plot([0, 1], [0, 1], color="#425362", linewidth=1, linestyle=":", label="Perfect calibration")
    stats = summary.set_index("rule")
    for name in SHOWN:
        part = reliability[reliability["rule"] == name]
        label = (f"{name}  (Brier {stats.loc[name, 'brier']:.3f}, "
                 f"slope {stats.loc[name, 'calibration_slope']:.2f})")
        top.plot(part["mean_forecast"], part["observed"], color=COLOURS[name], linewidth=1.6,
                 linestyle="--" if "perfect" in name else "-")
        top.scatter(part["mean_forecast"], part["observed"], s=8 + part["n"] / 2.5,
                    color=COLOURS[name], alpha=0.85, label=label, edgecolor="white", linewidth=0.6)
    top.set_xlim(0, 1)
    top.set_ylim(0, 1)
    top.set_xlabel("Mean forecast probability in bin")
    top.set_ylabel("Observed share of alert days")
    top.set_title("(a) Reliability, pooled 2012-2014 (10 bins; marker area ~ days)",
                  loc="left", fontsize=11)
    top.legend(fontsize=7.8, loc="upper left", frameon=False)
    main = reliability[reliability["rule"] == "Logistic, today's data"]
    bottom.bar(main["bin_low"] + 0.05, main["n"], width=0.09, color=COLOURS["Logistic, today's data"])
    bottom.set_xlim(0, 1)
    bottom.set_xlabel("Forecast probability, logistic model on today's data")
    bottom.set_ylabel("Test days")
    bottom.set_title("(b) Sharpness: how often each probability is issued", loc="left", fontsize=11)
    for ax in (top, bottom):
        style(ax)
    fig.suptitle("Calibration: informative, but too many mid-range alerts (slope below 1)",
                 fontweight="bold", x=0.01, ha="left")
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    save(fig, "10_calibration.png")


def figure_decision_curve(curve: pd.DataFrame) -> None:
    fig, ax = plt.subplots(figsize=(8, 5.2))
    x = curve["threshold_probability"]
    ax.plot(x, curve["Alert every day"], color="#c0504d", linewidth=1.6, linestyle=":",
            label="Alert every day")
    ax.axhline(0, color="#425362", linewidth=1, label="Never alert")
    for name in SHOWN:
        ax.plot(x, curve[name], color=COLOURS[name], linewidth=2, label=name,
                linestyle="--" if "perfect" in name else "-")
    bayes = 1 / (1 + am.COST_RATIO)
    ax.axvline(bayes, color="#7a8a99", linewidth=1, linestyle="--")
    ax.annotate(f"{am.COST_RATIO}:1 cost ratio\nthreshold {bayes:.2f}", (bayes, 0.47),
                xytext=(6, 0), textcoords="offset points", fontsize=8, color="#425362")
    ax.set_ylim(-0.05, 0.52)
    ax.set_xlim(x.min(), x.max())
    ax.set_xlabel("Threshold probability (equivalent to an assumed cost ratio)")
    ax.set_ylabel("Net benefit per day\n(caught alert days, net of weighted false alarms)")
    style(ax)
    ax.legend(fontsize=8, loc="upper right", frameon=False)
    fig.suptitle("Decision curve, pooled 2012-2014: highest deployable net benefit",
                 fontweight="bold", x=0.01, ha="left")
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    save(fig, "11_decision_curve.png")

def figure_groups(groups: pd.DataFrame) -> None:
    fig, (top, bottom) = plt.subplots(2, 1, figsize=(8, 7.6),
                                      gridspec_kw={"height_ratios": [4, 2.2]})
    rules = ["Persistence (baseline)", "Logistic, PM level only", "Logistic, today's data"]
    for ax, grouping, title in (
            (top, "season", "(a) By meteorological season"),
            (bottom, "day_type", "(b) By whether tomorrow's alert state differs from today's")):
        part = groups[groups["grouping"] == grouping]
        labels = list(dict.fromkeys(part["group"]))
        height = 0.26
        for k, name in enumerate(rules):
            rows = part[part["rule"] == name].set_index("group").loc[labels]
            pos = np.arange(len(labels)) + (k - 1) * height
            ax.barh(pos, rows["brier"], height=height * 0.92, color=COLOURS[name], label=name)
            for y_pos, value in zip(pos, rows["brier"]):
                ax.text(value + 0.004, y_pos, f"{value:.3f}", va="center", fontsize=7.5,
                        color="#425362")
        days = part[part["rule"] == rules[0]].set_index("group").loc[labels, "days"]
        ax.set_yticks(np.arange(len(labels)), [f"{g}\n{n} days" for g, n in zip(labels, days)],
                      fontsize=8.5)
        ax.invert_yaxis()
        ax.set_xlim(0, 0.5)
        ax.set_title(title, loc="left", fontsize=11)
        style(ax)
    bottom.set_xlabel("Brier score, pooled 2012-2014 (lower is better)")
    top.legend(fontsize=8, loc="lower right", frameon=False)
    fig.suptitle("Gains concentrate in winter and on days the alert state changes",
                 fontweight="bold", x=0.01, ha="left")
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    save(fig, "12_error_by_group.png")


def figure_ablation(ablation: pd.DataFrame) -> None:
    rows = ablation.iloc[1:].reset_index(drop=True)
    fig, (left, right) = plt.subplots(2, 1, figsize=(8, 7.0), sharey=True)
    pos = np.arange(len(rows))
    for ax, value, low, high, label in (
            (left, "brier_increase", "brier_increase_ci_low", "brier_increase_ci_high",
             "Brier increase when the group is removed"),
            (right, "cost_increase", "cost_increase_ci_low", "cost_increase_ci_high",
             f"Cost-per-day increase at {am.COST_RATIO}:1 when the group is removed")):
        colour = np.where(rows[low] > 0, "#1f6fb2", "#b9c3cc")
        ax.errorbar(rows[value], pos, xerr=[rows[value] - rows[low], rows[high] - rows[value]],
                    fmt="none", ecolor="#7a8a99", capsize=4, linewidth=1.2)
        ax.scatter(rows[value], pos, color=colour, s=60, zorder=3)
        ax.axvline(0, color="#425362", linewidth=1)
        ax.set_xlabel(label + "\n(right of 0: the group helps; 95% block-bootstrap interval)")
        style(ax)
    left.set_yticks(pos, [f"{g} ({len(GROUPS[g])})" for g in rows["dropped_group"]], fontsize=9)
    left.invert_yaxis()
    left.set_title("(a) Probability quality", loc="left", fontsize=11)
    right.set_title("(b) Alert decisions", loc="left", fontsize=11)
    fig.suptitle("Feature ablation: PM2.5 history dominates; wind matters for decisions",
                 fontweight="bold", x=0.01, ha="left")
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    save(fig, "13_feature_ablation.png",
         "Each group is dropped from the 12-feature same-day model and the model is refitted in "
         "every fold. Blue: interval excludes zero. Pooled 2012-2014 test days.")


def figures(per_fold, reliability, summary, curve, groups, ablation) -> None:
    """Write the five validation figures to figures/validation/."""
    with plt.rc_context({"font.size": 9.5, "axes.titleweight": "bold"}):
        figure_folds(per_fold)
        figure_calibration(reliability, summary)
        figure_decision_curve(curve)
        figure_groups(groups)
        figure_ablation(ablation)


if __name__ == "__main__":
    main()
