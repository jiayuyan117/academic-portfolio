"""Independently recompute saved evidence, then compare a complete fresh rerun."""
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd
from run import ROOT, SOURCE_SHA256, block_interval, scores
import robustness as rb

# Universe candidates that reproduce a first-stage policy exactly.
SAME_AS_PRIMARY = {"prior": "prior", "lr0.1_loc": "local_lr", "lr0.1_ret": "return_only",
                   "lr0.1_glb": "lagged_global_lr", "pca_loc": "pca_lr", "half": "half"}


def tables():
    out = ROOT / "results"
    frames = {p.stem: pd.read_csv(p) for p in sorted(out.glob("*.csv"))}
    frames.update({f"extended/{p.stem}": pd.read_csv(p) for p in sorted((out / "extended").glob("*.csv"))})
    return frames


def close(actual, expected, label):
    pd.testing.assert_frame_equal(actual.reset_index(drop=True), expected.reset_index(drop=True),
                                  check_exact=False, rtol=1e-9, atol=1e-11, check_dtype=False,
                                  obj=label)


def verify_primary(frames, meta):
    predictions = frames["predictions"]
    assert not predictions.duplicated(["origin", "model"]).any()
    assert predictions.probability.between(0, 1).all()
    assert (pd.to_datetime(predictions.target_date) > pd.to_datetime(predictions.origin)).all()
    reference_dates = predictions[predictions.model == "prior"].origin.tolist()
    for name, g in predictions.groupby("model"):
        assert g.origin.tolist() == reference_dates
        expected = frames["metrics"].set_index("model").loc[name]
        for key, value in scores(g.y, g.probability).items():
            np.testing.assert_allclose(value, expected[key], rtol=1e-9, atol=1e-11)
    for (fold, name), g in predictions.groupby(["fold", "model"]):
        expected = frames["fold_metrics"].set_index(["fold", "model"]).loc[(fold, name)]
        for key, value in scores(g.y, g.probability).items():
            np.testing.assert_allclose(value, expected[key], rtol=1e-9, atol=1e-11)
        if name == "prior":
            assert g.probability.nunique() == 1
    wide = predictions.pivot(index="origin", columns="model", values="probability")
    y = predictions[predictions.model == "prior"].set_index("origin").y.reindex(wide.index)
    for row in frames["intervals"].itertuples():
        delta = (wide[row.model] - y)**2 - (wide.prior - y)**2
        np.testing.assert_allclose(delta.mean(), row.delta_brier, atol=1e-11)
        np.testing.assert_allclose(block_interval(delta.to_numpy(), row.block),
                                   [row.low, row.high], atol=1e-11)
    splits = frames["splits"]
    assert (pd.to_datetime(splits.train_last_target) < pd.to_datetime(splits.test_first_origin)).all()
    assert splits.test_n.sum() == len(reference_dates) == meta["test_rows"]
    selected = frames["development"].groupby("model").brier.mean().idxmin()
    assert selected == meta["selected"]
    assert selected != "prior" or np.allclose(wide.selected, wide.prior, rtol=0, atol=0)
    print("Primary: saved metrics, fold metrics, all 24 intervals, dates and selection verified.", flush=True)
    return wide


def verify_extended(frames, primary_wide, meta):
    ext = ROOT / "results" / "extended"
    pred = frames["extended/universe_predictions"]
    assert pred.model.nunique() == meta["extended_candidates"] + 1
    assert not pred.duplicated(["origin", "model"]).any() and pred.probability.between(0, 1).all()
    wide = pred.pivot(index="origin", columns="model", values="probability")
    assert wide.index.tolist() == primary_wide.index.tolist()
    for name, primary in SAME_AS_PRIMARY.items():
        np.testing.assert_allclose(wide[name], primary_wide[primary], rtol=0, atol=1e-12, err_msg=name)
    tests, spa = rb.universe_tests(pred)
    close(tests, frames["extended/universe_tests"], "universe_tests")
    summary = json.loads((ext / "summary.json").read_text(encoding="utf-8"))
    for key in ("spa_statistic", "spa_lower", "spa_consistent", "spa_upper",
                "reality_check_statistic", "reality_check"):
        np.testing.assert_allclose(spa[key], summary[key], rtol=1e-9, atol=1e-12, err_msg=key)
    np.testing.assert_allclose(spa["spa_null"], frames["extended/null_draws"].spa_consistent, atol=1e-12)
    assert summary["holm_rejections_005"] == int((tests.holm_p < .05).sum())
    assert summary["bh_rejections_010"] == int((tests.bh_q < .10).sum())
    cal, bins = rb.calibration_tables(pred)
    close(cal, frames["extended/calibration"], "calibration")
    close(bins, frames["extended/calibration_bins"], "calibration_bins")
    trading, deflated = rb.trading_tables(pred)
    close(trading, frames["extended/trading"], "trading")
    close(deflated, frames["extended/deflated_sharpe"], "deflated_sharpe")
    embargo = frames["extended/embargo"]
    primary = embargo[(embargo.purge == 1) & (embargo.embargo == 0)].set_index("model").brier
    metrics = frames["metrics"].set_index("model").brier
    for name in ("prior", "lr0.1_loc", "lr0.1_ret", "lr0.1_glb"):
        np.testing.assert_allclose(primary[name], metrics[SAME_AS_PRIMARY[name]], atol=1e-12)
    perm = frames["extended/permutation"].set_index("model")
    observed = tests.set_index("model").delta_brier
    np.testing.assert_allclose(perm.observed_delta_brier, observed[perm.index], atol=1e-12)
    for name, row in perm.iterrows():
        null = frames["extended/null_draws"][f"perm_{name}"].dropna().to_numpy()
        assert len(null) == row.draws == meta["permutation_draws"]
        np.testing.assert_allclose((1 + np.sum(null <= row.observed_delta_brier)) / (len(null) + 1), row.p_value)
    print("Extended: universe identity with primary, HAC/Holm/BH, Reality Check, SPA, calibration, "
          "trading, deflated Sharpe, embargo and permutation tables verified.", flush=True)
    return summary


def verify():
    out = ROOT / "results"
    frames = tables()
    meta = json.loads((out / "manifest.json").read_text())
    assert meta["source_sha256"] == SOURCE_SHA256
    wide = verify_primary(frames, meta)
    summary = verify_extended(frames, wide, meta)
    subprocess.run([sys.executable, str(ROOT / "run.py")], cwd=ROOT, check=True)
    for name, expected in frames.items():
        actual = pd.read_csv(out / f"{name}.csv")
        pd.testing.assert_frame_equal(actual, expected, check_exact=False, rtol=1e-8, atol=1e-10, obj=name)
    fresh = json.loads((out / "extended" / "summary.json").read_text(encoding="utf-8"))
    assert fresh.keys() == summary.keys()
    for key, value in summary.items():
        if isinstance(value, float):
            np.testing.assert_allclose(fresh[key], value, rtol=1e-8, atol=1e-10, err_msg=key)
        else:
            assert fresh[key] == value or isinstance(value, dict), key
    print(f"PASS: fresh full rerun matches all {len(frames)} committed CSV tables and summary.json.", flush=True)


if __name__ == "__main__":
    verify()
