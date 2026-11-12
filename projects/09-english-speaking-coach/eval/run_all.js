#!/usr/bin/env node
// Run every evaluation and write results/. Usage:
//   node eval/run_all.js          regenerate results/ and results/manifest.json
//   node eval/run_all.js --check  recompute in memory and fail if any committed result differs
"use strict";
const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");
const L = require("./lib.js");
const retrieval = require("./retrieval_eval.js");
const scoring = require("./scoring_eval.js");
const schedule = require("./schedule_sim.js");

const ROOT = path.resolve(__dirname, "..");
const RESULTS = path.join(ROOT, "results");
const load = (p) => JSON.parse(fs.readFileSync(path.join(ROOT, p), "utf8"));
const sha256 = (buf) => crypto.createHash("sha256").update(buf).digest("hex");
const INPUTS = ["src/data/seed_items.json", "src/data/expressions.json", "eval/queries.json",
  "src/core/scoring.js", "src/core/retrieval.js", "src/core/scheduler.js", "src/core/coach.js"];

function produce() {
  const seed = load("src/data/seed_items.json"), expr = load("src/data/expressions.json"), queries = load("eval/queries.json");
  const items = seed.map((it, i) => Object.assign({ item_id: i + 1 }, it));
  const ret = retrieval.run(expr, queries);
  const sc = scoring.run(items);
  const sim = schedule.run(seed, expr);
  const files = {
    "retrieval_metrics.csv": L.csv(ret.rows),
    "retrieval_paired.csv": L.csv(ret.paired),
    "retrieval_per_query.csv": L.csv(ret.perQuery),
    "retrieval_threshold.csv": L.csv(ret.thresholds),
    "retrieval_abstention.csv": L.csv(ret.abstention),
    "retrieval_summary.json": L.json(ret.summary),
    "retrieval_methods.svg": retrieval.figureMethods(ret),
    "retrieval_threshold.svg": retrieval.figureThreshold(ret),
    "scoring_sensitivity.csv": L.csv(sc.summary),
    "scoring_per_sentence.csv": L.csv(sc.perSentence),
    "scoring_confidence_sweep.csv": L.csv(sc.sweep),
    "scoring_cases.csv": L.csv(sc.cases),
    "scoring_findings.json": L.json(sc.findings),
    "scoring_sensitivity.svg": scoring.figure(sc),
    "schedule_summary.csv": L.csv(sim.summary),
    "schedule_paired.csv": L.csv(sim.paired),
    "schedule_sensitivity.csv": L.csv(sim.sensitivity),
    "schedule_learners.csv": L.csv(sim.raw.map((r) => Object.assign({}, r, { mean_retention_end: L.round(r.mean_retention_end, 6) }))),
    "schedule_findings.json": L.json(sim.findings),
    "schedule_simulation.svg": schedule.figure(sim),
  };
  const manifest = {
    generator: "node eval/run_all.js", node_major: Number(process.versions.node.split(".")[0]),
    note: "All files are deterministic: fixed seeds, no timestamps. --check recomputes them and compares bytes.",
    inputs: Object.fromEntries(INPUTS.map((p) => [p, sha256(fs.readFileSync(path.join(ROOT, p)))])),
    results: Object.fromEntries(Object.keys(files).sort().map((n) => [n, sha256(Buffer.from(files[n], "utf8"))])),
  };
  files["manifest.json"] = L.json(manifest);
  return files;
}

function main() {
  const t0 = Date.now();
  const files = produce();
  if (process.argv.includes("--check")) {
    const bad = Object.keys(files).filter((n) => {
      const p = path.join(RESULTS, n);
      return !fs.existsSync(p) || fs.readFileSync(p, "utf8") !== files[n];
    });
    const extra = fs.existsSync(RESULTS) ? fs.readdirSync(RESULTS).filter((n) => !(n in files)) : [];
    if (bad.length || extra.length) {
      console.error("results differ from a fresh run: " + bad.concat(extra.map((n) => n + " (unexpected)")).join(", "));
      process.exit(1);
    }
    console.log("results/: " + Object.keys(files).length + " files reproduced byte-for-byte in " + (Date.now() - t0) + " ms");
    return;
  }
  fs.mkdirSync(RESULTS, { recursive: true });
  for (const [n, content] of Object.entries(files)) fs.writeFileSync(path.join(RESULTS, n), content, "utf8");
  console.log("wrote " + Object.keys(files).length + " files to results/ in " + (Date.now() - t0) + " ms");
}

if (require.main === module) main();
module.exports = { produce };
