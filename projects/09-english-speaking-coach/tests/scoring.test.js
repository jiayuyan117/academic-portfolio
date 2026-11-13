"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const S = require("../src/core/scoring.js");

const fixture = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "difflib_parity.json"), "utf8"));

test("word ratio and missed words match Python difflib on every fixture case", () => {
  assert.ok(fixture.cases.length >= 80);
  for (const c of fixture.cases) {
    const want = S.normalize(c.target), got = S.normalize(c.heard);
    assert.ok(Math.abs(S.seqRatio(want, got) - c.ratio) < 1e-12, c.target + " | " + c.heard);
    assert.deepEqual(S.missedWords(want, got), c.missed, c.target + " | " + c.heard);
  }
});

test("course acceptance example scores between 60 and 70 and reports the changed words", () => {
  const r = S.pronounceScore("I would like a latte please", "I want like a lot please", 0.6);
  // ratio = 2 * 4 matched words / 12 words; round(100 * (0.7 * 2/3 + 0.3 * 0.6)) = 65
  assert.equal(r.score, 65);
  assert.deepEqual(r.missed, ["would", "latte"]);
  assert.equal(r.breakdown.confidence, 0.6);
});

test("normalization ignores case and punctuation but keeps apostrophes", () => {
  assert.deepEqual(S.normalize("I'd like a LATTE, please!"), ["i'd", "like", "a", "latte", "please"]);
  assert.equal(S.pronounceScore("I'd like a latte, please.", "i'd like a latte please").score, 100);
});

test("score boundaries: empty target fails softly, empty transcript keeps only confidence points", () => {
  assert.equal(S.pronounceScore("", "hello"), S.FAIL + "目标句子为空");
  assert.equal(S.pronounceScore("   ...  ", "hello"), S.FAIL + "目标句子为空");
  assert.equal(S.pronounceScore("Take it easy.", "").score, 30);
  assert.equal(S.pronounceScore("Take it easy.", "", 0).score, 0);
  assert.equal(S.pronounceScore("Take it easy.", "take it easy", 0).score, 70);
  assert.deepEqual(S.pronounceScore("Take it easy.", null).missed, ["take", "it", "easy"]);
});

test("confidence is clamped; missing or non-numeric confidence counts as 1", () => {
  assert.equal(S.clampConfidence(undefined), 1);
  assert.equal(S.clampConfidence(""), 1);
  assert.equal(S.clampConfidence("abc"), 1);
  assert.equal(S.clampConfidence(NaN), 1);
  assert.equal(S.clampConfidence(-3), 0);
  assert.equal(S.clampConfidence(7), 1);
  assert.equal(S.clampConfidence("0.25"), 0.25);
  const r = S.pronounceScore("Take it easy.", "take it easy", "not a number");
  assert.equal(r.score, 100);
});

test("score is an integer in [0, 100] for adversarial inputs", () => {
  const inputs = ["", "a", "a a a a a a a a", "😀 ünïcödé", "x".repeat(500), "take take take it it easy"];
  for (const heard of inputs) {
    for (const c of [0, 0.37, 1]) {
      const r = S.pronounceScore("Take it easy.", heard, c);
      assert.ok(Number.isInteger(r.score) && r.score >= 0 && r.score <= 100, heard);
    }
  }
});

test("conversation score combines word usage (60%) and mean word score (40%)", () => {
  const words = [{ text: "latte" }, { text: "to go" }, { text: "menu" }, { text: "espresso" }];
  const log = [{ user: "I'd like a LATTE." }, { user: "Can I get it to go?" }];
  const scores = [{ score: 100 }, { score: 80 }, { score: 90 }, { score: 70 }];
  assert.equal(S.conversationScore(words, log, scores), Math.round(100 * (0.6 * 0.5 + 0.4 * 0.85)));
  assert.equal(S.conversationScore(words, [{ user: "togo lattes" }], scores), 34);
  assert.equal(S.conversationScore([], [], []), 0);
});

test("containsPhrase matches whole words only", () => {
  assert.ok(S.containsPhrase("can i get it to go", "to go"));
  assert.ok(!S.containsPhrase("lattes please", "latte"));
  assert.ok(!S.containsPhrase("anything", ""));
});

// ---------- v2 ----------
test("v2 normalisation: contractions, digits, homophones and fillers, each reported", () => {
  const n = S.normalizeV2("Um, I'd like 2 cups here; we can't wait, it's 21!");
  assert.deepEqual(n.words, ["i", "would", "like", "to", "cups", "here", "we", "can", "not", "wait", "it", "is", "twenty", "one"]);
  assert.deepEqual(n.notes.map((x) => x.rule), ["filler", "contraction", "number", "contraction", "contraction", "number"]);
  assert.equal(S.normalizeV2("hear").words[0], "here");
  assert.equal(S.normalizeV2("Zhang's").words[0], "zhang's", "possessive 's on a name is kept");
  assert.equal(S.numberWords(105), "one hundred five");
  assert.equal(S.normalizeV2("1000").words[0], "1000", "numbers from 1000 up are left as digits");
});

test("v2 score: coverage and confidence are multiplied, so partial and empty transcripts fail", () => {
  const t = "Could I have a late check-out?";
  assert.equal(S.pronounceScoreV2(t, t, 1).score, 100);
  assert.equal(S.pronounceScoreV2(t, t, 0).score, 70);
  assert.equal(S.pronounceScoreV2(t, "", 1).score, 0);
  const half = S.pronounceScoreV2(t, "could I have", 1);
  assert.equal(half.breakdown.coverage, 0.4286);
  assert.equal(half.score, 26);
  assert.equal(half.breakdown.v1_score, 72);
  assert.deepEqual(half.missed, ["a", "late", "check", "out"]);
  assert.ok(S.pronounceScoreV2(t, "could I have a check out", 1).score >= 60, "one dropped word in a 7-word sentence still passes");
});

test("v2 score: correct speech written differently is no longer penalised", () => {
  for (const [target, heard] of [["I'd like a latte, please.", "I would like a latte please"],
    ["One cappuccino with extra foam, please.", "1 cappuccino with extra foam please"],
    ["Is it far from here?", "is it far from hear"], ["Could we sit outside?", "um could we uh sit outside"]]) {
    const r = S.pronounceScoreV2(target, heard, 1);
    assert.equal(r.score, 100, heard);
    assert.ok(r.breakdown.normalization.length >= 1);
  }
  assert.ok(S.pronounceScoreV2("I have a reservation under Zhang.", "I have a reservation under jang", 1).score < 90, "names are not normalised");
});

test("v2 score keeps the v1 contract: bounded integer, failure string for an empty target", () => {
  assert.equal(S.pronounceScoreV2("", "x", 1), S.FAIL + "目标句子为空");
  for (const c of [-1, 0, 0.5, 1, 7, "abc", null]) {
    const r = S.pronounceScoreV2("Take it easy.", "take it", c);
    assert.ok(Number.isInteger(r.score) && r.score >= 0 && r.score <= 100);
  }
  assert.equal(S.SCORERS.v1, S.pronounceScore);
});
