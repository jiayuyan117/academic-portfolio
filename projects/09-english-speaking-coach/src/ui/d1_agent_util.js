// ===== Free-chat coach: rule-based routing in this offline demo; events mimic the course backend's SSE format =====
const START_DAY_TEXT = "开始今天的训练";
const TOOL_ANIMATION_MS = 260;
let toolSeq = 0;

// The spinner delay is presentation only. compute_ms measures the tool function itself.
async function runTool(emit, turn, name, args, fn) {
  const id = "tool" + (++toolSeq);
  emit({ type: "tool_start", id, name, args, turn });
  await sleep(TOOL_ANIMATION_MS);
  let result;
  const t0 = performance.now();
  try { result = fn(); } catch (e) { result = FAIL + e.message; }
  const computeMs = Math.round((performance.now() - t0) * 100) / 100;
  const ok = !(typeof result === "string" && result.indexOf(FAIL) === 0);
  TRACE.tool(name, args, ok, typeof result === "string" ? safeParse(result) : result, computeMs, "chat:turn " + turn);
  emit({ type: "tool_end", id, ok, result, ms: computeMs });
  return result;
}
function safeParse(s) { try { return JSON.parse(s); } catch (e) { return s; } }
async function streamText(emit, text) {
  for (let i = 0; i < text.length; i += 3) { emit({ type: "text", text: text.slice(i, i + 3) }); await sleep(16); }
}
const parse = (r) => (typeof r === "string" ? JSON.parse(r) : r);

const STOP = /\b(what|does|do|is|the|word|mean|means|meaning|of|how|to|pronounce|say|a|an|i|you|can)\b/gi;
function extractWord(text) {
  const en = text.replace(STOP, " ").match(/[A-Za-z][A-Za-z' -]*/g);
  if (en) return en.map((s) => s.trim()).filter(Boolean).sort((a, b) => b.length - a.length)[0] || "";
  return text.replace(/是什么意思|什么意思|啥意思|怎么念|怎么读|怎么发音|音标|的|是|吗|请问|这个词|单词/g, "").trim();
}
const GRAMMAR_FIX = [
  [/\bi very like\b/i, "I like it very much", "very 不能直接修饰动词 like"],
  [/\b(he|she|it) don't\b/i, "He/She/It doesn't", "第三人称单数否定用 doesn't"],
  [/\bmore better\b/i, "better", "better 本身就是比较级，不用再加 more"],
  [/\bi am agree\b/i, "I agree", "agree 是动词，前面不用 am"],
];
function listLine(h, i) {
  return (i + 1) + ". " + h.text + "  " + h.meaning + (h.note ? "（" + h.note + "）" : "") + (h.source ? " ——出处：" + h.source : "");
}
