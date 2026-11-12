function chatReply(t) {
  if (/^(hi|hello|hey|你好)/i.test(t)) return "Hi there! Nice to meet you. 你今天想练什么？可以说「我想练习」，或者问我「咖啡店点单怎么说」。";
  if (/thank|谢谢/i.test(t)) return "You're welcome! 继续加油，每天十分钟就有进步。";
  if (/how are you|最近怎么样/i.test(t)) return "I'm doing great, thanks! How about you? 试着用英文回答我。";
  if (/coffee|latte|咖啡/i.test(t)) return "Great choice! 咖啡店点单的句型我这里有，问我「咖啡店点单怎么说」试试。";
  if (/weekend|周末/i.test(t)) return "Sounds fun! What do you usually do on weekends? 用英文说一句，我帮你看表达。";
  if (/[\u4e00-\u9fff]/.test(t) && !/[A-Za-z]{3,}/.test(t)) return "听起来不错。试着用英文再说一遍？比如「我想练习」之后跟读例句，或者问我某个场景怎么说。";
  return "Nice sentence! 再多说一句我来帮你看表达。想练习的话说「我想练习」，想学表达可以问「点单怎么说」。";
}

async function openingTurn(st, emit) {
  const ctx = build_memory_context();
  emit({ type: "memory", data: ctx });
  await sleep(300);
  const due = ctx.due_today.slice(0, 3).map((x) => x.text);
  await streamText(emit, due.length
    ? "Welcome back! 今天该复习：" + due.join("、") + "。点「开始今天的训练」，或者直接跟我聊。"
    : "Hi! I'm your English speaking coach. 我是你的英语口语教练。想练什么都可以说，也可以点「开始今天的训练」。");
  emit({ type: "done", total_turns: 1 });
}
