// Spaced review and practice history. Dates are "YYYY-MM-DD" strings handled in UTC,
// so results do not depend on the machine's time zone or daylight-saving changes.
(function (root, name, deps, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory.apply(null, deps.map((d) => require("./" + d + ".js")));
  } else {
    root.CoachCore = root.CoachCore || {};
    root.CoachCore[name] = factory.apply(null, deps.map((d) => root.CoachCore[d]));
  }
})(typeof globalThis !== "undefined" ? globalThis : this, "scheduler", [], function () {
  "use strict";
  const INTERVALS = [1, 3, 7, 15, 30];
  const PASS_SCORE = 60;
  const MASTERED_STAGE = 3;
  const DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;

  const pad2 = (n) => String(n).padStart(2, "0");
  function localIsoDate(d) { return d.getFullYear() + "-" + pad2(d.getMonth() + 1) + "-" + pad2(d.getDate()); }
  function addDaysIso(iso, n) {
    const m = DATE_RE.exec(String(iso));
    if (!m) throw new Error("日期格式应为 YYYY-MM-DD：" + iso);
    const t = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]) + n));
    return t.getUTCFullYear() + "-" + pad2(t.getUTCMonth() + 1) + "-" + pad2(t.getUTCDate());
  }
  function daysBetween(fromIso, toIso) {
    const a = DATE_RE.exec(fromIso), b = DATE_RE.exec(toIso);
    if (!a || !b) throw new Error("日期格式应为 YYYY-MM-DD");
    return Math.round((Date.UTC(+b[1], +b[2] - 1, +b[3]) - Date.UTC(+a[1], +a[2] - 1, +a[3])) / 86400000);
  }

  // Pass (score >= passScore): move up one stage, capped at the last interval. Fail: back to stage 0.
  function nextProgress(old, score, todayIso, config) {
    const intervals = (config && config.intervals) || INTERVALS;
    const pass = (config && config.passScore != null) ? config.passScore : PASS_SCORE;
    const prev = old || { times: 0, stage: 0 };
    const stage = score >= pass ? Math.min(prev.stage + 1, intervals.length - 1) : 0;
    return { times: prev.times + 1, last_score: score, stage, next_review: addDaysIso(todayIso, intervals[stage]) };
  }
  function recordPractice(db, itemId, score, todayIso, config) {
    db.log.push({ item_id: itemId, score, date: todayIso });
    db.progress[itemId] = nextProgress(db.progress[itemId], score, todayIso, config);
    return db.progress[itemId];
  }

  function progressRows(db, items) {
    return Object.keys(db.progress).map((id) => {
      const it = items[id - 1], p = db.progress[id];
      return { item_id: Number(id), text: it.text, meaning: it.meaning, last_score: p.last_score, next_review: p.next_review };
    });
  }
  // Due items (earliest date first, then lowest score), at most 10; plus the 3 lowest scores overall.
  function memoryContext(db, items, todayIso) {
    const rows = progressRows(db, items);
    const due = rows.filter((r) => r.next_review <= todayIso)
      .sort((a, b) => (a.next_review < b.next_review ? -1 : a.next_review > b.next_review ? 1 : a.last_score - b.last_score)).slice(0, 10);
    const weak = rows.slice().sort((a, b) => a.last_score - b.last_score || a.item_id - b.item_id).slice(0, 3);
    return { due_today: due, weakest: weak };
  }

  // Prefer unseen items; otherwise choose among the three with the earliest review date.
  function pickPracticeItem(db, items, topic, rng) {
    const random = rng || Math.random;
    let pool = items.filter((it) => (!topic || it.topic.indexOf(topic) >= 0) && it.example);
    const fresh = pool.filter((it) => !db.progress[it.item_id]);
    if (fresh.length) pool = fresh;
    else pool = pool.slice().sort((a, b) => (db.progress[a.item_id].next_review < db.progress[b.item_id].next_review ? -1 : 1)).slice(0, 3);
    if (!pool.length) return { found: false, message: "词库里没有符合条件的词。" };
    const it = pool[Math.floor(random() * pool.length)];
    return { item_id: it.item_id, text: it.text, meaning: it.meaning, phonetic: it.phonetic, example: it.example };
  }

  function queryHistory(db, items, days, todayIso) {
    days = Math.max(1, parseInt(days || 7, 10) || 7);
    const since = addDaysIso(todayIso, -days), by = {};
    db.log.filter((l) => l.date >= since).forEach((l) => {
      const b = by[l.item_id] || (by[l.item_id] = { text: items[l.item_id - 1].text, times: 0, best_score: 0 });
      b.times++; b.best_score = Math.max(b.best_score, l.score);
    });
    const words = Object.keys(by).map((k) => by[k]).sort((a, b) => b.times - a.times || (a.text < b.text ? -1 : 1));
    return { days, practice_count: words.reduce((s, w) => s + w.times, 0), words };
  }

  // ===================== v2 planner =====================
  // v1 always adds the three lowest-scored items, due or not. v2 ranks seen items by a priority that
  // combines how overdue they are and how weak the last score was, fills the lesson with due items first,
  // then unseen items (optionally from other topics once the chosen topic is used up), and only then with
  // early reviews of not-yet-due items, so every lesson still has wordsPerLesson words.
  //   due:      priority = 1 + min(1, overdue_days / interval) + (1 - last_score / 100)
  //   not due:  priority = (1 - last_score / 100) - days_until_due / interval
  function priorityRows(db, items, todayIso, config) {
    const intervals = (config && config.intervals) || INTERVALS;
    return Object.keys(db.progress).map((id) => {
      const p = db.progress[id], it = items[id - 1];
      const interval = intervals[Math.min(p.stage || 0, intervals.length - 1)];
      const until = daysBetween(todayIso, p.next_review);
      const weakness = 1 - (Number(p.last_score) || 0) / 100;
      const due = until <= 0;
      const priority = due ? 1 + Math.min(1, -until / interval) + weakness : weakness - until / interval;
      return { item_id: Number(id), text: it.text, last_score: p.last_score, next_review: p.next_review, due,
        priority: Math.round(priority * 10000) / 10000 };
    }).sort((a, b) => b.priority - a.priority || a.item_id - b.item_id);
  }
  // opts: { topic, maxDifficulty, n, intervals, rollover }
  function planLessonV2(db, items, todayIso, opts) {
    const o = opts || {};
    const n = o.n != null ? o.n : 5, maxd = o.maxDifficulty || 2;
    const rows = priorityRows(db, items, todayIso, o);
    const due = rows.filter((r) => r.due).slice(0, n).map((r) => r.item_id);
    const ids = due.slice();
    const byLevel = (a, b) => (a.difficulty > maxd) - (b.difficulty > maxd) || a.item_id - b.item_id;
    const unseen = items.filter((it) => it.example && !db.progress[it.item_id] && ids.indexOf(it.item_id) < 0);
    let fresh = unseen.filter((it) => it.topic === o.topic).sort(byLevel);
    if (o.rollover && fresh.length < n - ids.length) fresh = fresh.concat(unseen.filter((it) => it.topic !== o.topic).sort(byLevel));
    const freshIds = fresh.slice(0, Math.max(0, n - ids.length)).map((it) => it.item_id);
    ids.push.apply(ids, freshIds);
    const early = rows.filter((r) => !r.due && ids.indexOf(r.item_id) < 0).slice(0, Math.max(0, n - ids.length)).map((r) => r.item_id);
    ids.push.apply(ids, early);
    return { ids, reasons: { due, weakest: [], early, fresh: freshIds,
      priority: Object.fromEntries(rows.filter((r) => ids.indexOf(r.item_id) >= 0).map((r) => [r.item_id, r.priority])) } };
  }

  return { INTERVALS, PASS_SCORE, MASTERED_STAGE, localIsoDate, addDaysIso, daysBetween, nextProgress,
    recordPractice, progressRows, memoryContext, pickPracticeItem, queryHistory, priorityRows, planLessonV2 };
});
