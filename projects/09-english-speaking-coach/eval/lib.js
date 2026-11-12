// Shared helpers for the evaluation scripts: seeded RNG, bootstrap intervals,
// CSV/JSON serialisation with CRLF line endings, and a minimal SVG chart builder.
"use strict";

// Mulberry32: small deterministic PRNG, adequate for resampling and simulation.
function rng(seed) {
  let a = seed >>> 0;
  return function () {
    a = (a + 0x6D2B79F5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const mean = (xs) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : NaN);
function quantile(sorted, q) {
  if (!sorted.length) return NaN;
  const pos = (sorted.length - 1) * q, lo = Math.floor(pos), hi = Math.ceil(pos);
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo);
}
// Percentile bootstrap of the mean over units (queries). Paired when given several arrays.
function bootstrapMean(values, opts) {
  const o = Object.assign({ B: 2000, seed: 20261112, level: 0.95 }, opts || {});
  const r = rng(o.seed), n = values.length, stats = new Array(o.B);
  for (let b = 0; b < o.B; b++) {
    let s = 0;
    for (let i = 0; i < n; i++) s += values[Math.floor(r() * n)];
    stats[b] = s / n;
  }
  stats.sort((x, y) => x - y);
  const alpha = (1 - o.level) / 2;
  return { mean: mean(values), lo: quantile(stats, alpha), hi: quantile(stats, 1 - alpha), B: o.B, seed: o.seed };
}
const round = (x, d) => (x == null || Number.isNaN(x) ? null : Math.round(x * Math.pow(10, d == null ? 4 : d)) / Math.pow(10, d == null ? 4 : d));

function csv(rows, columns) {
  const cols = columns || Object.keys(rows[0] || {});
  const cell = (v) => {
    if (v == null) return "";
    const s = typeof v === "number" ? String(v) : Array.isArray(v) ? v.join("|") : String(v);
    return /[",\r\n]/.test(s) ? "\"" + s.replace(/"/g, "\"\"") + "\"" : s;
  };
  return [cols.join(",")].concat(rows.map((r) => cols.map((c) => cell(r[c])).join(","))).join("\r\n") + "\r\n";
}
const json = (obj) => JSON.stringify(obj, null, 2).replace(/\n/g, "\r\n") + "\r\n";

// ---------- SVG ----------
const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const PALETTE = ["#146964", "#c9a13b", "#7a8f99", "#b5532f", "#4b6fa8"];
function svgDoc(width, height, title, body) {
  return ["<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 " + width + " " + height + "\" width=\"" + width + "\" height=\"" + height + "\" role=\"img\" aria-labelledby=\"t\">",
    "<title id=\"t\">" + esc(title) + "</title>",
    "<style>text{font-family:system-ui,-apple-system,'Segoe UI',Arial,sans-serif;fill:#14252c}.s{font-size:12px}.m{font-size:13px}.h{font-size:15px;font-weight:700}.mut{fill:#586c74}</style>",
    "<rect width=\"100%\" height=\"100%\" fill=\"#ffffff\"/>"].concat(body).concat(["</svg>"]).join("\r\n") + "\r\n";
}
function text(x, y, s, cls, anchor, extra) {
  return "<text x=\"" + round(x, 1) + "\" y=\"" + round(y, 1) + "\" class=\"" + (cls || "s") + "\"" + (anchor ? " text-anchor=\"" + anchor + "\"" : "") + (extra || "") + ">" + esc(s) + "</text>";
}
function line(x1, y1, x2, y2, stroke, width, dash) {
  return "<line x1=\"" + round(x1, 1) + "\" y1=\"" + round(y1, 1) + "\" x2=\"" + round(x2, 1) + "\" y2=\"" + round(y2, 1) + "\" stroke=\"" + (stroke || "#14252c") + "\" stroke-width=\"" + (width || 1) + "\"" + (dash ? " stroke-dasharray=\"" + dash + "\"" : "") + "/>";
}
function rect(x, y, w, h, fill, extra) {
  return "<rect x=\"" + round(x, 1) + "\" y=\"" + round(y, 1) + "\" width=\"" + round(Math.max(0, w), 1) + "\" height=\"" + round(Math.max(0, h), 1) + "\" fill=\"" + fill + "\"" + (extra || "") + "/>";
}
function circle(x, y, r, fill, extra) {
  return "<circle cx=\"" + round(x, 1) + "\" cy=\"" + round(y, 1) + "\" r=\"" + r + "\" fill=\"" + fill + "\"" + (extra || "") + "/>";
}
function polyline(points, stroke, width, dash) {
  return "<polyline fill=\"none\" stroke=\"" + stroke + "\" stroke-width=\"" + (width || 2) + "\"" + (dash ? " stroke-dasharray=\"" + dash + "\"" : "") + " points=\"" + points.map((p) => round(p[0], 1) + "," + round(p[1], 1)).join(" ") + "\"/>";
}

module.exports = { rng, mean, quantile, bootstrapMean, round, csv, json, esc, PALETTE, svgDoc, text, line, rect, circle, polyline };
