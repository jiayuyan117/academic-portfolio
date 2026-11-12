// Session trace: an append-only list of graph transitions and tool calls that can be
// exported as JSON. Times are offsets from the start of the trace, in milliseconds.
(function (root, name, deps, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory.apply(null, deps.map((d) => require("./" + d + ".js")));
  } else {
    root.CoachCore = root.CoachCore || {};
    root.CoachCore[name] = factory.apply(null, deps.map((d) => root.CoachCore[d]));
  }
})(typeof globalThis !== "undefined" ? globalThis : this, "trace", [], function () {
  "use strict";
  const SCHEMA = "english-coach-trace/1";
  const MAX_EVENTS = 2000;
  function createTrace(clock) {
    const now = clock || (() => Date.now());
    let start = now(), events = [], seq = 0, dropped = 0;
    function add(kind, fields) {
      const ev = Object.assign({ seq: ++seq, kind, t_ms: Math.round(now() - start) }, fields);
      events.push(ev);
      if (events.length > MAX_EVENTS) { events.shift(); dropped++; }
      return ev;
    }
    return {
      transition(from, to, condition) { return add("transition", { from, to, condition: condition || "always" }); },
      wait(node) { return add("wait", { node }); },
      tool(name, args, ok, result, computeMs, source) {
        return add("tool", { name, args, ok, compute_ms: computeMs, source: source || "chat", result });
      },
      note(text) { return add("note", { text }); },
      events() { return events.slice(); },
      clear() { start = now(); events = []; seq = 0; dropped = 0; },
      exportJSON(meta) {
        return JSON.stringify({ schema: SCHEMA, exported_events: events.length, dropped_events: dropped,
          meta: meta || {}, events }, null, 2);
      },
    };
  }
  return { SCHEMA, MAX_EVENTS, createTrace };
});
