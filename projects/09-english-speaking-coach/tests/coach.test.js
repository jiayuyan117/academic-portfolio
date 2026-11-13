"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const C = require("../src/core/coach.js");
const { createTrace } = require("../src/core/trace.js");
const SEED = require("../src/data/seed_items.json");
const EXPR = require("../src/data/expressions.json");

const HOUR = 3600 * 1000;
function makeCoach(extra) {
  const clock = { t: Date.UTC(2026, 10, 12, 9, 0, 0) };
  const saves = [];
  const coach = C.createCoach(Object.assign({
    items: SEED, expressions: EXPR, rng: () => 0,
    nowMs: () => clock.t, today: () => new Date(clock.t).toISOString().slice(0, 10),
    save: (db) => saves.push(JSON.stringify(db)),
  }, extra || {}));
  return { coach, clock, saves };
}
function returningUser(extra) {
  const h = makeCoach(extra);
  h.coach.db.user = { level: "PET", topics: ["cafe"], created: "2026-11-01" };
  return h;
}
const currentWord = (coach) => { const s = coach.db.session.state; return s.lesson_plan.words[s.word_index]; };
function learnAll(coach, transcript) {
  let r;
  for (let i = 0; i < 5; i++) r = coach.sessionResume(transcript(currentWord(coach)));
  return r;
}

test("new user: level, topic and trial lesson lead into the daily route", () => {
  const { coach } = makeCoach();
  let r = coach.startSession();
  assert.equal(r.node, "setup_level");
  assert.deepEqual(r.data.choices, C.LEVELS);
  r = coach.sessionResume("PET");
  assert.equal(r.node, "choose_topic");
  r = coach.sessionResume("travel");
  assert.equal(r.node, "trial_lesson");
  assert.equal(r.data.kind, "speak");
  r = coach.sessionResume(r.data.card.example);
  assert.equal(r.node, "learn_words");
  assert.deepEqual(r.data.transitions.map((t) => t.to), ["daily_start", "plan_lesson", "learn_words"]);
  assert.deepEqual(coach.db.user.topics, ["travel"]);
  const plan = coach.db.session.state.lesson_plan;
  assert.equal(plan.words.length, 5);
  for (const w of plan.words) assert.equal(coach.items[w.item_id - 1].topic, "travel");
  assert.equal(r.data.said[0], "试课得分 100。设置完成，进入每日训练！");
});

test("unsure level routes through the placement test; two correct answers give PET", () => {
  const { coach } = makeCoach();
  coach.startSession();
  let r = coach.sessionResume(C.UNSURE);
  assert.equal(r.node, "placement_test");
  r = coach.sessionResume(C.PLACEMENT[0].answer);
  r = coach.sessionResume("wrong");
  r = coach.sessionResume(C.PLACEMENT[2].answer);
  assert.equal(r.node, "choose_topic");
  assert.equal(coach.db.session.state.level, "PET");
});

test("invalid choices keep the user on the same node", () => {
  const { coach } = makeCoach();
  coach.startSession();
  assert.equal(coach.sessionResume("C2").node, "setup_level");
  coach.sessionResume("KET");
  assert.equal(coach.sessionResume("museum").node, "choose_topic");
});

test("conversation below 60 takes the back edge: same plan, progress cleared, nothing recorded", () => {
  const { coach } = returningUser();
  coach.startSession();
  const before = coach.db.session.state.lesson_plan;
  learnAll(coach, (w) => w.example);
  assert.equal(coach.db.session.state.current_node, "conversation");
  coach.sessionResume("今天天气不错");
  coach.sessionResume("hello there");
  const r = coach.sessionResume("nice to meet you");
  // usage 0/5, mean word score 100: round(100 * 0.4) = 40 < 60
  assert.equal(r.node, "learn_words");
  assert.ok(r.data.transitions.some((t) => t.from === "conversation" && t.to === "learn_words"));
  const s = coach.db.session.state;
  assert.deepEqual(s.lesson_plan, before);
  assert.equal(s.word_index, 0);
  assert.deepEqual(s.word_scores, []);
  assert.equal(s.turn, 0);
  assert.equal(s.score, null);
  assert.deepEqual(coach.db.progress, {});
  assert.equal(coach.db.convs.length, 3);
});

test("conversation at or above 60 reaches the summary and records each word once", () => {
  const { coach } = returningUser();
  coach.startSession();
  learnAll(coach, (w) => w.example);
  const words = coach.db.session.state.lesson_plan.words;
  coach.sessionResume(words[0].example + " " + words[1].example);
  coach.sessionResume(words[2].example);
  const r = coach.sessionResume("no thanks");
  // usage 3/5, mean 100: round(100 * (0.6 * 0.6 + 0.4)) = 76
  assert.equal(r.node, "summary");
  assert.equal(r.data.summary.conversation_score, 76);
  assert.equal(Object.keys(coach.db.progress).length, 5);
  assert.equal(coach.db.log.length, 5);
  for (const w of words) assert.equal(coach.db.progress[w.item_id].next_review, "2026-11-15");
  coach.sessionResume(null);
  assert.equal(coach.db.log.length, 5, "re-entering the summary must not record twice");
});

test("interrupted lesson resumes at the saved word within 24 hours", () => {
  const { coach, clock } = returningUser();
  coach.startSession();
  coach.sessionResume(currentWord(coach).example);
  coach.sessionResume("wrong words entirely");
  const third = currentWord(coach);
  clock.t += 23 * HOUR;
  const r = coach.startSession();
  assert.equal(r.resume, true);
  assert.equal(r.message, "上次练到学新词，继续吗");
  assert.equal(r.data.overview.word_index, 2);
  assert.equal(r.data.card.text, third.text);
  assert.equal(coach.db.session.state.word_scores.length, 2);
  coach.sessionResume(third.example);
  assert.equal(coach.db.session.state.word_scores[2].item_id, third.item_id);
});

test("a session older than 24 hours is discarded and today's lesson is planned again", () => {
  const { coach, clock } = returningUser();
  coach.startSession();
  coach.sessionResume(currentWord(coach).example);
  clock.t += 25 * HOUR;
  const r = coach.startSession();
  assert.equal(r.resume, false);
  assert.equal(r.message, C.EXPIRED_MESSAGE);
  assert.equal(r.node, "learn_words");
  assert.equal(coach.db.session.state.word_index, 0);
  assert.equal(coach.db.session.state.date, "2026-11-13");
});

test("an unstarted lesson is not offered as a resume; a finished one starts fresh", () => {
  const { coach } = returningUser();
  coach.startSession();
  assert.equal(coach.startSession().resume, false);
  coach.db.session.state.done = true;
  const r = coach.startSession();
  assert.equal(r.resume, false);
  assert.equal(r.message, undefined);
});

test("an unknown saved node restarts from onboarding", () => {
  const { coach } = returningUser();
  coach.db.session = { state: Object.assign(coach.newState(), { current_node: "deleted_node" }), updated_at: Date.UTC(2026, 10, 12, 8) };
  const r = coach.startSession();
  assert.equal(r.node, "learn_words");
  assert.equal(r.data.transitions[0].from, "onboarding_start");
});

test("the hop limit stops a configuration that would loop forever", () => {
  const { coach } = returningUser({ config: { wordsPerLesson: 0, convTurns: 0 } });
  assert.throws(() => coach.startSession(), /超过 50 跳/);
});

test("v1 plan prefers due and weakest items, then fresh items within the level", () => {
  const { coach } = returningUser({ config: { planner: "v1" } });
  coach.db.progress = { 30: { times: 1, last_score: 40, stage: 0, next_review: "2026-11-12" },
    31: { times: 1, last_score: 90, stage: 2, next_review: "2026-11-30" } };
  coach.startSession();
  const plan = coach.db.session.state.lesson_plan;
  assert.deepEqual(plan.words.slice(0, 2).map((w) => w.item_id), [30, 31]);
  assert.deepEqual(plan.reasons.due, [30]);
  assert.equal(plan.words.length, 5);
});

test("v2 plan takes due items by priority, then fresh items, and leaves a strong not-due item out", () => {
  const { coach } = returningUser();
  coach.db.progress = { 30: { times: 1, last_score: 40, stage: 0, next_review: "2026-11-12" },
    31: { times: 1, last_score: 90, stage: 2, next_review: "2026-11-30" },
    32: { times: 2, last_score: 70, stage: 1, next_review: "2026-11-09" } };
  coach.startSession();
  const plan = coach.db.session.state.lesson_plan;
  assert.equal(plan.planner, "v2");
  // 32: 1 + min(1, 3/3) + 0.3 = 2.3; 30: 1 + 0 + 0.6 = 1.6
  assert.deepEqual(plan.reasons.due, [32, 30]);
  assert.deepEqual(plan.words.slice(0, 2).map((w) => w.item_id), [32, 30]);
  assert.equal(plan.words.length, 5);
  assert.ok(!plan.words.some((w) => w.item_id === 31));
  assert.deepEqual(plan.reasons.early, []);
  for (const id of plan.reasons.fresh) assert.equal(coach.items[id - 1].topic, "cafe");
});

test("v2 plan rolls over to other topics once the chosen topic is used up, then fills with early reviews", () => {
  const { coach } = returningUser();
  coach.items.filter((it) => it.topic === "cafe").forEach((it, i) => {
    coach.db.progress[it.item_id] = { times: 1, last_score: 50 + i, stage: 1, next_review: "2026-11-20" };
  });
  coach.startSession();
  const plan = coach.db.session.state.lesson_plan;
  assert.equal(plan.words.length, 5);
  assert.ok(plan.words.every((w) => coach.items[w.item_id - 1].topic !== "cafe"));
  const { coach: c2 } = returningUser({ config: { topicRollover: false } });
  c2.items.filter((it) => it.topic === "cafe").forEach((it, i) => {
    c2.db.progress[it.item_id] = { times: 1, last_score: 50 + i, stage: 1, next_review: "2026-11-20" };
  });
  c2.startSession();
  const p2 = c2.db.session.state.lesson_plan;
  assert.equal(p2.words.length, 5);
  assert.deepEqual(p2.reasons.early, p2.words.map((w) => w.item_id));
  assert.equal(p2.reasons.early[0], c2.items.find((it) => it.topic === "cafe").item_id, "weakest early review first");
});

test("engine switch: v2 by default, v1 reproduces the course score and retrieval", () => {
  const v2 = returningUser().coach, v1 = returningUser({ config: { scoring: "v1", retrieval: "v1", planner: "v1" } }).coach;
  assert.deepEqual(v2.engines, { scoring: "v2", retrieval: "v2", planner: "v2" });
  const a = v2.tools.pronounce_score("I'd like a latte, please.", "I would like a latte please", 0.95);
  const b = v1.tools.pronounce_score("I'd like a latte, please.", "I would like a latte please", 0.95);
  assert.equal(b.score, 79);
  assert.equal(a.score, 98);
  assert.equal(a.breakdown.v1_score, 79);
  assert.equal(JSON.parse(v2.tools.find_expressions("怎么预约看牙医")).found, false);
  assert.equal(JSON.parse(v1.tools.find_expressions("怎么叫出租车去机场")).found, true, "v1 false answer kept for comparison");
});

test("graph specification exposes the back edge and the trace records transitions", () => {
  const trace = createTrace(() => 0);
  const { coach } = returningUser({ trace });
  coach.startSession();
  const spec = coach.graphSpec();
  assert.ok(spec.edges.some((e) => e.src === "conversation" && e.dst === "learn_words" && /back edge/.test(e.condition)));
  const exported = JSON.parse(trace.exportJSON({ test: true }));
  assert.equal(exported.schema, "english-coach-trace/1");
  assert.deepEqual(exported.events.filter((e) => e.kind === "transition").map((e) => e.to),
    ["daily_start", "plan_lesson", "learn_words"]);
  assert.equal(exported.events.at(-1).kind, "wait");
});

test("resetDB clears data in place so existing references stay valid", () => {
  const { coach } = returningUser();
  const ref = coach.db;
  coach.startSession();
  coach.resetDB();
  assert.equal(ref, coach.db);
  assert.deepEqual(ref, C.blankDB());
});

test("tools return the course result shapes", () => {
  const { coach } = returningUser();
  assert.equal(coach.tools.query_word("latte")[0].text, "latte");
  assert.deepEqual(coach.tools.query_word(""), []);
  assert.equal(JSON.parse(coach.tools.find_expressions("量子力学")).found, false);
  assert.equal(JSON.parse(coach.tools.recall_conversations("旅行")).found, false);
  assert.equal(coach.tools.pick_practice_item("cafe").text, "latte");
  assert.equal(coach.tools.query_my_history(7).practice_count, 0);
});
