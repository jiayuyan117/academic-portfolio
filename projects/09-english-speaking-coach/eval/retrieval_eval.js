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

module.exports = { run, makeRankers, metrics, figureMethods, figureThreshold, METRICS };
