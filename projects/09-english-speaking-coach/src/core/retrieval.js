// Offline expression retrieval: Chinese character bigrams + English words,
// term-frequency vectors and cosine similarity, with hand-written query expansion.
(function (root, name, deps, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory.apply(null, deps.map((d) => require("./" + d + ".js")));
  } else {
    root.CoachCore = root.CoachCore || {};
    root.CoachCore[name] = factory.apply(null, deps.map((d) => root.CoachCore[d]));
  }
})(typeof globalThis !== "undefined" ? globalThis : this, "retrieval", [], function () {
  "use strict";
  // Threshold applies to the displayed similarity sqrt(cosine), i.e. raw cosine >= 0.09.
  const SIM_THRESHOLD = 0.3;
  const RECALL_THRESHOLD = 0.25;
  const TOPIC_BONUS = 0.04;
  const TOPICS = ["cafe", "restaurant", "shopping", "travel", "smalltalk"];
  const TOPIC_CN = {
    cafe: "咖啡店 咖啡 点单 饮品", restaurant: "餐厅 吃饭 点菜 菜单 结账",
    shopping: "购物 买东西 商店 试穿 打折", travel: "旅行 旅游 出行 机场 酒店 问路",
    smalltalk: "闲聊 聊天 寒暄 打招呼 认识",
  };
  const SYN = {
    "点咖啡": "咖啡 点单 拿铁", "点单": "点单 想要 请给我", "问路": "怎么去 车站 地铁 远",
    "订房": "入住 酒店 预订", "结账": "账单 付款 买单 check bill", "打折": "折扣 on sale 优惠 预算",
    "试穿": "试穿 尺码 中码", "打包": "带走 to go", "退款": "退货 refund",
  };
  // Lets a Chinese question reach English conversation history.
  const EN_HINT = { "旅行": "travel trip flight hotel", "旅游": "travel trip", "咖啡": "coffee latte cafe",
    "购物": "shopping buy shirt", "周末": "weekend", "餐厅": "restaurant dinner food" };

  function tokens(s) {
    s = String(s == null ? "" : s).toLowerCase();
    const out = {};
    const add = (t) => { out[t] = (out[t] || 0) + 1; };
    (s.match(/[\u4e00-\u9fff]+/g) || []).forEach((run) => {
      if (run.length === 1) add(run);
      for (let i = 0; i < run.length - 1; i++) add(run.slice(i, i + 2));
    });
    (s.match(/[a-z']+/g) || []).forEach((w) => { if (w.length > 2) add(w); });
    return out;
  }
  function cosine(a, b) {
    let dot = 0, na = 0, nb = 0;
    for (const k in a) { na += a[k] * a[k]; if (b[k]) dot += a[k] * b[k]; }
    for (const k in b) nb += b[k] * b[k];
    return na && nb ? dot / Math.sqrt(na * nb) : 0;
  }
  function expandQuery(q) {
    q = String(q == null ? "" : q);
    let extra = "";
    for (const k in SYN) if (q.indexOf(k) >= 0) extra += " " + SYN[k];
    for (const t of TOPICS) if (q.toLowerCase().indexOf(t) >= 0) extra += " " + TOPIC_CN[t];
    for (const k in EN_HINT) if (q.indexOf(k) >= 0) extra += " " + EN_HINT[k];
    return q + extra;
  }
  // Which expansion entries a query triggers (used for explanations and evaluation subsets).
  function expansionTriggers(q) {
    q = String(q == null ? "" : q);
    const hit = [];
    for (const k in SYN) if (q.indexOf(k) >= 0) hit.push(k);
    for (const t of TOPICS) if (q.toLowerCase().indexOf(t) >= 0) hit.push(t);
    for (const k in EN_HINT) if (q.indexOf(k) >= 0) hit.push(k);
    return hit;
  }
  function guessTopic(text) {
    if (/咖啡|拿铁|点单|打包|cafe|coffee/i.test(text)) return "cafe";
    if (/餐厅|点菜|牛排|restaurant/i.test(text)) return "restaurant";
    if (/购物|试穿|打折|退款|商店|shopping/i.test(text)) return "shopping";
    if (/旅行|问路|订房|酒店|机场|travel/i.test(text)) return "travel";
    if (/闲聊|寒暄|smalltalk/i.test(text)) return "smalltalk";
    return null;
  }
  const displaySimilarity = (x) => Math.round(Math.min(0.99, Math.sqrt(Math.max(0, x))) * 100) / 100;
  function expressionDocument(e) {
    return e.text + " " + e.meaning + " " + e.scene + " " + e.note + " " + (TOPIC_CN[e.topic] || "");
  }

  // Document vectors are cached per corpus array (the corpus is never mutated).
  const docCache = typeof WeakMap === "function" ? new WeakMap() : null;
  function documentVectors(expressions) {
    let v = docCache && docCache.get(expressions);
    if (!v || v.length !== expressions.length) {
      v = expressions.map((e) => tokens(expressionDocument(e)));
      if (docCache) docCache.set(expressions, v);
    }
    return v;
  }

  // Ranking used by the app. Sorting is stable, so equal rounded similarities keep corpus order.
  function searchExpressions(expressions, query, topic, k) {
    const qv = tokens(expandQuery(query));
    const docs = documentVectors(expressions);
    const hits = expressions.map((e, index) => {
      let c = cosine(qv, docs[index]);
      if (topic && e.topic === topic) c += TOPIC_BONUS;
      return Object.assign({}, e, { index, similarity: displaySimilarity(c) });
    });
    hits.sort((a, b) => b.similarity - a.similarity);
    return hits.slice(0, k || 6);
  }
  function findExpressions(expressions, query, topic, k) {
    const hits = searchExpressions(expressions, query, topic, k || 6);
    if (!hits.length || hits[0].similarity < SIM_THRESHOLD) return { found: false, message: "没有找到相关的表达。" };
    return { found: true, hits };
  }
  function searchConversations(convs, query, k) {
    const qv = tokens(expandQuery(query));
    const hits = (convs || []).map((c) => ({
      text: c.user, meaning: c.coach, date: c.date, similarity: displaySimilarity(cosine(qv, tokens(c.user + " " + c.coach))),
    })).filter((h) => h.similarity >= RECALL_THRESHOLD);
    hits.sort((a, b) => b.similarity - a.similarity);
    return hits.slice(0, k || 3);
  }

  return { SIM_THRESHOLD, RECALL_THRESHOLD, TOPIC_BONUS, TOPICS, TOPIC_CN, SYN, EN_HINT, tokens, cosine,
    expandQuery, expansionTriggers, guessTopic, displaySimilarity, expressionDocument, searchExpressions,
    findExpressions, searchConversations };
});
