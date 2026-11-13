// Retrieval evaluation on the author-constructed query set.
// Compares a keyword-overlap baseline, BM25 (with and without the app's query
// expansion), plain cosine, and the shipped ranking (cosine + expansion + topic bonus).
"use strict";
const R = require("../src/core/retrieval.js");
const L = require("./lib.js");

const K_LIST = [1, 3, 5];
const SHOW = 3; // the app's retrieval card shows the top 3 hits

function docTokens(expressions) { return expressions.map((e) => R.tokens(R.expressionDocument(e))); }

// Each ranker returns [{index, score}] for documents with a positive score, best first.
// Ties keep corpus order, matching the app's stable sort.
function rankBy(scores) {
  return scores.map((score, index) => ({ index, score })).filter((h) => h.score > 0)
    .sort((a, b) => b.score - a.score || a.index - b.index);
}
function makeRankers(expressions) {
  const docs = docTokens(expressions);
  const N = docs.length;
  const lens = docs.map((d) => Object.values(d).reduce((a, b) => a + b, 0));
  const avgLen = lens.reduce((a, b) => a + b, 0) / N;
  const df = {};
  docs.forEach((d) => Object.keys(d).forEach((t) => { df[t] = (df[t] || 0) + 1; }));
  const bm25 = (q) => {
    const qv = R.tokens(q), k1 = 1.2, b = 0.75;
    return docs.map((d, i) => Object.keys(qv).reduce((s, t) => {
      if (!d[t]) return s;
      const idf = Math.log(1 + (N - df[t] + 0.5) / (df[t] + 0.5));
      return s + qv[t] * idf * (d[t] * (k1 + 1)) / (d[t] + k1 * (1 - b + b * lens[i] / avgLen));
    }, 0));
  };
  return {
    "Keyword overlap": (q) => rankBy(docs.map((d) => Object.keys(R.tokens(q)).filter((t) => d[t]).length)),
    "BM25": (q) => rankBy(bm25(q)),
    "BM25 + expansion": (q) => rankBy(bm25(R.expandQuery(q))),
    "Cosine (no expansion)": (q) => rankBy(docs.map((d) => R.cosine(R.tokens(q), d))),
    "Shipped: cosine + expansion + topic": (q) => R.searchExpressions(expressions, q, R.guessTopic(q), N)
      .filter((h) => h.similarity > 0).map((h) => ({ index: h.index, score: h.similarity })),
  };
}

function metrics(ranking, grades) {
  const rel = Object.keys(grades).filter((i) => grades[i] > 0).map(Number);
  const out = {};
  K_LIST.forEach((k) => {
    const top = ranking.slice(0, k).map((h) => h.index);
    out["hit@" + k] = top.some((i) => grades[i] > 0) ? 1 : 0;
    out["recall@" + k] = top.filter((i) => grades[i] > 0).length / rel.length;
  });
  const first = ranking.findIndex((h) => grades[h.index] > 0);
  out.mrr = first >= 0 && first < 10 ? 1 / (first + 1) : 0;
  const dcg = (gs) => gs.slice(0, 5).reduce((s, g, i) => s + (Math.pow(2, g) - 1) / Math.log2(i + 2), 0);
  const ideal = dcg(Object.values(grades).sort((a, b) => b - a));
  out.ndcg5 = ideal ? dcg(ranking.map((h) => grades[h.index] || 0)) / ideal : 0;
  return out;
}
const METRICS = ["hit@1", "hit@3", "recall@3", "recall@5", "mrr", "ndcg5"];

function run(expressions, querySet) {
  const byText = new Map(expressions.map((e, i) => [e.text, i]));
  const queries = querySet.queries.map((q) => {
    const grades = {};
    for (const [t, g] of Object.entries(q.relevant)) {
      if (!byText.has(t)) throw new Error(q.id + ": relevant text not in corpus: " + t);
      grades[byText.get(t)] = g;
    }
    return Object.assign({}, q, { grades, expansion: R.expansionTriggers(q.query).length > 0, topic: R.guessTopic(q.query) });
  });
  const answerable = queries.filter((q) => q.style !== "unanswerable");
  const unanswerable = queries.filter((q) => q.style === "unanswerable");
  const rankers = makeRankers(expressions);
  const methods = Object.keys(rankers);
  const perQuery = [], scores = {};
  methods.forEach((m) => { scores[m] = {}; METRICS.forEach((k) => { scores[m][k] = []; }); });
  for (const q of answerable) {
    for (const m of methods) {
      const ranking = rankers[m](q.query);
      const mt = metrics(ranking, q.grades);
      METRICS.forEach((k) => scores[m][k].push(mt[k]));
      perQuery.push(Object.assign({ id: q.id, style: q.style, expansion_triggered: q.expansion ? 1 : 0, method: m,
        top3: ranking.slice(0, SHOW).map((h) => h.index).join("|") }, Object.fromEntries(METRICS.map((k) => [k, L.round(mt[k], 4)]))));
    }
  }
  const subsets = {
    all: () => true, lexical: (q) => q.style === "lexical", paraphrase: (q) => q.style === "paraphrase", english: (q) => q.style === "english",
    "expansion triggered": (q) => q.expansion, "no expansion trigger": (q) => !q.expansion,
  };
  const rows = [];
  let seed = 101;
  for (const [subset, keep] of Object.entries(subsets)) {
    const idx = answerable.map((q, i) => (keep(q) ? i : -1)).filter((i) => i >= 0);
    for (const m of methods) {
      const row = { subset, method: m, n_queries: idx.length };
      for (const k of METRICS) {
        const ci = L.bootstrapMean(idx.map((i) => scores[m][k][i]), { seed: seed++ });
        row[k] = L.round(ci.mean, 4); row[k + "_lo"] = L.round(ci.lo, 4); row[k + "_hi"] = L.round(ci.hi, 4);
      }
      rows.push(row);
    }
  }
  // Paired differences against BM25 for the shipped method, per subset.
  const shipped = methods[methods.length - 1];
  const paired = [];
  for (const [subset, keep] of Object.entries(subsets)) {
    const idx = answerable.map((q, i) => (keep(q) ? i : -1)).filter((i) => i >= 0);
    for (const base of ["BM25", "BM25 + expansion", "Cosine (no expansion)"]) {
      for (const k of ["ndcg5", "mrr"]) {
        const diffs = idx.map((i) => scores[shipped][k][i] - scores[base][k][i]);
        const ci = L.bootstrapMean(diffs, { seed: seed++ });
        paired.push({ subset, comparison: shipped + " minus " + base, metric: k, n_queries: idx.length,
          mean_diff: L.round(ci.mean, 4), lo: L.round(ci.lo, 4), hi: L.round(ci.hi, 4),
          wins: diffs.filter((d) => d > 1e-12).length, ties: diffs.filter((d) => Math.abs(d) <= 1e-12).length, losses: diffs.filter((d) => d < -1e-12).length });
      }
    }
  }
  // Abstention: the app answers only when the top displayed similarity >= threshold.
  const top = (q) => { const h = R.searchExpressions(expressions, q.query, R.guessTopic(q.query), 1)[0]; return h ? { sim: h.similarity, index: h.index } : { sim: 0, index: -1 }; };
  const thresholds = [];
  for (let t = 0.05; t <= 0.651; t += 0.05) {
    const th = L.round(t, 2);
    const ans = answerable.map((q) => { const h = top(q); return { answered: h.sim >= th, correct: h.sim >= th && (q.grades[h.index] || 0) > 0 }; });
    const un = unanswerable.map((q) => top(q).sim >= th);
    thresholds.push({ threshold: th, answerable_answered: L.round(L.mean(ans.map((a) => (a.answered ? 1 : 0))), 4),
      answerable_top1_relevant: L.round(L.mean(ans.map((a) => (a.correct ? 1 : 0))), 4),
      unanswerable_false_answer: L.round(L.mean(un.map((x) => (x ? 1 : 0))), 4),
      is_app_threshold: th === R.SIM_THRESHOLD ? 1 : 0 });
  }
  const abstention = unanswerable.map((q) => { const h = top(q);
    const qv = R.tokens(R.expandQuery(q.query)), dv = h.index >= 0 ? R.tokens(R.expressionDocument(expressions[h.index])) : {};
    return { id: q.id, query: q.query, top_similarity: h.sim, top_text: h.index >= 0 ? expressions[h.index].text : "",
      shared_tokens: Object.keys(qv).filter((t) => dv[t]), answered_at_0_3: h.sim >= R.SIM_THRESHOLD ? 1 : 0 }; });
  const app = thresholds.find((t) => t.is_app_threshold);
  const summary = {
    query_set: "author-constructed; " + answerable.length + " answerable + " + unanswerable.length + " unanswerable queries; corpus of " + expressions.length + " expressions",
    counts: Object.fromEntries(Object.keys(subsets).map((s) => [s, answerable.filter(subsets[s]).length])),
    bootstrap: { resamples: 2000, unit: "query", interval: "95% percentile", note: "Intervals describe resampling variation within this small constructed query set only." },
    methods,
    headline: Object.fromEntries(methods.map((m) => [m, rows.find((r) => r.subset === "all" && r.method === m)])),
    app_threshold: { threshold: R.SIM_THRESHOLD, raw_cosine_equivalent: L.round(R.SIM_THRESHOLD * R.SIM_THRESHOLD, 4), ...app },
  };
  return { rows, perQuery, paired, thresholds, abstention, summary, methods };
}

// ---------- v2 against v1: development set (tuning) and frozen held-out set (reporting only) ----------
const V2_METRICS = ["hit@1", "hit@3", "recall@1", "recall@3", "recall@5", "mrr", "ndcg5"];
function v2Methods(expressions) {
  const base = makeRankers(expressions);
  const v2 = (o) => (q) => R.rankV2(expressions, q, R.guessTopic(q), o).ranked.map((index) => ({ index }));
  return {
    "v1 BM25": base["BM25"],
    "v1 shipped (cosine + expansion + topic)": base["Shipped: cosine + expansion + topic"],
    "v2 cosine only": v2({ fusion: "cosine" }),
    "v2 BM25 only": v2({ fusion: "bm25" }),
    "v2 RRF, no concept table": v2({ concepts: false }),
    "v2 RRF, no unigrams": v2({ unigramWeight: 0 }),
    "v2 shipped (RRF + concepts)": v2({}),
  };
}
const V1_SHIPPED = "v1 shipped (cosine + expansion + topic)", V2_SHIPPED = "v2 shipped (RRF + concepts)";
function prepare(expressions, querySet) {
  const byText = new Map(expressions.map((e, i) => [e.text, i]));
  return querySet.queries.map((q) => {
    const grades = {};
    for (const [t, g] of Object.entries(q.relevant)) {
      if (!byText.has(t)) throw new Error(q.id + ": relevant text not in corpus: " + t);
      grades[byText.get(t)] = g;
    }
    return Object.assign({}, q, { grades, concept: R.conceptTriggers(q.query).length > 0 });
  });
}
// Abstention signals: v1 = top displayed similarity of the shipped ranking; v2 = displayed v2 cosine confidence.
function topV1(expressions, q) { const h = R.searchExpressions(expressions, q.query, R.guessTopic(q.query), 1)[0]; return { conf: h ? h.similarity : 0, index: h ? h.index : -1 }; }
function topV2(expressions, q) { const r = R.rankV2(expressions, q.query, R.guessTopic(q.query)); return { conf: r.confidence, index: r.ranked.length ? r.ranked[0] : -1 }; }
function abstentionStats(qs, top, th) {
  const ans = qs.filter((q) => q.style !== "unanswerable"), un = qs.filter((q) => q.style === "unanswerable");
  const a = ans.map((q) => { const t = top(q); return { answered: t.conf >= th, good: t.conf >= th && (q.grades[t.index] || 0) > 0 }; });
  const d = un.map((q) => top(q).conf < th);
  const tp = d.filter(Boolean).length, fp = a.filter((x) => !x.answered).length;
  return { answerable: ans.length, unanswerable: un.length, answered: L.mean(a.map((x) => (x.answered ? 1 : 0))),
    answered_relevant_top1: L.mean(a.map((x) => (x.good ? 1 : 0))), false_answers: un.length - tp,
    abstain_precision: tp + fp ? tp / (tp + fp) : null, abstain_recall: un.length ? tp / un.length : null,
    balanced: (L.mean(a.map((x) => (x.good ? 1 : 0))) + L.mean(d.map((x) => (x ? 1 : 0)))) / 2 };
}
// Stratified bootstrap (answerable and unanswerable resampled separately) for abstention precision and recall.
function bootstrapAbstention(qs, top, th, seed) {
  const ans = qs.filter((q) => q.style !== "unanswerable").map((q) => { const t = top(q); return t.conf >= th ? 0 : 1; });
  const un = qs.filter((q) => q.style === "unanswerable").map((q) => (top(q).conf < th ? 1 : 0));
  const r = L.rng(seed), P = [], Rc = [];
  for (let b = 0; b < 2000; b++) {
    let fp = 0, tp = 0;
    for (let i = 0; i < ans.length; i++) fp += ans[Math.floor(r() * ans.length)];
    for (let i = 0; i < un.length; i++) tp += un[Math.floor(r() * un.length)];
    if (tp + fp) P.push(tp / (tp + fp));
    Rc.push(tp / un.length);
  }
  P.sort((x, y) => x - y); Rc.sort((x, y) => x - y);
  return { precision_lo: L.quantile(P, 0.025), precision_hi: L.quantile(P, 0.975), recall_lo: L.quantile(Rc, 0.025), recall_hi: L.quantile(Rc, 0.975) };
}
function runV2(expressions, devSet, holdoutSet) {
  const sets = { development: prepare(expressions, devSet), holdout: prepare(expressions, holdoutSet) };
  const methods = v2Methods(expressions), names = Object.keys(methods);
  const rows = [], paired = [], perQuery = [], abst = [];
  const scores = {};
  let seed = 9001;
  for (const [setName, qs] of Object.entries(sets)) {
    const ans = qs.filter((q) => q.style !== "unanswerable");
    scores[setName] = {};
    for (const m of names) {
      scores[setName][m] = ans.map((q) => metrics(methods[m](q.query), q.grades));
      ans.forEach((q, i) => { if (m === V1_SHIPPED || m === V2_SHIPPED) perQuery.push(Object.assign({ set: setName, id: q.id, style: q.style, query: q.query, concept_triggered: q.concept ? 1 : 0, method: m,
        top3: methods[m](q.query).slice(0, SHOW).map((h) => expressions[h.index].text) }, Object.fromEntries(["hit@1", "mrr", "ndcg5"].map((k) => [k, L.round(scores[setName][m][i][k], 4)])))); });
    }
    const subsets = { all: () => true, lexical: (q) => q.style === "lexical", paraphrase: (q) => q.style === "paraphrase", english: (q) => q.style === "english",
      "concept table triggered": (q) => q.concept, "concept table not triggered": (q) => !q.concept };
    for (const [subset, keep] of Object.entries(subsets)) {
      const idx = ans.map((q, i) => (keep(q) ? i : -1)).filter((i) => i >= 0);
      if (!idx.length) continue;
      for (const m of names) {
        const row = { set: setName, subset, method: m, n_queries: idx.length };
        for (const k of V2_METRICS) {
          const ci = L.bootstrapMean(idx.map((i) => scores[setName][m][i][k]), { seed: seed++ });
          row[k] = L.round(ci.mean, 4); row[k + "_lo"] = L.round(ci.lo, 4); row[k + "_hi"] = L.round(ci.hi, 4);
        }
        rows.push(row);
      }
      for (const base of ["v1 BM25", V1_SHIPPED, "v2 RRF, no concept table"]) {
        for (const k of ["ndcg5", "mrr", "recall@3"]) {
          const diffs = idx.map((i) => scores[setName][V2_SHIPPED][i][k] - scores[setName][base][i][k]);
          const ci = L.bootstrapMean(diffs, { seed: seed++ });
          paired.push({ set: setName, subset, comparison: V2_SHIPPED + " minus " + base, metric: k, n_queries: idx.length,
            mean_diff: L.round(ci.mean, 4), lo: L.round(ci.lo, 4), hi: L.round(ci.hi, 4),
            wins: diffs.filter((d) => d > 1e-12).length, ties: diffs.filter((d) => Math.abs(d) <= 1e-12).length, losses: diffs.filter((d) => d < -1e-12).length });
        }
      }
    }
  }
  // Threshold for v2: maximise the balanced rate (answerable with a relevant top hit + unanswerable declined) on the
  // development set only; ties go to the lowest threshold. The constant in retrieval.js must equal the result.
  const sweep = [];
  let best = null;
  for (let i = 10; i <= 80; i++) {
    const th = i / 100;
    const s1 = abstentionStats(sets.development, (q) => topV1(expressions, q), th), s2 = abstentionStats(sets.development, (q) => topV2(expressions, q), th);
    // Held-out columns are a post-hoc diagnostic only; they play no part in choosing the threshold.
    const h1 = abstentionStats(sets.holdout, (q) => topV1(expressions, q), th), h2 = abstentionStats(sets.holdout, (q) => topV2(expressions, q), th);
    sweep.push({ threshold: th, v1_answered: L.round(s1.answered, 4), v1_answered_relevant: L.round(s1.answered_relevant_top1, 4), v1_false_answers: s1.false_answers,
      v2_answered: L.round(s2.answered, 4), v2_answered_relevant: L.round(s2.answered_relevant_top1, 4), v2_false_answers: s2.false_answers,
      v2_balanced: L.round(s2.balanced, 4),
      holdout_v1_answered_relevant: L.round(h1.answered_relevant_top1, 4), holdout_v1_false_answers: h1.false_answers,
      holdout_v2_answered_relevant: L.round(h2.answered_relevant_top1, 4), holdout_v2_false_answers: h2.false_answers, holdout_v2_balanced: L.round(h2.balanced, 4) });
    if (!best || s2.balanced > best.balanced + 1e-12) best = { threshold: th, balanced: s2.balanced };
  }
  if (best.threshold !== R.V2.SIM_THRESHOLD) throw new Error("retrieval.js V2.SIM_THRESHOLD " + R.V2.SIM_THRESHOLD + " differs from the development-set choice " + best.threshold);
  let aseed = 9901;
  for (const [setName, qs] of Object.entries(sets)) {
    for (const [version, top, th] of [["v1", (q) => topV1(expressions, q), R.SIM_THRESHOLD], ["v2", (q) => topV2(expressions, q), R.V2.SIM_THRESHOLD]]) {
      const s = abstentionStats(qs, top, th), ci = bootstrapAbstention(qs, top, th, aseed++);
      abst.push({ set: setName, version, threshold: th, answerable: s.answerable, unanswerable: s.unanswerable,
        answered: L.round(s.answered, 4), answered_relevant_top1: L.round(s.answered_relevant_top1, 4), false_answers: s.false_answers,
        abstain_precision: L.round(s.abstain_precision, 4), precision_lo: L.round(ci.precision_lo, 4), precision_hi: L.round(ci.precision_hi, 4),
        abstain_recall: L.round(s.abstain_recall, 4), recall_lo: L.round(ci.recall_lo, 4), recall_hi: L.round(ci.recall_hi, 4) });
    }
  }
  const unanswered = (setName) => sets[setName].filter((q) => q.style === "unanswerable").map((q) => {
    const a = topV1(expressions, q), b = topV2(expressions, q);
    return { set: setName, id: q.id, query: q.query, v1_confidence: a.conf, v1_answered: a.conf >= R.SIM_THRESHOLD ? 1 : 0,
      v2_confidence: b.conf, v2_answered: b.conf >= R.V2.SIM_THRESHOLD ? 1 : 0, v2_top_text: b.index >= 0 ? expressions[b.index].text : "",
      v2_query_tokens: R.rankV2(expressions, q.query, R.guessTopic(q.query)).query_tokens.slice(0, 12) };
  });
  const head = (set, m) => rows.find((r) => r.set === set && r.subset === "all" && r.method === m);
  const summary = {
    sets: { development: { answerable: sets.development.filter((q) => q.style !== "unanswerable").length, unanswerable: sets.development.filter((q) => q.style === "unanswerable").length, role: "used to find v1 failures, write the concept table and choose UNIGRAM_WEIGHT, RRF_K and the threshold" },
      holdout: { answerable: sets.holdout.filter((q) => q.style !== "unanswerable").length, unanswerable: sets.holdout.filter((q) => q.style === "unanswerable").length, role: "frozen before v2 was run on it; reporting only" } },
    v2_config: R.V2, selected_threshold: best,
    headline: { development: { v1: head("development", V1_SHIPPED), v2: head("development", V2_SHIPPED) }, holdout: { v1: head("holdout", V1_SHIPPED), v2: head("holdout", V2_SHIPPED) } },
    abstention: abst,
    note: "Development-set v2 numbers are in-sample: the concept table was written from those queries. Use the held-out rows to judge v2.",
  };
  return { rows, paired, perQuery, sweep, abst, unanswered: unanswered("development").concat(unanswered("holdout")), summary, names };
}

function figureMethods(result) {
  const W = 760, left = 250, right = 30, top = 58, rowH = 30;
  const gridEnd = top + result.methods.length * 2 * rowH + 10, H = gridEnd + 60;
  const x = (v) => left + v * (W - left - right);
  const body = [L.text(20, 28, "Retrieval quality on " + result.summary.counts.all + " answerable author-constructed queries", "h"),
    L.text(20, 46, "Mean with 95% bootstrap interval over queries · higher is better", "s mut")];
  [0, 0.25, 0.5, 0.75, 1].forEach((v) => { body.push(L.line(x(v), top, x(v), gridEnd, "#d2ddd9")); body.push(L.text(x(v), gridEnd + 16, v.toFixed(2), "s mut", "middle")); });
  const metricsShown = [["ndcg5", "nDCG@5", L.PALETTE[0]], ["hit@3", "Hit@3", L.PALETTE[1]]];
  result.methods.forEach((m, i) => {
    const r = result.rows.find((row) => row.subset === "all" && row.method === m);
    const y0 = top + 16 + i * 2 * rowH;
    body.push(L.text(left - 10, y0 + 14, m, "s", "end"));
    metricsShown.forEach(([k, , color], j) => {
      const y = y0 + j * 16;
      body.push(L.rect(x(0), y, x(r[k]) - x(0), 11, color, " opacity=\"0.85\""));
      body.push(L.line(x(r[k + "_lo"]), y + 5.5, x(r[k + "_hi"]), y + 5.5, "#14252c", 1.5));
      body.push(L.text(x(r[k + "_hi"]) + 6, y + 10, r[k].toFixed(3), "s"));
    });
  });
  metricsShown.forEach(([, label, color], j) => { body.push(L.rect(left + j * 110, H - 26, 12, 12, color)); body.push(L.text(left + j * 110 + 18, H - 16, label, "s")); });
  return L.svgDoc(W, H, "Retrieval methods compared with bootstrap intervals", body);
}
function figureThreshold(result) {
  const W = 760, H = 380, left = 70, right = 240, top = 70, bottom = 60;
  const xs = result.thresholds.map((t) => t.threshold);
  const x = (v) => left + (v - xs[0]) / (xs[xs.length - 1] - xs[0]) * (W - left - right);
  const y = (v) => top + (1 - v) * (H - top - bottom);
  const body = [L.text(20, 28, "Abstention threshold: answered questions versus false answers", "h"),
    L.text(20, 46, "Shipped ranking; the app answers when top displayed similarity ≥ threshold", "s mut")];
  [0, 0.25, 0.5, 0.75, 1].forEach((v) => { body.push(L.line(left, y(v), W - right, y(v), "#d2ddd9")); body.push(L.text(left - 8, y(v) + 4, v.toFixed(2), "s mut", "end")); });
  xs.forEach((v, i) => { if (i % 2 === 1) body.push(L.text(x(v), H - bottom + 18, v.toFixed(2), "s mut", "middle")); });
  body.push(L.text((left + W - right) / 2, H - 18, "threshold", "s mut", "middle"));
  body.push(L.line(x(R.SIM_THRESHOLD), top, x(R.SIM_THRESHOLD), H - bottom, "#b5532f", 1.5, "5 4"));
  body.push(L.text(x(R.SIM_THRESHOLD) + 4, H - bottom - 8, "app: 0.30", "s"));
  const series = [["answerable_answered", "Answerable: answered", L.PALETTE[0], null],
    ["answerable_top1_relevant", "Answerable: top-1 relevant", L.PALETTE[1], null],
    ["unanswerable_false_answer", "Unanswerable: false answer", L.PALETTE[3], "6 4"]];
  series.forEach(([k, label, color, dash], j) => {
    body.push(L.polyline(result.thresholds.map((t) => [x(t.threshold), y(t[k])]), color, 2.5, dash));
    result.thresholds.forEach((t) => body.push(L.circle(x(t.threshold), y(t[k]), 2.5, color)));
    body.push(L.line(W - right + 16, top + 10 + j * 22, W - right + 40, top + 10 + j * 22, color, 2.5, dash));
    body.push(L.text(W - right + 46, top + 14 + j * 22, label, "s"));
  });
  return L.svgDoc(W, H, "Threshold sweep for abstention", body);
}

module.exports = { run, runV2, makeRankers, v2Methods, metrics, abstentionStats, figureMethods, figureThreshold, METRICS, V2_METRICS, V1_SHIPPED, V2_SHIPPED };
