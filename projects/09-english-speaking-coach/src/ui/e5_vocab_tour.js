// ================= 我的词库 =================
function vocabGroup(it) {
  const p = DB.progress[it.item_id];
  if (!p) return "new";
  return p.stage >= MASTERED_STAGE ? "mastered" : "learning";
}
function renderVocab() {
  const root = document.getElementById("vocab");
  root.innerHTML = "";
  [["new", "未学"], ["learning", "学习中"], ["mastered", "已掌握"]].forEach(([key, label]) => {
    const list = ITEMS.filter((it) => vocabGroup(it) === key);
    const box = el("section", "vocab-group");
    const h = el("h2", null, label + " ");
    h.appendChild(el("span", null, list.length + " 个"));
    box.appendChild(h);
    if (!list.length) box.appendChild(el("div", "vocab-empty", "暂无"));
    list.forEach((it) => {
      const p = DB.progress[it.item_id];
      const row = el("div", "vocab-item");
      row.append(el("div", "vi-text", it.text), el("div", null, it.meaning),
        el("div", "vi-meta", p ? "练了 " + p.times + " 次" : ""), el("div", "vi-meta", p ? "复习 " + p.next_review : ""));
      box.appendChild(row);
    });
    root.appendChild(box);
  });
}
function openVocab() { renderVocab(); vocabView.classList.add("show"); }

// ================= 演示路线 =================
function ensureUser() { if (!DB.user) { DB.user = { level: "PET", topics: ["cafe"], created: today() }; saveDB(); } }
function freshSession() { DB.session = null; saveDB(); }
function fastForwardWords(n) {
  sessionResume(null);
  for (let i = 0; i < n; i++) {
    const st = DB.session.state, w = st.lesson_plan.words[st.word_index];
    sessionResume(simulateRead(i % 3 === 1 ? "miss" : "good", w.example));
  }
}
function seedDemoData() {
  ensureUser();
  DB.progress = {}; DB.log = []; DB.convs = [];
  const picks = [[1, 92, 2], [2, 64, 0], [5, 88, 3], [6, 45, 0], [7, 71, 1], [8, 95, 3], [9, 58, 0], [12, 80, 2], [14, 76, 1], [15, 90, 3], [17, 52, 0], [18, 85, 2]];
  const days = [-6, -5, -4, -3, -2, -1, 0];
  picks.forEach(([id, sc, stage], i) => {
    const d = days[i % days.length];
    DB.progress[id] = { times: 1 + (i % 3), last_score: sc, stage, next_review: addDays(d + INTERVALS[stage]) };
    DB.log.push({ item_id: id, score: sc, date: addDays(d) });
  });
  DB.convs.push({ user: "I want to travel to Guangzhou Tower next weekend.", coach: "Sounds fun! How will you get there?", date: addDays(-3) },
    { user: "I'd like a latte, please.", coach: "Nice! Would you like it hot or iced?", date: addDays(-2) },
    { user: "Is this shirt on sale?", coach: "Good question! Yes, it is 20% off today.", date: addDays(-1) });
  freshSession();
}
function runTour(name) {
  if (name === "reset") { resetDB(); chat = { rounds: 0, compacted: 0, pending: null, confidence: 1 }; loadHome(); toast("已重置，回到新用户状态"); return; }
  if (name === "seed") { seedDemoData(); loadHome(); toast("已载入示例学习记录（练过一周，有待复习的词）"); return; }
  if (name === "setup") { resetDB(); loadHome(); toast("新用户首页：点「开始设置」走一遍选级别、定级、选话题、试课"); return; }
  if (name === "free") { enterFree(); return; }
  if (name === "vocab") { openVocab(); return; }
  ensureUser(); freshSession();
  if (name === "words") { loadHome(); enterTraining(); toast("学新词：点「念对了 / 漏掉几个词 / 念得不对」看评分"); }
  else if (name === "conv") { fastForwardWords(WORDS_PER_LESSON); loadHome(); enterTraining(); toast("已跳到对话练习：点示例回答，用上今天的词"); }
  else if (name === "resume") { fastForwardWords(2); loadHome(); toast("练到第 3 个词时退出了：首页出现「继续训练」，点它从断点接着练"); }
}
