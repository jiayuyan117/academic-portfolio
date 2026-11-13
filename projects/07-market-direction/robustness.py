"""Second-stage evidence on the same 216 test origins.

Adds a 25-candidate forecaster universe, purge/embargo sensitivity, HAC
Diebold-Mariano tests with Holm/BH correction, White's Reality Check and
Hansen's SPA, calibration diagnostics, a circular-shift permutation test and a
transaction-cost backtest with probabilistic and deflated Sharpe ratios.
The locked primary policy in run.py is not changed by anything here.
"""
from pathlib import Path
import json
import math
from statistics import NormalDist

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

from run import FOREIGN, LOCAL, SEED, block_interval, model, scores

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results" / "extended"
FIRST_TEST, STEP = 300, 50
MEAN_BLOCK = 10
DRAWS = 4000
PERMUTATIONS = 500
EMBARGOES = (0, 5, 20)
COSTS_BPS = (0, 5, 10, 25, 50)
FEATURES = {"ret": ["return"], "loc": LOCAL, "glb": LOCAL + FOREIGN}
EULER = 0.5772156649015329
NORMAL = NormalDist()


def universe():
    """Name -> (estimator kind, feature set, trailing window). Benchmark is 'prior'."""
    spec = {"half": ("half", "loc", None), "sign_freq": ("sign_freq", "ret", None)}
    for c in ("0.01", "0.1", "1.0", "10.0"):
        for f in ("ret", "loc", "glb"):
            spec[f"lr{c}_{f}"] = (f"lr_{c}", f, None)
    for kind in ("tree", "rf_2", "rf_4", "gbm"):
        for f in ("loc", "glb"):
            spec[f"{kind.replace('_', '')}_{f}"] = (kind, f, None)
    spec["pca_loc"] = ("pca", "loc", None)
    spec["lr0.1_loc_w252"] = ("lr_0.1", "loc", 252)
    spec["lr0.1_glb_w252"] = ("lr_0.1", "glb", 252)
    return spec


def fit_predict(kind, train, test, cols):
    """Probability of an up day; every estimator sees only the training frame."""
    if kind == "prior":
        return np.full(len(test), train.y.mean())
    if kind == "half":
        return np.full(len(test), 0.5)
    if kind == "sign_freq":
        up = (train["return"] > 0).to_numpy()
        y = train.y.to_numpy()
        p_up = (y[up].sum() + 1) / (up.sum() + 2)
        p_down = (y[~up].sum() + 1) / ((~up).sum() + 2)
        return np.where(test["return"].to_numpy() > 0, p_up, p_down)
    if kind == "gbm":
        est = HistGradientBoostingClassifier(max_depth=2, learning_rate=0.05, max_iter=100,
                                             min_samples_leaf=20, early_stopping=False,
                                             random_state=SEED)
    else:
        est = model(kind)
    return est.fit(train[cols], train.y).predict_proba(test[cols])[:, 1]


def folds(s, purge=1, embargo=0):
    """Expanding windows; drop `purge` boundary rows plus `embargo` extra rows."""
    for fold, start in enumerate(range(FIRST_TEST, len(s), STEP)):
        train = s.iloc[:start - purge - embargo]
        test = s.iloc[start:start + STEP]
        if purge >= 1:
            assert train.target_date.max() < test.index.min()
        yield fold, train, test


def walk_forward(s, kind, feat, window=None, purge=1, embargo=0):
    out = []
    for _, train, test in folds(s, purge, embargo):
        train = train if window is None else train.iloc[-window:]
        out.append(fit_predict(kind, train, test, FEATURES[feat]))
    return np.concatenate(out)
# ---------------------------------------------------------------- inference
def stationary_counts(n, draws, mean_block, seed):
    """Politis-Romano stationary bootstrap, returned as per-draw index counts."""
    rng = np.random.default_rng(seed)
    idx = np.empty((draws, n), dtype=np.int64)
    idx[:, 0] = rng.integers(0, n, draws)
    restart = rng.random((draws, n)) < 1 / mean_block
    fresh = rng.integers(0, n, (draws, n))
    for t in range(1, n):
        idx[:, t] = np.where(restart[:, t], fresh[:, t], (idx[:, t - 1] + 1) % n)
    counts = np.zeros((draws, n))
    np.add.at(counts, (np.arange(draws)[:, None], idx), 1)
    return counts


def spa_test(d, draws=DRAWS, mean_block=MEAN_BLOCK, seed=SEED):
    """White (2000) Reality Check and Hansen (2005) SPA p-values.

    d is (n, k): benchmark loss minus candidate loss, so positive favours a
    candidate. H0: no candidate has a positive expected differential.
    """
    d = np.asarray(d, float)
    n = d.shape[0]
    boot = stationary_counts(n, draws, mean_block, seed) @ d / n
    dbar = d.mean(axis=0)
    omega = np.sqrt(n) * boot.std(axis=0)
    safe = np.where(omega > 0, omega, np.inf)
    t = np.sqrt(n) * dbar / safe
    observed = max(float(t.max()), 0.0)
    threshold = -math.sqrt(2 * math.log(math.log(n)))
    centres = {"spa_lower": np.maximum(dbar, 0), "spa_consistent": dbar * (t >= threshold),
               "spa_upper": dbar}
    result = {"spa_statistic": observed}
    for name, centre in centres.items():
        null = np.maximum((np.sqrt(n) * (boot - centre) / safe).max(axis=1), 0)
        result[name] = float(np.mean(null >= observed))
        if name == "spa_consistent":
            result["spa_null"] = null
    rc_obs = math.sqrt(n) * float(dbar.max())
    rc_null = math.sqrt(n) * (boot - dbar).max(axis=1)
    result.update(reality_check_statistic=rc_obs, reality_check=float(np.mean(rc_null >= rc_obs)))
    return result


def newey_west_dm(d, lag=None):
    """One-sided HAC Diebold-Mariano test of E[d] <= 0 (d = benchmark - candidate loss)."""
    d = np.asarray(d, float)
    n = len(d)
    lag = int(4 * (n / 100) ** (2 / 9)) if lag is None else lag
    u = d - d.mean()
    var = u @ u / n
    for j in range(1, lag + 1):
        var += 2 * (1 - j / (lag + 1)) * (u[j:] @ u[:-j]) / n
    se = math.sqrt(var / n) if var > 0 else 0.0
    stat = d.mean() / se if se > 0 else 0.0
    return {"mean": float(d.mean()), "se": se, "stat": stat, "lag": lag,
            "p_one_sided": 1 - NORMAL.cdf(stat) if se > 0 else 1.0}


def holm(p):
    p = np.asarray(p, float)
    order = np.argsort(p, kind="stable")
    adj = np.maximum.accumulate((len(p) - np.arange(len(p))) * p[order])
    out = np.empty_like(p)
    out[order] = np.minimum(adj, 1)
    return out


def benjamini_hochberg(p):
    p = np.asarray(p, float)
    m = len(p)
    order = np.argsort(p, kind="stable")
    ranked = p[order] * m / np.arange(1, m + 1)
    adj = np.minimum.accumulate(ranked[::-1])[::-1]
    out = np.empty_like(p)
    out[order] = np.minimum(adj, 1)
    return out


# -------------------------------------------------------------- calibration
def equal_count_bins(p, bins):
    order = np.argsort(np.asarray(p), kind="stable")
    labels = np.empty(len(p), dtype=int)
    labels[order] = np.arange(len(p)) * bins // len(p)
    return labels


def logistic_recalibration(y, p, iterations=50):
    """Unpenalised Newton fit of y ~ a + b*logit(p); returns (intercept, slope)."""
    y, p = np.asarray(y, float), np.asarray(p, float)
    x = np.log(p / (1 - p))
    if np.ptp(x) < 1e-12:
        return float("nan"), float("nan")
    design = np.column_stack([np.ones_like(x), x])
    beta = np.zeros(2)
    for _ in range(iterations):
        mu = 1 / (1 + np.exp(-design @ beta))
        hessian = design.T @ (design * (mu * (1 - mu))[:, None])
        step = np.linalg.solve(hessian, design.T @ (y - mu))
        beta += step
        if np.abs(step).max() < 1e-12:
            break
    return float(beta[0]), float(beta[1])


def calibration(y, p, bins=5):
    """Murphy decomposition on equal-count bins: Brier = REL - RES + UNC + residual."""
    y, p = np.asarray(y, float), np.asarray(p, float)
    labels = equal_count_bins(p, bins)
    base = y.mean()
    rel = res = ece = 0.0
    table = []
    for b in range(bins):
        m = labels == b
        pb, yb, w = p[m].mean(), y[m].mean(), m.mean()
        rel += w * (pb - yb) ** 2
        res += w * (yb - base) ** 2
        ece += w * abs(pb - yb)
        table.append({"bin": b, "n": int(m.sum()), "mean_probability": pb, "up_rate": yb})
    brier = float(np.mean((p - y) ** 2))
    unc = base * (1 - base)
    intercept, slope = logistic_recalibration(y, p)
    summary = {"brier": brier, "reliability": rel, "resolution": res, "uncertainty": unc,
               "residual": brier - (rel - res + unc), "ece": ece,
               "mean_minus_rate": float(p.mean() - base), "probability_sd": float(p.std()),
               "recal_intercept": intercept, "recal_slope": slope}
    return summary, table
# ------------------------------------------------------------------ trading
def positions(p, mode):
    p = np.asarray(p, float)
    return (p > .5).astype(float) if mode == "long_flat" else np.sign(p - .5)


def net_returns(p, r, cost_bps, mode):
    """Trade at the origin close; cost charged on |change in position|, starting flat."""
    pos = positions(p, mode)
    turnover = np.abs(np.diff(np.concatenate([[0.0], pos])))
    return pos * np.asarray(r, float) - turnover * cost_bps / 1e4, turnover


def moments(x):
    """Per-period Sharpe (ddof=1), skewness and non-excess kurtosis."""
    x = np.asarray(x, float)
    sd = x.std(ddof=1)
    if sd == 0:
        return 0.0, 0.0, 3.0
    z = (x - x.mean()) / x.std()
    return float(x.mean() / sd), float(np.mean(z ** 3)), float(np.mean(z ** 4))


def probabilistic_sharpe(sr, benchmark, n, skew, kurt):
    """Bailey & Lopez de Prado (2012) PSR with per-period (non-annualised) Sharpe."""
    denom = 1 - skew * sr + (kurt - 1) / 4 * sr ** 2
    if denom <= 0:
        return float("nan")
    return NORMAL.cdf((sr - benchmark) * math.sqrt(n - 1) / math.sqrt(denom))


def expected_max_sharpe(var_sr, trials):
    """Expected maximum of `trials` zero-skill Sharpe ratios (Bailey & Lopez de Prado 2014)."""
    if trials < 2 or var_sr <= 0:
        return 0.0
    return math.sqrt(var_sr) * ((1 - EULER) * NORMAL.inv_cdf(1 - 1 / trials)
                                + EULER * NORMAL.inv_cdf(1 - 1 / (trials * math.e)))


def performance(net, turnover):
    sr, skew, kurt = moments(net)
    wealth = np.cumprod(1 + net)
    peak = np.maximum.accumulate(np.concatenate([[1.0], wealth]))[1:]
    return {"ann_return": float(net.mean() * 252), "ann_vol": float(net.std(ddof=1) * math.sqrt(252)),
            "sharpe_daily": sr, "sharpe_ann": sr * math.sqrt(252), "skew": skew, "kurtosis": kurt,
            "total_return": float(wealth[-1] - 1), "max_drawdown": float((wealth / peak - 1).min()),
            "turnover": float(turnover.sum()), "trades": int((turnover > 0).sum())}


# -------------------------------------------------------------- permutation
def circular_shift_null(s, kind, feat, draws=PERMUTATIONS, seed=SEED):
    """Refit on training labels rotated by a random offset in every fold.

    Rotation keeps each window's base rate (so the prior is unchanged) and the
    label autocorrelation, but breaks the alignment between features and labels.
    Returns null draws of (candidate Brier - prior Brier) on the fixed test days.
    """
    rng = np.random.default_rng(seed)
    parts = list(folds(s))
    y_test = np.concatenate([te.y.to_numpy() for _, _, te in parts])
    prior = np.concatenate([fit_predict("prior", tr, te, LOCAL) for _, tr, te in parts])
    prior_brier = np.mean((prior - y_test) ** 2)
    cols = FEATURES[feat]
    null = np.empty(draws)
    for b in range(draws):
        p = []
        for _, tr, te in parts:
            rotated = tr.copy()
            rotated["y"] = np.roll(tr.y.to_numpy(), int(rng.integers(20, len(tr) - 20)))
            p.append(fit_predict(kind, rotated, te, cols))
        null[b] = np.mean((np.concatenate(p) - y_test) ** 2) - prior_brier
    return null
# ------------------------------------------------------------ orchestration
EMBARGO_MODELS = ["prior", "lr0.1_ret", "lr0.1_loc", "lr0.1_glb", "rf4_loc"]
CALIBRATION_MODELS = ["prior", "sign_freq", "lr0.1_ret", "lr0.1_loc", "lr0.1_glb", "rf4_loc", "gbm_loc"]
PERMUTATION_MODELS = ["lr0.1_ret", "lr0.1_loc", "lr0.1_glb"]


def universe_predictions(s):
    parts = list(folds(s))
    test = pd.concat([te for _, _, te in parts])
    fold_id = np.concatenate([[f] * len(te) for f, _, te in parts])
    rows = []
    for name, (kind, feat, window) in {"prior": ("prior", "loc", None), **universe()}.items():
        p = walk_forward(s, kind, feat, window)
        rows.append(pd.DataFrame({"fold": fold_id, "origin": test.index.strftime("%Y-%m-%d"),
                                  "target_date": test.target_date.dt.strftime("%Y-%m-%d"),
                                  "y": test.y.to_numpy(), "next_return": test.next_return.to_numpy(),
                                  "model": name, "probability": p}))
        print("Universe fitted:", name, flush=True)
    return pd.concat(rows, ignore_index=True)


def universe_tests(pred):
    wide = pred.pivot(index="origin", columns="model", values="probability")
    y = pred[pred.model == "prior"].set_index("origin").y.reindex(wide.index).to_numpy()
    names = list(universe())
    prior_loss = (wide.prior.to_numpy() - y) ** 2
    d = np.column_stack([prior_loss - (wide[n].to_numpy() - y) ** 2 for n in names])
    rows = []
    for j, name in enumerate(names):
        dm = newey_west_dm(d[:, j])
        lo, hi = block_interval(-d[:, j], MEAN_BLOCK)
        rows.append({"model": name, **scores(y, wide[name].to_numpy()), "delta_brier": -dm["mean"],
                     "block_low": lo, "block_high": hi, "dm_stat": dm["stat"],
                     "dm_p_one_sided": dm["p_one_sided"], "hac_lag": dm["lag"]})
    table = pd.DataFrame(rows)
    table["holm_p"] = holm(table.dm_p_one_sided)
    table["bh_q"] = benjamini_hochberg(table.dm_p_one_sided)
    return table, spa_test(d)


def embargo_table(s):
    settings = [(0, 0)] + [(1, e) for e in EMBARGOES]
    rows = []
    for purge, embargo in settings:
        parts = list(folds(s, purge, embargo))
        y = np.concatenate([te.y.to_numpy() for _, _, te in parts])
        prior = None
        for name in EMBARGO_MODELS:
            kind, feat, window = ("prior", "loc", None) if name == "prior" else universe()[name]
            p = walk_forward(s, kind, feat, window, purge, embargo)
            loss = (p - y) ** 2
            prior = loss if name == "prior" else prior
            lo, hi = block_interval(loss - prior, MEAN_BLOCK)
            rows.append({"purge": purge, "embargo": embargo, "first_train_n": len(parts[0][1]),
                         "model": name, "brier": loss.mean(), "delta_brier": (loss - prior).mean(),
                         "block_low": lo, "block_high": hi})
    return pd.DataFrame(rows)


def calibration_tables(pred):
    summaries, bins = [], []
    for name in CALIBRATION_MODELS:
        g = pred[pred.model == name]
        summary, table = calibration(g.y, g.probability)
        summaries.append({"model": name, **summary})
        bins += [{"model": name, **row} for row in table]
    return pd.DataFrame(summaries), pd.DataFrame(bins)


def trading_tables(pred):
    names = ["prior", *universe()]
    rows, deflated = [], []
    for mode in ("long_flat", "long_short"):
        for cost in COSTS_BPS:
            block = []
            for name in names:
                g = pred[pred.model == name]
                net, turnover = net_returns(g.probability, g.next_return, cost, mode)
                perf = performance(net, turnover)
                perf["psr_vs_zero"] = probabilistic_sharpe(perf["sharpe_daily"], 0, len(net),
                                                           perf["skew"], perf["kurtosis"])
                block.append({"mode": mode, "cost_bps": cost, "model": name, **perf})
            frame = pd.DataFrame(block)
            n = int(pred.origin.nunique())
            var_sr = float(frame.sharpe_daily.var(ddof=1))
            sr0 = expected_max_sharpe(var_sr, len(frame))
            best = frame.loc[frame.sharpe_daily.idxmax()]
            deflated.append({"mode": mode, "cost_bps": cost, "trials": len(frame),
                             "best_model": best.model, "best_sharpe_ann": best.sharpe_ann,
                             "expected_max_sharpe_ann": sr0 * math.sqrt(252),
                             "deflated_sharpe": probabilistic_sharpe(best.sharpe_daily, sr0, n,
                                                                     best["skew"], best["kurtosis"]),
                             "prior_sharpe_ann": frame.set_index("model").sharpe_ann["prior"]})
            rows += block
    return pd.DataFrame(rows), pd.DataFrame(deflated)


def buy_and_hold(pred):
    g = pred[pred.model == "prior"]
    net, turnover = net_returns(np.ones(len(g)), g.next_return, 0, "long_flat")
    return performance(net, turnover)
def permutation_table(s, tests):
    rows, draws = [], {}
    observed = tests.set_index("model").delta_brier
    for name in PERMUTATION_MODELS:
        kind, feat, _ = universe()[name]
        null = circular_shift_null(s, kind, feat)
        draws[f"perm_{name}"] = null
        obs = float(observed[name])
        rows.append({"model": name, "observed_delta_brier": obs, "null_mean": null.mean(),
                     "null_q05": np.quantile(null, .05), "null_q95": np.quantile(null, .95),
                     "p_value": (1 + np.sum(null <= obs)) / (len(null) + 1), "draws": len(null)})
        print("Permutation null finished:", name, flush=True)
    return pd.DataFrame(rows), draws


def run_extended(s):
    OUT.mkdir(parents=True, exist_ok=True)
    pred = universe_predictions(s)
    tests, spa = universe_tests(pred)
    embargo = embargo_table(s)
    cal, cal_bins = calibration_tables(pred)
    trading, deflated = trading_tables(pred)
    perm, null_draws = permutation_table(s, tests)
    null_draws = pd.DataFrame({"draw": np.arange(DRAWS), "spa_consistent": spa.pop("spa_null")}) \
        .merge(pd.DataFrame({"draw": np.arange(PERMUTATIONS), **null_draws}), on="draw", how="left")
    gross = trading[(trading["mode"] == "long_flat") & (trading.cost_bps == 0)].set_index("model")
    best_gross = gross.drop(index="prior").ann_return.idxmax()
    g = pred[pred.model == best_gross]
    _, turnover = net_returns(g.probability, g.next_return, 0, "long_flat")
    gross_mean = float(gross.ann_return[best_gross] / 252)
    tables = {"universe_predictions": pred, "universe_tests": tests, "embargo": embargo,
              "calibration": cal, "calibration_bins": cal_bins, "trading": trading,
              "deflated_sharpe": deflated, "permutation": perm, "null_draws": null_draws}
    for name, frame in tables.items():
        frame.to_csv(OUT / f"{name}.csv", index=False, float_format="%.12g")
    best = tests.loc[tests.delta_brier.idxmin()]
    summary = {
        "candidates": len(tests), "benchmark": "prior", "test_origins": int(pred.origin.nunique()),
        "bootstrap": {"type": "stationary", "mean_block": MEAN_BLOCK, "draws": DRAWS, "seed": SEED},
        "best_brier_candidate": best.model, "best_delta_brier": float(best.delta_brier),
        "candidates_better_than_prior": int((tests.delta_brier < 0).sum()),
        "dm_raw_p_below_005": int((tests.dm_p_one_sided < .05).sum()),
        "holm_rejections_005": int((tests.holm_p < .05).sum()),
        "bh_rejections_010": int((tests.bh_q < .10).sum()),
        **{k: float(v) for k, v in spa.items()},
        "permutation_draws": PERMUTATIONS,
        "buy_and_hold_gross": buy_and_hold(pred),
        "best_gross_long_flat": best_gross,
        "best_gross_break_even_bps": gross_mean / float(turnover.mean()) * 1e4 if turnover.sum() else None,
    }
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(tests.sort_values("delta_brier").head(8).to_string(index=False), flush=True)
    print(json.dumps({k: v for k, v in summary.items() if k != "buy_and_hold_gross"}, indent=2))
    print(deflated.to_string(index=False))
    print(perm.to_string(index=False))
    print(embargo.to_string(index=False))
    return summary


if __name__ == "__main__":
    from run import load_data, features
    run_extended(features(load_data()[0]))