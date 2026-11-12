// chatTurn 分两段写：d2 是入口和分流，d3 是各个分支的回复
async function chatTurn(text, st, emit0) {
  text = text.trim();
  let reply = "";
  const emit = (ev) => { if (ev.type === "text") reply += ev.text; emit0(ev); };
  if (text === "/compact") {
    const removed = (st.rounds - st.compacted) - COMPACT_KEEP;
    if (removed > 0) { emit({ type: "compacted", from_round: st.compacted + 1, to_round: st.compacted + removed }); st.compacted += removed; }
    else await streamText(emit, "目前对话还很短，不需要压缩。");
    emit({ type: "done", total_turns: 0 });
    return;
  }
  st.rounds++;
  if (st.rounds - st.compacted > MAX_ROUNDS) {
    const to = st.rounds - MAX_ROUNDS;
    emit({ type: "compacted", from_round: st.compacted + 1, to_round: to });
    st.compacted = to;
  }
  let turn = 0;
  const call = (name, args, fn) => runTool(emit, ++turn, name, args, fn);
  const topic = guessTopic(text);
  const g = GRAMMAR_FIX.find((x) => x[0].test(text));

  if (text.indexOf(START_DAY_TEXT) >= 0) await branchStartDay(text, topic, st, emit, call);
  else if (g) await streamText(emit, "先鼓励一下：你敢开口就很棒！有一处可以改：" + g[2] + "。更自然的说法是 \"" + g[1] + "\"。你再完整说一遍？");
  else if (/练了几次|练过|练习记录|这周|本周|最近练|history/i.test(text)) await branchHistory(emit, call);
  else if (/之前|聊过|说过|上次|记得|earlier|did i (say|talk)/i.test(text)) await branchRecall(text, emit, call);
  else if (/什么意思|啥意思|怎么念|怎么读|怎么发音|音标|meaning|\bmean\b|pronounce/i.test(text)) await branchWord(text, emit, call);
  else if (/怎么说|如何说|表达|地道|说法|how (do|can|to) .*say/i.test(text) || (topic && /点单|点咖啡|问路|结账|试穿|打折|订房|退款|打包|点菜/.test(text))) await branchExpr(text, topic, emit, call);
  else if (/练习|出题|考考我|来一个|practice|quiz|test me/i.test(text)) await branchPractice(topic, st, emit, call);
  else if (st.pending && /[A-Za-z]/.test(text)) await branchScore(text, st, emit, call);
  else await streamText(emit, chatReply(text));

  DB.convs.push({ user: text, coach: reply, date: today() });
  saveDB();
  emit({ type: "done", total_turns: turn ? turn + 1 : 1, capped: false });
}
