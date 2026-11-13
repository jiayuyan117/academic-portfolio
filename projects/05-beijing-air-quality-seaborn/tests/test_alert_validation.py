"""Checks for the rolling-origin, calibration and decision stress tests."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import alert_model  # noqa: E402
import alert_validation as v  # noqa: E402


class FoldDesignTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.day = v.add_columns(alert_model.daily_frame())

    def test_folds_are_strictly_ordered_in_time(self):
        """Training years precede the validation year, which precedes the test year."""
        for year, train, valid, test in v.folds(self.day):
            self.assertLess(train.index.max(), valid.index.min())
            self.assertLess(valid.index.max(), test.index.min())
            self.assertEqual(set(valid["year"]), {year - 1})
            self.assertEqual(set(test["year"]), {year})

    def test_2014_fold_is_the_headline_split(self):
        """The last fold reproduces alert_model.py's 2014 numbers exactly."""
        pooled, thresholds = v.run_folds(self.day)
        headline = json.loads((alert_model.OUTPUTS / "alert_findings.json")
                              .read_text(encoding="utf-8"))["rules"]
        part = pooled[pooled["year"] == 2014]
        y = part["target"].to_numpy()
        for name in ("Persistence (baseline)", "Logistic, today's data",
                     "Logistic + perfect weather forecast"):
            brier = float(((part[name].to_numpy() - y) ** 2).mean())
            self.assertAlmostEqual(brier, headline[name]["brier"], places=4)
            self.assertEqual(thresholds[(2014, name)], headline[name]["threshold"])
            alerts = part[f"alert::{name}"].to_numpy()
            self.assertEqual(int(((y == 0) & alerts).sum()), headline[name]["false_alarms"])

    def test_predictions_ignore_test_targets(self):
        """Flipping every test-year target must not change any test-year forecast."""
        year, train, valid, test = list(v.folds(self.day))[-1]
        rules = v.build_rules(train)
        flipped = test.assign(target=1 - test["target"])
        for name, rule in rules.items():
            np.testing.assert_array_equal(rule(test), rule(flipped), err_msg=name)

    def test_regime_change_flag_matches_definition(self):
        changed = self.day["alert_today"] != self.day["target"]
        self.assertTrue((self.day["regime_change"] == changed).all())


class MetricTest(unittest.TestCase):
    def test_brier_decomposition_is_exact_for_binned_forecasts(self):
        """With one forecast value per bin the binning residual is zero."""
        rng = np.random.default_rng(1)
        p = rng.choice([0.05, 0.35, 0.65, 0.95], size=4000)
        y = (rng.random(4000) < p).astype(float)
        parts = v.brier_decomposition(y, p)
        self.assertAlmostEqual(parts["residual"], 0.0, places=12)
        self.assertAlmostEqual(parts["reliability"] - parts["resolution"] + parts["uncertainty"],
                               parts["brier"], places=12)

    def test_calibration_fit_recovers_identity(self):
        rng = np.random.default_rng(2)
        p = rng.uniform(0.02, 0.98, size=20000)
        y = (rng.random(20000) < p).astype(float)
        intercept, slope = v.calibration_fit(y, p)
        self.assertAlmostEqual(intercept, 0.0, delta=0.08)
        self.assertAlmostEqual(slope, 1.0, delta=0.08)
        self.assertTrue(np.isnan(v.calibration_fit(y, np.full_like(p, 0.5))[1]))

    def test_net_benefit_of_alerting_every_day(self):
        y = np.array([1, 1, 0, 0, 0])
        for pt in (0.1, 0.25, 0.5):
            expected = 0.4 - 0.6 * pt / (1 - pt)
            self.assertAlmostEqual(v.net_benefit(y, np.ones(5), pt), expected)
        self.assertEqual(v.net_benefit(y, np.zeros(5), 0.25), 0.0)

    def test_oracle_threshold_is_never_worse_than_tuned(self):
        y = np.array([0, 0, 1, 1, 1, 0])
        p = np.array([0.1, 0.4, 0.35, 0.8, 0.9, 0.2])
        _, best = v.oracle_threshold(y, p, 3)
        for t in np.arange(0, 1.01, 0.05):
            self.assertLessEqual(best, alert_model.expected_cost(y, p >= t, 3) + 1e-12)

    def test_block_bootstrap_stays_inside_each_year(self):
        years = np.repeat([2012, 2013, 2014], [30, 40, 35])
        idx = v.stratified_blocks(years, np.random.default_rng(3))
        self.assertEqual(len(idx), len(years))
        for year in (2012, 2013, 2014):
            self.assertEqual((years[idx] == year).sum(), (years == year).sum())

    def test_safe_auc_single_class_is_nan(self):
        self.assertTrue(np.isnan(v.safe_auc(np.ones(4), np.array([0.1, 0.2, 0.3, 0.4]))))
        self.assertEqual(v.safe_auc(np.array([0, 1]), np.array([0.2, 0.8])), 1.0)


class SavedOutputTest(unittest.TestCase):
    def test_saved_validation_is_complete(self):
        data = json.loads((alert_model.OUTPUTS / "alert_validation.json").read_text(encoding="utf-8"))
        self.assertEqual(data["test_years"], v.TEST_YEARS)
        self.assertEqual(sum(data["days_per_test_year"].values()), data["pooled_test_days"])
        self.assertEqual(set(data["pooled"]), set(v.MODELS))
        self.assertEqual(len(data["ablation"]), len(v.GROUPS) + 1)
        figures = sorted(p.name for p in v.FIGURES.glob("*.png"))
        self.assertEqual(len(figures), 5, figures)


if __name__ == "__main__":
    unittest.main()
