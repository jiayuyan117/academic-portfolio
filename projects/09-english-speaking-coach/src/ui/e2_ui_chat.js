// 记忆卡片：新会话第一次回复前，显示这次带进对话的记忆
function addMemoryCard(data) {
  const card = el("div", "memory-card");
  card.appendChild(el("div", "memory-title", "本次带入的记忆"));
  let any = false;
  [["due_today", "今天该复习"], ["weakest", "分数最低"]].forEach(([key, label]) => {
    const items = (data && data[key]) || [];
    if (!items.length) return;
    any = true;
    card.appendChild(el("div", "memory-row", label + "：" + items.map((it) => it.text + "（" + it.last_score + "分）").join("、")));
  });
  if (!any) card.appendChild(el("div", "memory-row", "这是一位新同学，还没有练习记录"));
  messagesEl.appendChild(card); scrollEnd();
}

// 执行轨迹面板：本次请求的每一步列成一行（轮次、工具、参数、耗时、状态）
function renderTracePanel(steps, done) {
  if (!steps.length) return;
  const panel = el("div", "trace-panel");
  const failed = steps.filter((s) => !s.ok).length;
  const total = done && done.total_turns !== undefined ? done.total_turns : steps.length;
  const head = el("div", "trace-head");
  head.append(el("span", null, "执行轨迹"), el("span", "trace-stat", "总轮数 " + total + " · 总调用 " + steps.length + " 次" + (failed ? " · 失败 " + failed : "")));
  panel.appendChild(head);
  const table = document.createElement("table");
  const hr = document.createElement("tr");
  ["轮次", "工具", "参数", "计算耗时", "状态"].forEach((h) => hr.appendChild(el("th", null, h)));
  table.appendChild(hr);
  steps.forEach((s) => {
    const tr = document.createElement("tr");
    if (!s.ok) tr.className = "trace-fail";
    ["turn " + s.turn, TOOL_LABELS[s.name] || s.name, shortArgs(s.args), Number(s.ms).toFixed(2) + " ms", s.ok ? "成功" : "失败"]
      .forEach((t) => tr.appendChild(el("td", null, t)));
    table.appendChild(tr);
  });
  panel.appendChild(table);
  const exp = el("button", "trace-export", "导出本次会话轨迹 JSON");
  exp.type = "button";
  exp.addEventListener("click", downloadTrace);
  panel.appendChild(exp);
  messagesEl.appendChild(panel); scrollEnd();
}

// ===== 自由聊天 =====
let busy = false, lastConfidence = 1;
let chat = { rounds: 0, compacted: 0, pending: null, confidence: 1 };

async function streamChat(text, showUser, opening) {
  if (busy) return;
  busy = true;
  if (showUser) addMessage("user", text);
  let bubble = null;
  const steps = [], started = {};
  const emit = (ev) => {
    if (ev.type === "tool_start") {
      addToolCard(ev.id, ev.name, ev.args);
      started[ev.id] = { t0: performance.now(), turn: ev.turn, name: ev.name, args: ev.args };
      bubble = null;
    } else if (ev.type === "tool_end") {
      finishToolCard(ev.id, ev.ok, ev.result, ev.ms);
      const st = started[ev.id] || {};
      steps.push({ turn: st.turn, name: st.name, args: st.args, ok: ev.ok, ms: ev.ms });
    } else if (ev.type === "done") renderTracePanel(steps, ev);
    else if (ev.type === "memory") addMemoryCard(ev.data);
    else if (ev.type === "compacted") addDivider(ev.from_round, ev.to_round);
    else if (ev.type === "text") {
      if (!bubble) bubble = addMessage("assistant", "");
      bubble.textContent += ev.text; scrollEnd();
    }
  };
  try {
    chat.confidence = lastConfidence; lastConfidence = 1;
    if (opening) await openingTurn(chat, emit); else await chatTurn(text, chat, emit);
  } catch (e) {
    addMessage("assistant", "出错了：" + e.message);
  } finally { busy = false; }
}

// 语音识别：失败时给出明确提示，不让页面卡住
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
function listenOnce(onText, btn) {
  if (!SR) { toast("当前浏览器不支持语音识别，请直接输入，或点「模拟跟读」"); return; }
  let rec;
  try { rec = new SR(); } catch (e) { toast("语音识别无法启动，请直接输入"); return; }
  rec.lang = "en-US";
  rec.onresult = (e) => { const r = e.results[0][0]; onText(r.transcript, r.confidence); };
  rec.onerror = (e) => toast(e.error === "not-allowed" ? "没有麦克风权限，请允许后重试，或直接输入"
    : e.error === "network" ? "语音识别需要联网，请直接输入，或点「模拟跟读」" : "没听清，请再说一次，或直接输入");
  rec.onend = () => { if (btn) btn.classList.remove("listening"); };
  try { rec.start(); if (btn) btn.classList.add("listening"); } catch (e) { toast("语音识别无法启动，请直接输入"); }
}
