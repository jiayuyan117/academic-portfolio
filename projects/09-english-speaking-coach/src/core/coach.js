// Training state machine (onboarding, then plan -> learn words -> conversation -> summary,
// with a back edge when the conversation score is below the pass mark) and the tool layer.
// Everything that touches time, randomness or storage is injected, so Node tests can run it.
(function (root, name, deps, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory.apply(null, deps.map((d) => require("./" + d + ".js")));
  } else {
    root.CoachCore = root.CoachCore || {};
    root.CoachCore[name] = factory.apply(null, deps.map((d) => root.CoachCore[d]));
  }
})(typeof globalThis !== "undefined" ? globalThis : this, "coach", ["scoring", "retrieval", "scheduler"], function (scoring, retrieval, scheduler) {
  "use strict";
  const LEVELS = ["KET", "PET", "TOEFL", "IELTS", "不确定"];
  const UNSURE = "不确定";
  const LEVEL_MAX = { KET: 1, PET: 2, TOEFL: 3, IELTS: 3 };
  const PLACEMENT = [
    { q: "Which sentence is correct?", choices: ["She go to school every day.", "She goes to school every day.", "She going to school every day."], answer: "She goes to school every day." },
    { q: "Choose the polite way to order: \"I ____ a coffee, please.\"", choices: ["would like", "am wanting for", "like to"], answer: "would like" },
    { q: "If it rains tomorrow, we ____ at home.", choices: ["stay", "will stay", "stayed"], answer: "will stay" },
  ];
  const NODE_LABELS = { plan_lesson: "备课", learn_words: "学新词", conversation: "对话练习", summary: "今日总结" };
  const RESUMABLE = ["learn_words", "conversation"];
  const EXPIRED_MESSAGE = "上次的训练隔得有点久，我们今天重新安排";
  const MAX_HOPS = 50;
  // scoring / retrieval / planner select the engine version; "v1" reproduces the course behaviour.
  const DEFAULTS = { intervals: scheduler.INTERVALS, passScore: scheduler.PASS_SCORE, wordsPerLesson: 5,
    convTurns: 3, sessionTtlMs: 24 * 3600 * 1000, scoring: "v2", retrieval: "v2", planner: "v2", topicRollover: true };
  const CONV_Q = {
    cafe: ["What would you like to drink today?", "Do you prefer it hot or iced?", "Anything else with your order?"],
    restaurant: ["What would you like to eat tonight?", "Do you have any allergies?", "How would you like to pay?"],
    shopping: ["What are you looking for today?", "What size do you wear?", "Would you like to pay by card?"],
    travel: ["Where are you traveling to?", "How long will you stay?", "Do you need help with your luggage?"],
    smalltalk: ["How was your weekend?", "What do you do in your free time?", "What are you doing next weekend?"],
  };

  function blankDB() { return { user: null, session: null, progress: {}, log: [], convs: [] }; }
  const deepCopy = (o) => JSON.parse(JSON.stringify(o));

  function createCoach(options) {
    const opts = options || {};
    const items = (opts.items || []).map((it, i) => Object.assign({ item_id: i + 1 }, it));
    const expressions = opts.expressions || [];
    const cfg = Object.assign({}, DEFAULTS, opts.config || {});
    const db = Object.assign(blankDB(), opts.db || {});
    const save = opts.save || (() => {});
    const nowMs = opts.nowMs || (() => Date.now());
    const today = opts.today || (() => scheduler.localIsoDate(new Date(nowMs())));
    const rng = opts.rng || Math.random;
    const trace = opts.trace || null;
    const schedCfg = { intervals: cfg.intervals, passScore: cfg.passScore };
    const score = scoring.SCORERS[cfg.scoring] || scoring.pronounceScoreV2;
    const engines = { scoring: cfg.scoring, retrieval: cfg.retrieval, planner: cfg.planner };

    function saveDB() { save(db); }
    // Reset in place so that every holder of the db reference sees the change.
    function resetDB() { Object.keys(db).forEach((k) => delete db[k]); Object.assign(db, blankDB()); saveDB(); }

    // ----- tools (same names and arguments as the course backend) -----
    const tools = {
      pronounce_score: (target, heard, confidence) => score(target, heard, confidence),
      query_word(word) {
        const w = String(word || "").toLowerCase();
        if (!w) return [];
        return items.filter((it) => it.text.toLowerCase().indexOf(w) >= 0 || it.meaning.indexOf(word) >= 0).slice(0, 10)
          .map((it) => ({ text: it.text, kind: it.kind, meaning: it.meaning, phonetic: it.phonetic, topic: it.topic, difficulty: it.difficulty }));
      },
      pick_practice_item: (topic) => scheduler.pickPracticeItem(db, items, topic, rng),
      query_my_history: (days) => scheduler.queryHistory(db, items, days, today()),
      find_expressions: (query, topic) => JSON.stringify(cfg.retrieval === "v1" ? retrieval.findExpressions(expressions, query, topic, 6)
        : retrieval.findExpressionsV2(expressions, query, topic, 6)),
      recall_conversations(query, k) {
        const hits = retrieval.searchConversations(db.convs, query, k || 3);
        return JSON.stringify(hits.length ? { found: true, hits } : { found: false, message: "没有找到相关的表达。" });
      },
    };
    function recordPractice(itemId, score) { const p = scheduler.recordPractice(db, itemId, score, today(), schedCfg); saveDB(); return p; }
    function memoryContext() { return scheduler.memoryContext(db, items, today()); }

    // ----- graph -----
    function newState() {
      return { current_node: "onboarding_start", user_input: null, is_new: null, level: null, topic: null, lesson_plan: null,
        word_index: 0, word_scores: [], turn: 0, score: null, done: false };
    }
    function consume(state, ui) { const v = ui != null ? ui : state.user_input; state.user_input = null; return v; }
    function wait(prompt, choices, kind, extra) { return Object.assign({ wait: true, prompt, choices: choices || [], kind: kind || "choice" }, extra || {}); }
    function persist(state) { db.session = { state: deepCopy(state), updated_at: nowMs() }; saveDB(); }
    function lessonWords(ids) {
      return ids.map((i) => { const it = items[i - 1]; return { item_id: it.item_id, text: it.text, meaning: it.meaning, phonetic: it.phonetic, example: it.example || it.text }; });
    }
    const scoreOf = (res) => (typeof res === "object" ? res.score : 0);

    const NODES = {
      onboarding_start(state) { state.is_new = db.user == null; return {}; },
      setup_level(state, ui0) {
        const ui = consume(state, ui0);
        if (LEVELS.indexOf(ui) >= 0) { state.level = ui; return {}; }
        return wait("先选一个你的英语级别。不确定的话选「不确定」，我来帮你测一下。", LEVELS);
      },
      placement_test(state, ui0) {
        let idx = state.placement_index || 0, correct = state.placement_correct || 0;
        const ui = consume(state, ui0);
        if (ui != null && idx < PLACEMENT.length) {
          if (ui === PLACEMENT[idx].answer) correct++;
          idx++;
          state.placement_index = idx; state.placement_correct = correct;
        }
        if (idx >= PLACEMENT.length) {
          state.level = ["KET", "KET", "PET", "IELTS"][correct];
          return { say: "定级完成：答对 " + correct + "/" + PLACEMENT.length + " 题，先按 " + state.level + " 为你安排。" };
        }
        const q = PLACEMENT[idx];
        return wait("定级测试 第 " + (idx + 1) + "/" + PLACEMENT.length + " 题：" + q.q, q.choices);
      },
      choose_topic(state, ui0) {
        const ui = consume(state, ui0);
        if (retrieval.TOPICS.indexOf(ui) >= 0) { state.topic = ui; return {}; }
        return wait("选一个你想先练的话题：cafe 咖啡店 / restaurant 餐厅 / shopping 购物 / travel 旅行 / smalltalk 闲聊", retrieval.TOPICS);
      },
      trial_lesson(state, ui0) {
        if (!state.trial_item) {
          const list = items.filter((it) => it.topic === state.topic && it.example).sort((a, b) => a.difficulty - b.difficulty || a.item_id - b.item_id);
          const it = list[0] || { text: "hello", example: "Nice to meet you." };
          state.trial_item = { item_id: it.item_id, text: it.text, example: it.example };
        }
        const item = state.trial_item;
        const ui = consume(state, ui0);
        if (ui == null) return wait("试一课：请跟读这句话：" + item.example, [], "speak", { card: { text: item.text, example: item.example } });
        const res = score(item.example, ui);
        state.trial_score = scoreOf(res);
        if (!db.user) { db.user = { level: state.level, topics: [state.topic], created: today() }; saveDB(); }
        return { say: "试课得分 " + state.trial_score + "。设置完成，进入每日训练！",
          trace: { name: "pronounce_score", args: { target: item.example, heard: ui }, result: res } };
      },
      daily_start(state) {
        Object.assign(state, { date: today(), lesson_plan: null, word_index: 0, word_scores: [], turn: 0, score: null, done: false, started: false, conv_log: [] });
        return {};
      },
      plan_lesson(state) {
        if (state.lesson_plan) return {};
        const level = (db.user && db.user.level) || state.level || "KET";
        const topic = state.topic || (db.user && db.user.topics && db.user.topics[0]) || "cafe";
        const maxd = LEVEL_MAX[level] || 2;
        let ids = [], reasons;
        if (cfg.planner === "v1") {
          const ctx = memoryContext();
          ["due_today", "weakest"].forEach((n) => ctx[n].forEach((it) => { if (ids.indexOf(it.item_id) < 0) ids.push(it.item_id); }));
          ids = ids.slice(0, cfg.wordsPerLesson);
          const fresh = items.filter((it) => it.topic === topic && it.example && ids.indexOf(it.item_id) < 0 && !db.progress[it.item_id])
            .sort((a, b) => (a.difficulty > maxd) - (b.difficulty > maxd) || a.item_id - b.item_id);
          fresh.slice(0, cfg.wordsPerLesson - ids.length).forEach((it) => ids.push(it.item_id));
          reasons = { due: ctx.due_today.map((r) => r.item_id), weakest: ctx.weakest.map((r) => r.item_id) };
        } else {
          const p = scheduler.planLessonV2(db, items, today(), { topic, maxDifficulty: maxd, n: cfg.wordsPerLesson,
            intervals: cfg.intervals, rollover: !!cfg.topicRollover });
          ids = p.ids; reasons = p.reasons;
        }
        const exprs = retrieval.searchExpressions(expressions, topic, topic, 3).map((e) => ({ text: e.text, meaning: e.meaning, source: e.source }));
        state.lesson_plan = { topic, level, planner: cfg.planner, words: lessonWords(ids), expressions: exprs, reasons };
        persist(state);
        return { say: "今天的课备好了：话题 " + topic + "，级别 " + level + "。要练的词：" + state.lesson_plan.words.map((w) => w.text).join("、") + "。" };
      },
      learn_words(state, ui0) {
        const words = state.lesson_plan.words;
        let idx = state.word_index || 0, said = "", tr = null;
        const ui = consume(state, ui0);
        if (ui != null && idx < words.length) {
          const w = words[idx];
          const res = score(w.example, ui);
          const missed = typeof res === "object" ? res.missed : [];
          state.word_scores.push({ item_id: w.item_id, score: scoreOf(res), missed });
          idx++;
          state.word_index = idx; state.started = true;
          persist(state);
          said = "「" + w.text + "」得分 " + scoreOf(res) + (missed.length ? "，没念清：" + missed.join("、") : "，很清楚！");
          tr = { name: "pronounce_score", args: { target: w.example, heard: ui, item_id: w.item_id }, result: res };
        }
        if (idx >= words.length) return { say: said, trace: tr };
        const w = words[idx];
        return wait("第 " + (idx + 1) + "/" + words.length + " 个词：" + w.text + "（" + w.meaning + "）。请跟读例句：" + w.example, [], "word",
          { say: said || null, trace: tr, card: { index: idx, total: words.length, text: w.text, meaning: w.meaning, phonetic: w.phonetic, example: w.example } });
      },
      conversation(state, ui0) {
        let turn = state.turn || 0, said = "";
        const log = state.conv_log || (state.conv_log = []);
        const ui = consume(state, ui0);
        if (ui != null && turn < cfg.convTurns) {
          const reply = coachReply(state, ui, turn);
          log.push({ user: ui, coach: reply });
          db.convs.push({ user: ui, coach: reply, date: today() });
          turn++;
          state.turn = turn; state.started = true;
          persist(state);
          said = reply;
        }
        if (turn >= cfg.convTurns) {
          state.score = scoring.conversationScore(state.lesson_plan.words, state.conv_log, state.word_scores);
          const tail = "本轮对话评分 " + state.score + " 分。" + (state.score < cfg.passScore ? "低于 " + cfg.passScore + " 分，我们退回学新词，把今天的词再练一遍。" : "达标，进入今日总结。");
          return { say: (said ? said + "\n" : "") + tail, conv_score: state.score };
        }
        const names = state.lesson_plan.words.map((w) => w.text).join("、");
        return wait("对话练习 第 " + (turn + 1) + "/" + cfg.convTurns + " 轮：试着用今天的词（" + names + "）说一句英文。", [], "chat",
          { say: said || null, card: { turn, total: cfg.convTurns } });
      },
      summary(state) {
        if (!state.done) {
          state.word_scores.forEach((s) => recordPractice(s.item_id, s.score));
          state.done = true;
        }
        const names = {};
        state.lesson_plan.words.forEach((w) => { names[w.item_id] = w.text; });
        return { say: "今天的训练完成！对话评分 " + state.score + "。", kind: "summary",
          summary: { words: state.word_scores.map((s) => ({ text: names[s.item_id] || "?", score: s.score })), conversation_score: state.score } };
      },
    };

    function coachReply(state, ui, turn) {
      const words = state.lesson_plan.words, topic = state.lesson_plan.topic;
      const before = (state.conv_log || []).map((t) => scoring.normalize(t.user).join(" ")).join(" ");
      const all = before + " " + scoring.normalize(ui).join(" ");
      const now = scoring.normalize(ui).join(" ");
      const used = words.filter((w) => scoring.containsPhrase(now, w.text));
      const unused = words.filter((w) => !scoring.containsPhrase(all, w.text));
      const q = (CONV_Q[topic] || CONV_Q.smalltalk)[Math.min(turn, 2)];
      if (!/[a-zA-Z]/.test(ui)) return "试着用英文说一句哦。For example: " + (unused[0] || words[0]).example + " " + q;
      const head = used.length ? "Nice! You used \"" + used[0].text + "\". " : "Good try! ";
      const tip = unused.length ? "Next, try \"" + unused[0].text + "\" (" + unused[0].meaning + "): " + unused[0].example + " " : "";
      return head + tip + q;
    }

    const pass = (s) => s.score >= cfg.passScore;
    const EDGES = [
      { src: "onboarding_start", dst: "daily_start", cond: (s) => s.is_new === false, label: "returning user" },
      { src: "onboarding_start", dst: "setup_level", cond: (s) => s.is_new === true, label: "new user" },
      { src: "setup_level", dst: "placement_test", cond: (s) => s.level === UNSURE, label: "level unsure" },
      { src: "setup_level", dst: "choose_topic", cond: (s) => s.level !== UNSURE, label: "level chosen" },
      { src: "placement_test", dst: "choose_topic", cond: null },
      { src: "choose_topic", dst: "trial_lesson", cond: null },
      { src: "trial_lesson", dst: "daily_start", cond: null },
      { src: "daily_start", dst: "plan_lesson", cond: null },
      { src: "plan_lesson", dst: "learn_words", cond: null },
      { src: "learn_words", dst: "conversation", cond: null },
      { src: "conversation", dst: "learn_words", cond: (s) => !pass(s), label: "score < pass mark (back edge)" },
      { src: "conversation", dst: "summary", cond: pass, label: "score >= pass mark" },
    ];
    // Only the conversation back edge clears progress; resuming after an interruption keeps it.
    const ON_TAKE = {
      "conversation>learn_words": (s) => { s.word_index = 0; s.word_scores = []; s.turn = 0; s.score = null; s.conv_log = []; },
    };

    function overview(state) {
      const plan = state.lesson_plan || {};
      return { level: plan.level || state.level, topic: plan.topic || state.topic,
        words: (plan.words || []).map((w) => w.text), word_index: state.word_index || 0, word_total: (plan.words || []).length,
        turn: state.turn || 0, done: !!state.done, score: state.score };
    }
    function mkData(state, result, said, traces, transitions) {
      const data = {};
      Object.keys(result).forEach((k) => { if (k !== "wait" && k !== "say" && k !== "trace") data[k] = result[k]; });
      data.said = said; data.traces = traces; data.transitions = transitions; data.overview = overview(state);
      return data;
    }

    function runGraph(userInput) {
      const state = (db.session && db.session.state) ? deepCopy(db.session.state) : newState();
      if (!NODES[state.current_node]) state.current_node = "onboarding_start";
      if (userInput != null) state.user_input = userInput;
      const said = [], traces = [], transitions = [];
      for (let hop = 0; hop < MAX_HOPS; hop++) {
        const nodeName = state.current_node;
        const result = NODES[nodeName](state, state.user_input) || {};
        if (result.say) said.push(result.say);
        if (result.trace) { traces.push(result.trace); if (trace) trace.tool(result.trace.name, result.trace.args, typeof result.trace.result === "object", result.trace.result, null, "graph:" + nodeName); }
        if (result.wait) { persist(state); if (trace) trace.wait(nodeName); return { node: nodeName, data: mkData(state, result, said, traces, transitions) }; }
        const edge = EDGES.find((e) => e.src === nodeName && (!e.cond || e.cond(state)));
        if (!edge) { persist(state); return { node: nodeName, data: mkData(state, result, said, traces, transitions) }; }
        const act = ON_TAKE[nodeName + ">" + edge.dst];
        if (act) act(state);
        transitions.push({ from: nodeName, to: edge.dst, condition: edge.label || "always" });
        if (trace) trace.transition(nodeName, edge.dst, edge.label);
        state.current_node = edge.dst;
        persist(state);
      }
      throw new Error("状态图推进超过 " + MAX_HOPS + " 跳，检查边的条件");
    }

    // Opening the product: read the saved session first, then advance.
    function startSession() {
      const saved = db.session;
      if (!saved) { const out = runGraph(); out.resume = false; return out; }
      const state = saved.state, expired = nowMs() - saved.updated_at > cfg.sessionTtlMs;
      if (expired || state.done) {
        db.session = null; saveDB();
        const out = runGraph();
        out.resume = false;
        if (expired && !state.done && db.user) out.message = EXPIRED_MESSAGE;
        return out;
      }
      const savedNode = state.current_node;
      const out = runGraph();
      out.resume = !!state.started && RESUMABLE.indexOf(savedNode) >= 0;
      if (out.resume) out.message = "上次练到" + (NODE_LABELS[savedNode] || savedNode) + "，继续吗";
      return out;
    }
    function sessionResume(input) { const out = runGraph(input == null ? null : input); out.resume = false; return out; }
    function graphSpec() {
      return { nodes: Object.keys(NODES), edges: EDGES.map((e) => ({ src: e.src, dst: e.dst, condition: e.label || "always" })) };
    }

    return { db, items, expressions, config: cfg, engines, tools, saveDB, resetDB, today, recordPractice, memoryContext,
      runGraph, startSession, sessionResume, graphSpec, coachReply, newState };
  }

  return { LEVELS, UNSURE, LEVEL_MAX, PLACEMENT, NODE_LABELS, RESUMABLE, EXPIRED_MESSAGE, MAX_HOPS, DEFAULTS, CONV_Q,
    blankDB, createCoach };
});
