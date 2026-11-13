"""Tests for robustness.py: leakage, statistics and committed-evidence consistency.

Run from the repository root:
    python -m unittest discover -s projects/01-equity-time-series-forecasting/tests -v
"""

import json
from pathlib import Path
import sys
import unittest

import numpy as np
import pandas as pd

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

import robustness as rb  # noqa: E402


def synthetic(n=420, seed=7):
    rng = np.random.default_rng(seed)
    e = rng.standard_normal(n + 2)
    return 0.05 + e[2:] + 0.3 * e[1:-1] - 0.1 * e[:-2]


class NoLookAhead(unittest.TestCase):
    def test_future_data_cannot_change_earlier_forecasts(self):
        y = synthetic()
        start, k = 340, 365          # k lies inside the second refit block
        base, _, _, log = rb.one_step_forecasts(y, start, {"MA(2)": (0, 0, 2)}, 20)
        shocked = y.copy()
        shocked[k:] += 50.0
        moved, _, _, _ = rb.one_step_forecasts(shocked, start, {"MA(2)": (0, 0, 2)}, 20)
        np.testing.assert_array_equal(base["MA(2)"][:k - start], moved["MA(2)"][:k - start])
        self.assertFalse(np.allclose(base["MA(2)"][k - start + 1:], moved["MA(2)"][k - start + 1:]))
        self.assertTrue((log.fit_last < log.block_start).all())

    def test_rolling_window_uses_exactly_window_observations(self):
        y = synthetic()
        _, _, _, log = rb.one_step_forecasts(y, 340, {"AR(1)": (1, 0, 0)}, 40, window=200)
        self.assertTrue((log.n_fit == 200).all())
        self.assertTrue((log.fit_first == log.block_start - 200).all())

    def test_benchmarks_and_variances_use_only_the_past(self):
        y = synthetic()
        naive = [y[:t].mean() for t in range(300, len(y))]
        np.testing.assert_allclose(rb.prevailing_mean(y, 300), naive)
        rolling = [y[t - 50:t].mean() for t in range(300, len(y))]
        np.testing.assert_allclose(rb.prevailing_mean(y, 300, 50), rolling)
        shocked = y.copy()
        shocked[350:] *= 10
        np.testing.assert_array_equal(rb.ewma_variance(y)[:351], rb.ewma_variance(shocked)[:351])
        np.testing.assert_array_equal(rb.fhs_multiplier(y, 300)[:51],
                                      rb.fhs_multiplier(shocked, 300)[:51])


class Statistics(unittest.TestCase):
    def test_dm_matches_closed_form_without_hac_lags(self):
        rng = np.random.default_rng(1)
        a, b = rng.random(200), rng.random(200)
        d = a - b
        expected = d.mean() / np.sqrt(np.mean((d - d.mean()) ** 2) / 200) * np.sqrt(199 / 200)
        self.assertAlmostEqual(rb.diebold_mariano(a, b, lag=0)["stat"], expected, places=12)

    def test_clark_west_detects_real_predictability_and_not_noise(self):
        rng = np.random.default_rng(2)
        signal = rng.standard_normal(800)
        y = 0.5 * signal + rng.standard_normal(800)
        zero = np.zeros(800)
        self.assertLess(rb.clark_west(y, zero, 0.5 * signal)["p_one_sided"], 1e-6)
        noise = 0.5 * rng.standard_normal(800)
        self.assertGreater(rb.clark_west(rng.standard_normal(800), zero, noise)["p_one_sided"], 0.05)

    def test_holm_adjustment(self):
        adjusted = rb.holm({"a": 0.01, "b": 0.04, "c": 0.03})
        self.assertAlmostEqual(adjusted["a"], 0.03)
        self.assertAlmostEqual(adjusted["c"], 0.06)
        self.assertAlmostEqual(adjusted["b"], 0.06)

    def test_coverage_tests(self):
        hits = np.zeros(1000, dtype=bool)
        hits[::20] = True                       # exactly 5% violations, evenly spaced
        self.assertAlmostEqual(rb.kupiec(hits, 0.95)["lr"], 0.0, places=10)
        clustered = np.zeros(1000, dtype=bool)
        clustered[100:150] = True
        self.assertLess(rb.christoffersen(clustered)["p_value"], 1e-6)

    def test_pesaran_timmermann_detects_perfect_direction(self):
        rng = np.random.default_rng(3)
        y = rng.standard_normal(500)
        self.assertLess(rb.pesaran_timmermann(y, y)["p_one_sided"], 1e-10)

    def test_block_bootstrap_is_seeded_and_brackets_the_ratio(self):
        rng = np.random.default_rng(4)
        e0 = rng.standard_normal(300)
        e1 = 0.9 * e0
        first = rb.bootstrap_rmse_ratio(e1, e0, 10, 300, 11)
        self.assertEqual(first, rb.bootstrap_rmse_ratio(e1, e0, 10, 300, 11))
        self.assertAlmostEqual(first["ratio"], 0.9)
        self.assertEqual(len(rb.block_indices(103, 10, rng)), 103)


class CommittedEvidence(unittest.TestCase):
    """The committed tables must be recomputable from the committed forecasts."""

    @classmethod
    def setUpClass(cls):
        out = PROJECT / "results" / "robustness"
        cls.frame = pd.read_csv(out / "one_step_forecasts.csv", index_col=0, parse_dates=True)
        cls.summary = json.loads((out / "robustness_summary.json").read_text(encoding="utf-8"))

    def test_design_and_sample(self):
        design = self.summary["design"]
        self.assertEqual(len(self.frame), design["n_forecasts"])
        self.assertEqual(str(self.frame.index[0].date()), "2016-01-04")
        self.assertEqual(str(self.frame.index[-1].date()), "2021-12-31")
        self.assertEqual(design["non_converged_fits"], 0)
        np.testing.assert_allclose(self.frame["Actual"], rb.load_returns().loc[self.frame.index])

    def test_reported_ratios_match_forecasts(self):
        y = self.frame["Actual"]
        for name, row in self.summary["comparison"].items():
            with self.subTest(model=name):
                ratio = np.sqrt(((y - self.frame[name]) ** 2).sum() / (y ** 2).sum())
                self.assertAlmostEqual(row["RMSE_ratio_vs_zero"], ratio, places=12)
                self.assertLessEqual(row["Boot95_low"], ratio)
                self.assertGreaterEqual(row["Boot95_high"], ratio)

    def test_bic_selected_follows_recorded_choice(self):
        for choice, part in self.frame.groupby("BIC choice"):
            np.testing.assert_array_equal(part["BIC-selected"], part[choice])

    def test_original_holdout_ratio_matches_notebook_metrics(self):
        metrics = pd.read_csv(PROJECT / "results" / "q4_return_metrics.csv", index_col=0)
        ratio = metrics.loc["MA(2)", "RMSE"] / metrics.loc["Zero return", "RMSE"]
        holdout = self.summary["original_holdout_bootstrap"]
        self.assertAlmostEqual(holdout["rmse_ratio"], ratio, places=6)
        self.assertLess(holdout["boot95"][0], 1.0)
        self.assertGreater(holdout["boot95"][1], 1.0)


if __name__ == "__main__":
    unittest.main()