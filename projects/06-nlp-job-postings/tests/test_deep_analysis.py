"""Invariants for the second-level statistical, calibration, robustness and span analyses."""
import csv
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from classification import trie_pattern
from deep_analysis import (
    EXPECTED_INVARIANT, calibration_metrics, cluster_bootstrap, cluster_sign_flip, fit_temperature,
    holm, mcnemar_exact, perturb, selective, softmax, span_errors,
)

LABELS = ["a", "b", "c"]


class StatisticalInvariants(unittest.TestCase):
    def test_holm_matches_hand_calculation_and_is_monotone(self):
        self.assertEqual(holm([0.01, 0.04, 0.03]), [0.03, 0.06, 0.06])
        self.assertEqual(holm([0.5, 0.9]), [1.0, 1.0])

    def test_mcnemar_identical_and_swapped(self):
        first = np.array([1, 0, 1, 1, 0], bool)
        self.assertEqual(mcnemar_exact(first, first),
                         {"first_only_correct": 0, "second_only_correct": 0, "p_value": 1.0})
        second = np.array([0, 1, 1, 0, 0], bool)
        forward, backward = mcnemar_exact(first, second), mcnemar_exact(second, first)
        self.assertEqual((forward["first_only_correct"], forward["second_only_correct"]), (2, 1))
        self.assertEqual((backward["first_only_correct"], backward["second_only_correct"]), (1, 2))
        self.assertAlmostEqual(forward["p_value"], backward["p_value"])

    def test_sign_flip_identical_predictions_is_one(self):
        correct = np.array([1, 0, 1, 0], bool)
        result = cluster_sign_flip(correct, correct, np.array(["x", "x", "y", "z"]), replicates=200)
        self.assertEqual(result["p_value"], 1.0)
        self.assertEqual(result["clusters"], 3)

    def test_bootstrap_identical_models_has_zero_intervals(self):
        truth, predicted = ["a", "b", "c", "a"], ["a", "c", "c", "b"]
        result = cluster_bootstrap(truth, predicted, predicted, np.array(["g1", "g1", "g2", "g3"]), LABELS, 50)
        self.assertEqual(result["accuracy_ci95"], [0.0, 0.0])
        self.assertEqual(result["macro_f1_ci95"], [0.0, 0.0])
        self.assertTrue(all(interval == [0.0, 0.0] for interval in result["per_class_ci95"]))

    def test_bootstrap_is_invariant_to_row_order(self):
        rng = np.random.default_rng(0)
        truth = rng.choice(LABELS, 60).tolist()
        first = rng.choice(LABELS, 60).tolist()
        second = rng.choice(LABELS, 60).tolist()
        groups = np.array([f"g{i % 9}" for i in range(60)])
        order = rng.permutation(60)
        original = cluster_bootstrap(truth, first, second, groups, LABELS, 80)
        shuffled = cluster_bootstrap([truth[i] for i in order], [first[i] for i in order],
                                     [second[i] for i in order], groups[order], LABELS, 80)
        for key in ("accuracy_ci95", "macro_f1_ci95", "per_class_delta", "per_class_ci95"):
            np.testing.assert_allclose(original[key], shuffled[key], atol=1e-12)


class SpanTaxonomy(unittest.TestCase):
    def test_every_error_type_and_relaxed_bounds(self):
        gold = {(0, 2), (4, 6), (8, 9), (12, 13)}
        predicted = {(0, 2), (4, 5), (7, 9), (10, 11), (12, 14)}
        result = span_errors(gold, predicted)
        self.assertEqual(result["exact"], 1)
        self.assertEqual(result["boundary_too_short"], 1)
        self.assertEqual(result["boundary_too_long"], 2)
        self.assertEqual(result["spurious"], 1)
        self.assertEqual(result["gold_partially_found"], 3)
        self.assertEqual(result["gold_missed"], 0)
        self.assertGreaterEqual(result["relaxed_predicted_hits"], result["exact"])
        self.assertGreaterEqual(result["relaxed_gold_hits"], result["exact"])

    def test_adjacent_half_open_spans_do_not_overlap(self):
        result = span_errors({(0, 2)}, {(2, 3)})
        self.assertEqual((result["spurious"], result["gold_missed"]), (1, 1))

class CalibrationAndRouting(unittest.TestCase):
    def test_temperature_scaling_preserves_ranking_and_normalizes(self):
        scores = np.array([[2.0, 0.5, -1.0], [0.1, 0.3, 0.2]])
        for temperature in (0.3, 1.0, 4.0):
            probabilities = softmax(scores, temperature)
            np.testing.assert_allclose(probabilities.sum(1), 1.0)
            np.testing.assert_array_equal(probabilities.argmax(1), scores.argmax(1))

    def test_perfect_confident_predictions_have_zero_ece(self):
        probabilities = np.eye(3)[[0, 1, 2, 0]]
        result = calibration_metrics(probabilities, np.array([0, 1, 2, 0]))
        self.assertAlmostEqual(result["ece_15_bins"], 0.0)
        self.assertAlmostEqual(result["brier"], 0.0)

    def test_temperature_grows_for_overconfident_wrong_scores(self):
        rng = np.random.default_rng(1)
        truth = rng.integers(0, 3, 300)
        scores = rng.normal(size=(300, 3)) * 8
        self.assertGreater(fit_temperature(scores, truth), 1.0)

    def test_selective_threshold_meets_target_on_fit_data(self):
        confidence = np.array([0.99, 0.95, 0.9, 0.8, 0.7, 0.6])
        correct = np.array([1, 1, 1, 0, 1, 0], bool)
        threshold = selective(confidence, correct, 0.8)
        accepted = confidence >= threshold
        self.assertGreaterEqual(correct[accepted].mean(), 0.8)
        self.assertEqual(threshold, 0.7)
        self.assertIsNone(selective(confidence, np.zeros(6, bool), 0.5))


class PerturbationInvariants(unittest.TestCase):
    def test_case_and_whitespace_perturbations_leave_tfidf_unchanged(self):
        texts = ["Senior Accountant: prepare BAS and payroll", "Retail sales\nassistant, weekend shifts"]
        vectorizer = TfidfVectorizer(ngram_range=(1, 2)).fit(texts)
        for name in EXPECTED_INVARIANT:
            changed, _ = perturb(texts, [{}] * len(texts), name, None)
            self.assertNotEqual(changed, texts)
            np.testing.assert_allclose(vectorizer.transform(changed).toarray(), vectorizer.transform(texts).toarray())

    def test_employer_removal_is_whole_word_and_counted(self):
        texts, records = ["Join Acme today. Acmeville office.", "No name here"], [{"company": "Acme"}, {"company": "Acme"}]
        changed, affected = perturb(texts, records, "remove_employer_name", None)
        self.assertNotIn("Join Acme", changed[0])
        self.assertIn("Acmeville", changed[0])
        self.assertEqual(affected, 1)

    def test_truncation_and_lexicon_removal(self):
        changed, _ = perturb(["one two three four"], [{}], "first_64_words", None)
        self.assertEqual(changed, ["one two three four"])
        pattern = trie_pattern(["data science", "python"])
        changed, affected = perturb(["Python and data science teams"], [{}], "remove_lexicon_phrases", pattern)
        self.assertEqual(changed[0].split(), ["and", "teams"])
        self.assertEqual(affected, 1)


class CommittedAnalysisConsistency(unittest.TestCase):
    def test_exact_span_scores_match_primary_metrics(self):
        analysis = json.loads((ROOT / "results/analysis/prediction_analysis.json").read_text(encoding="utf-8"))
        with (ROOT / "results/extraction/metrics.csv").open(encoding="utf-8", newline="") as stream:
            primary = {(r["channel"], r["method"]): float(r["f1"]) for r in csv.DictReader(stream) if r["split"] == "test"}
        for row in analysis["extraction"]["evaluations"]:
            self.assertAlmostEqual(row["exact"]["f1"], primary[(row["channel"], row["method"])], places=12)
            self.assertGreaterEqual(row["overlap_relaxed"]["f1"], row["exact"]["f1"])

    def test_classification_scores_match_primary_summary(self):
        analysis = json.loads((ROOT / "results/analysis/prediction_analysis.json").read_text(encoding="utf-8"))
        summary = json.loads((ROOT / "results/classification/summary.json").read_text(encoding="utf-8"))
        for name in ("text", "lexicon", "fusion"):
            self.assertAlmostEqual(analysis["classification"]["scores"][name]["macro_f1"],
                                   summary["results"][name]["macro_f1"], places=12)
        pair = analysis["classification"]["paired_tests"][0]
        self.assertEqual((pair["first"], pair["second"]), ("text", "fusion"))
        self.assertAlmostEqual(pair["delta_macro_f1"], summary["hypothesis"]["delta_macro_f1"], places=12)

    def test_refit_reproduces_committed_predictions(self):
        path = ROOT / "results/analysis/fulltext_analysis.json"
        analysis = json.loads(path.read_text(encoding="utf-8"))
        for name in ("text", "fusion"):
            result = analysis["reproduction"][name]
            self.assertEqual(result["identical_predictions"], result["rows"])
        invariant = [r for r in analysis["robustness"] if r["expected_invariant"]]
        self.assertTrue(invariant and all(r["prediction_flip_rate"] == 0.0 for r in invariant))


if __name__ == "__main__":
    unittest.main()