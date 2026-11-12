"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { createStore } = require("../src/core/store.js");

function fakeStorage(opts) {
  const o = opts || {}, data = {};
  let writes = 0;
  return {
    data,
    setItem(k, v) {
      writes++;
      if (o.failAfter != null && writes > o.failAfter) { const e = new Error("quota"); e.name = "QuotaExceededError"; throw e; }
      data[k] = String(v);
    },
    getItem(k) { return Object.prototype.hasOwnProperty.call(data, k) ? data[k] : null; },
    removeItem(k) { delete data[k]; },
  };
}

test("uses working storage and round-trips JSON", () => {
  const ls = fakeStorage();
  const s = createStore(() => ls);
  s.set("k", { a: [1, 2] });
  assert.equal(s.mode(), "localStorage");
  assert.deepEqual(s.get("k"), { a: [1, 2] });
  assert.equal(ls.data.k, "{\"a\":[1,2]}");
  assert.equal(ls.data.__t, undefined);
});

test("falls back to memory when accessing storage throws (e.g. SecurityError)", () => {
  const s = createStore(() => { const e = new Error("denied"); e.name = "SecurityError"; throw e; });
  assert.equal(s.mode(), "memory");
  assert.match(s.reason(), /SecurityError/);
  s.set("k", 1);
  assert.equal(s.get("k"), 1);
  s.del("k");
  assert.equal(s.get("k", "default"), "default");
});

test("falls back to memory when storage is missing", () => {
  const s = createStore(() => undefined);
  assert.equal(s.mode(), "memory");
  s.set("x", [1]);
  assert.deepEqual(s.get("x"), [1]);
});

test("a quota error during a write keeps the latest value readable from memory", () => {
  const ls = fakeStorage({ failAfter: 2 }); // probe write + one real write succeed
  const s = createStore(() => ls);
  s.set("db", { v: 1 });
  assert.equal(s.mode(), "localStorage");
  s.set("db", { v: 2 });
  assert.equal(s.mode(), "memory");
  assert.match(s.reason(), /QuotaExceededError/);
  assert.deepEqual(s.get("db"), { v: 2 });
  assert.equal(ls.data.db, "{\"v\":1}");
});

test("values read before a failure stay available after switching to memory", () => {
  const ls = fakeStorage({ failAfter: 1 });
  ls.data.saved = "{\"old\":true}";
  const s = createStore(() => ls);
  assert.deepEqual(s.get("saved"), { old: true });
  s.set("other", 1);
  assert.equal(s.mode(), "memory");
  assert.deepEqual(s.get("saved"), { old: true });
});

test("corrupt JSON returns the supplied default instead of throwing", () => {
  const ls = fakeStorage();
  ls.data.db = "{not json";
  const s = createStore(() => ls);
  assert.equal(s.get("db", null), null);
});
