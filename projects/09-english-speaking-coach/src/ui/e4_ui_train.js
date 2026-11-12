function showTraces(traces) {
  (traces || []).forEach((t) => {
    const id = "p" + (++traceSeq);
    addToolCard(id, t.name, t.args);
    // Graph-node tool calls are not timed separately, so no duration is shown.
    finishToolCard(id, typeof t.result === "object", t.result, null);
  });
}
function clearChips() { if (chipsEl && chipsEl.parentNode) chipsEl.parentNode.removeChild(chipsEl); chipsEl = null; }
function setChips(label, items, onPick) {
  clearChips();
  chipsEl = el("div", "chips");
  chipsEl.appendChild(el("span", null, label));
  items.forEach((t) => {
    const b = el("button", null, t); b.type = "button";
    b.addEventListener("click", () => onPick(t));
    chipsEl.appendChild(b);
  });
  chatBar.parentNode.insertBefore(chipsEl, chatBar);
}
// 对话练习的示例回答：挑今天还没用上的词，给出它的例句，点一下填进输入框
function convSamples() {
  const st = DB.session && DB.session.state;
  if (!st || !st.lesson_plan) return [];
  const said = " " + (st.conv_log || []).map((t) => normalize(t.user).join(" ")).join(" ") + " ";
  return st.lesson_plan.words.filter((w) => said.indexOf(" " + normalize(w.text).join(" ") + " ") < 0).slice(0, 3).map((w) => w.example);
}

function renderNode(r) {
  const d = r.data || {};
  trainTitle.textContent = NODE_TITLES[r.node] || "每日训练";
  showTraces(d.traces);
  (d.said || []).forEach((s) => addMessage("assistant", s));
  nodePanel.innerHTML = "";
  clearChips();
  chatBar.style.display = "none";
  const prompt = el("div", "node-prompt", d.prompt || "");
  if (d.kind === "choice") {
    nodePanel.appendChild(prompt);
    const group = el("div", "choice-group");
    (d.choices || []).forEach((c) => {
      const b = el("button", null, c); b.type = "button";
      b.addEventListener("click", () => advance(c));
      group.appendChild(b);
    });
    nodePanel.appendChild(group);
  } else if (d.kind === "word" || d.kind === "speak") {
    const card = d.card || {};
    const box = el("div", "word-card");
    if (card.total) box.appendChild(el("div", "word-progress", "第 " + (card.index + 1) + " / " + card.total + " 个词"));
    box.appendChild(el("div", "word-text", card.text || ""));
    if (card.phonetic || card.meaning) box.appendChild(el("div", "word-meaning", (card.phonetic || "") + "  " + (card.meaning || "")));
    const play = el("button", null, "听示范"); play.type = "button";
    play.addEventListener("click", () => speak(card.example || ""));
    box.append(el("div", "word-example", card.example || ""), play, makeReadControl("跟读后点语音，或直接输入你念的句子", card.example || ""));
    nodePanel.appendChild(box);
  } else if (d.kind === "chat") {
    nodePanel.appendChild(prompt);
    chatBar.style.display = "flex";
    setChips("示例回答（点一下填入）：", convSamples(), (t) => { inputEl.value = t; inputEl.focus(); });
    inputEl.focus();
  } else if (d.kind === "summary") {
    const box = el("div", "summary-card");
    box.appendChild(el("h2", null, "今日总结"));
    const sm = d.summary || {};
    (sm.words || []).forEach((w) => box.appendChild(el("div", "summary-row", w.text + "：" + w.score + " 分")));
    box.appendChild(el("div", "summary-row", "对话评分：" + sm.conversation_score + " 分"));
    nodePanel.appendChild(box);
  } else nodePanel.appendChild(prompt);
  scrollEnd();
}

// 往图里送一步：text 为 null 表示只读当前节点（进入训练 / 继续训练）
async function advance(text) {
  if (trainBusy) return;
  trainBusy = true;
  try {
    if (text !== null) { addMessage("user", text); await sleep(220); }
    renderNode(sessionResume(text));
  } catch (e) { addMessage("assistant", "出错了：" + e.message); } finally { trainBusy = false; }
}
function enterTraining() {
  showView("train");
  messagesEl.innerHTML = ""; nodePanel.innerHTML = ""; clearChips();
  chatBar.style.display = "none";
  return advance(null);
}
const FREE_SAMPLES = ["咖啡店点单怎么说", "refund 是什么意思", "我想练习", "我这周练了几次", "我之前是不是聊过旅行", "I very like coffee"];
function enterFree() {
  showView("free");
  nodePanel.innerHTML = ""; messagesEl.innerHTML = "";
  trainTitle.textContent = "自由聊天";
  chatBar.style.display = "flex";
  chat = { rounds: 0, compacted: 0, pending: null, confidence: 1 };
  setChips("试试问：", FREE_SAMPLES, (t) => { inputEl.value = ""; streamChat(t, true); });
  streamChat("", false, true);
}
function send() {
  const t = inputEl.value.trim();
  if (!t || busy) return;
  inputEl.value = "";
  streamChat(t, true);
}
function onSend() {
  if (mode === "train") { const t = inputEl.value.trim(); if (t) { inputEl.value = ""; advance(t); } } else send();
}
