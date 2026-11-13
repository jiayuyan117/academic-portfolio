"""Integrity and semantics checks for the robustness layer (forecast_robustness.py)."""
from __future__ import annotations

import hashlib
import json
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import forecast_robustness as fr  # noqa: E402
import market_backtest as mb  # noqa: E402


class ForecastRobustnessTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.share = mb.load_share()
        cls.table = fr.extended_forecasts(cls.share)

    def test_reproduces_original_six_models(self):
        original, _ = mb.forecasts(self.share)
        merged = self.table.merge(original, on=["origin", "model", "target_year"],
                                  suffixes=("", "_original"))
        self.assertEqual(len(merged), len(original))
        np.testing.assert_allclose(merged["forecast"], merged["forecast_original"], atol=1e-9)

    def test_new_models_ignore_data_after_origin(self):
        altered = self.share.copy()
        altered.loc[2022:] = altered.loc[2022:] + 5
        table = fr.extended_forecasts(altered)
        for origin in (2020, 2021):
            np.testing.assert_allclose(self.table.loc[self.table["origin"] == origin, "forecast"],
                                       table.loc[table["origin"] == origin, "forecast"])

    def test_combination_is_equal_weight_mean(self):
        wide = self.table.pivot_table(index=["origin", "target_year"], columns="model",
                                      values="forecast")
        np.testing.assert_allclose(wide[fr.COMBINED], wide[fr.DATA_FITTED].mean(axis=1))

    def test_sign_flip_is_exact(self):
        self.assertAlmostEqual(fr.sign_flip_p([1, 2, 3, 4, 5]), 2 / 32)
        self.assertAlmostEqual(fr.sign_flip_p([1, -1, 1, -1]), 1.0)

    def test_origin_bootstrap_enumerates_all_resamples(self):
        boot = fr.origin_bootstrap(self.table, ["Naive (last value)"])["Naive (last value)"]
        self.assertEqual(len(boot), 5 ** 5)
        pooled = self.table.loc[self.table["model"] == "Naive (last value)", "error"].abs().mean()
        self.assertIn(round(pooled, 9), set(np.round(boot, 9)))  # identity resample
        self.assertTrue(boot.min() <= pooled <= boot.max())

    def test_profile_set_contains_free_fit(self):
        _, sets = fr.ceiling_profile(self.share, [2023, 2024, 2025])
        for row in sets.itertuples():
            self.assertLessEqual(row.set_low - 0.5, row.fitted_ceiling)
            self.assertLessEqual(row.fitted_ceiling, row.set_high + 0.5)
        self.assertFalse(bool(sets.set_index("origin").loc[2025, "set_reaches_100"]))

    def test_manifest_matches_committed_results(self):
        manifest = json.loads((mb.RESULTS / "manifest.json").read_text(encoding="utf-8"))
        files = {p.relative_to(mb.RESULTS).as_posix() for p in mb.RESULTS.rglob("*")
                 if p.is_file() and p.name != "manifest.json"}
        self.assertEqual(files, set(manifest["results"]))
        for name, digest in manifest["results"].items():
            self.assertEqual(hashlib.sha256((mb.RESULTS / name).read_bytes()).hexdigest(), digest)
        for name, digest in manifest["inputs"].items():
            self.assertEqual(hashlib.sha256((mb.ROOT / name).read_bytes()).hexdigest(), digest)


if __name__ == "__main__":
    unittest.main()
