// Sensitivity and failure-case analysis of the pronunciation score
// score = round(100 * (0.7 * word-sequence similarity + 0.3 * ASR confidence)).
// Transcripts are synthetic edits of the 60 lesson example sentences, not recordings.
"use strict";
const S = require("../src/core/scoring.js");
const L = require("./lib.js");

const PASS = 60;
const CONFIDENCES = [1, 0.8, 0.6];
const HOMOPHONES = { to: "two", for: "four", here: "hear", by: "buy", no: "know", one: "won", right: "write", see: "sea",
  meet: "meat", week: "weak", our: "hour", hour: "our", new: "knew", some: "sum", way: "weigh", would: "wood", there: "their",
  i: "eye", be: "bee", sale: "sail", fare: "fair", tea: "tee", flour: "flower", whole: "hole", piece: "peace", plain: "plane" };
const CONTRACTIONS = { "i'd": "i would", "i'll": "i will", "it's": "it is", "what's": "what is", "couldn't": "could not",
  "let's": "let us", "i'm": "i am", "we'd": "we would", "how's": "how is", "don't": "do not", "can't": "cannot",
  "that's": "that is", "you're": "you are", "isn't": "is not", "we're": "we are" };

const words = (s) => S.normalize(s);
// Each perturbation returns a transcript, or null when it does not apply to the sentence.
const PERTURBATIONS = {
  "exact": (w) => w.join(" "),
  "drop 1 word (middle)": (w) => (w.length >= 2 ? w.filter((_, i) => i !== Math.floor(w.length / 2)).join(" ") : null),
  "drop 2 words": (w) => (w.length >= 4 ? w.filter((_, i) => i !== 1 && i !== w.length - 2).join(" ") : null),
  "drop half (keep first half)": (w) => (w.length >= 2 ? w.slice(0, Math.ceil(w.length / 2)).join(" ") : null),
  "swap adjacent pair": (w) => { if (w.length < 3) return null; const c = w.slice(); const i = Math.floor(w.length / 2) - 1; [c[i], c[i + 1]] = [c[i + 1], c[i]]; return c.join(" "); },
  "reverse word order": (w) => (w.length >= 2 ? w.slice().reverse().join(" ") : null),
  "homophone (1 word)": (w) => { const i = w.findIndex((x) => HOMOPHONES[x]); if (i < 0) return null; const c = w.slice(); c[i] = HOMOPHONES[c[i]]; return c.join(" "); },
  "contraction expanded": (w) => (w.some((x) => CONTRACTIONS[x]) ? w.map((x) => CONTRACTIONS[x] || x).join(" ") : null),
  "filler inserted (uh)": (w) => [w[0], "uh"].concat(w.slice(1)).join(" "),
  "empty transcript": () => "",
};

function run(items) {
  const targets = items.map((it) => it.example);
  const perSentence = [], summary = [];
  for (const [name, fn] of Object.entries(PERTURBATIONS)) {
    const applied = targets.map((t) => ({ t, heard: fn(words(t)) })).filter((x) => x.heard != null);
    const row = { perturbation: name, n_sentences: applied.length };
    for (const c of CONFIDENCES) {
      const sc = applied.map((x) => S.pronounceScore(x.t, x.heard, c).score);
      const tag = "c" + String(c).replace(".", "");
      row["mean_" + tag] = L.round(L.mean(sc), 2);
      row["min_" + tag] = Math.min(...sc);
      row["max_" + tag] = Math.max(...sc);
      row["pass_rate_" + tag] = L.round(L.mean(sc.map((s) => (s >= PASS ? 1 : 0))), 4);
    }
    summary.push(row);
    applied.forEach((x) => {
      const r = S.pronounceScore(x.t, x.heard, 1);
      perSentence.push({ perturbation: name, target: x.t, heard: x.heard, n_words: words(x.t).length,
        word_similarity: r.breakdown.word_similarity, score_c1: r.score, missed: r.missed });
    });
  }
  // Penalty of a single dropped word against sentence length (confidence 1).
  const drop = perSentence.filter((r) => r.perturbation === "drop 1 word (middle)");
  const byLen = {};
  drop.forEach((r) => { (byLen[r.n_words] = byLen[r.n_words] || []).push(100 - r.score_c1); });
  const lengthEffect = Object.keys(byLen).map(Number).sort((a, b) => a - b)
    .map((n) => ({ n_words: n, sentences: byLen[n].length, mean_penalty: L.round(L.mean(byLen[n]), 2) }));
  // Confidence sweep for three fixed transcripts of one sentence.
  const target = "Could I have a late check-out?";
  const sweep = [];
  for (let i = 0; i <= 10; i++) {
    const c = i / 10;
    sweep.push({ confidence: c, exact: S.pronounceScore(target, target, c).score,
      drop_1_word: S.pronounceScore(target, "could I have a check-out", c).score,
      keep_first_half: S.pronounceScore(target, "could I have", c).score });
  }
  const passAtZero = summary.find((r) => r.perturbation === "exact");
  const cases = [
    ["Contraction spoken in full", "I'd like a latte, please.", "I would like a latte please", 0.95, "Correct speech; word-level text match penalises the expansion."],
    ["ASR homophone", "Is it far from here?", "is it far from hear", 0.92, "Acoustically plausible; text cannot separate a homophone from a mispronunciation."],
    ["Digits from ASR", "One cappuccino with extra foam, please.", "1 cappuccino with extra foam please", 0.9, "Number formatting changes the token."],
    ["Name spelled differently", "I have a reservation under Zhang.", "I have a reservation under jang", 0.7, "Proper nouns are fragile under ASR."],
    ["Hyphen normalised", "Could I have a late check-out?", "could I have a late check out", 0.9, "Punctuation removal makes both sides 'check out'."],
    ["Perfect text, zero confidence", "Take it easy.", "take it easy", 0, "Text alone contributes 70 points, above the pass mark of 60."],
    ["Nothing recognised", "Take it easy.", "", 1, "Confidence alone contributes at most 30 points."],
    ["Words reversed", "Take it easy.", "easy it take", 1, "Order matters through the longest matching blocks."],
    ["Fillers", "Could we sit outside?", "um could we uh sit outside", 0.85, "Insertions lower similarity even when every target word is present."],
    ["Course acceptance example", "I would like a latte please", "I want like a lot please", 0.6, "Expected range in the course brief: 60-70."],
  ].map(([label, t, heard, c, note]) => {
    const r = S.pronounceScore(t, heard, c), v = S.pronounceScoreV2(t, heard, c);
    return { case: label, target: t, heard, confidence: c, word_similarity: r.breakdown.word_similarity, score: r.score,
      passes: r.score >= PASS ? 1 : 0, missed: r.missed, note,
      v2_score: v.score, v2_passes: v.score >= PASS ? 1 : 0, v2_coverage: v.breakdown.coverage, v2_rules: v.breakdown.normalization.map((n) => n.rule + ":" + n.from) };
  });
  const homo = summary.find((r) => r.perturbation === "homophone (1 word)");
  const contr = summary.find((r) => r.perturbation === "contraction expanded");
  const drop1 = summary.find((r) => r.perturbation === "drop 1 word (middle)");
  const findings = {
    sentences: targets.length, pass_score: PASS, formula: "round(100 * (0.7 * word_similarity + 0.3 * confidence))",
    exact_text_score_range_over_confidence: [S.pronounceScore(target, target, 0).score, S.pronounceScore(target, target, 1).score],
    exact_text_always_passes: passAtZero.min_c06 >= PASS && S.pronounceScore(target, target, 0).score >= PASS,
    empty_transcript_max_score: Math.max(...CONFIDENCES.map((c) => S.pronounceScore(target, "", c).score)),
    drop_1_word_pass_rate: { c1: drop1.pass_rate_c1, c08: drop1.pass_rate_c08, c06: drop1.pass_rate_c06 },
    homophone_sentences: homo.n_sentences, homophone_mean_score_c1: homo.mean_c1,
    contraction_sentences: contr.n_sentences, contraction_mean_score_c1: contr.mean_c1,
    single_drop_penalty_by_length: lengthEffect,
    min_word_similarity_to_pass: Object.fromEntries([1, 0.8, 0.6, 0].map((c) => ["confidence_" + c, L.round((PASS - 0.5 - 100 * S.CONFIDENCE_WEIGHT * c) / (100 * S.TEXT_WEIGHT), 4)])),
    note: "Synthetic transcripts. Scores measure text agreement with the target and reported ASR confidence, not pronunciation quality judged by listeners.",
  };
  return { summary, perSentence, lengthEffect, sweep, cases, findings };
}

// ---------- v2 against v1 ----------
// Same perturbations and failure cases, scored by both versions, plus the frozen held-out case set.
function decide(score) { return score >= PASS ? "accept" : "reject"; }
function exactMcNemar(b, c) {
  // Two-sided exact binomial test on the discordant pairs (b: only v1 right, c: only v2 right).
  const n = b + c, k = Math.min(b, c);
  if (!n) return 1;
  let p = 0, coef = 1;
  for (let i = 0; i <= k; i++) { if (i > 0) coef = coef * (n - i + 1) / i; p += coef; }
  return Math.min(1, 2 * p / Math.pow(2, n));
}
function runV2(items, holdout) {
  const targets = items.map((it) => it.example);
  const summary = [];
  for (const [name, fn] of Object.entries(PERTURBATIONS)) {
    const applied = targets.map((t) => ({ t, heard: fn(words(t)) })).filter((x) => x.heard != null);
    for (const [version, scorer] of Object.entries(S.SCORERS)) {
      const row = { version, perturbation: name, n_sentences: applied.length };
      for (const c of CONFIDENCES) {
        const sc = applied.map((x) => scorer(x.t, x.heard, c).score);
        const tag = "c" + String(c).replace(".", "");
        row["mean_" + tag] = L.round(L.mean(sc), 2);
        row["min_" + tag] = Math.min(...sc);
        row["max_" + tag] = Math.max(...sc);
        row["pass_rate_" + tag] = L.round(L.mean(sc.map((s) => (s >= PASS ? 1 : 0))), 4);
      }
      summary.push(row);
    }
  }
  const perSentence = [];
  for (const [name, fn] of Object.entries(PERTURBATIONS)) {
    targets.forEach((t) => {
      const heard = fn(words(t));
      if (heard == null) return;
      const a = S.pronounceScore(t, heard, 1), b = S.pronounceScoreV2(t, heard, 1);
      perSentence.push({ perturbation: name, target: t, heard, v1_score_c1: a.score, v2_score_c1: b.score,
        v2_similarity: b.breakdown.word_similarity, v2_coverage: b.breakdown.coverage, v2_rules: b.breakdown.normalization.map((n) => n.rule + ":" + n.from) });
    });
  }
  const target = "Could I have a late check-out?";
  const sweep = [];
  for (let i = 0; i <= 10; i++) {
    const c = i / 10;
    sweep.push({ confidence: c,
      v1_exact: S.pronounceScore(target, target, c).score, v2_exact: S.pronounceScoreV2(target, target, c).score,
      v1_drop_1_word: S.pronounceScore(target, "could I have a check-out", c).score, v2_drop_1_word: S.pronounceScoreV2(target, "could I have a check-out", c).score,
      v1_keep_first_half: S.pronounceScore(target, "could I have", c).score, v2_keep_first_half: S.pronounceScoreV2(target, "could I have", c).score,
      v1_empty: S.pronounceScore(target, "", c).score, v2_empty: S.pronounceScoreV2(target, "", c).score });
  }
  // Held-out cases: decision accuracy, false accepts and false rejects, by version and group.
  const cases = holdout.cases.map((h) => {
    const a = S.pronounceScore(h.target, h.heard, h.confidence), b = S.pronounceScoreV2(h.target, h.heard, h.confidence);
    return { id: h.id, group: h.group, expect: h.expect, target: h.target, heard: h.heard, confidence: h.confidence,
      v1_score: a.score, v1_decision: decide(a.score), v1_correct: decide(a.score) === h.expect ? 1 : 0,
      v2_score: b.score, v2_decision: decide(b.score), v2_correct: decide(b.score) === h.expect ? 1 : 0,
      v2_coverage: b.breakdown.coverage, v2_rules: b.breakdown.normalization.map((n) => n.rule + ":" + n.from) };
  });
  const groups = ["all"].concat([...new Set(cases.map((c) => c.group))]);
  const holdoutSummary = [];
  let seed = 7001;
  for (const g of groups) {
    const cs = cases.filter((c) => g === "all" || c.group === g);
    const row = { group: g, n_cases: cs.length, expect: g === "all" ? "mixed" : cs[0].expect };
    for (const v of ["v1", "v2"]) {
      const ci = L.bootstrapMean(cs.map((c) => c[v + "_correct"]), { seed: seed++ });
      row[v + "_accuracy"] = L.round(ci.mean, 4); row[v + "_lo"] = L.round(ci.lo, 4); row[v + "_hi"] = L.round(ci.hi, 4);
    }
    const d = L.bootstrapMean(cs.map((c) => c.v2_correct - c.v1_correct), { seed: seed++ });
    row.diff = L.round(d.mean, 4); row.diff_lo = L.round(d.lo, 4); row.diff_hi = L.round(d.hi, 4);
    row.only_v1_right = cs.filter((c) => c.v1_correct && !c.v2_correct).length;
    row.only_v2_right = cs.filter((c) => !c.v1_correct && c.v2_correct).length;
    row.mcnemar_exact_p = L.round(exactMcNemar(row.only_v1_right, row.only_v2_right), 4);
    holdoutSummary.push(row);
  }
  const rate = (v, expect) => { const cs = cases.filter((c) => c.expect === expect); return L.round(L.mean(cs.map((c) => (c[v + "_decision"] !== expect ? 1 : 0))), 4); };
  const pick = (v, p) => summary.find((r) => r.version === v && r.perturbation === p);
  const findings = {
    pass_score: PASS,
    formulas: { v1: "round(100 * (0.7 * similarity + 0.3 * confidence))", v2: "round(100 * similarity * coverage * (0.7 + 0.3 * confidence)) on v2-normalised words" },
    min_text_quality_to_pass: Object.fromEntries([1, 0.6, 0].map((c) => ["confidence_" + c, {
      v1_similarity: L.round((PASS - 0.5 - 100 * S.CONFIDENCE_WEIGHT * c) / (100 * S.TEXT_WEIGHT), 4),
      v2_similarity_times_coverage: L.round((PASS - 0.5) / (100 * (S.TEXT_WEIGHT + S.CONFIDENCE_WEIGHT * c)), 4) }])),
    development_pass_rate_c1: Object.fromEntries(Object.keys(PERTURBATIONS).map((p) => [p, { v1: pick("v1", p).pass_rate_c1, v2: pick("v2", p).pass_rate_c1 }])),
    development_note: "The homophone and contraction perturbations use the same tables as v2 normalisation, so v2 handles them by construction.",
    holdout: { cases: cases.length, accept_cases: cases.filter((c) => c.expect === "accept").length, reject_cases: cases.filter((c) => c.expect === "reject").length,
      v1_false_accept_rate: rate("v1", "reject"), v2_false_accept_rate: rate("v2", "reject"),
      v1_false_reject_rate: rate("v1", "accept"), v2_false_reject_rate: rate("v2", "accept"),
      all: holdoutSummary[0], note: "Author-constructed and frozen before v2 was run on it; labels are one annotator's judgement of whether a teacher should accept the attempt." },
  };
  return { summary, perSentence, sweep, cases, holdoutSummary, findings };
}

function figure(result) {
  const rows = result.summary;
  const W = 760, left = 230, right = 120, top = 66, rowH = 30, H = top + rows.length * rowH + 56;
  const x = (v) => left + v / 100 * (W - left - right);
  const body = [L.text(20, 28, "Pronunciation score under synthetic transcript edits (60 sentences)", "h"),
    L.text(20, 46, "Bar: min–max across sentences · dot: mean · confidence 1.0 (filled) and 0.6 (open)", "s mut")];
  [0, 20, 40, 60, 80, 100].forEach((v) => {
    body.push(L.line(x(v), top - 8, x(v), top + rows.length * rowH, v === 60 ? "#b5532f" : "#d2ddd9", v === 60 ? 1.5 : 1, v === 60 ? "5 4" : null));
    body.push(L.text(x(v), top + rows.length * rowH + 16, String(v), "s mut", "middle"));
  });
  body.push(L.text(x(60) + 4, top - 12, "pass mark 60", "s"));
  body.push(L.text(W - right + 12, top - 12, "pass rate (c=1)", "s mut"));
  rows.forEach((r, i) => {
    const y = top + i * rowH + 12;
    body.push(L.text(left - 10, y + 4, r.perturbation + " (n=" + r.n_sentences + ")", "s", "end"));
    body.push(L.rect(x(r.min_c1), y - 4, Math.max(2, x(r.max_c1) - x(r.min_c1)), 8, L.PALETTE[0], " opacity=\"0.35\""));
    body.push(L.circle(x(r.mean_c1), y, 4.5, L.PALETTE[0]));
    body.push(L.circle(x(r.mean_c06), y, 4.5, "#ffffff", " stroke=\"" + L.PALETTE[3] + "\" stroke-width=\"2\""));
    body.push(L.text(W - right + 12, y + 4, (r.pass_rate_c1 * 100).toFixed(0) + "%", "s"));
  });
  body.push(L.text((left + W - right) / 2, H - 14, "score", "s mut", "middle"));
  return L.svgDoc(W, H, "Score sensitivity to transcript edits", body);
}

// v1 against v2: one row per perturbation, mean and range at confidence 1.0, pass rate on the right.
function figureCompare(v2) {
  const names = Object.keys(PERTURBATIONS);
  const W = 760, left = 230, right = 130, top = 74, rowH = 34, H = top + names.length * rowH + 60;
  const x = (v) => left + v / 100 * (W - left - right);
  const body = [L.text(20, 28, "Pronunciation score v1 and v2 under synthetic transcript edits (60 sentences)", "h"),
    L.text(20, 46, "Confidence 1.0 · bar: min–max across sentences · dot: mean · grey = v1, green = v2", "s mut")];
  [0, 20, 40, 60, 80, 100].forEach((v) => {
    body.push(L.line(x(v), top - 8, x(v), top + names.length * rowH, v === 60 ? "#b5532f" : "#d2ddd9", v === 60 ? 1.5 : 1, v === 60 ? "5 4" : null));
    body.push(L.text(x(v), top + names.length * rowH + 16, String(v), "s mut", "middle"));
  });
  body.push(L.text(x(60) + 4, top - 12, "pass mark 60", "s"));
  body.push(L.text(W - right + 10, top - 12, "pass rate v1 → v2", "s mut"));
  names.forEach((n, i) => {
    const y = top + i * rowH + 10;
    const a = v2.summary.find((r) => r.version === "v1" && r.perturbation === n), b = v2.summary.find((r) => r.version === "v2" && r.perturbation === n);
    body.push(L.text(left - 10, y + 8, n + " (n=" + a.n_sentences + ")", "s", "end"));
    [[a, L.PALETTE[2], 0], [b, L.PALETTE[0], 11]].forEach(([r, color, dy]) => {
      body.push(L.rect(x(r.min_c1), y + dy - 3, Math.max(2, x(r.max_c1) - x(r.min_c1)), 6, color, " opacity=\"0.35\""));
      body.push(L.circle(x(r.mean_c1), y + dy, 4, color));
    });
    body.push(L.text(W - right + 10, y + 9, (a.pass_rate_c1 * 100).toFixed(0) + "% → " + (b.pass_rate_c1 * 100).toFixed(0) + "%", "s"));
  });
  body.push(L.text((left + W - right) / 2, H - 16, "score", "s mut", "middle"));
  return L.svgDoc(W, H, "Score sensitivity to transcript edits, v1 and v2", body);
}

module.exports = { run, runV2, figure, figureCompare, exactMcNemar, PERTURBATIONS, HOMOPHONES, CONTRACTIONS };
