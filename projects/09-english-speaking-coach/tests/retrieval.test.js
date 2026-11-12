"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const R = require("../src/core/retrieval.js");
const EXPR = require("../src/data/expressions.json");

test("tokens: Chinese character bigrams, single characters kept, English words longer than two letters", () => {
  assert.deepEqual(R.tokens("点咖啡"), { "点咖": 1, "咖啡": 1 });
  assert.deepEqual(R.tokens("茶"), { "茶": 1 });
  assert.deepEqual(R.tokens("I'd like a LATTE to go"), { "i'd": 1, like: 1, latte: 1 });
  assert.deepEqual(R.tokens(null), {});
});

test("cosine is symmetric, bounded and zero for empty or disjoint vectors", () => {
  const a = R.tokens("咖啡 点单"), b = R.tokens("咖啡店 点单 拿铁");
  assert.ok(Math.abs(R.cosine(a, b) - R.cosine(b, a)) < 1e-12);
  assert.ok(R.cosine(a, b) > 0 && R.cosine(a, b) <= 1);
  assert.equal(R.cosine(a, {}), 0);
  assert.equal(R.cosine(R.tokens("refund"), R.tokens("咖啡")), 0);
  assert.ok(Math.abs(R.cosine(a, a) - 1) < 1e-12);
});

test("query expansion appends synonym, topic and English-hint entries", () => {
  assert.equal(R.expandQuery("怎么点咖啡"), "怎么点咖啡 咖啡 点单 拿铁 coffee latte cafe");
  assert.deepEqual(R.expansionTriggers("旅行时怎么问路"), ["问路", "旅行"]);
  assert.deepEqual(R.expansionTriggers("看牙医"), []);
});

test("app ranking: a coffee-ordering query returns cafe expressions first", () => {
  const hits = R.searchExpressions(EXPR, "咖啡店点单怎么说", "cafe", 3);
  assert.equal(hits.length, 3);
  for (const h of hits) assert.equal(h.topic, "cafe");
  assert.ok(hits[0].similarity >= R.SIM_THRESHOLD);
  for (let i = 1; i < hits.length; i++) assert.ok(hits[i - 1].similarity >= hits[i].similarity);
});

test("topic bonus adds 0.04 to raw cosine before the square-root display transform", () => {
  const without = R.searchExpressions(EXPR, "退款", null, 42).find((h) => h.text === "Could I get a refund?");
  const withTopic = R.searchExpressions(EXPR, "退款", "shopping", 42).find((h) => h.text === "Could I get a refund?");
  const raw = Math.pow(without.similarity, 2);
  assert.ok(withTopic.similarity > without.similarity);
  assert.ok(Math.abs(withTopic.similarity - R.displaySimilarity(raw + 0.04)) <= 0.011);
});

test("ties in rounded similarity keep corpus order (stable sort)", () => {
  const hits = R.searchExpressions(EXPR, "zzzz", null, 42);
  assert.deepEqual(hits.map((h) => h.index), EXPR.map((_, i) => i));
  assert.ok(hits.every((h) => h.similarity === 0));
});

test("findExpressions abstains below the threshold and answers above it", () => {
  assert.deepEqual(R.findExpressions(EXPR, "量子力学", null), { found: false, message: "没有找到相关的表达。" });
  const r = R.findExpressions(EXPR, "怎么问路去车站", "travel");
  assert.equal(r.found, true);
  assert.equal(r.hits[0].text, "Excuse me, how do I get to the station?");
});

test("conversation recall filters by its own threshold and reaches English history from Chinese", () => {
  const convs = [
    { user: "I want to travel to Guangzhou Tower next weekend.", coach: "Sounds fun!", date: "2026-11-01" },
    { user: "I'd like a latte, please.", coach: "Hot or iced?", date: "2026-11-02" },
  ];
  const hits = R.searchConversations(convs, "旅行", 3);
  assert.equal(hits.length, 1);
  assert.equal(hits[0].date, "2026-11-01");
  assert.deepEqual(R.searchConversations(convs, "量子力学", 3), []);
  assert.deepEqual(R.searchConversations([], "旅行", 3), []);
});

test("guessTopic routes Chinese and English cues", () => {
  assert.equal(R.guessTopic("拿铁怎么说"), "cafe");
  assert.equal(R.guessTopic("I need a refund at the shop"), null);
  assert.equal(R.guessTopic("退款"), "shopping");
  assert.equal(R.guessTopic("机场在哪"), "travel");
});
