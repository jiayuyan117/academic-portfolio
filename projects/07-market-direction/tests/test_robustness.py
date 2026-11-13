"""Known-answer tests for the second-stage statistics in robustness.py."""
import math
import sys
from pathlib import Path
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import robustness as rb
from run import FOREIGN, features


def sample(n=400, seed=4):
    rng = np.random.default_rng(seed)
    return pd.DataFrame(rng.normal(0, .01, (n, 9)), columns=["ISE", "ISE_USD", *FOREIGN],
                        index=pd.bdate_range("2000-01-01", periods=n))


class Bootstrap(unittest.TestCase):
    def test_counts_sum_to_sample_size(self):
        counts = rb.stationary_counts(50, 200, 5, seed=1)
        np.testing.assert_array_equal(counts.sum(axis=1), 50)

    def test_infinite_block_is_a_rotation(self):
        counts = rb.stationary_counts(30, 50, 1e12, seed=1)
        np.testing.assert_array_equal(counts, 1)

    def test_spa_detects_a_real_edge(self):
        rng = np.random.default_rng(0)
        d = rng.normal(0, 1, (300, 10))
        d[:, 3] += .4
        result = rb.spa_test(d, draws=1000)
        self.assertLess(result["spa_consistent"], .01)
        self.assertLess(result["reality_check"], .01)

    def test_spa_does_not_reject_pure_noise(self):
        d = np.random.default_rng(1).normal(0, 1, (300, 10)) - .05
        result = rb.spa_test(d, draws=1000)
        self.assertGreater(result["spa_consistent"], .2)

    def test_spa_p_value_ordering(self):
        rng = np.random.default_rng(2)
        d = rng.normal(0, 1, (200, 8)) + np.linspace(-.5, .05, 8)
        r = rb.spa_test(d, draws=1000)
        self.assertLessEqual(r["spa_lower"], r["spa_consistent"])
        self.assertLessEqual(r["spa_consistent"], r["spa_upper"])

    def test_spa_resists_many_poor_candidates(self):
        rng = np.random.default_rng(3)
        good = rng.normal(0, 1, (300, 1)) + .15
        bad = rng.normal(0, 3, (300, 40)) - 1
        alone = rb.spa_test(good, draws=1000)["spa_consistent"]
        crowded = rb.spa_test(np.hstack([good, bad]), draws=1000)
        self.assertLess(abs(crowded["spa_consistent"] - alone), .05)
        self.assertGreaterEqual(crowded["reality_check"], crowded["spa_consistent"])


class MultipleTesting(unittest.TestCase):
    def test_holm_known_values(self):
        np.testing.assert_allclose(rb.holm([.01, .04, .03, .2]), [.04, .09, .09, .2])

    def test_bh_known_values(self):
        np.testing.assert_allclose(rb.benjamini_hochberg([.01, .04, .03, .2]),
                                   [.04, .16 / 3, .16 / 3, .2])

    def test_dm_without_lag_is_a_t_statistic(self):
        d = np.random.default_rng(5).normal(.1, 1, 500)
        dm = rb.newey_west_dm(d, lag=0)
        self.assertAlmostEqual(dm["stat"], d.mean() / (d.std() / math.sqrt(len(d))))


class Calibration(unittest.TestCase):
    def test_decomposition_is_exact_for_binned_forecasts(self):
        rng = np.random.default_rng(6)
        p = np.repeat([.2, .4, .5, .6, .8], 200)
        y = (rng.random(len(p)) < p).astype(float)
        summary, _ = rb.calibration(y, p)
        self.assertAlmostEqual(summary["residual"], 0, places=12)

    def test_perfect_calibration_has_zero_reliability(self):
        p = np.repeat([.25, .5, .75], 4)
        y = np.array([1, 0, 0, 0, 1, 1, 0, 0, 1, 1, 1, 0], float)
        summary, table = rb.calibration(y, p, bins=3)
        self.assertAlmostEqual(summary['reliability'], 0, places=12)
        self.assertAlmostEqual(summary['ece'], 0, places=12)
        self.assertEqual([row['n'] for row in table], [4, 4, 4])

    def test_recalibration_slope_near_one_when_calibrated(self):
        rng = np.random.default_rng(7)
        p = rng.uniform(.1, .9, 20000)
        y = (rng.random(len(p)) < p).astype(float)
        intercept, slope = rb.logistic_recalibration(y, p)
        self.assertAlmostEqual(slope, 1, delta=.08)
        self.assertAlmostEqual(intercept, 0, delta=.05)


class Trading(unittest.TestCase):
    def test_costs_charged_on_position_changes(self):
        net, turnover = rb.net_returns([.6, .6, .4, .6], [.01, .02, .03, .04], 10, "long_flat")
        np.testing.assert_allclose(turnover, [1, 0, 1, 1])
        np.testing.assert_allclose(net, [.009, .02, -.001, .039])

    def test_long_short_flip_costs_two_units(self):
        _, turnover = rb.net_returns([.6, .4], [0, 0], 10, "long_short")
        np.testing.assert_allclose(turnover, [1, 2])

    def test_psr_is_half_at_benchmark(self):
        self.assertAlmostEqual(rb.probabilistic_sharpe(.05, .05, 200, 0, 3), .5)

    def test_expected_max_sharpe_grows_with_trials(self):
        values = [rb.expected_max_sharpe(.01, n) for n in (2, 10, 100, 1000)]
        self.assertTrue(all(a < b for a, b in zip(values, values[1:])))


class TemporalStructure(unittest.TestCase):
    def test_universe_is_complete(self):
        spec = rb.universe()
        self.assertEqual(len(spec), 25)
        self.assertTrue(all(f in rb.FEATURES for _, f, _ in spec.values()))

    def test_embargo_removes_rows_before_each_block(self):
        s = features(sample())
        for (_, a, test), (_, b, _) in zip(rb.folds(s, 1, 0), rb.folds(s, 1, 5)):
            self.assertEqual(len(a) - len(b), 5)
            self.assertLess(b.target_date.max(), test.index.min())

    def test_permutation_null_rejects_a_planted_signal(self):
        s = features(sample()).copy()
        s["y"] = (s["return"] > 0).astype(int)
        y = np.concatenate([te.y for _, _, te in rb.folds(s)])
        prior = np.concatenate([rb.fit_predict("prior", tr, te, ["return"]) for _, tr, te in rb.folds(s)])
        observed = np.mean((rb.walk_forward(s, "lr_0.1", "ret") - y) ** 2) - np.mean((prior - y) ** 2)
        null = rb.circular_shift_null(s, "lr_0.1", "ret", draws=20)
        self.assertLess(observed, null.min())


if __name__ == "__main__":
    unittest.main()
