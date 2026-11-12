// ===== Browser binding: connect the tested core modules to the page =====
// Storage prefers localStorage and falls back to memory when the browser blocks it.
const Core = globalThis.CoachCore;
const Store = Core.store.createStore(() => window.localStorage);
const DB_KEY = "english_coach_demo_v1";
const TRACE = Core.trace.createTrace(() => performance.now());
const coach = Core.coach.createCoach({
  items: SEED, expressions: EXPR, db: Store.get(DB_KEY, null) || {},
  save: (db) => Store.set(DB_KEY, db), trace: TRACE,
});
const DB = coach.db;
const ITEMS = coach.items;
const { TOPIC_CN, TOPICS, SIM_THRESHOLD, guessTopic } = Core.retrieval;
const { INTERVALS, PASS_SCORE, MASTERED_STAGE } = Core.scheduler;
const { FAIL, normalize } = Core.scoring;
const TOPIC_NAME = { cafe: "咖啡店", restaurant: "餐厅", shopping: "购物", travel: "旅行", smalltalk: "闲聊" };
const WORDS_PER_LESSON = coach.config.wordsPerLesson, CONV_TURNS = coach.config.convTurns;
const MAX_ROUNDS = 6, COMPACT_KEEP = 2;

function saveDB() { coach.saveDB(); }
function resetDB() { coach.resetDB(); TRACE.clear(); }
const today = () => coach.today();
const addDays = (n) => Core.scheduler.addDaysIso(today(), n);
const REDUCED_MOTION = !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
const sleep = (ms) => new Promise((r) => setTimeout(r, REDUCED_MOTION ? 0 : ms));
const deepCopy = (o) => JSON.parse(JSON.stringify(o));

// Tool functions keep the course names and arguments.
const pronounce_score = (target, heard, confidence) => coach.tools.pronounce_score(target, heard, confidence);
const query_word = (w) => coach.tools.query_word(w);
const pick_practice_item = (topic) => coach.tools.pick_practice_item(topic);
const query_my_history = (days) => coach.tools.query_my_history(days);
const find_expressions = (q, topic) => coach.tools.find_expressions(q, topic);
const recall_conversations = (q, k) => coach.tools.recall_conversations(q, k);
const record_practice = (id, score) => coach.recordPractice(id, score);
const build_memory_context = () => coach.memoryContext();
const startSession = () => coach.startSession();
const sessionResume = (input) => coach.sessionResume(input);

function downloadTrace() {
  const meta = { app: "english-speaking-coach offline demo", storage: Store.mode(), storage_note: Store.reason(),
    graph: coach.graphSpec(), exported_at_local_date: today() };
  const blob = new Blob([TRACE.exportJSON(meta)], { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "english-coach-trace-" + today() + ".json";
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
