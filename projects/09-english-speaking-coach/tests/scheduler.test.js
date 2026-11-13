"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const T = require("../src/core/scheduler.js");
const SEED = require("../src/data/seed_items.json");
const ITEMS = SEED.map((it, i) => Object.assign({ item_id: i + 1 }, it));

test("date arithmetic crosses month, year and leap-day boundaries in UTC", () => {
  assert.equal(T.addDaysIso("2026-12-31", 1), "2027-01-01");
  assert.equal(T.addDaysIso("2028-02-28", 1), "2028-02-29");
  assert.equal(T.addDaysIso("2027-02-28", 1), "2027-03-01");
  assert.equal(T.addDaysIso("2026-03-29", 30), "2026-04-28");
  assert.equal(T.addDaysIso("2026-11-12", -7), "2026-11-05");
  assert.equal(T.daysBetween("2026-11-12", "2027-01-01"), 50);
  assert.throws(() => T.addDaysIso("12/11/2026", 1));
});

test("a pass moves up one stage; the first pass therefore schedules 3 days later", () => {
  const p = T.nextProgress(null, 60, "2026-11-12");
  assert.deepEqual(p, { times: 1, last_score: 60, stage: 1, next_review: "2026-11-15" });
});

test("score 59 is a fail and resets to stage 0 (1 day); 60 is the pass boundary", () => {
  const old = { times: 3, stage: 3 };
  assert.deepEqual(T.nextProgress(old, 59, "2026-11-12"), { times: 4, last_score: 59, stage: 0, next_review: "2026-11-13" });
  assert.equal(T.nextProgress(old, 60, "2026-11-12").stage, 4);
});

test("consecutive passes follow the intervals and stay capped at 30 days", () => {
  let p = null, day = "2026-01-01";
  const gaps = [];
  for (let i = 0; i < 7; i++) {
    p = T.nextProgress(p, 95, day);
    gaps.push(T.daysBetween(day, p.next_review));
    day = p.next_review;
  }
  assert.deepEqual(gaps, [3, 7, 15, 30, 30, 30, 30]);
  assert.equal(p.stage, 4);
  assert.equal(p.times, 7);
});

test("intervals and pass mark are configurable for simulation", () => {
  const cfg = { intervals: [2, 4], passScore: 80 };
  assert.equal(T.nextProgress(null, 79, "2026-01-01", cfg).next_review, "2026-01-03");
  assert.equal(T.nextProgress({ times: 1, stage: 1 }, 80, "2026-01-01", cfg).next_review, "2026-01-05");
});

test("recordPractice appends to the log and updates progress", () => {
  const db = { progress: {}, log: [] };
  T.recordPractice(db, 4, 45, "2026-11-12");
  T.recordPractice(db, 4, 90, "2026-11-13");
  assert.equal(db.log.length, 2);
  assert.deepEqual(db.progress[4], { times: 2, last_score: 90, stage: 1, next_review: "2026-11-16" });
});

test("memory context: due items by date then score, plus three weakest overall", () => {
  const db = { progress: {
    1: { times: 1, last_score: 80, stage: 1, next_review: "2026-11-10" },
    2: { times: 1, last_score: 40, stage: 0, next_review: "2026-11-12" },
    3: { times: 1, last_score: 30, stage: 0, next_review: "2026-11-10" },
    4: { times: 1, last_score: 95, stage: 2, next_review: "2026-11-20" },
    5: { times: 1, last_score: 30, stage: 0, next_review: "2026-11-13" },
  }, log: [] };
  const ctx = T.memoryContext(db, ITEMS, "2026-11-12");
  assert.deepEqual(ctx.due_today.map((r) => r.item_id), [3, 1, 2]);
  assert.deepEqual(ctx.weakest.map((r) => r.item_id), [3, 5, 2]);
});

test("pickPracticeItem prefers unseen items and is deterministic with an injected RNG", () => {
  const db = { progress: {}, log: [] };
  const first = T.pickPracticeItem(db, ITEMS, "travel", () => 0);
  assert.equal(first.text, ITEMS.filter((it) => it.topic === "travel")[0].text);
  ITEMS.filter((it) => it.topic === "travel").forEach((it, i) => {
    db.progress[it.item_id] = { times: 1, last_score: 70, stage: 1, next_review: T.addDaysIso("2026-11-01", i) };
  });
  const due = T.pickPracticeItem(db, ITEMS, "travel", () => 0.99);
  const earliest = ITEMS.filter((it) => it.topic === "travel").slice(0, 3).map((it) => it.text);
  assert.ok(earliest.includes(due.text));
  assert.deepEqual(T.pickPracticeItem(db, ITEMS, "nonexistent", () => 0), { found: false, message: "词库里没有符合条件的词。" });
});

test("history counts practice within the window and sorts by frequency", () => {
  const db = { progress: {}, log: [
    { item_id: 1, score: 50, date: "2026-11-01" }, { item_id: 2, score: 70, date: "2026-11-10" },
    { item_id: 2, score: 90, date: "2026-11-11" }, { item_id: 1, score: 65, date: "2026-11-12" },
  ] };
  const h = T.queryHistory(db, ITEMS, 7, "2026-11-12");
  assert.equal(h.practice_count, 3);
  assert.deepEqual(h.words.map((w) => [w.text, w.times, w.best_score]), [[ITEMS[1].text, 2, 90], [ITEMS[0].text, 1, 65]]);
  assert.equal(T.queryHistory(db, ITEMS, "junk", "2026-11-12").days, 7);
});

// ---------- v2 planner ----------
test("v2 priority: overdue and weak items first; not-due items rank below every due item", () => {
  const db = { progress: {
    1: { times: 1, last_score: 80, stage: 1, next_review: "2026-11-09" },   // 3 days over a 3-day interval
    2: { times: 1, last_score: 40, stage: 0, next_review: "2026-11-12" },   // due today, weak
    3: { times: 1, last_score: 20, stage: 2, next_review: "2026-11-13" },   // very weak, due tomorrow
    4: { times: 1, last_score: 95, stage: 3, next_review: "2026-11-27" },
  }, log: [] };
  const rows = T.priorityRows(db, ITEMS, "2026-11-12");
  assert.deepEqual(rows.map((r) => r.item_id), [1, 2, 3, 4]);
  assert.deepEqual(rows.map((r) => r.priority), [2.2, 1.6, 0.6571, -0.95]);
  const plan = T.planLessonV2(db, ITEMS, "2026-11-12", { topic: "cafe", n: 5 });
  assert.deepEqual(plan.reasons.due, [1, 2]);
  assert.equal(plan.reasons.fresh.length, 3);
  assert.deepEqual(plan.reasons.early, []);
  const tight = T.planLessonV2(db, ITEMS, "2026-11-12", { topic: "nonexistent", n: 4 });
  assert.deepEqual(tight.ids, [1, 2, 3, 4], "with nothing new to learn, not-due items fill the lesson by priority");
});
