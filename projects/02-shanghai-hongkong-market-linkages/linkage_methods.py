"""Pure numerical methods used by robustness.py; no file output, no plotting.

Everything here is a plain function of NumPy arrays so that it can be unit
tested against statsmodels (see tests/test_linkage_methods.py):

* least-squares VAR / AR estimation and one-step forecasts, optionally ridge
  shrunk on the lag coefficients (the intercept is never penalized);
* moving-average coefficients, Cholesky FEVD for any variable order and the
  order-free generalized FEVD of Pesaran and Shin (1998);
* Diebold-Mariano and Clark-West (2007) forecast tests, Holm adjustment;
* the recursive-design wild bootstrap (Goncalves and Kilian, 2004), which stays
  valid under the conditional heteroskedasticity that daily returns show, an
  i.i.d. residual bootstrap for comparison, and a circular block bootstrap for
  forecast-loss ratios.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats


def load_returns(root: Path) -> pd.DataFrame:
    """Daily log returns in percent, sorted by date; same construction as the notebook."""
    raw = pd.read_csv(root / "VARSJ.csv", encoding="gbk")
    prices = raw[["SZH", "XGH"]].apply(pd.to_numeric)
    prices.index = pd.to_datetime(raw.iloc[:, 0])
    prices.index.name = "date"
    prices = prices.sort_index()
    return 100 * np.log(prices).diff().dropna()


# --------------------------------------------------------------------------- VAR by OLS
def var_design(y: np.ndarray, p: int) -> tuple[np.ndarray, np.ndarray]:
    """Regressors [1, y_{t-1}, ..., y_{t-p}] and targets y_t for t = p .. T-1."""
    y = np.asarray(y, dtype=float)
    if y.ndim == 1:
        y = y[:, None]
    n = len(y) - p
    blocks = [np.ones((n, 1))] + [y[p - j - 1:len(y) - j - 1] for j in range(p)]
    return np.hstack(blocks), y[p:]


def fit_var(y: np.ndarray, p: int, ridge: float | np.ndarray = 0.0) -> dict:
    """OLS (or ridge on lag coefficients) VAR(p) with constant.

    ``ridge`` may be a scalar or one penalty per equation. The returned
    ``sigma`` uses the same degrees-of-freedom correction as statsmodels.
    """
    X, Y = var_design(y, p)
    k = Y.shape[1]
    penalties = np.broadcast_to(np.asarray(ridge, dtype=float), (k,))
    if not penalties.any():
        B = np.linalg.lstsq(X, Y, rcond=None)[0]
    else:
        gram, cross = X.T @ X, X.T @ Y
        mask = np.ones(X.shape[1])
        mask[0] = 0.0
        B = np.column_stack([np.linalg.solve(gram + lam * np.diag(mask), cross[:, i])
                             for i, lam in enumerate(penalties)])
    resid = Y - X @ B
    sigma = resid.T @ resid / (len(Y) - X.shape[1])
    A = np.stack([B[1 + j * k:1 + (j + 1) * k].T for j in range(p)]) if p else np.zeros((0, k, k))
    return {"p": p, "B": B, "intercept": B[0], "A": A, "sigma": sigma, "resid": resid}


def forecast_one(fit: dict, history: np.ndarray) -> np.ndarray:
    """One-step forecast from the last p rows of ``history`` (oldest first)."""
    p = fit["p"]
    history = np.asarray(history, dtype=float)
    if history.ndim == 1:
        history = history[:, None]
    x = np.concatenate([[1.0]] + [history[-j - 1] for j in range(p)]) if p else np.ones(1)
    return x @ fit["B"]

# ----------------------------------------------------------------- variance decompositions
def ma_coefficients(A: np.ndarray, horizon: int) -> np.ndarray:
    """Phi_0 .. Phi_{horizon-1} of the VAR moving-average representation."""
    p, k = A.shape[0], A.shape[-1]
    phi = np.zeros((horizon, k, k))
    phi[0] = np.eye(k)
    for i in range(1, horizon):
        for j in range(1, min(i, p) + 1):
            phi[i] += A[j - 1] @ phi[i - j]
    return phi


def generalized_fevd_from(phi: np.ndarray, sigma: np.ndarray) -> np.ndarray:
    """Pesaran-Shin generalized FEVD, rows normalized; [response, horizon, shock]."""
    horizon, k = phi.shape[0], sigma.shape[0]
    out = np.zeros((k, horizon, k))
    numerator, denominator = np.zeros((k, k)), np.zeros(k)
    for h in range(horizon):
        numerator += (phi[h] @ sigma) ** 2
        denominator += np.diag(phi[h] @ sigma @ phi[h].T)
        theta = numerator / np.diag(sigma)[None, :] / denominator[:, None]
        out[:, h, :] = theta / theta.sum(axis=1, keepdims=True)
    return out


def cholesky_fevd_from(phi: np.ndarray, sigma: np.ndarray, order: list[int]) -> np.ndarray:
    """Cholesky FEVD with variables placed in ``order``; indices refer to the original order."""
    order = list(order)
    perm = np.eye(len(order))[order]
    phi_o = perm @ phi @ perm.T
    sigma_o = perm @ sigma @ perm.T
    chol = np.linalg.cholesky(sigma_o)
    contrib = np.cumsum(np.einsum("hij,jk->hik", phi_o, chol) ** 2, axis=0)
    total = contrib.sum(axis=2)
    shares = (contrib / total[:, :, None]).transpose(1, 0, 2)    # [response, h, shock]
    back = np.argsort(order)
    return shares[back][:, :, back]


def linkage_statistics(fit: dict, horizon: int = 10, response: int = 1, shock: int = 0) -> dict:
    """Shares (%) of response's h-step variance attributed to shock, plus residual correlation."""
    phi = ma_coefficients(fit["A"], horizon)
    sigma = fit["sigma"]
    k = sigma.shape[0]
    natural, reverse = list(range(k)), list(range(k))[::-1]
    return {
        "generalized": 100 * generalized_fevd_from(phi, sigma)[response, -1, shock],
        "cholesky_szh_first": 100 * cholesky_fevd_from(phi, sigma, natural)[response, -1, shock],
        "cholesky_xgh_first": 100 * cholesky_fevd_from(phi, sigma, reverse)[response, -1, shock],
        "residual_correlation": sigma[0, 1] / np.sqrt(sigma[0, 0] * sigma[1, 1]),
    }


# ----------------------------------------------------------------------- forecast tests
def newey_west_variance(d: np.ndarray, lags: int) -> float:
    """Bartlett-kernel long-run variance of a series (not divided by n)."""
    centred = d - d.mean()
    n = len(d)
    variance = centred @ centred / n
    for k in range(1, lags + 1):
        variance += 2 * (1 - k / (lags + 1)) * (centred[k:] @ centred[:-k]) / n
    return float(variance)


def diebold_mariano(loss_model: np.ndarray, loss_base: np.ndarray, lags: int = 5):
    """DM statistic (HLN-corrected, h = 1) and two-sided p; negative favours the model."""
    d = np.asarray(loss_model) - np.asarray(loss_base)
    n = len(d)
    statistic = d.mean() / np.sqrt(newey_west_variance(d, lags) / n)
    statistic *= np.sqrt((n - 1) / n)
    return float(statistic), float(2 * stats.t.sf(abs(statistic), df=n - 1))


def clark_west(actual: np.ndarray, small: np.ndarray, large: np.ndarray, lags: int = 5):
    """Clark-West (2007) MSPE-adjusted test that a larger nested model adds information.

    The plain DM test is biased against the larger model when models are
    nested, because the larger model must estimate parameters that are zero
    under the null. One-sided: a positive statistic favours the larger model.
    """
    actual, small, large = (np.asarray(v, dtype=float) for v in (actual, small, large))
    f = (actual - small) ** 2 - ((actual - large) ** 2 - (small - large) ** 2)
    statistic = f.mean() / np.sqrt(newey_west_variance(f, lags) / len(f))
    return float(statistic), float(stats.norm.sf(statistic))

def holm(pvalues) -> np.ndarray:
    """Holm step-down adjusted p-values (family-wise error control)."""
    p = np.asarray(pvalues, dtype=float)
    order = np.argsort(p)
    adjusted = np.empty_like(p)
    running = 0.0
    for rank, index in enumerate(order):
        running = max(running, (len(p) - rank) * p[index])
        adjusted[index] = min(1.0, running)
    return adjusted


def circular_block_indices(n: int, block: int, reps: int, rng: np.random.Generator) -> np.ndarray:
    """Index matrix (reps, n) of circular block bootstrap resamples."""
    blocks = int(np.ceil(n / block))
    starts = rng.integers(0, n, size=(reps, blocks))
    idx = (starts[:, :, None] + np.arange(block)[None, None, :]) % n
    return idx.reshape(reps, -1)[:, :n]


def loss_ratio_interval(loss_model, loss_base, block: int, reps: int, seed: int,
                        level: float = 0.95) -> tuple[float, float]:
    """Percentile CI for mean(loss_model) / mean(loss_base) under serial dependence."""
    loss_model, loss_base = np.asarray(loss_model), np.asarray(loss_base)
    idx = circular_block_indices(len(loss_model), block, reps, np.random.default_rng(seed))
    ratios = loss_model[idx].mean(axis=1) / loss_base[idx].mean(axis=1)
    tail = (1 - level) / 2
    return float(np.quantile(ratios, tail)), float(np.quantile(ratios, 1 - tail))


# ------------------------------------------------------------- robust in-sample inference
def granger_wald(y: np.ndarray, p: int, cause: int, response: int) -> dict:
    """Single-equation Granger Wald tests under three covariance assumptions.

    The response equation regresses y_response,t on a constant and p lags of
    every series; the null sets all p lags of ``cause`` to zero.
    """
    import statsmodels.api as sm

    X, Y = var_design(y, p)
    k = Y.shape[1]
    columns = [1 + j * k + cause for j in range(p)]
    R = np.zeros((p, X.shape[1]))
    R[np.arange(p), columns] = 1.0
    out = {}
    for label, kwargs in (("classical", {}), ("HC3", {"cov_type": "HC3"}),
                          ("HAC(5)", {"cov_type": "HAC", "cov_kwds": {"maxlags": 5}})):
        result = sm.OLS(Y[:, response], X).fit(**kwargs).f_test(R)
        out[label] = {"F": float(np.squeeze(result.fvalue)), "p": float(result.pvalue)}
    return out


def residual_diagnostics(resid: np.ndarray, names, arch_lags: int = 5) -> list[dict]:
    """ARCH-LM, Jarque-Bera and excess kurtosis for each residual series."""
    import warnings
    from statsmodels.stats.diagnostic import het_arch

    rows = []
    for index, name in enumerate(names):
        series = resid[:, index]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", FutureWarning)
            lm, lm_p, _, _ = het_arch(series, nlags=arch_lags)
        jb = stats.jarque_bera(series)
        rows.append({"series": name, "arch_lm": float(lm), "arch_lm_p": float(lm_p),
                     "arch_lags": arch_lags, "jarque_bera": float(jb.statistic),
                     "jarque_bera_p": float(jb.pvalue),
                     "excess_kurtosis": float(stats.kurtosis(series)),
                     "skewness": float(stats.skew(series))})
    return rows

# ---------------------------------------------------------------------------- bootstrap
def simulate_var(fit: dict, y: np.ndarray, shocks: np.ndarray) -> np.ndarray:
    """Recursive simulation for many replications at once; shocks is (reps, T-p, k).

    The first p observations are the actual data, as in a recursive-design
    bootstrap; each later value is built from the simulated past only.
    """
    p = fit["p"]
    reps, steps, k = shocks.shape
    out = np.empty((reps, p + steps, k))
    out[:, :p] = np.asarray(y, dtype=float)[:p]
    for t in range(p, p + steps):
        value = np.broadcast_to(fit["intercept"], (reps, k)).copy()
        for j in range(p):
            value += out[:, t - j - 1] @ fit["A"][j].T
        out[:, t] = value + shocks[:, t - p]
    return out


def bootstrap_linkage(y: np.ndarray, p: int, reps: int, seed: int, scheme: str = "mbb",
                      horizon: int = 10, block: int = 20) -> pd.DataFrame:
    """Bootstrap distribution of linkage_statistics for a VAR(p) fitted to y.

    ``mbb``: residual-based moving block bootstrap of Brueggemann, Jentsch and
    Trenkler (2016). Blocks of ``block`` consecutive residual rows are drawn
    jointly and recentred by block position. This is the scheme that remains
    valid for functions of the residual covariance (FEVD, correlation) under
    conditional heteroskedasticity.
    ``wild``: u*_t = u_t * eta_t with one Rademacher eta_t per day (Goncalves
    and Kilian, 2004). Valid for slope coefficients, but u*_t u*_t' = u_t u_t'
    exactly, so it cannot reproduce sampling uncertainty in the covariance and
    understates uncertainty in FEVD shares. Reported as a contrast.
    ``iid``: rows of recentred residuals drawn with replacement, which assumes
    homoskedastic, independent shocks.
    """
    y = np.asarray(y, dtype=float)
    fit = fit_var(y, p)
    resid = fit["resid"]
    rng = np.random.default_rng(seed)
    if scheme == "mbb":
        n = len(resid)
        positions = np.arange(block)
        centring = np.stack([resid[s:s + n - block + 1].mean(axis=0) for s in positions])
        starts = rng.integers(0, n - block + 1, size=(reps, int(np.ceil(n / block))))
        idx = (starts[:, :, None] + positions[None, None, :]).reshape(reps, -1)[:, :n]
        within = np.tile(positions, int(np.ceil(n / block)))[:n]
        shocks = resid[idx] - centring[within][None, :, :]
    elif scheme == "wild":
        eta = rng.choice([-1.0, 1.0], size=(reps, len(resid)))
        shocks = resid[None, :, :] * eta[:, :, None]
    elif scheme == "iid":
        centred = resid - resid.mean(axis=0)
        shocks = centred[rng.integers(0, len(resid), size=(reps, len(resid)))]
    else:
        raise ValueError(f"unknown bootstrap scheme: {scheme}")
    samples = simulate_var(fit, y, shocks)
    return pd.DataFrame([linkage_statistics(fit_var(sample, p), horizon) for sample in samples])