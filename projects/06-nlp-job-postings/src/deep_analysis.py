"""Second-level evidence from committed predictions and, optionally, full source text.

Stage ``predictions`` needs only committed artifacts. It adds exact McNemar tests,
employer-cluster sign-flip tests, per-category intervals, employer-size error
structure, model agreement, validation-to-test stability and a span error taxonomy.

Stage ``fulltext`` needs ``data/full`` (``python run.py data``). It refits the
archived text and fusion configurations, checks that they reproduce the committed
test predictions, then measures feature weights, temperature calibration,
selective routing, perturbation robustness and five-fold employer-grouped stability.
All analyses are post hoc and exploratory relative to the original study design.
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import gzip
import json
from pathlib import Path
import re

import numpy as np
from scipy.stats import binomtest, spearmanr

from skill_extraction import CHANNELS, METHODS, digest, load, read_jsonl, require_equal, save, validate_spans

PROJECT = Path(__file__).resolve().parents[1]
RESULTS = PROJECT / "results"
OUT = RESULTS / "analysis"
DATA = PROJECT / "data/full"
CLASSIFICATION = ("text", "lexicon", "fusion")
COMPARISON = ("fair_tfidf", "cnn", "minilm")
PAIRS = (("text", "fusion"), ("text", "lexicon"), ("text", "fair_tfidf"),
         ("fair_tfidf", "minilm"), ("fair_tfidf", "cnn"), ("minilm", "cnn"))
SIZE_BUCKETS = ((1, 1, "1 posting"), (2, 4, "2-4"), (5, 19, "5-19"), (20, 10**9, "20+"))
SEED = 42


def cohort():
    with gzip.open(PROJECT / "data/cohort.jsonl.gz", "rt", encoding="utf-8") as stream:
        return [json.loads(line) for line in stream]


def holm(pvalues):
    """Holm step-down adjusted p-values in the original order."""
    order = np.argsort(pvalues, kind="stable")
    adjusted, running = np.empty(len(pvalues)), 0.0
    for rank, index in enumerate(order):
        running = max(running, min(1.0, (len(pvalues) - rank) * pvalues[index]))
        adjusted[index] = running
    return adjusted.tolist()


def mcnemar_exact(first_correct, second_correct):
    first_correct, second_correct = np.asarray(first_correct, bool), np.asarray(second_correct, bool)
    if first_correct.shape != second_correct.shape:
        raise ValueError("McNemar inputs must be paired")
    b = int(np.sum(first_correct & ~second_correct))
    c = int(np.sum(~first_correct & second_correct))
    p = 1.0 if b + c == 0 else float(binomtest(min(b, c), b + c, 0.5).pvalue)
    return {"first_only_correct": b, "second_only_correct": c, "p_value": min(1.0, p)}


def cluster_sign_flip(first_correct, second_correct, groups, replicates=10000, seed=SEED):
    """Two-sided paired test of the accuracy difference that flips employer-level signs."""
    difference = np.asarray(second_correct, float) - np.asarray(first_correct, float)
    _, inverse = np.unique(groups, return_inverse=True)
    totals = np.bincount(inverse, weights=difference)
    observed = float(totals.sum())
    rng = np.random.default_rng(seed)
    extreme = 0
    for start in range(0, replicates, 1000):
        size = min(1000, replicates - start)
        signs = rng.choice((-1.0, 1.0), size=(size, len(totals)))
        extreme += int(np.sum(np.abs(signs @ totals) >= abs(observed) - 1e-9))
    return {"p_value": (extreme + 1) / (replicates + 1), "replicates": replicates, "seed": seed,
            "clusters": len(totals)}


def group_counts(truth, predicted, groups, labels):
    index = {label: i for i, label in enumerate(labels)}
    unique, inverse = np.unique(groups, return_inverse=True)
    k = len(labels)
    counts = np.zeros((len(unique), k, k))
    np.add.at(counts, (inverse, [index[v] for v in truth], [index[v] for v in predicted]), 1)
    return counts.reshape(len(unique), -1)


def class_f1(matrix, k):
    matrix = matrix.reshape(-1, k, k)
    tp = np.diagonal(matrix, axis1=1, axis2=2)
    denominator = matrix.sum(1) + matrix.sum(2)
    return np.divide(2 * tp, denominator, out=np.zeros_like(denominator), where=denominator != 0)

def cluster_bootstrap(truth, first, second, groups, labels, replicates=1000, seed=SEED):
    """Paired employer bootstrap for accuracy, Macro-F1 and every per-class F1 difference."""
    k = len(labels)
    matrices = [group_counts(truth, p, groups, labels) for p in (first, second)]
    rng = np.random.default_rng(seed)
    n = matrices[0].shape[0]
    accuracy, macro, per_class = [], [], []
    diagonal = np.arange(k) * (k + 1)
    for start in range(0, replicates, 100):
        weights = rng.multinomial(n, np.full(n, 1 / n), size=min(100, replicates - start)).astype(float)
        a, b = weights @ matrices[0], weights @ matrices[1]
        fa, fb = class_f1(a, k), class_f1(b, k)
        per_class.append(fb - fa)
        macro.extend((fb.mean(1) - fa.mean(1)).tolist())
        accuracy.extend(((b[:, diagonal].sum(1) - a[:, diagonal].sum(1)) / b.sum(1)).tolist())
    per_class = np.vstack(per_class)
    observed = [class_f1(m.sum(0), k)[0] for m in matrices]
    return {
        "accuracy_ci95": np.quantile(accuracy, [0.025, 0.975]).tolist(),
        "macro_f1_ci95": np.quantile(macro, [0.025, 0.975]).tolist(),
        "per_class_delta": (observed[1] - observed[0]).tolist(),
        "per_class_ci95": np.quantile(per_class, [0.025, 0.975], axis=0).T.tolist(),
        "replicates": replicates, "seed": seed,
    }


def macro_f1(truth, predicted, labels):
    matrix = group_counts(truth, predicted, np.zeros(len(truth)), labels)
    return float(class_f1(matrix.sum(0), len(labels))[0].mean())


def kappa(first, second):
    first, second = np.asarray(first), np.asarray(second)
    observed = float(np.mean(first == second))
    expected = float(sum(np.mean(first == v) * np.mean(second == v) for v in np.union1d(first, second)))
    return (observed - expected) / (1 - expected) if expected < 1 else 1.0


def read_rows(path):
    if path.suffix == ".jsonl":
        return read_jsonl(path)
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def checked(rows, expected, labels, name):
    """Return predicted labels after checking IDs, employer groups and truth against the cohort."""
    require_equal(len(rows), len(expected), name + " row count")
    for row, record in zip(rows, expected):
        for key, field in (("id", "id"), ("group", "group"), ("true", "label")):
            require_equal(row[key], record[field], f"{name}.{key}")
        if row["predicted"] not in labels:
            raise ValueError(name + ": unknown predicted category")
    return np.array([r["predicted"] for r in rows])


def load_predictions(records, labels):
    """Return the test records and six committed, validated test prediction vectors."""
    test = [r for r in records if r["split"] == "test"]
    predictions, sources = {}, {}
    paths = {**{n: RESULTS / "classification" / f"{n}_predictions.jsonl" for n in CLASSIFICATION},
             **{n: RESULTS / "comparison" / n / "predictions.csv" for n in COMPARISON}}
    for name, path in paths.items():
        predictions[name] = checked(read_rows(path), test, labels, name)
        sources[path.relative_to(PROJECT).as_posix()] = digest(path)
    return test, predictions, sources


def validation_predictions(records, labels):
    """Selected-configuration validation predictions for the three comparison models."""
    by_id = {r["id"]: r for r in records}
    valid = [by_id[i] for i in load(RESULTS / "comparison/fair_split_ids.json")["valid"]]
    output = {}
    for name in COMPARISON:
        folder = RESULTS / "comparison" / name
        selection = load(folder / "run_config.json")["selection"]
        if name == "cnn":
            filename = f"validation_epoch{selection['selected_epoch']}.csv"
        else:
            grid = [g["C"] for g in selection["validation_grid"]]
            filename = f"validation_c{grid.index(selection['C'])}.csv"
        output[name] = (filename, checked(read_rows(folder / filename), valid, labels, name + " validation"))
    return valid, output


def size_bucket(count):
    return next(label for low, high, label in SIZE_BUCKETS if low <= count <= high)

def classification_analysis(records):
    labels = sorted({r["label"] for r in records})
    k = len(labels)
    test, predictions, sources = load_predictions(records, labels)
    truth = np.array([r["label"] for r in test])
    groups = np.array([r["group"] for r in test])
    correct = {name: values == truth for name, values in predictions.items()}
    scores = {name: {"accuracy": float(correct[name].mean()), "macro_f1": macro_f1(truth, p, labels)}
              for name, p in predictions.items()}

    paired = []
    for first, second in PAIRS:
        interval = cluster_bootstrap(truth, predictions[first], predictions[second], groups, labels)
        paired.append({
            "first": first, "second": second,
            "delta_accuracy": scores[second]["accuracy"] - scores[first]["accuracy"],
            "delta_macro_f1": scores[second]["macro_f1"] - scores[first]["macro_f1"],
            "accuracy_ci95_employer_bootstrap": interval["accuracy_ci95"],
            "macro_f1_ci95_employer_bootstrap": interval["macro_f1_ci95"],
            "mcnemar_exact": mcnemar_exact(correct[first], correct[second]),
            "employer_sign_flip": cluster_sign_flip(correct[first], correct[second], groups),
        })
    for key in ("mcnemar_exact", "employer_sign_flip"):
        for row, adjusted in zip(paired, holm([r[key]["p_value"] for r in paired])):
            row[key]["holm_p_value"] = adjusted

    fusion = cluster_bootstrap(truth, predictions["text"], predictions["fusion"], groups, labels)
    f1_values = {name: class_f1(group_counts(truth, p, groups, labels).sum(0), k)[0]
                 for name, p in predictions.items()}
    support = Counter(truth.tolist())
    per_class = []
    for i, label in enumerate(labels):
        low, high = fusion["per_class_ci95"][i]
        per_class.append({"label": label, "support": support[label],
                          **{f"f1_{name}": float(f1_values[name][i]) for name in predictions},
                          "delta_fusion_minus_text": fusion["per_class_delta"][i],
                          "ci95_employer_bootstrap": [low, high],
                          "interval_excludes_zero": bool(low > 0 or high < 0)})

    employer_size = Counter(groups.tolist())
    buckets = []
    for _, _, label in SIZE_BUCKETS:
        mask = np.array([size_bucket(employer_size[g]) == label for g in groups])
        buckets.append({"bucket": label, "postings": int(mask.sum()), "employers": len(set(groups[mask])),
                        **{f"accuracy_{name}": float(correct[name][mask].mean()) for name in predictions}})
    wrong = ~correct["text"]
    errors = Counter(groups[wrong].tolist())
    confusions = Counter(zip(truth[wrong].tolist(), predictions["text"][wrong].tolist()))
    top_confusions = [{"true": t, "predicted": p, "text_count": c,
                       "fusion_count": int(np.sum((truth == t) & (predictions["fusion"] == p)))}
                      for (t, p), c in sorted(confusions.items(), key=lambda x: (-x[1], x[0]))[:10]]

    agreement = {}
    for family in (CLASSIFICATION, COMPARISON):
        stacked = np.vstack([correct[n] for n in family])
        votes = []
        for i in range(len(truth)):
            counts = Counter(predictions[n][i] for n in family)
            best = max(counts.values())
            votes.append(next(predictions[n][i] for n in family if counts[predictions[n][i]] == best))
        votes = np.array(votes)
        agreement["+".join(family)] = {
            "all_correct": float(stacked.all(0).mean()), "all_wrong": float((~stacked).all(0).mean()),
            "oracle_any_correct": float(stacked.any(0).mean()),
            "pairwise_kappa": {f"{a}|{b}": kappa(predictions[a], predictions[b])
                               for i, a in enumerate(family) for b in family[i + 1:]},
            "majority_vote": {"accuracy": float(np.mean(votes == truth)), "macro_f1": macro_f1(truth, votes, labels),
                              "rule": f"plurality vote; ties go to {family[0]}; fixed rule, no tuning"},
        }

    valid, chosen = validation_predictions(records, labels)
    valid_truth = np.array([r["label"] for r in valid])
    stability = []
    for name in COMPARISON:
        filename, values = chosen[name]
        valid_f1 = class_f1(group_counts(valid_truth, values, np.zeros(len(values)), labels).sum(0), k)[0]
        stability.append({"model": name, "validation_source": filename, "validation_rows": len(valid),
                          "validation_macro_f1": float(valid_f1.mean()), "test_macro_f1": scores[name]["macro_f1"],
                          "test_minus_validation": scores[name]["macro_f1"] - float(valid_f1.mean()),
                          "per_class_f1_spearman": float(spearmanr(valid_f1, f1_values[name]).statistic)})
    summary = load(RESULTS / "classification/summary.json")
    for name in CLASSIFICATION:
        best = max(g["valid_macro_f1"] for g in summary["results"][name]["parameters"]["validation_grid"])
        stability.append({"model": name, "validation_source": "classification/summary.json validation_grid",
                          "validation_rows": summary["split_counts"]["valid"], "validation_macro_f1": best,
                          "test_macro_f1": scores[name]["macro_f1"],
                          "test_minus_validation": scores[name]["macro_f1"] - best, "per_class_f1_spearman": None})
    return {"labels": labels, "test_postings": len(test), "test_employers": len(employer_size),
            "scores": scores, "paired_tests": paired, "per_class": per_class,
            "per_class_intervals_excluding_zero": sum(r["interval_excludes_zero"] for r in per_class),
            "employer_size": buckets, "text_errors": int(wrong.sum()),
            "text_errors_top10_employer_share": sum(c for _, c in errors.most_common(10)) / max(1, int(wrong.sum())),
            "top_text_confusions": top_confusions, "agreement": agreement,
            "validation_to_test": stability, "inputs_sha256": sources}

def overlaps(a, b):
    return a[0] < b[1] and b[0] < a[1]


def span_errors(gold, predicted):
    """Classify every non-exact predicted and gold span in one sentence."""
    result = Counter()
    for span in predicted:
        if span in gold:
            result["exact"] += 1
            continue
        hits = [g for g in gold if overlaps(span, g)]
        if not hits:
            result["spurious"] += 1
        elif any(span[0] <= g[0] and g[1] <= span[1] for g in hits):
            result["boundary_too_long"] += 1
        elif any(g[0] <= span[0] and span[1] <= g[1] for g in hits):
            result["boundary_too_short"] += 1
        else:
            result["boundary_shifted"] += 1
    for span in gold:
        if span in predicted:
            continue
        result["gold_partially_found" if any(overlaps(span, p) for p in predicted) else "gold_missed"] += 1
    result["relaxed_predicted_hits"] += sum(any(overlaps(p, g) for g in gold) for p in predicted)
    result["relaxed_gold_hits"] += sum(any(overlaps(g, p) for p in predicted) for g in gold)
    return result


def prf(hits_precision, predicted, hits_recall, gold):
    precision = hits_precision / predicted if predicted else 0.0
    recall = hits_recall / gold if gold else 0.0
    return {"precision": precision, "recall": recall,
            "f1": 2 * precision * recall / (precision + recall) if precision + recall else 0.0}


def length_bucket(length):
    return str(length) if length < 4 else "4+"


def extraction_analysis(folder=RESULTS / "extraction"):
    output, sources = [], {}
    for channel in CHANNELS:
        for method in METHODS:
            path = folder / f"test_{channel}_{method}.json"
            sources[path.relative_to(PROJECT).as_posix()] = digest(path)
            totals, by_length, by_source = Counter(), {}, {}
            predicted_lengths, gold_lengths, false_alarm_sentences, empty_gold = [], [], 0, 0
            for row in load(path):
                gold = {tuple(s) for s in validate_spans(row["gold"], row["token_count"])}
                predicted = {tuple(s) for s in validate_spans(row["prediction"], row["token_count"])}
                totals += span_errors(gold, predicted)
                totals["gold"] += len(gold)
                totals["predicted"] += len(predicted)
                if not gold:
                    empty_gold += 1
                    false_alarm_sentences += bool(predicted)
                predicted_lengths += [b - a for a, b in predicted]
                gold_lengths += [b - a for a, b in gold]
                for span in gold:
                    bucket = by_length.setdefault(length_bucket(span[1] - span[0]), Counter())
                    bucket["gold"] += 1
                    bucket["exact"] += span in predicted
                source = by_source.setdefault(row["source"], Counter())
                source["gold"] += len(gold)
                source["predicted"] += len(predicted)
                source["exact"] += len(gold & predicted)
            output.append({
                "channel": channel, "method": method, "gold_spans": totals["gold"],
                "predicted_spans": totals["predicted"],
                "exact": prf(totals["exact"], totals["predicted"], totals["exact"], totals["gold"]),
                "overlap_relaxed": prf(totals["relaxed_predicted_hits"], totals["predicted"],
                                       totals["relaxed_gold_hits"], totals["gold"]),
                "predicted_span_outcomes": {k: totals[k] for k in (
                    "exact", "boundary_too_long", "boundary_too_short", "boundary_shifted", "spurious")},
                "gold_span_outcomes": {"exact": totals["exact"], "partially_found": totals["gold_partially_found"],
                                       "missed": totals["gold_missed"]},
                "mean_predicted_length": float(np.mean(predicted_lengths)) if predicted_lengths else 0.0,
                "mean_gold_length": float(np.mean(gold_lengths)) if gold_lengths else 0.0,
                "sentences_without_gold": empty_gold,
                "false_alarm_rate_on_empty_sentences": false_alarm_sentences / max(1, empty_gold),
                "exact_recall_by_gold_length": {k: {"gold": v["gold"], "recall": v["exact"] / v["gold"]}
                                                for k, v in sorted(by_length.items())},
                "exact_by_source": {k: {"gold": v["gold"], **prf(v["exact"], v["predicted"], v["exact"], v["gold"])}
                                    for k, v in sorted(by_source.items())},
            })
    return {"evaluations": output, "inputs_sha256": sources,
            "definitions": {"overlap_relaxed": "a span counts if it shares at least one token with an opposite-side span",
                            "boundary_too_long": "prediction contains an overlapping gold span",
                            "boundary_too_short": "prediction lies inside an overlapping gold span",
                            "boundary_shifted": "prediction crosses a gold boundary on one side",
                            "spurious": "prediction overlaps no gold span"}}


def prediction_stage():
    records = cohort()
    return {"status": "passed", "evidence": "Recomputed from committed predictions and cohort metadata only",
            "scope": "Post hoc exploratory analyses; none was used for model or threshold selection",
            "classification": classification_analysis(records), "extraction": extraction_analysis()}

def softmax(scores, temperature):
    z = scores / temperature
    z = z - z.max(1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(1, keepdims=True)


def calibration_metrics(probabilities, truth_index, bins=15):
    n = len(truth_index)
    confidence = probabilities.max(1)
    correct = probabilities.argmax(1) == truth_index
    onehot = np.zeros_like(probabilities)
    onehot[np.arange(n), truth_index] = 1
    edges = np.linspace(0, 1, bins + 1)
    table, ece = [], 0.0
    for low, high in zip(edges[:-1], edges[1:]):
        mask = (confidence > low) & (confidence <= high)
        if mask.any():
            gap = abs(float(correct[mask].mean()) - float(confidence[mask].mean()))
            ece += mask.mean() * gap
            table.append({"low": float(low), "high": float(high), "count": int(mask.sum()),
                          "mean_confidence": float(confidence[mask].mean()), "accuracy": float(correct[mask].mean())})
    return {"ece_15_bins": float(ece),
            "nll": float(-np.mean(np.log(np.clip(probabilities[np.arange(n), truth_index], 1e-15, 1)))),
            "brier": float(np.mean(np.sum((probabilities - onehot) ** 2, 1))),
            "mean_confidence": float(confidence.mean()), "accuracy": float(correct.mean()), "reliability": table}


def fit_temperature(scores, truth_index):
    from scipy.optimize import minimize_scalar
    def loss(log_t):
        p = softmax(scores, np.exp(log_t))
        return -np.mean(np.log(np.clip(p[np.arange(len(truth_index)), truth_index], 1e-15, 1)))
    return float(np.exp(minimize_scalar(loss, bounds=(-6, 3), method="bounded",
                                        options={"xatol": 1e-10}).x))


def selective(confidence, correct, target=0.90):
    """Lowest validation threshold whose accepted accuracy reaches the target."""
    order = np.argsort(-confidence, kind="stable")
    running = np.cumsum(correct[order]) / np.arange(1, len(order) + 1)
    feasible = np.flatnonzero(running >= target)
    if not len(feasible):
        return None
    return float(confidence[order][feasible.max()])


def risk_coverage(confidence, correct):
    order = np.argsort(-confidence, kind="stable")
    accuracy = np.cumsum(correct[order]) / np.arange(1, len(order) + 1)
    points = [{"coverage": c, "accuracy": float(accuracy[max(0, int(round(c * len(order))) - 1)])}
              for c in (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0)]
    return {"points": points, "aurc": float(np.mean(1 - accuracy))}


def perturb(texts, records, name, pattern, rng_seed=SEED):
    rng = np.random.default_rng(rng_seed)
    if name == "uppercase":
        return [t.upper() for t in texts], None
    if name == "extra_whitespace":
        return [re.sub(r"\s+", " \n\t ", t) for t in texts], None
    if name.startswith("first_"):
        limit = int(name.split("_")[1])
        return [" ".join(t.split()[:limit]) for t in texts], None
    if name.startswith("drop_"):
        rate = int(name.split("_")[1]) / 100
        output = []
        for t in texts:
            words = t.split()
            keep = rng.random(len(words)) >= rate
            output.append(" ".join(w for w, k in zip(words, keep) if k))
        return output, None
    if name == "remove_employer_name":
        output, changed = [], 0
        for t, r in zip(texts, records):
            name_text = r.get("company", "").strip()
            new = re.sub(r"(?<!\w)" + re.escape(name_text) + r"(?!\w)", " ", t, flags=re.I) if len(name_text) > 2 else t
            changed += new != t
            output.append(new)
        return output, changed
    if name == "remove_lexicon_phrases":
        output = [pattern.sub(" ", t) for t in texts]
        return output, sum(a != b for a, b in zip(output, texts))
    raise ValueError(name)


PERTURBATIONS = ("uppercase", "extra_whitespace", "first_256_words", "first_128_words", "first_64_words",
                 "drop_10_pct", "drop_30_pct", "remove_employer_name", "remove_lexicon_phrases")
EXPECTED_INVARIANT = ("uppercase", "extra_whitespace")

def fulltext_stage(data_dir=DATA, prediction_results=None):
    from scipy import sparse
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.model_selection import StratifiedGroupKFold
    from sklearn.svm import LinearSVC
    from threadpoolctl import threadpool_limits
    from classification import lexical_matrix, lexicon, prepare
    from skill_extraction import prepare as prepare_spans, token_digest

    records, labels = prepare(data_dir)
    index = {label: i for i, label in enumerate(labels)}
    texts = [r["text"] for r in records]
    y = np.array([r["label"] for r in records])
    y_index = np.array([index[v] for v in y])
    split = {s: np.array([i for i, r in enumerate(records) if r["split"] == s]) for s in ("train", "valid", "test")}
    summary = load(RESULTS / "classification/summary.json")
    selected_c = {name: summary["results"][name]["parameters"]["C"] for name in ("text", "fusion")}
    terms, pattern = lexicon(data_dir)
    term_set = set(terms)

    def vectorizer():
        return TfidfVectorizer(ngram_range=(1, 2), min_df=3, max_df=0.98, max_features=100000,
                               sublinear_tf=True, dtype=np.float64)

    def svc(c):
        return LinearSVC(C=c, dual="auto", random_state=SEED, max_iter=5000)

    with threadpool_limits(limits=2):
        lex = lexical_matrix(texts, terms, pattern)
        tfidf = vectorizer().fit([texts[i] for i in split["train"]])
        text_x = tfidf.transform(texts)
        fusion_x = sparse.hstack([text_x, lex], format="csr")
        text_model = svc(selected_c["text"]).fit(text_x[split["train"]], y[split["train"]])
        fusion_model = svc(selected_c["fusion"]).fit(fusion_x[split["train"]], y[split["train"]])
    test = split["test"]
    text_pred = text_model.predict(text_x[test])
    fusion_pred = fusion_model.predict(fusion_x[test])
    committed = {n: np.array([r["predicted"] for r in read_jsonl(RESULTS / f"classification/{n}_predictions.jsonl")])
                 for n in ("text", "fusion")}
    reproduction = {n: {"identical_predictions": int(np.sum(p == committed[n])), "rows": len(test)}
                    for n, p in (("text", text_pred), ("fusion", fusion_pred))}

    # Feature weights: top text n-grams per category and the lexicon block's share in fusion.
    vocabulary = np.array(tfidf.get_feature_names_out())
    classes = list(text_model.classes_)
    require_equal(classes, labels, "model class order")
    top_features, lexicon_flags = [], []
    for c, label in enumerate(classes):
        order = np.argsort(-text_model.coef_[c], kind="stable")[:50]
        lexicon_flags += [vocabulary[j] in term_set for j in order]
        top_features.append({"label": label, "top_ngrams": [
            {"ngram": str(vocabulary[j]), "weight": float(text_model.coef_[c, j]), "in_skill_lexicon": vocabulary[j] in term_set}
            for j in order[:8]]})
    width = text_x.shape[1]
    w_text, w_lex = fusion_model.coef_[:, :width], fusion_model.coef_[:, width:]
    text_part = np.asarray(fusion_x[test][:, :width] @ w_text.T)
    lex_part = np.asarray(fusion_x[test][:, width:] @ w_lex.T)
    rows = np.arange(len(test))
    chosen = np.array([index[v] for v in fusion_pred])
    without_lexicon = np.array(classes)[(text_part + fusion_model.intercept_).argmax(1)]
    weights = {
        "text_vocabulary": int(width), "lexicon_phrases": len(terms),
        "text_top50_ngrams_that_are_lexicon_phrases": float(np.mean(lexicon_flags)),
        "fusion_lexicon_weight_norm_share": float(np.sum(w_lex ** 2) / np.sum(fusion_model.coef_ ** 2)),
        "fusion_lexicon_share_of_abs_winning_score": float(np.mean(
            np.abs(lex_part[rows, chosen]) / (np.abs(lex_part[rows, chosen]) + np.abs(text_part[rows, chosen]) + 1e-12))),
        "fusion_predictions_changed_by_zeroing_lexicon_block": float(np.mean(without_lexicon != fusion_pred)),
        "test_postings_with_any_lexicon_match": float(np.mean(lex[test].getnnz(1) > 0)),
        "top_features": top_features,
    }
    # Calibration: one temperature on validation margins, assessed once on test.
    valid = split["valid"]
    valid_scores, test_scores = text_model.decision_function(text_x[valid]), text_model.decision_function(text_x[test])
    temperature = fit_temperature(valid_scores, y_index[valid])
    raw, calibrated = softmax(test_scores, 1.0), softmax(test_scores, temperature)
    valid_prob = softmax(valid_scores, temperature)
    valid_conf, test_conf = valid_prob.max(1), calibrated.max(1)
    valid_correct = valid_prob.argmax(1) == y_index[valid]
    test_correct = calibrated.argmax(1) == y_index[test]
    routing = []
    for target in (0.85, 0.90, 0.95):
        threshold = selective(valid_conf, valid_correct, target)
        accepted = test_conf >= threshold if threshold is not None else np.zeros(len(test), bool)
        routing.append({"target_accuracy": target, "threshold_from_validation": threshold,
                        "validation_coverage": float(np.mean(valid_conf >= threshold)) if threshold is not None else 0.0,
                        "test_coverage": float(accepted.mean()),
                        "test_accuracy_accepted": float(test_correct[accepted].mean()) if accepted.any() else None,
                        "test_accuracy_deferred": float(test_correct[~accepted].mean()) if (~accepted).any() else None})
    calibration = {"model": "text TF-IDF + LinearSVC; softmax of one-vs-rest margins",
                   "temperature_fit_on": "validation split (3,052 postings)", "temperature": temperature,
                   "test_uncalibrated_t1": calibration_metrics(raw, y_index[test]),
                   "test_temperature_scaled": calibration_metrics(calibrated, y_index[test]),
                   "selective_routing": routing, "risk_coverage_test": risk_coverage(test_conf, test_correct)}

    # Perturbation robustness of the refit text model on held-out employers.
    base = text_pred
    robustness = []
    for name in PERTURBATIONS:
        changed_texts, affected = perturb([texts[i] for i in test], [records[i] for i in test], name, pattern)
        with threadpool_limits(limits=2):
            predicted = text_model.predict(tfidf.transform(changed_texts))
        robustness.append({"perturbation": name, "expected_invariant": name in EXPECTED_INVARIANT,
                           "macro_f1": macro_f1(y[test], predicted, labels),
                           "accuracy": float(np.mean(predicted == y[test])),
                           "prediction_flip_rate": float(np.mean(predicted != base)),
                           "postings_text_changed": affected,
                           "mean_words_after": float(np.mean([len(t.split()) for t in changed_texts]))})
    base_f1 = macro_f1(y[test], base, labels)
    for row in robustness:
        row["delta_macro_f1"] = row["macro_f1"] - base_f1

    # Five-fold employer-grouped stability with the archived C values held fixed.
    folds = []
    splitter = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=SEED)
    groups = np.array([r["group"] for r in records])
    for fold, (train_idx, held_idx) in enumerate(splitter.split(np.zeros(len(y)), y, groups)):
        require_equal(len(set(groups[train_idx]) & set(groups[held_idx])), 0, "fold employer overlap")
        with threadpool_limits(limits=2):
            vec = vectorizer().fit([texts[i] for i in train_idx])
            fx = vec.transform(texts)
            gx = sparse.hstack([fx, lex], format="csr")
            p_text = svc(selected_c["text"]).fit(fx[train_idx], y[train_idx]).predict(fx[held_idx])
            p_fusion = svc(selected_c["fusion"]).fit(gx[train_idx], y[train_idx]).predict(gx[held_idx])
        t_f1, f_f1 = macro_f1(y[held_idx], p_text, labels), macro_f1(y[held_idx], p_fusion, labels)
        folds.append({"fold": fold, "held_out_postings": len(held_idx), "held_out_employers": len(set(groups[held_idx])),
                      "text_macro_f1": t_f1, "fusion_macro_f1": f_f1, "delta_fusion_minus_text": f_f1 - t_f1})
    deltas = np.array([f["delta_fusion_minus_text"] for f in folds])
    stability = {"design": "StratifiedGroupKFold(5, shuffle, seed 42) over all 21,663 postings; employer groups never cross folds; C fixed at archived validation choice",
                 "folds": folds,
                 "text_macro_f1_mean": float(np.mean([f["text_macro_f1"] for f in folds])),
                 "text_macro_f1_sd": float(np.std([f["text_macro_f1"] for f in folds], ddof=1)),
                 "fusion_macro_f1_mean": float(np.mean([f["fusion_macro_f1"] for f in folds])),
                 "fusion_macro_f1_sd": float(np.std([f["fusion_macro_f1"] for f in folds], ddof=1)),
                 "delta_mean": float(deltas.mean()), "delta_sd": float(deltas.std(ddof=1)),
                 "folds_with_delta_at_least_0_02": int(np.sum(deltas >= 0.02)),
                 "folds_with_positive_delta": int(np.sum(deltas > 0))}
    # Qualitative cases, chosen by fixed rules rather than by hand.
    pairs = (prediction_results or prediction_stage())["classification"]["top_text_confusions"][:3]
    test_x = text_x[test]
    cases = []
    for pair in pairs:
        t, p = index[pair["true"]], index[pair["predicted"]]
        candidates = np.flatnonzero((y_index[test] == t) & (text_pred == pair["predicted"]))
        best = candidates[np.argmax(test_conf[candidates])]
        row = test_x[best].toarray()[0] * (text_model.coef_[p] - text_model.coef_[t])
        drivers = [str(vocabulary[j]) for j in np.argsort(-row, kind="stable")[:6] if row[j] > 0]
        record = records[test[best]]
        cases.append({"id": record["id"], "true": pair["true"], "text_predicted": pair["predicted"],
                      "fusion_predicted": str(fusion_pred[best]), "calibrated_confidence": float(test_conf[best]),
                      "excerpt_first_45_words": " ".join(record["text"].split()[:45]),
                      "ngrams_pushing_toward_prediction": drivers,
                      "selection_rule": "highest-confidence text error within one of the three most frequent confusions"})
    _, filtered = prepare_spans(data_dir)
    sentences = {r["sentence_id"]: r for r in filtered["test"]}
    span_cases = []
    for channel in CHANNELS:
        found = set()
        for row in load(RESULTS / f"extraction/test_{channel}_context_BIO_LR.json"):
            if row["token_count"] > 28:
                continue
            record = sentences[row["sentence_id"]]
            require_equal(token_digest(record["tokens"]), row["tokens_sha256"], "example tokens")
            gold = {tuple(s) for s in row["gold"]}
            predicted = {tuple(s) for s in row["prediction"]}
            kinds = span_errors(gold, predicted)
            for kind in ("boundary_too_long", "boundary_too_short", "spurious", "gold_missed"):
                if kinds[kind] and kind not in found:
                    found.add(kind)
                    span_cases.append({"channel": channel, "error_type": kind, "sentence_id": row["sentence_id"],
                                       "tokens": record["tokens"], "gold": sorted(map(list, gold)),
                                       "prediction": sorted(map(list, predicted))})
                    break
            if len(found) == 4:
                break
    return {
        "status": "passed",
        "evidence": "Refit from data/full with archived settings; reproduction counts compare with committed predictions",
        "scope": "Post hoc exploratory analyses; calibration and routing thresholds use validation data only",
        "inputs_sha256": {name: digest(Path(data_dir) / name) for name in ("jobs.csv", "skillspan_train.csv", "skillspan_test.csv")},
        "selected_c": selected_c, "reproduction": reproduction, "feature_weights": weights,
        "calibration": calibration, "robustness": robustness, "unperturbed_macro_f1": base_f1,
        "grouped_cv_stability": stability, "classification_cases": cases, "span_cases": span_cases,
        "case_licenses": "SEEK excerpts: CC0 1.0 publisher declaration; SkillSpan tokens: CC BY 4.0, Zhang et al. (2022)",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=("predictions", "fulltext", "all", "verify", "verify-fulltext"),
                        default="all")
    parser.add_argument("--data-dir", type=Path, default=DATA)
    args = parser.parse_args()
    if args.stage == "verify":
        require_equal(prediction_stage(), load(OUT / "prediction_analysis.json"), "prediction analysis")
        print("Prediction analysis verified")
        return
    if args.stage == "verify-fulltext":
        require_equal(fulltext_stage(args.data_dir), load(OUT / "fulltext_analysis.json"), "fulltext analysis")
        print("Full-text analysis refit and verified")
        return
    predictions = prediction_stage()
    if args.stage in ("predictions", "all"):
        save(OUT / "prediction_analysis.json", predictions)
        print("Saved", OUT / "prediction_analysis.json")
    if args.stage in ("fulltext", "all"):
        save(OUT / "fulltext_analysis.json", fulltext_stage(args.data_dir, predictions))
        print("Saved", OUT / "fulltext_analysis.json")


if __name__ == "__main__":
    main()