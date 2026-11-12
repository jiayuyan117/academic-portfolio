// ================= 训练首页与每日训练 =================
const homeEl = document.getElementById("home");
const trainingEl = document.getElementById("training");
const vocabView = document.getElementById("vocab-view");
const homeBody = document.getElementById("home-body");
const nodePanel = document.getElementById("node-panel");
const chatBar = document.getElementById("chat-bar");
const trainTitle = document.getElementById("train-title");
const btnSetting = document.getElementById("start-setting");
const btnTraining = document.getElementById("start-training");
const btnResume = document.getElementById("resume-training");
const SETUP_NODES = ["onboarding_start", "setup_level", "placement_test", "choose_topic", "trial_lesson"];
const NODE_TITLES = { setup_level: "选级别", placement_test: "定级测试", choose_topic: "选话题", trial_lesson: "试一课",
  plan_lesson: "备课", learn_words: "学新词", conversation: "对话练习", summary: "今日总结" };
let mode = "home", homeState = null, trainBusy = false, traceSeq = 0;
let chipsEl = null;

function showView(view) {
  homeEl.style.display = view === "home" ? "block" : "none";
  trainingEl.style.display = view === "home" ? "none" : "block";
  trainingEl.className = view === "free" ? "free" : "train";
  vocabView.classList.remove("show");
  mode = view;
}
function progressText(r) {
  const ov = (r.data && r.data.overview) || {};
  if (r.node === "learn_words") return "学新词·第 " + (ov.word_index + 1) + " 个";
  if (r.node === "conversation") return "对话练习·第 " + (ov.turn + 1) + " 轮";
  return NODE_TITLES[r.node] || r.node;
}
function renderHome(r) {
  const ov = (r.data && r.data.overview) || {};
  btnSetting.style.display = btnTraining.style.display = btnResume.style.display = "none";
  homeBody.innerHTML = "";
  const h = el("h2"), p = el("p");
  homeBody.append(h, p);
  if (SETUP_NODES.indexOf(r.node) >= 0) {
    h.textContent = "欢迎来到英语口语教练";
    p.textContent = "先花一分钟做个设置：选级别、选话题、试一课，之后每天一键开始训练。";
    btnSetting.style.display = "inline-block";
    homeBody.appendChild(el("div", "tour-hint", "演示提示：页面最上方的绿色按钮是演示路线，点一下就能直达对应功能；也可以一步步自己点。"));
  } else if (r.resume) {
    h.textContent = "你有一次没结束的训练";
    p.textContent = "上次停在：" + progressText(r);
    btnResume.style.display = "inline-block";
  } else {
    h.textContent = "今天的训练";
    p.textContent = "级别 " + (ov.level || "—") + " · 话题 " + (TOPIC_NAME[ov.topic] || ov.topic || "—");
    if (ov.words && ov.words.length) homeBody.appendChild(el("p", "home-words", "今天练：" + ov.words.join("、")));
    if (r.message) homeBody.appendChild(el("p", "home-note", r.message));
    btnTraining.style.display = "inline-block";
  }
}
function loadHome() {
  showView("home");
  try { homeState = startSession(); renderHome(homeState); } catch (e) { homeBody.textContent = "加载失败：" + e.message; }
}
function simulateRead(kind, target) {
  const w = target.replace(/[.,?!]/g, "").split(/\s+/);
  if (kind === "good") return target;
  if (kind === "miss") return w.filter((_, i) => i % 3 !== 1).join(" ");
  return w[0] + " uh";
}
// 跟读控件：输入框 + 提交 + 语音；下面一行"模拟跟读"用来在没有麦克风时演示评分
function makeReadControl(placeholder, target) {
  const wrap = el("div");
  const row = el("div", "read-row");
  const input = el("input"); input.type = "text"; input.placeholder = placeholder;
  const mic = el("button", null, "语音"); mic.type = "button";
  mic.addEventListener("click", () => listenOnce((t) => { input.value = t; }, mic));
  const ok = el("button", "primary", "提交"); ok.type = "button";
  const submit = () => { const t = input.value.trim(); if (t) advance(t); };
  ok.addEventListener("click", submit);
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") submit(); });
  row.append(input, mic, ok);
  const sim = el("div", "sim-row");
  sim.appendChild(el("span", null, "模拟跟读（演示用）："));
  [["good", "念对了"], ["miss", "漏掉几个词"], ["bad", "念得不对"]].forEach(([k, label]) => {
    const b = el("button", null, label); b.type = "button";
    b.addEventListener("click", () => advance(simulateRead(k, target)));
    sim.appendChild(b);
  });
  wrap.append(row, sim);
  return wrap;
}
