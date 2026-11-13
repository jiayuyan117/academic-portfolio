// Pronunciation scoring: word-level comparison of a target sentence with an
// ASR transcript. Pure functions; the same file runs in Node and the browser.
(function (root, name, deps, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory.apply(null, deps.map((d) => require("./" + d + ".js")));
  } else {
    root.CoachCore = root.CoachCore || {};
    root.CoachCore[name] = factory.apply(null, deps.map((d) => root.CoachCore[d]));
  }
})(typeof globalThis !== "undefined" ? globalThis : this, "scoring", [], function () {
  "use strict";
  const FAIL = "工具调用失败：";
  const TEXT_WEIGHT = 0.7, CONFIDENCE_WEIGHT = 0.3;

  // Lowercase, replace punctuation except apostrophes with spaces, split on whitespace.
  function normalize(text) {
    return String(text == null ? "" : text).toLowerCase().replace(/[^\w\s']/g, " ").split(/\s+/).filter(Boolean);
  }

  // Minimal port of Python difflib.SequenceMatcher (no junk heuristic; inputs are short).
  // Returns the longest common block; ties resolve to the earliest start in a, then in b.
  function longestMatch(a, b, alo, ahi, blo, bhi) {
    let bi = alo, bj = blo, bk = 0, prev = {};
    for (let i = alo; i < ahi; i++) {
      const cur = {};
      for (let j = blo; j < bhi; j++) {
        if (a[i] === b[j]) {
          const k = (prev[j - 1] || 0) + 1;
          cur[j] = k;
          if (k > bk) { bi = i - k + 1; bj = j - k + 1; bk = k; }
        }
      }
      prev = cur;
    }
    return [bi, bj, bk];
  }
  function matchingBlocks(a, b) {
    const queue = [[0, a.length, 0, b.length]], out = [];
    while (queue.length) {
      const [alo, ahi, blo, bhi] = queue.pop();
      const [i, j, k] = longestMatch(a, b, alo, ahi, blo, bhi);
      if (k) {
        out.push([i, j, k]);
        if (alo < i && blo < j) queue.push([alo, i, blo, j]);
        if (i + k < ahi && j + k < bhi) queue.push([i + k, ahi, j + k, bhi]);
      }
    }
    return out.sort((x, y) => x[0] - y[0] || x[1] - y[1]);
  }
  function seqRatio(a, b) {
    const total = a.length + b.length;
    return total ? 2 * matchingBlocks(a, b).reduce((s, m) => s + m[2], 0) / total : 1;
  }
  // Target words that are not part of any matching block.
  function missedWords(want, got) {
    const missed = [];
    let i = 0;
    for (const [ai, , k] of matchingBlocks(want, got).concat([[want.length, got.length, 0]])) {
      for (let x = i; x < ai; x++) missed.push(want[x]);
      i = ai + k;
    }
    return missed;
  }

  // Unknown or non-numeric confidence is treated as 1.0 (the course default);
  // numeric values are clamped to [0, 1].
  function clampConfidence(confidence) {
    if (confidence == null || confidence === "") return 1;
    const c = Number(confidence);
    if (!Number.isFinite(c)) return 1;
    return Math.max(0, Math.min(1, c));
  }

  // score = round(100 * (0.7 * word-sequence similarity + 0.3 * confidence))
  function pronounceScore(target, heard, confidence) {
    const want = normalize(target), got = normalize(heard);
    if (!want.length) return FAIL + "目标句子为空";
    const c = clampConfidence(confidence);
    const ratio = seqRatio(want, got);
    const score = Math.round(100 * (TEXT_WEIGHT * ratio + CONFIDENCE_WEIGHT * c));
    return { score, missed: missedWords(want, got), heard: heard == null ? "" : String(heard),
      breakdown: { word_similarity: Math.round(ratio * 10000) / 10000, confidence: c,
        text_points: Math.round(1000 * TEXT_WEIGHT * ratio) / 10, confidence_points: Math.round(1000 * CONFIDENCE_WEIGHT * c) / 10 } };
  }

  // A lesson word counts as "used" when its normalized phrase appears as whole words.
  function containsPhrase(normalizedText, phrase) {
    const needle = normalize(phrase).join(" ");
    return needle.length > 0 && (" " + normalizedText + " ").indexOf(" " + needle + " ") >= 0;
  }
  // Conversation score = round(100 * (0.6 * share of lesson words used + 0.4 * mean word score / 100)).
  function conversationScore(words, convLog, wordScores) {
    const said = (convLog || []).map((t) => normalize(t.user).join(" ")).join(" ");
    const used = (words || []).filter((w) => containsPhrase(said, w.text)).length;
    const usage = words && words.length ? used / words.length : 0;
    const scores = (wordScores || []).map((s) => s.score);
    const avg = scores.length ? scores.reduce((a, b) => a + b, 0) / scores.length : 0;
    return Math.round(100 * (0.6 * usage + 0.4 * avg / 100));
  }

  // ===================== v2 =====================
  // score = round(100 * word_similarity * coverage * (0.7 + 0.3 * confidence)), on v2-normalised words.
  //  - coverage = share of target words found in the matching blocks, so a half sentence cannot pass;
  //  - confidence scales the text score instead of adding 30 points, so an empty transcript scores 0;
  //  - normalisation expands contractions, writes digits as words, canonicalises a fixed homophone
  //    table and drops fillers, applied identically to target and transcript; each rule used is reported.
  const FILLERS = ["uh", "um", "er", "erm", "ah", "hmm", "mm", "uhm"];
  const WHOLE_CONTRACTIONS = { "can't": "can not", cannot: "can not", "won't": "will not", "shan't": "shall not",
    "let's": "let us", "i'm": "i am", "ain't": "is not" };
  const SUFFIXES = { re: "are", ll: "will", ve: "have", m: "am", d: "would" };
  const IS_PRONOUNS = ["it", "that", "what", "there", "here", "he", "she", "how", "where", "who", "when", "why", "this"];
  // Same 26 pairs as the development perturbation table (eval/scoring_eval.js); the first word is canonical.
  const HOMOPHONE_GROUPS = [["to", "two", "too"], ["for", "four"], ["here", "hear"], ["by", "buy", "bye"], ["no", "know"],
    ["one", "won"], ["right", "write"], ["see", "sea"], ["meet", "meat"], ["week", "weak"], ["our", "hour"], ["new", "knew"],
    ["some", "sum"], ["way", "weigh"], ["would", "wood"], ["there", "their"], ["i", "eye"], ["be", "bee"], ["sale", "sail"],
    ["fare", "fair"], ["tea", "tee"], ["flour", "flower"], ["whole", "hole"], ["piece", "peace"], ["plain", "plane"]];
  const CANON = {};
  HOMOPHONE_GROUPS.forEach((g) => g.forEach((w) => { CANON[w] = g[0]; }));
  const ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
    "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"];
  const TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"];
  function numberWords(n) {
    if (n < 20) return ONES[n];
    if (n < 100) return TENS[Math.floor(n / 10)] + (n % 10 ? " " + ONES[n % 10] : "");
    return ONES[Math.floor(n / 100)] + " hundred" + (n % 100 ? " " + numberWords(n % 100) : "");
  }
  function expandContraction(w) {
    if (WHOLE_CONTRACTIONS[w]) return WHOLE_CONTRACTIONS[w];
    let m = /^(.+)n't$/.exec(w);
    if (m) return m[1] + " not";
    m = /^(.+)'(re|ll|ve|m|d)$/.exec(w);
    if (m) return m[1] + " " + SUFFIXES[m[2]];
    m = /^(.+)'s$/.exec(w);
    if (m && IS_PRONOUNS.indexOf(m[1]) >= 0) return m[1] + " is";
    return null;
  }
  // Returns { words, notes }; notes list each rule that changed a token ("contraction", "number", "homophone", "filler").
  function normalizeV2(text) {
    const notes = [], seen = {};
    const note = (rule, from, to) => { const k = rule + ":" + from; if (!seen[k]) { seen[k] = 1; notes.push({ rule, from, to }); } };
    const out = [];
    for (const raw of normalize(text)) {
      const w0 = raw.replace(/^'+|'+$/g, "");
      if (!w0) continue;
      let parts = [w0];
      const ex = expandContraction(w0);
      if (ex) { note("contraction", w0, ex); parts = ex.split(" "); }
      for (let w of parts) {
        if (FILLERS.indexOf(w) >= 0) { note("filler", w, ""); continue; }
        if (/^\d+$/.test(w) && Number(w) < 1000) { const t = numberWords(Number(w)); note("number", w, t); out.push.apply(out, t.split(" ").map((x) => CANON[x] || x)); continue; }
        if (CANON[w] && CANON[w] !== w) { note("homophone", w, CANON[w]); w = CANON[w]; }
        out.push(w);
      }
    }
    return { words: out, notes };
  }
  function pronounceScoreV2(target, heard, confidence) {
    const t = normalizeV2(target), h = normalizeV2(heard);
    if (!t.words.length) return FAIL + "目标句子为空";
    const c = clampConfidence(confidence);
    const ratio = seqRatio(t.words, h.words);
    const missed = missedWords(t.words, h.words);
    const coverage = 1 - missed.length / t.words.length;
    const factor = TEXT_WEIGHT + CONFIDENCE_WEIGHT * c;
    const score = Math.round(100 * ratio * coverage * factor);
    const v1 = pronounceScore(target, heard, confidence);
    const r4 = (x) => Math.round(x * 10000) / 10000;
    return { score, missed, heard: heard == null ? "" : String(heard), version: "v2",
      breakdown: { word_similarity: r4(ratio), coverage: r4(coverage), confidence: c, confidence_factor: r4(factor),
        formula: "100 × similarity × coverage × (0.7 + 0.3 × confidence)", normalization: t.notes.concat(h.notes.filter((n) => !t.notes.some((m) => m.rule === n.rule && m.from === n.from))),
        v1_score: typeof v1 === "object" ? v1.score : null } };
  }
  const SCORERS = { v1: pronounceScore, v2: pronounceScoreV2 };

  return { FAIL, TEXT_WEIGHT, CONFIDENCE_WEIGHT, normalize, matchingBlocks, seqRatio, missedWords,
    clampConfidence, pronounceScore, containsPhrase, conversationScore,
    FILLERS, HOMOPHONE_GROUPS, numberWords, expandContraction, normalizeV2, pronounceScoreV2, SCORERS };
});
