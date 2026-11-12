const messagesEl = document.getElementById("messages");
const inputEl = document.getElementById("input");
const sendBtn = document.getElementById("send");
const micBtn = document.getElementById("mic");
const TOOL_LABELS = { pronounce_score: "发音评分", query_word: "查询词库", pick_practice_item: "挑一个词",
  find_expressions: "查地道表达", recall_conversations: "查聊过的内容", query_my_history: "查练习记录" };
const toolCards = {};

function toast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg; el.classList.add("show");
  clearTimeout(toast.t); toast.t = setTimeout(() => el.classList.remove("show"), 2600);
}
function scrollEnd() { messagesEl.scrollTop = messagesEl.scrollHeight; }
function addMessage(role, text, cls) {
  const el = document.createElement("div");
  el.className = "msg " + role + (cls ? " " + cls : "");
  el.textContent = text;
  messagesEl.appendChild(el); scrollEnd();
  return el;
}
function addDivider(from, to) {
  const el = document.createElement("div");
  el.className = "divider";
  el.textContent = "—— " + (from === to ? "第 " + from + " 轮" : "第 " + from + "–" + to + " 轮") + "已移出上下文 ——";
  messagesEl.appendChild(el); scrollEnd();
}
function shortArgs(args) {
  const s = Object.entries(args || {}).map(([k, v]) => k + "=" + (typeof v === "string" ? v : JSON.stringify(v))).join(", ");
  return s.length > 48 ? s.slice(0, 48) + "…" : s;
}
function prettyJson(v) {
  if (typeof v === "string") { try { return JSON.stringify(JSON.parse(v), null, 2); } catch (e) { return v; } }
  return JSON.stringify(v, null, 2);
}
function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

// 工具卡片：调工具时插入，转圈 → 打勾/叉，点开看参数和结果；调完不消失
function addToolCard(id, name, args) {
  const card = el("div", "tool-card running");
  card.dataset.tool = name;
  const head = el("button", "tool-head");
  head.type = "button";
  head.setAttribute("aria-expanded", "false");
  head.setAttribute("aria-controls", "body-" + id);
  head.append(el("span", "tool-icon"), el("span", "tool-name", name), el("span", "tool-label", TOOL_LABELS[name] || name),
    el("span", "tool-sum", shortArgs(args)), el("span", "tool-ms"));
  head.querySelector(".tool-icon").setAttribute("aria-hidden", "true");
  const body = el("div", "tool-body");
  body.id = "body-" + id;
  const a = el("div", "tool-block"), r = el("div", "tool-block tool-result");
  a.append(el("div", "tool-key", "参数"), el("pre", null, prettyJson(args || {})));
  r.append(el("div", "tool-key", "结果"), el("pre", null, "执行中……"));
  body.append(a, r);
  card.append(head, body);
  head.addEventListener("click", () => head.setAttribute("aria-expanded", String(card.classList.toggle("open"))));
  messagesEl.appendChild(card); scrollEnd();
  toolCards[id] = card;
  return card;
}
const RETRIEVAL_TOOLS = ["find_expressions", "recall_conversations"];
const RETRIEVAL_SHOW = 3;

function renderRetrievalCard(name, data) {
  const box = el("div", "retrieval-card");
  if (!data || !data.found) { box.appendChild(el("div", "rv-none", (data && data.message) || "没有找到相关的表达。")); return box; }
  const hits = data.hits || [];
  hits.forEach((h, i) => {
    const row = el("div", "rv-hit" + (i >= RETRIEVAL_SHOW ? " rv-extra" : ""));
    const main = el("div", "rv-main");
    main.appendChild(el("div", "rv-text", h.text));
    if (h.meaning) main.appendChild(el("div", "rv-meaning", h.meaning));
    const sim = el("div", "rv-sim"), bar = el("div", "rv-bar"), fill = document.createElement("div");
    fill.style.width = Math.max(0, Math.min(1, h.similarity)) * 100 + "%";
    bar.appendChild(fill);
    sim.append(bar, el("span", null, Number(h.similarity).toFixed(2)));
    row.append(main, sim);
    const src = name === "find_expressions" ? h.source : h.date;
    if (src) row.appendChild(el("div", "rv-source", src));
    box.appendChild(row);
  });
  if (hits.length > RETRIEVAL_SHOW) {
    const more = el("button", "rv-more", "查看全部命中（" + hits.length + "）");
    more.type = "button";
    more.addEventListener("click", () => {
      const open = box.classList.toggle("rv-open");
      more.textContent = open ? "收起" : "查看全部命中（" + hits.length + "）";
    });
    box.appendChild(more);
  }
  return box;
}
function finishToolCard(id, ok, result, ms) {
  const card = toolCards[id];
  if (!card) return;
  card.classList.remove("running");
  card.classList.add(ok ? "done" : "failed");
  card.querySelector(".tool-ms").textContent = ms == null ? "" : "计算 " + Number(ms).toFixed(2) + " ms";
  card.querySelector(".tool-result pre").textContent = prettyJson(result);
  if (ok && RETRIEVAL_TOOLS.indexOf(card.dataset.tool) >= 0) {
    try { card.insertAdjacentElement("afterend", renderRetrievalCard(card.dataset.tool, typeof result === "string" ? JSON.parse(result) : result)); } catch (e) { /* 退回纯文本 */ }
  }
  scrollEnd();
}
function speak(text) {
  if (!window.speechSynthesis) { toast("当前浏览器不支持朗读示范"); return; }
  window.speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  u.lang = "en-US"; u.rate = 0.9;
  window.speechSynthesis.speak(u);
}
