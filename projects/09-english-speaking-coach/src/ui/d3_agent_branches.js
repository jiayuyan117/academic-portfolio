async function branchStartDay(text, topic, st, emit, call) {
  const h = await call("query_my_history", { days: 7 }, () => query_my_history(7));
  const tp = topic || (DB.user && DB.user.topics && DB.user.topics[0]) || "cafe";
  const q = TOPIC_CN[tp].split(" ")[0];
  const ex = parse(await call("find_expressions", { query: q, topic: tp }, () => find_expressions(q, tp)));
  const it = await call("pick_practice_item", { topic: tp }, () => pick_practice_item(tp));
  st.pending = it.item_id ? it : null;
  const hist = h.practice_count ? "最近 7 天你练了 " + h.practice_count + " 次" : "最近 7 天还没有练习记录，我们从头开始";
  const phr = ex.found ? "我从语料库里挑了一句地道表达：" + ex.hits[0].text + "（" + ex.hits[0].source + "）。" : "";
  await streamText(emit, "今天的安排：" + hist + "。" + phr + "\n先练一个词「" + it.text + "」（" + it.meaning + "），请跟读：\n" + it.example);
}
async function branchHistory(emit, call) {
  const r = await call("query_my_history", { days: 7 }, () => query_my_history(7));
  await streamText(emit, r.practice_count
    ? "最近 " + r.days + " 天你一共练了 " + r.practice_count + " 次：" + r.words.map((w) => w.text + "（最高 " + w.best_score + " 分）").join("、") + "。"
    : "最近 " + r.days + " 天还没有练习记录。要不要现在就来一个？说「我想练习」就行。");
}
async function branchRecall(text, emit, call) {
  const q = text.replace(/我|之前|是不是|有没有|聊过|说过|上次|吗|？|\?/g, "").trim() || text;
  const r = parse(await call("recall_conversations", { query: q, k: 3 }, () => recall_conversations(q, 3)));
  await streamText(emit, r.found ? "有的，你在 " + r.hits[0].date + " 说过：\"" + r.hits[0].text + "\"。"
    : "这个我暂时没有找到你以前说过的相关内容。聊过的内容会自动记下来，多练几次就有了。");
}
async function branchWord(text, emit, call) {
  const w = extractWord(text);
  const r = await call("query_word", { word: w }, () => query_word(w));
  await streamText(emit, r.length
    ? "「" + r[0].text + "」" + r[0].phonetic + "，意思是：" + r[0].meaning + "。" + (r.length > 1 ? "词库里还有：" + r.slice(1, 3).map((x) => x.text).join("、") + "。" : "") + "要不要跟读一句？说「我想练习」。"
    : "词库里没有「" + w + "」，这个我不乱说。可以换一个词，或者问我某个场景怎么说。");
}
async function branchExpr(text, topic, emit, call) {
  const r = parse(await call("find_expressions", topic ? { query: text, topic } : { query: text }, () => find_expressions(text, topic)));
  await streamText(emit, r.found
    ? "语料库里查到这几句地道的说法，我优先用原文：\n" + r.hits.slice(0, 3).map(listLine).join("\n") + "\n挑一句跟读，我来给你打分？"
    : "这个场景我暂时没有把握的说法，不想乱编。可以换个场景试试，比如咖啡店点单、问路、结账。");
}
async function branchPractice(topic, st, emit, call) {
  const it = await call("pick_practice_item", topic ? { topic } : {}, () => pick_practice_item(topic));
  st.pending = it.item_id ? it : null;
  await streamText(emit, it.item_id ? "好，来一个：「" + it.text + "」" + it.phonetic + "（" + it.meaning + "）。请跟读：\n" + it.example : it.message);
}
async function branchScore(text, st, emit, call) {
  const p = st.pending;
  const r = await call("pronounce_score", { target: p.example, heard: text, confidence: st.confidence, item_id: p.item_id }, () => {
    const x = pronounce_score(p.example, text, st.confidence, p.item_id);
    if (typeof x === "object") record_practice(p.item_id, x.score);
    return x;
  });
  st.confidence = 1;
  st.pending = r.score >= PASS_SCORE ? null : p;
  const miss = r.missed.length ? r.missed.join("、") : "";
  await streamText(emit, r.score >= 85 ? "太棒了，" + r.score + " 分！发音很清楚。想再来一个就说「我想练习」。"
    : r.score >= PASS_SCORE ? r.score + " 分，不错。" + (miss ? "没念清的词：" + miss + "。" : "") + "再说一遍冲高分？"
      : r.score + " 分，别灰心。" + (miss ? "重点练：" + miss + "。" : "") + "我们再来一次：" + p.example);
}
