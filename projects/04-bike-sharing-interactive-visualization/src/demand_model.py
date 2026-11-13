"""Statistical layer for the bike-sharing project: audit, effects and forecasts.

Called from ``build_charts.main()`` so ``tools/rebuild.py`` needs no new entry.

1. ``audit_inputs`` re-checks the raw files (hashes, identities, calendar,
   coverage, suspicious sensor values) and fails on hard contradictions.
2. ``fit_effects`` estimates adjusted weather and calendar associations with a
   Poisson quasi-likelihood GLM and cluster-robust (calendar-week) intervals,
   separately for casual and registered riders in one stacked model so their
   difference has a valid standard error.
3. ``rolling_forecast`` runs a day-ahead, expanding-window evaluation over the
   twelve months of 2012 against two naive baselines, with a moving-block
   bootstrap interval for the MAE difference.

Everything is an association in observational, citywide data; nothing here
identifies a causal effect of weather on riding.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import warnings

import numpy as np
import pandas as pd
from scipy import stats
import statsmodels.api as sm
import statsmodels.formula.api as smf

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUTPUTS = ROOT / "outputs"
FIGURES = ROOT / "figures"

INPUT_SHA256 = {
    "data/hour.csv": "2199384812d1ba97c2af95f4fe6edeaf065bcffe97c16980878ab6ae21e3892a",
    "data/day.csv": "a6bcf826782d3c0fbfdcbeead17cd0884185a0dafe8ff10cd48a874ee7ba18be",
}
SEED = 42
BOOTSTRAP_DRAWS = 2000
BLOCK_DAYS = 7
PROFILE_DAYS = 28
TEMP_SCALE_C = 41.0  # data/Readme.txt: temp "divided to 41 (max)"
FIRST_DAY, LAST_DAY = pd.Timestamp("2011-01-01"), pd.Timestamp("2012-12-31")
WX_LABELS = {1: "Clear", 2: "Mist/cloudy", 3: "Rain/snow (codes 3-4)"}
# Date-based season names. The UCI readme calls code 1 "springer", but code 1
# spans 21 Dec - 20 Mar in the data, i.e. astronomical winter.
SEASON_NAMES = {1: "Winter", 2: "Spring", 3: "Summer", 4: "Fall"}
PALETTE = {"total": "#146964", "registered": "#0072B2", "casual": "#D55E00",
           "baseline": "#8a9a9f", "accent": "#E69F00"}

EFFECT_RHS = ("C(hr):C(workingday) + C(workingday) + holiday + C(yr) + C(mnth)"
              " + C(wx) + cr(tempc, df=4, constraints='center') + hum + windspeed")
FORECAST_CAL = "cnt ~ C(hr):C(workingday) + C(workingday) + holiday + C(mnth) + loglvl"
FORECAST_WX = FORECAST_CAL + " + C(wx) + cr(tempc, df=4, constraints='center') + hum + windspeed"
OFFSET_WX = "cnt ~ holiday + C(wx) + cr(tempc, df=4, constraints='center') + hum + windspeed"
MODELS = {
    "seasonal_naive": "Seasonal naive (same hour, 7 days earlier)",
    "profile28": "Recent profile (28-day mean, same hour and day type)",
    "glm_calendar": "Poisson GLM: calendar + recent level, no weather",
    "glm_weather": "Poisson GLM: calendar + recent level + observed weather",
    "profile_weather": "Recent profile x weather adjustment (GLM offset)",
}
BASELINES = ("seasonal_naive", "profile28")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_inputs(root: Path = ROOT) -> dict:
    """Refuse to analyse inputs that differ from the recorded UCI files."""
    for name, expected in INPUT_SHA256.items():
        actual = sha256(root / name)
        if actual != expected:
            raise ValueError(f"{name}: SHA-256 {actual} != recorded {expected}")
    return dict(INPUT_SHA256)


def audit_inputs(hour: pd.DataFrame, day: pd.DataFrame) -> dict:
    """Hard checks raise ValueError; soft findings are counted and returned."""
    hour, day = hour.copy(), day.copy()
    hour["date"] = pd.to_datetime(hour["dteday"], format="mixed").dt.normalize()
    day["date"] = pd.to_datetime(day["dteday"], format="mixed").dt.normalize()
    for name, frame in (("hour.csv", hour), ("day.csv", day)):
        if not (frame["casual"] + frame["registered"]).eq(frame["cnt"]).all():
            raise ValueError(f"{name}: casual + registered != cnt")
        if (frame[["casual", "registered", "cnt"]] < 0).any().any():
            raise ValueError(f"{name}: negative counts")
        for column in ("temp", "atemp", "hum", "windspeed"):
            if not frame[column].between(0, 1).all():
                raise ValueError(f"{name}: {column} outside the normalised 0-1 range")
        if not frame["weathersit"].isin([1, 2, 3, 4]).all():
            raise ValueError(f"{name}: unknown weathersit code")
    if hour.duplicated(["date", "hr"]).any():
        raise ValueError("hour.csv: duplicate date-hour rows")
    if not hour["hr"].between(0, 23).all():
        raise ValueError("hour.csv: hour outside 0-23")
    merged = hour.merge(day, on="date", suffixes=("", "_day"), how="left",
                        validate="many_to_one")
    if merged["cnt_day"].isna().any():
        raise ValueError("hour.csv: dates absent from day.csv")
    calendar = {}
    for column in ("season", "yr", "mnth", "holiday", "weekday", "workingday"):
        calendar[column] = int((merged[column] != merged[f"{column}_day"]).sum())
    if any(calendar.values()):
        raise ValueError(f"Calendar fields disagree between files: {calendar}")
    if not ((day["date"].dt.year - 2011) == day["yr"]).all():
        raise ValueError("day.csv: yr does not match the date")
    if not (day["date"].dt.month == day["mnth"]).all():
        raise ValueError("day.csv: mnth does not match the date")
    weekend = day["date"].dt.dayofweek >= 5
    if not day["workingday"].eq((~weekend & day["holiday"].eq(0)).astype(int)).all():
        raise ValueError("day.csv: workingday is not (weekday and not holiday)")

    grid = pd.MultiIndex.from_product([pd.date_range(FIRST_DAY, LAST_DAY), range(24)])
    present = pd.MultiIndex.from_arrays([hour["date"], hour["hr"]])
    missing = grid.difference(present).to_frame(index=False, name=["date", "hr"])
    per_day = missing.groupby("date").size()
    dst = pd.to_datetime(["2011-03-13", "2012-03-11"])
    seasons = {}
    for code, block in day.groupby("season"):
        months = sorted(int(m) for m in block["mnth"].unique())
        seasons[SEASON_NAMES[int(code)]] = {"uci_code": int(code), "months": months}
    jan = day[day["mnth"] == 1]["season"].unique().tolist()
    if jan != [1]:
        raise ValueError(f"Season code for January is {jan}; expected 1 (winter)")
    return {
        "hard_checks": {
            "casual_plus_registered_equals_cnt": True,
            "unique_date_hour": True,
            "normalised_weather_in_0_1": True,
            "calendar_fields_agree_between_files": calendar,
            "workingday_rule_holds": True,
        },
        "hourly_rows": int(len(hour)),
        "expected_hours": int(len(grid)),
        "missing_hours": int(len(missing)),
        "days_with_missing_hours": int(per_day.size),
        "missing_hours_03_to_05": int(missing["hr"].between(3, 5).sum()),
        "dst_spring_forward_hours_missing": int(
            ((missing["date"].isin(dst)) & (missing["hr"] == 2)).sum()),
        "largest_gaps": {d.strftime("%Y-%m-%d"): int(24 - n) for d, n in
                         (24 - per_day).sort_values().head(3).items()},
        "zero_count_hours": int((hour["cnt"] == 0).sum()),
        "humidity_zero_hours": int((hour["hum"] == 0).sum()),
        "humidity_zero_dates": sorted(hour.loc[hour["hum"] == 0, "date"]
                                      .dt.strftime("%Y-%m-%d").unique().tolist()),
        "windspeed_zero_hours": int((hour["windspeed"] == 0).sum()),
        "severe_weather_hours": int((hour["weathersit"] == 4).sum()),
        "season_codes": seasons,
    }

def prepare(hour: pd.DataFrame) -> pd.DataFrame:
    """Add model features. Every lagged feature uses only days before ``date``."""
    df = hour.copy()
    df["date"] = pd.to_datetime(df["dteday"], format="mixed").dt.normalize()
    df = df.sort_values(["date", "hr"]).reset_index(drop=True)
    df["tempc"] = df["temp"] * TEMP_SCALE_C
    df["wx"] = df["weathersit"].clip(upper=3)
    first_monday = FIRST_DAY - pd.Timedelta(days=FIRST_DAY.dayofweek)
    df["week"] = (df["date"] - first_monday).dt.days // 7
    days = pd.date_range(FIRST_DAY, LAST_DAY)
    daily = df.groupby("date")["cnt"].sum().reindex(days)
    level = np.log(daily.rolling(7).mean().shift(1))
    df["loglvl"] = df["date"].map(level)
    stamp = df["date"] + pd.to_timedelta(df["hr"], unit="h")
    clock = df.set_index(stamp)["cnt"].reindex(
        pd.date_range(FIRST_DAY, LAST_DAY + pd.Timedelta(hours=23), freq="h"))
    df["seasonal_naive"] = stamp.map(clock.shift(168)).to_numpy()
    profile = recent_profile(df)
    df = df.merge(profile, on=["date", "hr"], how="left", validate="one_to_one")
    df["logprof"] = np.log(df["profile28"].clip(lower=0.5))
    return df


def recent_profile(df: pd.DataFrame, window: int = PROFILE_DAYS) -> pd.DataFrame:
    """Mean count at each hour over the previous ``window`` days of the same day type.

    Uses days d-window .. d-1 only, and at least three matching days.
    """
    days = pd.date_range(FIRST_DAY, LAST_DAY)
    counts = df.pivot(index="date", columns="hr", values="cnt").reindex(
        index=days, columns=range(24)).to_numpy(dtype=float)
    working = df.groupby("date")["workingday"].first().reindex(days).to_numpy()
    out = np.full(counts.shape, np.nan)
    for i in range(len(days)):
        lo = max(0, i - window)
        same = working[lo:i] == working[i]
        block = counts[lo:i][same]
        if same.sum() >= 3:
            seen = np.isfinite(block).sum(axis=0)
            total = np.nansum(block, axis=0)
            out[i] = np.where(seen > 0, total / np.maximum(seen, 1), np.nan)
    frame = pd.DataFrame(out, index=days, columns=range(24)).stack().rename("profile28")
    frame.index.names = ["date", "hr"]
    return frame.reset_index()


def _glm(formula: str, data: pd.DataFrame, cluster=None, offset=None):
    model = smf.glm(formula, data, family=sm.families.Poisson(), offset=offset)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        if cluster is None:
            return model.fit()
        return model.fit(cov_type="cluster", cov_kwds={"groups": data[cluster].to_numpy()})


def contrast(result, rows: list[tuple[dict, float]], base: dict) -> tuple[float, float]:
    """Weighted sum of linear predictors at covariate rows; returns (estimate, se)."""
    from patsy import build_design_matrices
    data = result.model.data
    info = getattr(data, 'model_spec', None) or data.design_info
    frame = pd.DataFrame([{**base, **row} for row, _ in rows])
    matrix = np.asarray(build_design_matrices([info], frame)[0])
    weights = np.array([w for _, w in rows])
    vector = weights @ matrix
    estimate = float(vector @ result.params.to_numpy())
    se = float(np.sqrt(vector @ result.cov_params().to_numpy() @ vector))
    return estimate, se


def _ratio(estimate: float, se: float) -> dict:
    z = stats.norm.ppf(0.975)
    return {"rate_ratio": float(np.exp(estimate)), "ci_low": float(np.exp(estimate - z * se)),
            "ci_high": float(np.exp(estimate + z * se)),
            "p_value": float(2 * stats.norm.sf(abs(estimate / se))) if se > 0 else 1.0}


EFFECTS = {
    "Mist/cloudy vs clear": ({"wx": 2}, {"wx": 1}),
    "Rain/snow vs clear": ({"wx": 3}, {"wx": 1}),
    "+10 pp humidity": ({"hum": 0.7}, {"hum": 0.6}),
    "+0.1 normalised wind speed": ({"windspeed": 0.29}, {"windspeed": 0.19}),
    "Holiday vs weekend, same hour": ({"holiday": 1}, {"holiday": 0}),
    "Temperature 28 C vs 12 C": ({"tempc": 28.0}, {"tempc": 12.0}),
    "2012 vs 2011": ({"yr": 1}, {"yr": 0}),
}
REFERENCE = {"hr": 17, "workingday": 0, "holiday": 0, "yr": 1, "mnth": 6, "wx": 1,
             "tempc": 20.0, "hum": 0.6, "windspeed": 0.19}


def fit_effects(df: pd.DataFrame) -> dict:
    """Adjusted rate ratios with calendar-week cluster-robust 95% intervals."""
    total = _glm("cnt ~ " + EFFECT_RHS, df, cluster="week")
    day_cluster = _glm("cnt ~ " + EFFECT_RHS, df.assign(day=df["date"].factorize()[0]),
                       cluster="day")
    long = pd.concat([df.assign(y=df[k], kind=k) for k in ("casual", "registered")],
                     ignore_index=True)
    stacked = _glm("y ~ C(kind) * (" + EFFECT_RHS + ")", long, cluster="week")
    rows = []
    for label, (a, b) in EFFECTS.items():
        estimate, se = contrast(total, [(a, 1.0), (b, -1.0)], REFERENCE)
        rows.append({"effect": label, "riders": "all", **_ratio(estimate, se)})
        by_kind = {}
        for kind in ("casual", "registered"):
            base = {**REFERENCE, "kind": kind}
            by_kind[kind] = contrast(stacked, [(a, 1.0), (b, -1.0)], base)
            rows.append({"effect": label, "riders": kind, **_ratio(*by_kind[kind])})
        diff = contrast(stacked, [({**a, "kind": "casual"}, 1.0), ({**b, "kind": "casual"}, -1.0),
                                  ({**a, "kind": "registered"}, -1.0),
                                  ({**b, "kind": "registered"}, 1.0)], REFERENCE)
        rows.append({"effect": label, "riders": "casual / registered", **_ratio(*diff)})
    table = pd.DataFrame(rows)
    rain_week = contrast(total, [({"wx": 3}, 1.0), ({"wx": 1}, -1.0)], REFERENCE)[1]
    rain_day = contrast(day_cluster, [({"wx": 3}, 1.0), ({"wx": 1}, -1.0)], REFERENCE)[1]
    resid = pd.Series(np.asarray(total.resid_pearson))
    lo, hi = np.percentile(df["tempc"], [2, 98])
    grid = np.arange(np.ceil(lo), np.floor(hi) + 1)
    curve = []
    for t in grid:
        estimate, se = contrast(total, [({"tempc": t}, 1.0), ({"tempc": 20.0}, -1.0)], REFERENCE)
        curve.append({"tempc": float(t), "riders": "all", **_ratio(estimate, se)})
        for kind in ("casual", "registered"):
            base = {**REFERENCE, "kind": kind}
            estimate, se = contrast(stacked, [({"tempc": t}, 1.0), ({"tempc": 20.0}, -1.0)], base)
            curve.append({"tempc": float(t), "riders": kind, **_ratio(estimate, se)})
    diagnostics = {
        "rows": int(total.nobs), "parameters": int(len(total.params)),
        "week_clusters": int(df["week"].nunique()),
        "pearson_dispersion": float(total.pearson_chi2 / total.df_resid),
        "pseudo_r2_deviance": float(1 - total.deviance / total.null_deviance),
        "pearson_residual_acf_lag1h": float(resid.autocorr(1)),
        "pearson_residual_acf_lag24h": float(resid.autocorr(24)),
        "rain_se_week_over_day_cluster": float(rain_week / rain_day),
    }
    return {"table": table, "curve": pd.DataFrame(curve), "diagnostics": diagnostics}

def forecast_folds(year: int = 2012) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """Monthly origins: refit on everything before the month, then forecast it."""
    starts = pd.date_range(f"{year}-01-01", periods=12, freq="MS")
    return [(start, start + pd.offsets.MonthBegin(1)) for start in starts]


def nb_alpha(y: np.ndarray, mu: np.ndarray) -> float:
    """Method-of-moments NB2 dispersion: Var = mu + alpha * mu^2."""
    return float(max(1e-6, np.mean(((y - mu) ** 2 - mu) / mu ** 2)))


def rolling_forecast(df: pd.DataFrame, folds=None) -> pd.DataFrame:
    """Day-ahead forecasts for each hour; models only see days before the fold start.

    Within a fold the lag features (seasonal naive, 28-day profile, 7-day level)
    use realised counts up to the previous day, as an operator would have them.
    Weather enters as the *observed* hourly weather, i.e. a perfect weather
    forecast, so weather-model gains are an upper bound.
    """
    pieces = []
    for start, end in folds or forecast_folds():
        train = df[(df["date"] < start) & df["loglvl"].notna() & df["profile28"].notna()]
        test = df[(df["date"] >= start) & (df["date"] < end)].copy()
        if train["date"].max() >= start:
            raise AssertionError("training window overlaps the forecast month")
        for name, formula in (("glm_calendar", FORECAST_CAL), ("glm_weather", FORECAST_WX)):
            fit = _glm(formula, train)
            test[name] = np.asarray(fit.predict(test))
            if name == "glm_weather":
                test["alpha"] = nb_alpha(train["cnt"].to_numpy(), np.asarray(fit.predict(train)))
        fit = _glm(OFFSET_WX, train, offset=train["logprof"])
        test["profile_weather"] = np.asarray(fit.predict(test, offset=test["logprof"]))
        test["fold"] = start.strftime("%Y-%m")
        pieces.append(test)
    keep = ["date", "hr", "workingday", "holiday", "wx", "cnt", "fold", "alpha", *MODELS]
    return pd.concat(pieces, ignore_index=True)[keep]


def moving_block_ci(daily_diff: np.ndarray, block: int = BLOCK_DAYS,
                    draws: int = BOOTSTRAP_DRAWS, seed: int = SEED) -> tuple[float, float]:
    """Percentile CI for the mean of a daily series via circular moving blocks."""
    n = len(daily_diff)
    rng = np.random.default_rng(seed)
    blocks = int(np.ceil(n / block))
    starts = rng.integers(0, n, size=(draws, blocks))
    index = (starts[:, :, None] + np.arange(block)[None, None, :]).reshape(draws, -1)[:, :n] % n
    means = daily_diff[index].mean(axis=1)
    return float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def score_forecasts(pred: pd.DataFrame) -> dict:
    """Score every model on the common hours where all forecasts exist."""
    common = pred.dropna(subset=list(MODELS)).copy()
    scores = []
    for key, label in MODELS.items():
        error = common[key] - common["cnt"]
        day = common.assign(f=common[key]).groupby("date")[["f", "cnt"]].sum()
        scores.append({"model": key, "label": label,
                       "mae": float(error.abs().mean()),
                       "rmse": float(np.sqrt((error ** 2).mean())),
                       "rmsle": float(np.sqrt(((np.log1p(common[key].clip(lower=0))
                                                - np.log1p(common["cnt"])) ** 2).mean())),
                       "daily_total_mae": float((day["f"] - day["cnt"]).abs().mean()),
                       "bias": float(error.mean())})
    scores = pd.DataFrame(scores)
    best_baseline = scores[scores["model"].isin(BASELINES)].sort_values("mae").iloc[0]["model"]
    absolute = common[list(MODELS)].sub(common["cnt"], axis=0).abs()
    daily_abs = absolute.groupby(common["date"]).mean()
    hours = common.groupby("date").size()
    comparisons = []
    for key in MODELS:
        if key == best_baseline:
            continue
        diff = (daily_abs[key] - daily_abs[best_baseline]).to_numpy()
        weights = hours.to_numpy() / hours.mean()
        point = float((absolute[key] - absolute[best_baseline]).mean())
        lo, hi = moving_block_ci(diff * weights)
        comparisons.append({"model": key, "reference": best_baseline,
                            "mae_difference": point, "ci_low": lo, "ci_high": hi,
                            "relative_change": point / float(absolute[best_baseline].mean())})
    by_month = absolute.groupby(common["fold"]).mean().reset_index()
    by_hour = absolute.groupby(common["hr"]).mean().reset_index()
    by_weather = absolute.groupby(common["wx"]).mean()
    by_weather.index = by_weather.index.map(WX_LABELS)
    best = scores.sort_values("mae").iloc[0]["model"]
    mu = common["glm_weather"].to_numpy()
    n = 1 / common["alpha"].to_numpy()
    lo80 = stats.nbinom.ppf(0.1, n, n / (n + mu))
    hi80 = stats.nbinom.ppf(0.9, n, n / (n + mu))
    inside = (common["cnt"] >= lo80) & (common["cnt"] <= hi80)
    daily = common.assign(forecast=common["glm_weather"]).groupby("date").agg(
        actual=("cnt", "sum"), forecast=("forecast", "sum"), hours=("cnt", "size"),
        holiday=("holiday", "max"), workingday=("workingday", "max"))
    daily["error"] = daily["forecast"] - daily["actual"]
    worst = daily.reindex(daily["error"].abs().sort_values(ascending=False).index).head(8)
    return {
        "scores": scores, "comparisons": pd.DataFrame(comparisons),
        "by_month": by_month, "by_hour": by_hour,
        "by_weather": by_weather.reset_index(names="weather"),
        "worst_days": worst.reset_index(),
        "summary": {
            "evaluation_hours": int(len(common)),
            "forecast_hours": int(len(pred)),
            "evaluation_days": int(common["date"].nunique()),
            "dropped_hours_without_lag": int(len(pred) - len(common)),
            "best_model": best, "best_baseline": best_baseline,
            "glm_weather_80pct_interval_coverage": float(inside.mean()),
            "glm_weather_nb_alpha_range": [float(common["alpha"].min()),
                                           float(common["alpha"].max())],
        },
    }

def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False,
                         "axes.edgecolor": "#5b6f75", "axes.labelcolor": "#243c45",
                         "xtick.color": "#243c45", "ytick.color": "#243c45",
                         "axes.titleweight": "bold", "axes.titlesize": 11,
                         "svg.hashsalt": "bike-sharing", "figure.dpi": 100})
    return plt


def _save(fig, name: str) -> None:
    FIGURES.mkdir(exist_ok=True)
    fig.savefig(FIGURES / name, dpi=150, bbox_inches="tight", metadata={"Software": None})
    import matplotlib.pyplot as plt
    plt.close(fig)


def plot_effects(table: pd.DataFrame) -> None:
    plt = _plt()
    effects = [e for e in EFFECTS if e != "2012 vs 2011"]
    fig, ax = plt.subplots(figsize=(8, 4.6))
    offsets = {"all": 0.0, "registered": 0.22, "casual": -0.22}
    for kind, shift in offsets.items():
        part = table[table["riders"] == kind].set_index("effect").loc[effects]
        y = np.arange(len(effects))[::-1] + shift
        ax.errorbar(part["rate_ratio"], y, xerr=[part["rate_ratio"] - part["ci_low"],
                                                  part["ci_high"] - part["rate_ratio"]],
                    fmt="o", ms=5, capsize=3, color=PALETTE["total" if kind == "all" else kind],
                    label={"all": "All riders"}.get(kind, kind.capitalize()))
    ax.axvline(1, color="#5b6f75", lw=1, ls="--")
    ax.set_xscale("log")
    ax.set_yticks(np.arange(len(effects))[::-1], effects)
    ax.set_xlabel("Adjusted rate ratio (log scale), 95% CI clustered by calendar week")
    ax.set_title("Weather and calendar associations with hourly rides")
    ax.legend(frameon=False, loc="lower right")
    _save(fig, "model_rate_ratios.png")


def plot_temperature(curve: pd.DataFrame) -> None:
    plt = _plt()
    fig, ax = plt.subplots(figsize=(8, 4.2))
    for kind, label in (("casual", "Casual"), ("registered", "Registered"), ("all", "All riders")):
        part = curve[curve["riders"] == kind]
        color = PALETTE["total" if kind == "all" else kind]
        ax.fill_between(part["tempc"], part["ci_low"], part["ci_high"], color=color, alpha=0.18, lw=0)
        ax.plot(part["tempc"], part["rate_ratio"], color=color, lw=2, label=label)
    ax.axhline(1, color="#5b6f75", lw=1, ls="--")
    ax.set_yscale("log")
    ax.set_xlabel("Temperature, deg C (dataset scaling: normalised value x 41)")
    ax.set_ylabel("Rate ratio vs 20 deg C (log)")
    ax.set_title("Adjusted temperature curve, other covariates held fixed")
    ax.legend(frameon=False)
    _save(fig, "model_temperature_curve.png")


def plot_forecast(result: dict) -> None:
    plt = _plt()
    fig, (left, right) = plt.subplots(1, 2, figsize=(10, 4.2), gridspec_kw={"width_ratios": [1.5, 1]})
    styles = {"seasonal_naive": (PALETTE["baseline"], ":"), "profile28": ("#243c45", "--"),
              "glm_calendar": (PALETTE["accent"], "-."), "glm_weather": (PALETTE["registered"], "-"),
              "profile_weather": (PALETTE["casual"], "-")}
    month = result["by_month"]
    labels = [f[5:] for f in month["fold"]]
    for key, (color, ls) in styles.items():
        left.plot(labels, month[key], color=color, ls=ls, lw=2, marker="o", ms=3, label=key)
    left.set_xlabel("Forecast month (2012), model refit before each month")
    left.set_ylabel("MAE, rides per hour")
    left.set_title("Day-ahead error by month")
    left.legend(frameon=False, fontsize=8, ncol=2)
    comp = result["comparisons"].iloc[::-1]
    y = np.arange(len(comp))
    right.errorbar(comp["mae_difference"], y, xerr=[comp["mae_difference"] - comp["ci_low"],
                                                     comp["ci_high"] - comp["mae_difference"]],
                   fmt="o", color=PALETTE["total"], capsize=3)
    right.axvline(0, color="#5b6f75", lw=1, ls="--")
    right.set_yticks(y, comp["model"])
    right.set_xlabel(f"MAE minus {comp['reference'].iloc[0]} (95% block bootstrap)")
    right.set_title("Difference vs best baseline")
    fig.tight_layout()
    _save(fig, "forecast_backtest.png")


def plot_hourly_error(result: dict) -> None:
    plt = _plt()
    fig, ax = plt.subplots(figsize=(8, 3.8))
    hour = result["by_hour"]
    ax.plot(hour["hr"], hour["profile28"], color="#243c45", ls="--", lw=2, label="profile28 (baseline)")
    ax.plot(hour["hr"], hour["glm_weather"], color=PALETTE["registered"], lw=2, label="glm_weather")
    ax.plot(hour["hr"], hour["profile_weather"], color=PALETTE["casual"], lw=2, label="profile_weather")
    ax.set_xticks(range(0, 24, 3))
    ax.set_xlabel("Hour of day")
    ax.set_ylabel("MAE, rides per hour")
    ax.set_title("Where the day-ahead errors occur (2012)")
    ax.legend(frameon=False)
    _save(fig, "forecast_error_by_hour.png")


def _csv(frame: pd.DataFrame, name: str) -> None:
    frame.to_csv(OUTPUTS / name, index=False, encoding="utf-8-sig", float_format="%.6g")


def run(hour: pd.DataFrame | None = None, day: pd.DataFrame | None = None) -> dict:
    """Run audit, effects and backtest; write tables, figures and a findings JSON."""
    verify_inputs()
    hour = pd.read_csv(DATA / "hour.csv") if hour is None else hour
    day = pd.read_csv(DATA / "day.csv") if day is None else day
    OUTPUTS.mkdir(exist_ok=True)
    audit = audit_inputs(hour, day)
    (OUTPUTS / "05_data_audit.json").write_text(
        json.dumps(audit, indent=2, ensure_ascii=False), encoding="utf-8")
    df = prepare(hour)
    effects = fit_effects(df)
    _csv(effects["table"], "06_rate_ratios.csv")
    _csv(effects["curve"], "07_temperature_curve.csv")
    pred = rolling_forecast(df)
    result = score_forecasts(pred)
    _csv(result["scores"], "08_forecast_scores.csv")
    _csv(result["comparisons"], "09_forecast_vs_baseline.csv")
    _csv(result["by_month"], "10_forecast_mae_by_month.csv")
    _csv(result["by_hour"], "11_forecast_mae_by_hour.csv")
    worst = result["worst_days"].assign(date=lambda f: f["date"].dt.strftime("%Y-%m-%d"))
    _csv(worst, "12_forecast_worst_days.csv")
    plot_effects(effects["table"])
    plot_temperature(effects["curve"])
    plot_forecast(result)
    plot_hourly_error(result)
    findings = {
        "audit": audit,
        "effects": {"diagnostics": effects["diagnostics"],
                    "rate_ratios": effects["table"].round(4).to_dict(orient="records")},
        "forecast": {**result["summary"],
                     "scores": result["scores"].round(4).to_dict(orient="records"),
                     "comparisons": result["comparisons"].round(4).to_dict(orient="records"),
                     "worst_days": worst.round(1).to_dict(orient="records"),
                     "mae_by_weather": result["by_weather"].round(2).to_dict(orient="records")},
        "settings": {"seed": SEED, "bootstrap_draws": BOOTSTRAP_DRAWS, "block_days": BLOCK_DAYS,
                     "profile_days": PROFILE_DAYS, "cluster": "calendar week (Monday start)",
                     "family": "Poisson quasi-likelihood, cluster-robust covariance"},
    }
    (OUTPUTS / "model_findings.json").write_text(
        json.dumps(findings, indent=2, ensure_ascii=False), encoding="utf-8")
    return findings


def write_manifest(root: Path = ROOT) -> dict:
    """Record SHA-256 of inputs and every generated artefact for later verification."""
    generated = sorted(
        p for pattern in ("outputs/*.csv", "outputs/*.json", "figures/model_*.png",
                          "figures/forecast_*.png", "charts/*.html", "README.md", "FIRST_READ.html")
        for p in root.glob(pattern) if p.name != "manifest.json")
    manifest = {"inputs": {name: sha256(root / name) for name in INPUT_SHA256},
                "generated": {p.relative_to(root).as_posix(): sha256(p) for p in generated}}
    (root / "outputs/manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def verify_manifest(root: Path = ROOT) -> None:
    manifest = json.loads((root / "outputs/manifest.json").read_text(encoding="utf-8"))
    for group in ("inputs", "generated"):
        for name, expected in manifest[group].items():
            if sha256(root / name) != expected:
                raise AssertionError(f"manifest mismatch: {name}")


if __name__ == "__main__":
    print(json.dumps(run()["forecast"]["scores"], indent=2))