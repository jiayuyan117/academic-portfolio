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

  // ===================== v2 =====================
  // Changes against v1, each aimed at a failure found in the first evaluation:
  //  1. function words (怎么, 什么, 请问, the, how, ...) are removed before tokenising, so question
  //     wording alone no longer links a query to small-talk glosses such as 周末过得怎么样;
  //  2. Chinese content characters are added as low-weight unigrams next to the bigrams;
  //  3. English words are lower-cased, stop-listed and lightly stemmed (cards -> card);
  //  4. a concept table, written from the development queries only, maps paraphrases to corpus words;
  //  5. ranking fuses BM25 and cosine by reciprocal rank (RRF); abstention uses the v2 cosine,
  //     with the threshold chosen on the development set (eval/queries.json).
  // UNIGRAM_WEIGHT, RRF_K and SIM_THRESHOLD were chosen on the development set only (eval/retrieval_eval.js
  // re-derives the threshold and fails if it differs); the held-out set was not used for any choice.
  const V2 = { UNIGRAM_WEIGHT: 0.3, RRF_K: 10, SIM_THRESHOLD: 0.41, BM25_K1: 1.2, BM25_B: 0.75 };
  const ZH_FUNCTION = ["怎么说", "怎么讲", "怎么样", "怎么办", "怎么", "怎样", "如何", "什么", "请问", "一下", "可以",
    "能不能", "是不是", "有没有", "我们", "你们", "我想", "想要", "一点"];
  const ZH_FUNCTION_CHARS = /[的了吗呢吧啊呀我你他她]/g;
  const EN_STOP = new Set(("a an the to for of in on at with and or is are was be do does did you your i me my we our us " +
    "can could would will may might please how what where which when who this that it there here have has get got " +
    "just some any want need say ask about").split(" "));
  // Concept table (v2). Triggers come from the development paraphrases and English queries; expansions use corpus words.
  const CONCEPTS = [
    [["外卖", "外带"], "打包 带走 to go"], [["建议"], "推荐 recommend"], [["乳糖"], "不含乳制品 dairy free 燕麦奶"],
    [["无线网"], "Wi-Fi 密码 password"], [["不吃肉", "吃素"], "素食 选择 vegetarian"], [["露天"], "坐外面 outside"],
    [["太贵", "买不起"], "超预算 预算 budget"], [["信用卡"], "刷卡 card"], [["决定要"], "我买了 决定买下"],
    [["合影"], "拍张照 photo"], [["晚点离开"], "延迟退房 late check out"], [["上班"], "工作 职业 living"],
    [["很久", "碰面"], "好久不见 重逢"], [["放松"], "放轻松 别紧张 easy"],
    [["checkout"], "check out"], [["credit"], "card"], [["order"], "点单"], [["dinner"], "restaurant"],
  ];

  function stemEn(w) { return w.length > 3 && /s$/.test(w) && !/ss$/.test(w) ? w.slice(0, -1) : w; }
  function tokensV2(s, opts) {
    const o = opts || {};
    const uni = o.unigramWeight != null ? o.unigramWeight : V2.UNIGRAM_WEIGHT;
    let t = String(s == null ? "" : s).toLowerCase();
    for (const f of ZH_FUNCTION) t = t.split(f).join(" ");
    t = t.replace(ZH_FUNCTION_CHARS, " ");
    const out = {};
    const add = (k, w) => { out[k] = (out[k] || 0) + w; };
    (t.match(/[\u4e00-\u9fff]+/g) || []).forEach((run) => {
      for (let i = 0; i < run.length - 1; i++) add(run.slice(i, i + 2), 1);
      if (run.length === 1 || uni > 0) for (const ch of run) add(ch, run.length === 1 ? Math.max(uni, 0.5) : uni);
    });
    (t.match(/[a-z']+/g) || []).forEach((w) => {
      w = w.replace(/^'+|'+$/g, "");
      if (w.length < 2 || EN_STOP.has(w)) return;
      add(stemEn(w), 1);
    });
    return out;
  }
  function conceptTriggers(q) {
    const s = String(q == null ? "" : q).toLowerCase();
    return CONCEPTS.filter(([trig]) => trig.some((t) => s.indexOf(t) >= 0)).map(([trig]) => trig[0]);
  }
  function expandQueryV2(q, opts) {
    const o = opts || {};
    let out = expandQuery(q);
    if (o.concepts !== false) {
      const s = String(q == null ? "" : q).toLowerCase();
      for (const [trig, add] of CONCEPTS) if (trig.some((t) => s.indexOf(t) >= 0)) out += " " + add;
    }
    return out;
  }
  // Per-corpus index for v2 (document vectors, lengths and document frequencies), cached by array and options.
  const v2Cache = typeof WeakMap === "function" ? new WeakMap() : null;
  function indexV2(expressions, opts) {
    const key = JSON.stringify({ u: (opts && opts.unigramWeight) });
    let byKey = v2Cache && v2Cache.get(expressions);
    if (byKey && byKey[key] && byKey[key].N === expressions.length) return byKey[key];
    const docs = expressions.map((e) => tokensV2(expressionDocument(e), opts));
    const lens = docs.map((d) => Object.values(d).reduce((a, b) => a + b, 0));
    const df = {};
    docs.forEach((d) => Object.keys(d).forEach((t) => { df[t] = (df[t] || 0) + 1; }));
    const idx = { docs, lens, avgLen: lens.reduce((a, b) => a + b, 0) / Math.max(1, docs.length), df, N: docs.length };
    if (v2Cache) { byKey = byKey || {}; byKey[key] = idx; v2Cache.set(expressions, byKey); }
    return idx;
  }
  function bm25Scores(idx, qv) {
    const { docs, lens, avgLen, df, N } = idx, k1 = V2.BM25_K1, b = V2.BM25_B;
    return docs.map((d, i) => Object.keys(qv).reduce((s, t) => {
      if (!d[t]) return s;
      const idf = Math.log(1 + (N - df[t] + 0.5) / (df[t] + 0.5));
      return s + qv[t] * idf * (d[t] * (k1 + 1)) / (d[t] + k1 * (1 - b + b * lens[i] / avgLen));
    }, 0));
  }
  // Rank with v2. opts: { concepts, unigramWeight, fusion: "rrf" | "cosine" | "bm25", rrfK }.
  // Returns every document with a positive score, best first, plus the abstention confidence.
  function rankV2(expressions, query, topic, opts) {
    const o = opts || {};
    const idx = indexV2(expressions, o);
    const qv = tokensV2(expandQueryV2(query, o), o);
    const cos = idx.docs.map((d, i) => { const c = cosine(qv, d); return c > 0 ? c + (topic && expressions[i].topic === topic ? TOPIC_BONUS : 0) : 0; });
    const bm = bm25Scores(idx, qv);
    const order = (scores) => scores.map((s, i) => [s, i]).filter((x) => x[0] > 0).sort((a, b) => b[0] - a[0] || a[1] - b[1]).map((x) => x[1]);
    const k = o.rrfK != null ? o.rrfK : V2.RRF_K;
    const fused = new Array(idx.N).fill(0);
    const fusion = o.fusion || "rrf";
    if (fusion !== "bm25") order(cos).forEach((i, r) => { fused[i] += 1 / (k + r + 1); });
    if (fusion !== "cosine") order(bm).forEach((i, r) => { fused[i] += 1 / (k + r + 1); });
    const ranked = fused.map((s, i) => [s, i]).filter((x) => x[0] > 0)
      .sort((a, b) => b[0] - a[0] || cos[b[1]] - cos[a[1]] || a[1] - b[1]).map((x) => x[1]);
    const confidence = displaySimilarity(Math.max(0, ...cos));
    return { ranked, cos, bm25: bm, fused, confidence, query_tokens: Object.keys(qv), concepts: o.concepts === false ? [] : conceptTriggers(query) };
  }
  function searchExpressionsV2(expressions, query, topic, k, opts) {
    const r = rankV2(expressions, query, topic, opts);
    return r.ranked.slice(0, k || 6).map((i) => Object.assign({}, expressions[i], { index: i, similarity: displaySimilarity(r.cos[i]),
      rrf: Math.round(r.fused[i] * 10000) / 10000 }));
  }
  function findExpressionsV2(expressions, query, topic, k, opts) {
    const r = rankV2(expressions, query, topic, opts);
    const threshold = (opts && opts.threshold != null) ? opts.threshold : V2.SIM_THRESHOLD;
    const explain = { version: "v2", confidence: r.confidence, threshold, concepts: r.concepts };
    if (!r.ranked.length || r.confidence < threshold) return Object.assign({ found: false, message: "没有找到相关的表达。" }, explain);
    const hits = r.ranked.slice(0, k || 6).map((i) => Object.assign({}, expressions[i], { index: i, similarity: displaySimilarity(r.cos[i]),
      rrf: Math.round(r.fused[i] * 10000) / 10000 }));
    return Object.assign({ found: true, hits }, explain);
  }

  return { SIM_THRESHOLD, RECALL_THRESHOLD, TOPIC_BONUS, TOPICS, TOPIC_CN, SYN, EN_HINT, tokens, cosine,
    expandQuery, expansionTriggers, guessTopic, displaySimilarity, expressionDocument, searchExpressions,
    findExpressions, searchConversations,
    V2, ZH_FUNCTION, EN_STOP, CONCEPTS, stemEn, tokensV2, conceptTriggers, expandQueryV2, indexV2, bm25Scores, rankV2,
    searchExpressionsV2, findExpressionsV2 };
});
