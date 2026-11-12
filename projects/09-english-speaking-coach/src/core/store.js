// Persistence with graceful degradation: use a Web Storage object when it works,
// otherwise keep data in memory and report that it will not survive a reload.
(function (root, name, deps, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory.apply(null, deps.map((d) => require("./" + d + ".js")));
  } else {
    root.CoachCore = root.CoachCore || {};
    root.CoachCore[name] = factory.apply(null, deps.map((d) => root.CoachCore[d]));
  }
})(typeof globalThis !== "undefined" ? globalThis : this, "store", [], function () {
  "use strict";
  // getStorage is a function so that a SecurityError thrown on property access is caught.
  function createStore(getStorage) {
    let storage = null, reason = null;
    const mem = {};
    try {
      storage = getStorage ? getStorage() : null;
      if (!storage) throw new Error("storage unavailable");
      storage.setItem("__t", "1"); storage.removeItem("__t");
    } catch (e) { storage = null; reason = "unavailable: " + (e && e.name ? e.name : String(e)); }
    function degrade(e) {
      // Keep everything already persisted readable from memory after switching.
      reason = "write failed: " + (e && e.name ? e.name : String(e));
      storage = null;
    }
    return {
      get(k, d) {
        try {
          let v = mem[k];
          if (storage) { v = storage.getItem(k); if (v != null) mem[k] = v; }
          return v == null ? d : JSON.parse(v);
        } catch (e) { return d; }
      },
      set(k, v) {
        const s = JSON.stringify(v);
        mem[k] = s;
        if (storage) { try { storage.setItem(k, s); } catch (e) { degrade(e); } }
      },
      del(k) {
        if (storage) { try { storage.removeItem(k); } catch (e) { /* memory copy is removed below */ } }
        delete mem[k];
      },
      mode() { return storage ? "localStorage" : "memory"; },
      reason() { return reason; },
    };
  }
  return { createStore };
});
