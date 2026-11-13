// Reproducible simulation of the daily route under different review intervals.
// It drives the real state machine (src/core/coach.js) with a fake clock and a
// simulated learner whose forgetting follows an ASSUMED exponential model.
// The output describes the scheduler's mechanics, not evidence of learning gains.
"use strict";
const C = require("../src/core/coach.js");
const S = require("../src/core/scoring.js");
const L = require("./lib.js");

const DAY = 86400000;
const SCHEDULES = {
  "Course [1,3,7,15,30]": [1, 3, 7, 15, 30],
  "Short [1,1,2,3,5]": [1, 1, 2, 3, 5],
  "Long [2,6,14,30,60]": [2, 6, 14, 30, 60],
};
const BASE_LEARNER = { firstRecall: 0.35, initialStrength: 1.5, growth: 2.2, lapseFactor: 0.6, attendance: 0.85, sameDayRecall: 0.9 };

// Simulated learner: recall probability exp(-elapsed_days / strength).
function makeLearner(rand, params) {
  const p = Object.assign({}, BASE_LEARNER, params || {});
  const mem = {}; // item_id -> { strength, last }
  return {
    params: p, mem,
    attempt(item, day) {
      const m = mem[item.item_id];
      let prob = p.firstRecall;
      if (m) {
        const elapsed = day - m.last;
        prob = elapsed < 0.5 ? Math.max(p.sameDayRecall, Math.exp(-elapsed / m.strength)) : Math.exp(-elapsed / m.strength);
      }
      const recalled = rand() < prob;
      if (!m) mem[item.item_id] = { strength: p.initialStrength, last: day };
      else if (day - m.last >= 0.5) m.strength = recalled ? m.strength * p.growth : Math.max(p.initialStrength, m.strength * p.lapseFactor);
      mem[item.item_id].last = day;
      const w = S.normalize(item.example);
      let heard;
      if (recalled) heard = rand() < 0.15 && w.length > 2 ? w.filter((_, i) => i !== 1).join(" ") : w.join(" ");
      else heard = w.filter(() => rand() < 0.5).join(" ");
      const confidence = recalled ? 0.75 + 0.23 * rand() : 0.4 + 0.4 * rand();
      return { recalled, heard, confidence };
    },
    retention(day) {
      const ids = Object.keys(mem);
      return ids.map((id) => Math.exp(-(day - mem[id].last) / mem[id].strength));
    },
  };
}

// The first evaluation ran with the course engines; v1 results are reproduced with them explicitly.
const ENGINE_V1 = { planner: "v1", scoring: "v1", topicRollover: false };
function simulateLearner(items, expressions, intervals, seed, days, learnerParams, engine) {
  const rand = L.rng(seed);
  const start = Date.UTC(2026, 0, 5, 19, 0, 0);
  const clock = { t: start };
  const coach = C.createCoach({ items, expressions, config: Object.assign({ intervals, retrieval: "v1" }, ENGINE_V1, engine || {}), rng: rand,
    nowMs: () => clock.t, today: () => new Date(clock.t).toISOString().slice(0, 10) });
  coach.db.user = { level: "PET", topics: ["cafe"], created: "2026-01-05" };
  const learner = makeLearner(rand, learnerParams);
  const stats = { sessions: 0, attempts: 0, back_edges: 0, completed: 0, slots_due: 0, slots_weak_not_due: 0, slots_new: 0, quit: 0 };
  for (let d = 0; d < days; d++) {
    clock.t = start + d * DAY + Math.floor(rand() * 2 * 3600 * 1000);
    if (rand() > learner.params.attendance) continue;
    stats.sessions++;
    const dayNum = d + (clock.t - start - d * DAY) / DAY;
    let r = coach.startSession();
    if (!r.resume) {
      const plan = coach.db.session.state.lesson_plan;
      // "weak, not due" = review slots on items that were not due: v1's three weakest, v2's early reviews.
      const due = new Set(plan.reasons.due), weak = new Set(plan.reasons.weakest.concat(plan.reasons.early || []));
      plan.words.forEach((w) => {
        if (due.has(w.item_id)) stats.slots_due++;
        else if (weak.has(w.item_id)) stats.slots_weak_not_due++;
        else stats.slots_new++;
      });
    }
    // At most three passes through the lesson; after that the learner stops for the day.
    for (let pass = 0; pass < 3 && r.node !== "summary"; pass++) {
      const recalledWords = [];
      while (r.node === "learn_words") {
        const st = coach.db.session.state;
        const w = st.lesson_plan.words[st.word_index];
        const a = learner.attempt(coach.items[w.item_id - 1], dayNum);
        stats.attempts++;
        if (a.recalled) recalledWords.push(w);
        r = coach.sessionResume(a.heard);
      }
      for (let turn = 0; r.node === "conversation" && turn < 3; turn++) {
        const said = recalledWords.slice(turn * 2, turn * 2 + 2).map((w) => w.example).join(" ") || "I am not sure.";
        r = coach.sessionResume(said);
      }
      if (r.node === "learn_words") stats.back_edges++;
    }
    if (r.node === "summary") stats.completed++; else stats.quit++;
  }
  const ret = learner.retention(days);
  return Object.assign(stats, {
    items_introduced: ret.length,
    mean_retention_end: ret.length ? L.mean(ret) : 0,
    expected_items_recalled_end: ret.reduce((a, b) => a + b, 0),
    items_above_0_8_end: ret.filter((p) => p >= 0.8).length,
    practice_records: coach.db.log.length,
  });
}

function run(items, expressions, opts) {
  const o = Object.assign({ learners: 100, days: 60, sensitivityLearners: 50 }, opts || {});
  const raw = [], summary = [];
  for (const [name, intervals] of Object.entries(SCHEDULES)) {
    for (let i = 0; i < o.learners; i++) raw.push(Object.assign({ schedule: name, learner_seed: 1000 + i }, simulateLearner(items, expressions, intervals, 1000 + i, o.days)));
  }
  const keys = ["sessions", "completed", "back_edges", "attempts", "items_introduced", "mean_retention_end", "items_above_0_8_end", "slots_due", "slots_weak_not_due", "slots_new"];
  for (const name of Object.keys(SCHEDULES)) {
    const rows = raw.filter((r) => r.schedule === name);
    const row = { schedule: name, learners: rows.length, days: o.days };
    for (const k of keys) {
      const v = rows.map((r) => r[k]).sort((a, b) => a - b);
      row[k + "_mean"] = L.round(L.mean(v), 3);
      row[k + "_p2_5"] = L.round(L.quantile(v, 0.025), 3);
      row[k + "_p97_5"] = L.round(L.quantile(v, 0.975), 3);
    }
    const slots = row.slots_due_mean + row.slots_weak_not_due_mean + row.slots_new_mean;
    row.share_slots_weak_not_due = L.round(row.slots_weak_not_due_mean / slots, 4);
    summary.push(row);
  }
  // Paired comparison with the course schedule (same learner seeds).
  const paired = [];
  for (const name of Object.keys(SCHEDULES).slice(1)) {
    for (const k of ["attempts", "mean_retention_end", "items_introduced"]) {
      const diffs = [];
      for (let i = 0; i < o.learners; i++) {
        const a = raw.find((r) => r.schedule === name && r.learner_seed === 1000 + i);
        const b = raw.find((r) => r.schedule === "Course [1,3,7,15,30]" && r.learner_seed === 1000 + i);
        diffs.push(a[k] - b[k]);
      }
      const sorted = diffs.slice().sort((x, y) => x - y);
      paired.push({ comparison: name + " minus Course", metric: k, mean_diff: L.round(L.mean(diffs), 4),
        p2_5: L.round(L.quantile(sorted, 0.025), 4), p97_5: L.round(L.quantile(sorted, 0.975), 4) });
    }
  }
  // Sensitivity of the comparison to the assumed memory growth factor.
  const sensitivity = [];
  for (const growth of [1.6, 2.2, 3.0]) {
    for (const [name, intervals] of Object.entries(SCHEDULES)) {
      const rs = [];
      for (let i = 0; i < o.sensitivityLearners; i++) rs.push(simulateLearner(items, expressions, intervals, 5000 + i, o.days, { growth }));
      sensitivity.push({ growth_factor: growth, schedule: name, learners: rs.length,
        attempts_mean: L.round(L.mean(rs.map((r) => r.attempts)), 2),
        mean_retention_end: L.round(L.mean(rs.map((r) => r.mean_retention_end)), 4),
        retention_per_100_attempts: L.round(100 * L.mean(rs.map((r) => r.mean_retention_end * r.items_introduced / r.attempts)), 4) });
    }
  }
  const findings = {
    status: "simulation under an assumed forgetting model; not evidence of learning effect",
    learner_model: Object.assign({ recall: "exp(-elapsed_days / strength)", pass_through: "real coach.js state machine, plan, scoring and summary" }, BASE_LEARNER),
    learners_per_schedule: o.learners, days: o.days, seeds: "learners 1000.." + (1000 + o.learners - 1) + "; sensitivity 5000.." + (5000 + o.sensitivityLearners - 1),
    summary, paired, sensitivity,
  };
  return { raw, summary, paired, sensitivity, findings };
}

// ---------- v2 planner against v1, same simulator ----------
const VARIANTS = {
  "v1 planner (course)": ENGINE_V1,
  "v2 priority, no topic rollover": { planner: "v2", topicRollover: false },
  "v2 priority + topic rollover": { planner: "v2", topicRollover: true },
  "v1 planner + v2 scoring": { scoring: "v2" },
  "v2 planner + v2 scoring (app)": { planner: "v2", topicRollover: true, scoring: "v2" },
};
const V2_KEYS = ["attempts", "completed", "back_edges", "items_introduced", "mean_retention_end", "expected_items_recalled_end", "items_above_0_8_end",
  "slots_due", "slots_weak_not_due", "slots_new"];
function describe(rows) {
  const out = { learners: rows.length };
  for (const k of V2_KEYS) {
    const v = rows.map((r) => r[k]).sort((a, b) => a - b);
    out[k + "_mean"] = L.round(L.mean(v), 3); out[k + "_p2_5"] = L.round(L.quantile(v, 0.025), 3); out[k + "_p97_5"] = L.round(L.quantile(v, 0.975), 3);
  }
  const slots = out.slots_due_mean + out.slots_weak_not_due_mean + out.slots_new_mean;
  out.share_slots_weak_not_due = L.round(out.slots_weak_not_due_mean / slots, 4);
  out.share_slots_new = L.round(out.slots_new_mean / slots, 4);
  return out;
}
function runV2(items, expressions, opts) {
  const o = Object.assign({ blocks: [1000, 2000, 3000], learners: 100, days: 60, sensLearners: 30 }, opts || {});
  const course = SCHEDULES["Course [1,3,7,15,30]"];
  const raw = [];
  for (const [variant, engine] of Object.entries(VARIANTS)) {
    for (const block of o.blocks) for (let i = 0; i < o.learners; i++) {
      raw.push(Object.assign({ variant, seed_block: block, learner_seed: block + i }, simulateLearner(items, expressions, course, block + i, o.days, null, engine)));
    }
  }
  const summary = [];
  for (const variant of Object.keys(VARIANTS)) {
    for (const block of ["all"].concat(o.blocks)) {
      const rows = raw.filter((r) => r.variant === variant && (block === "all" || r.seed_block === block));
      summary.push(Object.assign({ variant, intervals: "Course [1,3,7,15,30]", seed_block: block, days: o.days }, describe(rows)));
    }
  }
  // Paired differences against the v1 planner on identical learner seeds; bootstrap over learners.
  const paired = [];
  let seed = 31001;
  for (const variant of Object.keys(VARIANTS).slice(1)) {
    for (const block of ["all"].concat(o.blocks)) {
      for (const k of ["attempts", "mean_retention_end", "expected_items_recalled_end", "items_introduced", "slots_weak_not_due"]) {
        const diffs = [];
        for (const r of raw.filter((x) => x.variant === variant && (block === "all" || x.seed_block === block))) {
          const b = raw.find((x) => x.variant === "v1 planner (course)" && x.learner_seed === r.learner_seed);
          diffs.push(r[k] - b[k]);
        }
        const ci = L.bootstrapMean(diffs, { seed: seed++ });
        paired.push({ comparison: variant + " minus v1 planner", seed_block: block, metric: k, learners: diffs.length,
          mean_diff: L.round(ci.mean, 4), lo: L.round(ci.lo, 4), hi: L.round(ci.hi, 4), learners_higher: diffs.filter((d) => d > 1e-12).length, learners_lower: diffs.filter((d) => d < -1e-12).length });
      }
    }
  }
  // Sensitivity: assumed memory growth and attendance, v1 planner against the app configuration.
  const sensitivity = [];
  for (const growth of [1.6, 2.2, 3.0]) for (const attendance of [0.6, 0.85, 1.0]) {
    const res = {};
    for (const variant of ["v1 planner (course)", "v2 planner + v2 scoring (app)"]) {
      res[variant] = [];
      for (let i = 0; i < o.sensLearners; i++) res[variant].push(simulateLearner(items, expressions, course, 8000 + i, o.days, { growth, attendance }, VARIANTS[variant]));
    }
    const d = (k) => L.round(L.mean(res["v2 planner + v2 scoring (app)"].map((r, i) => r[k] - res["v1 planner (course)"][i][k])), 4);
    sensitivity.push({ growth_factor: growth, attendance, learners: o.sensLearners,
      v1_attempts: L.round(L.mean(res["v1 planner (course)"].map((r) => r.attempts)), 2), v2_attempts: L.round(L.mean(res["v2 planner + v2 scoring (app)"].map((r) => r.attempts)), 2),
      v1_expected_recalled: L.round(L.mean(res["v1 planner (course)"].map((r) => r.expected_items_recalled_end)), 3), v2_expected_recalled: L.round(L.mean(res["v2 planner + v2 scoring (app)"].map((r) => r.expected_items_recalled_end)), 3),
      v1_mean_recall: L.round(L.mean(res["v1 planner (course)"].map((r) => r.mean_retention_end)), 4), v2_mean_recall: L.round(L.mean(res["v2 planner + v2 scoring (app)"].map((r) => r.mean_retention_end)), 4),
      diff_expected_recalled: d("expected_items_recalled_end"), diff_attempts: d("attempts") });
  }
  // Other interval schedules, app configuration only (v1 planner rows come from the first evaluation).
  const schedules = [];
  for (const [name, intervals] of Object.entries(SCHEDULES)) {
    const rows = [];
    for (let i = 0; i < o.learners; i++) rows.push(simulateLearner(items, expressions, intervals, 1000 + i, o.days, null, VARIANTS["v2 planner + v2 scoring (app)"]));
    schedules.push(Object.assign({ variant: "v2 planner + v2 scoring (app)", intervals: name }, describe(rows)));
  }
  const findings = {
    status: "simulation under an assumed forgetting model; not evidence of learning effect",
    variants: VARIANTS, seed_blocks: o.blocks, learners_per_block: o.learners, days: o.days,
    priority_rule: "due: 1 + min(1, overdue/interval) + (1 - last/100); not due: (1 - last/100) - days_until_due/interval",
    summary: summary.filter((r) => r.seed_block === "all"), paired: paired.filter((r) => r.seed_block === "all"), sensitivity, schedules,
  };
  return { raw, summary, paired, sensitivity, schedules, findings };
}

function figure(result) {
  const W = 760, H = 380, left = 80, right = 40, top = 70, bottom = 70;
  const rows = result.summary;
  const xs = rows.map((r) => r.attempts_mean), ys = rows.map((r) => r.mean_retention_end_mean);
  const xmin = Math.floor(Math.min(...rows.map((r) => r.attempts_p2_5)) / 20) * 20, xmax = Math.ceil(Math.max(...rows.map((r) => r.attempts_p97_5)) / 20) * 20;
  const ymin = Math.max(0, Math.floor(Math.min(...rows.map((r) => r.mean_retention_end_p2_5)) * 10) / 10), ymax = Math.min(1, Math.ceil(Math.max(...rows.map((r) => r.mean_retention_end_p97_5)) * 10) / 10);
  const x = (v) => left + (v - xmin) / (xmax - xmin) * (W - left - right);
  const y = (v) => top + (1 - (v - ymin) / (ymax - ymin)) * (H - top - bottom);
  const body = [L.text(20, 28, "Simulated workload and end-of-period recall, 60 days × " + rows[0].learners + " learners", "h"),
    L.text(20, 46, "Assumed exponential forgetting model · mean with 2.5–97.5% range across simulated learners", "s mut"),
    L.text(20, 62, "Describes planner mechanics; not a learning-effect measurement", "s mut")];
  for (let v = xmin; v <= xmax; v += 20) { body.push(L.line(x(v), top, x(v), H - bottom, "#eef2ef")); body.push(L.text(x(v), H - bottom + 16, String(v), "s mut", "middle")); }
  for (let v = ymin; v <= ymax + 1e-9; v += 0.1) { body.push(L.line(left, y(v), W - right, y(v), "#eef2ef")); body.push(L.text(left - 8, y(v) + 4, v.toFixed(1), "s mut", "end")); }
  body.push(L.text((left + W - right) / 2, H - 22, "word practice attempts per learner (workload)", "s mut", "middle"));
  body.push(L.text(18, (top + H - bottom) / 2, "mean recall probability at day 60", "s mut", "middle", " transform=\"rotate(-90 18 " + (top + H - bottom) / 2 + ")\""));
  rows.forEach((r, i) => {
    const c = L.PALETTE[i];
    body.push(L.line(x(r.attempts_p2_5), y(ys[i]), x(r.attempts_p97_5), y(ys[i]), c, 2));
    body.push(L.line(x(xs[i]), y(r.mean_retention_end_p2_5), x(xs[i]), y(r.mean_retention_end_p97_5), c, 2));
    body.push(L.circle(x(xs[i]), y(ys[i]), 6, c));
    // Labels go above the point, or below it for the lowest-recall schedule to avoid overlap.
    const below = ys[i] === Math.min(...ys);
    body.push(L.text(x(xs[i]) + 10, y(ys[i]) + (below ? 20 : -10), r.schedule, "m"));
  });
  return L.svgDoc(W, H, "Schedule simulation", body);
}

// Planner comparison: workload against expected items recalled at day 60, per variant (course intervals).
function figureV2(v2) {
  const rows = v2.summary.filter((r) => r.seed_block === "all");
  const W = 760, H = 400, left = 80, right = 40, top = 74, bottom = 70;
  const xmin = Math.floor(Math.min(...rows.map((r) => r.attempts_p2_5)) / 20) * 20, xmax = Math.ceil(Math.max(...rows.map((r) => r.attempts_p97_5)) / 20) * 20;
  const ymin = Math.floor(Math.min(...rows.map((r) => r.expected_items_recalled_end_p2_5))), ymax = Math.ceil(Math.max(...rows.map((r) => r.expected_items_recalled_end_p97_5)));
  const x = (v) => left + (v - xmin) / (xmax - xmin) * (W - left - right);
  const y = (v) => top + (1 - (v - ymin) / (ymax - ymin)) * (H - top - bottom);
  const body = [L.text(20, 28, "Lesson planner v1 and v2, 60 days × " + rows[0].learners + " simulated learners, course intervals", "h"),
    L.text(20, 46, "Assumed exponential forgetting model · mean with 2.5–97.5% range across learners · identical seeds", "s mut"),
    L.text(20, 62, "Describes planner mechanics; not a learning-effect measurement", "s mut")];
  for (let v = xmin; v <= xmax; v += 20) { body.push(L.line(x(v), top, x(v), H - bottom, "#eef2ef")); body.push(L.text(x(v), H - bottom + 16, String(v), "s mut", "middle")); }
  const step = ymax - ymin > 10 ? 2 : 1;
  for (let v = ymin; v <= ymax; v += step) { body.push(L.line(left, y(v), W - right, y(v), "#eef2ef")); body.push(L.text(left - 8, y(v) + 4, String(v), "s mut", "end")); }
  body.push(L.text((left + W - right) / 2, H - 22, "word practice attempts per learner (workload)", "s mut", "middle"));
  body.push(L.text(18, (top + H - bottom) / 2, "expected items recalled at day 60", "s mut", "middle", " transform=\"rotate(-90 18 " + (top + H - bottom) / 2 + ")\""));
  rows.forEach((r, i) => {
    const c = L.PALETTE[i % L.PALETTE.length], cx = x(r.attempts_mean), cy = y(r.expected_items_recalled_end_mean);
    body.push(L.line(x(r.attempts_p2_5), cy, x(r.attempts_p97_5), cy, c, 2));
    body.push(L.line(cx, y(r.expected_items_recalled_end_p2_5), cx, y(r.expected_items_recalled_end_p97_5), c, 2));
    body.push(L.circle(cx, cy, 6, c));
    body.push(L.rect(W - right - 250, top + 4 + i * 18, 10, 10, c));
    body.push(L.text(W - right - 234, top + 13 + i * 18, r.variant + " · " + (r.share_slots_weak_not_due * 100).toFixed(0) + "% not-due", "s"));
  });
  return L.svgDoc(W, H, "Planner comparison under the schedule simulation", body);
}

module.exports = { run, runV2, figure, figureV2, SCHEDULES, VARIANTS, ENGINE_V1, BASE_LEARNER, makeLearner, simulateLearner };
