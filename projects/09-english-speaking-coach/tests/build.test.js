"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const { build, OUT } = require("../build.js");

test("committed single-file demo equals a fresh, deterministic build", () => {
  const a = build(), b = build();
  assert.equal(a, b);
  assert.equal(fs.readFileSync(OUT, "utf8"), a);
  assert.ok(!/\r(?!\n)/.test(a) && !/[^\r]\n/.test(a), "line endings must be CRLF only");
});

test("built demo loads no external resources and its inline script parses", () => {
  const html = build();
  assert.ok(!/<(script|img|link|iframe)[^>]+(src|href)=["']?(https?:)?\/\//i.test(html));
  const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)];
  assert.equal(scripts.length, 1);
  assert.doesNotThrow(() => new vm.Script(scripts[0][1]));
});

test("core modules register in a browser-like global without CommonJS", () => {
  const html = build();
  const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
  const core = script.slice(0, script.indexOf("// ---- ui/a_bind.js ----"));
  const sandbox = { console };
  sandbox.globalThis = sandbox;
  vm.runInNewContext(core, sandbox);
  assert.deepEqual(Object.keys(sandbox.CoachCore).sort(), ["coach", "retrieval", "scheduler", "scoring", "store", "trace"]);
  assert.equal(sandbox.CoachCore.scoring.pronounceScore("Take it easy.", "take it easy").score, 100);
});
