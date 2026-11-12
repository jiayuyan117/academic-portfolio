#!/usr/bin/env node
// Build the single-file offline demo from src/. Usage:
//   node build.js          write app/english-coach.html
//   node build.js --check  fail if the committed file differs from a fresh build
"use strict";
const fs = require("node:fs");
const path = require("node:path");

const HERE = __dirname;
const SRC = path.join(HERE, "src");
const OUT = path.join(HERE, "app", "english-coach.html");
const CORE = ["scoring.js", "retrieval.js", "scheduler.js", "store.js", "trace.js", "coach.js"];
const UI = ["a_bind.js", "d1_agent_util.js", "d3_agent_branches.js", "d2_agent_turn.js", "d4_agent_reply.js",
  "e1_ui_cards.js", "e2_ui_chat.js", "e3_ui_home.js", "e4_ui_train.js", "e5_vocab_tour.js", "f_boot.js"];

const read = (p) => fs.readFileSync(p, "utf8").replace(/^\uFEFF/, "").replace(/\r\n/g, "\n");
// JSON embedded in <script> must not contain a closing tag sequence.
const dump = (p) => JSON.stringify(JSON.parse(read(p))).replace(/<\//g, "<\\/");

function build() {
  const css = read(path.join(SRC, "style.css")) + "\n" + read(path.join(SRC, "extra.css"));
  const data = "const SEED = " + dump(path.join(SRC, "data", "seed_items.json")) + ";\n" +
    "const EXPR = " + dump(path.join(SRC, "data", "expressions.json")) + ";\n";
  const js = ["\"use strict\";"]
    .concat(CORE.map((f) => "// ---- core/" + f + " ----\n" + read(path.join(SRC, "core", f))))
    .concat(UI.map((f) => "// ---- ui/" + f + " ----\n" + read(path.join(SRC, "ui", f))))
    .join("\n");
  if (/<\/script/i.test(js) || /<!--/.test(js)) throw new Error("script source contains a sequence that would end the inline script");
  const template = read(path.join(SRC, "template.html"));
  for (const marker of ["/*CSS*/", "/*DATA*/", "/*JS*/"]) {
    if (template.split(marker).length !== 2) throw new Error("template must contain " + marker + " exactly once");
  }
  // split/join avoids String.replace treating "$" in the sources as a pattern.
  const html = template.split("/*CSS*/").join(css).split("/*DATA*/").join(data).split("/*JS*/").join(js);
  return html.replace(/\n/g, "\r\n");
}

function main() {
  const html = build();
  if (process.argv.includes("--check")) {
    const current = fs.existsSync(OUT) ? fs.readFileSync(OUT, "utf8") : "";
    if (current !== html) { console.error("app/english-coach.html is out of date; run node build.js"); process.exit(1); }
    console.log("app/english-coach.html matches a fresh build (" + Buffer.byteLength(html) + " bytes)");
    return;
  }
  fs.mkdirSync(path.dirname(OUT), { recursive: true });
  fs.writeFileSync(OUT, html, "utf8");
  console.log("written app/english-coach.html, " + Buffer.byteLength(html) + " bytes");
}

if (require.main === module) main();
module.exports = { build, OUT, CORE, UI };
