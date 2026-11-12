// ================= 启动与事件绑定 =================
sendBtn.addEventListener("click", onSend);
inputEl.addEventListener("keydown", (e) => { if (e.key === "Enter") onSend(); });
document.getElementById("newChat").addEventListener("click", enterFree);
document.getElementById("vocabBtn").addEventListener("click", openVocab);
document.getElementById("home-vocab").addEventListener("click", openVocab);
document.getElementById("vocab-close").addEventListener("click", () => vocabView.classList.remove("show"));
document.getElementById("startDay").addEventListener("click", () => streamChat(START_DAY_TEXT, true));
micBtn.addEventListener("click", () => listenOnce((t, c) => { inputEl.value = t; lastConfidence = c; }, micBtn));
btnSetting.addEventListener("click", enterTraining);
btnTraining.addEventListener("click", enterTraining);
btnResume.addEventListener("click", () => {
  if (confirm((homeState && homeState.message) || "继续上次的训练吗？")) enterTraining();
});
document.getElementById("back-home").addEventListener("click", loadHome);
document.getElementById("free-chat").addEventListener("click", enterFree);
document.querySelectorAll("[data-tour]").forEach((b) => b.addEventListener("click", () => runTour(b.dataset.tour)));

let zoomLevel = 1;
function setZoom(z) { zoomLevel = Math.max(0.8, Math.min(1.5, z)); document.getElementById("app").style.zoom = zoomLevel; }
document.getElementById("zoom-in").addEventListener("click", () => setZoom(zoomLevel + 0.1));
document.getElementById("zoom-out").addEventListener("click", () => setZoom(zoomLevel - 0.1));
window.addEventListener("error", (e) => { toast("页面出错：" + e.message); });
document.getElementById("export-trace").addEventListener("click", downloadTrace);
if (Store.mode() !== "localStorage") {
  const note = document.getElementById("storage-note");
  note.textContent = "浏览器禁止本地存储：本次练习记录只保存在内存中，关闭页面后会丢失。";
  note.hidden = false;
}

loadHome();
