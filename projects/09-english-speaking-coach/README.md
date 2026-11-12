# 09 · English Speaking Coach: An Offline Applied-AI Prototype

A browser-based speaking coach that runs entirely offline: a rule-based coach,
word-level pronunciation scoring, a fixed training state machine, spaced review
and sparse-vector retrieval of everyday expressions. It grew out of a course
project (see [PROVENANCE.md](PROVENANCE.md)). This version separates the core
logic into tested modules and evaluates retrieval, scoring and scheduling with
reproducible scripts.

**No language model is called.** Coach replies come from hand-written rules.
Scoring, the state machine, review scheduling, retrieval and the tool cards are
real local computation. There is no backend, no deployment and no user study.

[Project brief](PROJECT.html) · [Open the offline demo](app/english-coach.html) ·
[Sources and authorship](PROVENANCE.md) · [Results folder](results/)

## Question and scope

Can a small offline prototype give a learner feedback that is explainable and
checkable? Each tool call, state transition and score in this demo can be
reproduced from its inputs. The evaluation asks three narrower questions:

1. **Retrieval.** How well does the shipped ranking find a suitable expression
   for a Chinese or English request, compared with simpler baselines? When
   does it answer a question it should decline?
2. **Scoring.** How does `score = round(100 × (0.7 × word similarity + 0.3 × ASR confidence))`
   respond to missing words, word order, homophones and confidence?
3. **Scheduling.** What does the daily lesson planner actually put in front of a
   learner under different review intervals?

## What runs where

| Component | Implementation | Evidence |
| --- | --- | --- |
| Pronunciation score | Port of Python `difflib.SequenceMatcher` over normalised words | 88 parity cases against Python `difflib`; boundary tests |
| Training route | State machine: onboarding → plan → learn words → conversation → summary; back edge when the conversation scores < 60 | Transition, back-edge, resume, 24-hour expiry and hop-limit tests |
| Spaced review | Stages with intervals [1, 3, 7, 15, 30] days; pass ≥ 60 moves up, a fail resets | Boundary and date tests; 60-day simulation |
| Retrieval | Chinese character bigrams + English words, term-frequency cosine, synonym expansion, +0.04 topic bonus, threshold 0.3 on √cosine | 62-query evaluation against four alternatives |
| Storage | `localStorage`, falling back to memory with a visible notice | Fake-storage tests for SecurityError, quota failure and corrupt JSON |
| Coach replies | Regular-expression routing and templates | Not evaluated as language quality |

## Architecture

```
src/core/      pure modules, loadable by Node (CommonJS) and the browser (global CoachCore)
  scoring.js    normalisation, SequenceMatcher port, pronunciation and conversation scores
  retrieval.js  tokeniser, cosine ranking, query expansion, abstention threshold
  scheduler.js  UTC date arithmetic, review stages, memory context, practice history
  coach.js      state machine and the six course tools; clock, RNG and storage are injected
  store.js      storage with memory fallback
  trace.js      exportable JSON trace of transitions and tool calls
src/ui/        browser layer (chat, training view, vocabulary page); a_bind.js wires core to the page
src/data/      60 lesson items and 42 expressions supplied by the course
build.js       concatenates src/ into app/english-coach.html (CRLF, deterministic, --check mode)
tests/         node:test suites, no dependencies
eval/          query set, rankers, scoring perturbations, schedule simulation
results/       generated CSV/JSON/SVG and a SHA-256 manifest
```

Because the core receives its clock, random-number generator and storage as
arguments, the same state machine runs in the browser and in Node tests and
simulations with a fake clock.

## Results

All numbers below come from `node eval/run_all.js` on 2026-11-12. Intervals are
95% percentile bootstrap intervals over queries (2,000 resamples, fixed seeds).
They describe resampling variation in a small constructed query set. They are
not estimates for real learners.

### Retrieval on an author-constructed query set

The [query set](eval/queries.json) has 50 answerable queries (30 lexical
Chinese, 14 Chinese paraphrases, 6 English) and 12 unanswerable ones. It was
written for this portfolio after reading the corpus and the synonym tables,
with AI-assisted drafting and a single annotator. It was not changed after the
first evaluation run. Documents with zero score are treated as not retrieved.

| Method (all 50 answerable) | Hit@1 | Hit@3 | MRR | nDCG@5 [95% CI] |
| --- | --- | --- | --- | --- |
| Keyword overlap | 0.66 | 0.76 | 0.715 | 0.687 [0.573, 0.795] |
| BM25 | 0.70 | 0.80 | 0.754 | 0.747 [0.633, 0.844] |
| BM25 + query expansion | 0.72 | 0.80 | 0.764 | 0.762 [0.654, 0.862] |
| Cosine, no expansion | 0.72 | 0.80 | 0.759 | 0.753 [0.636, 0.860] |
| **Shipped: cosine + expansion + topic** | 0.74 | 0.80 | 0.769 | 0.766 [0.649, 0.873] |

- The shipped ranking's nDCG@5 advantage over BM25 is **+0.019, paired 95% CI
  [−0.011, +0.049]**: 7 queries better, 41 tied, 2 worse. This set does not
  separate the methods overall.
- Expansion helps only when it fires. On the 10 queries that trigger a synonym
  or hint entry, the shipped ranking reaches nDCG@5 1.000, versus 0.896 for
  BM25 (+0.104 [+0.035, +0.186]). The tables were written by the same person
  who wrote the queries, so this subset favours expansion.
- **Paraphrases fail for every method**: nDCG@5 is 0.30–0.32 and Hit@3 0.36 on
  14 paraphrased Chinese queries (for example 我不吃肉 for *Do you have a
  vegetarian option?*). Lexical matching cannot bridge synonyms that are not in
  the hand-written table.

![Retrieval methods with bootstrap intervals](results/retrieval_methods.svg)

**Abstention.** The app answers when the top displayed similarity (√cosine) is
at least 0.30, i.e. raw cosine ≥ 0.09. At that threshold it answers 84% of
answerable queries (74% with a relevant top hit) and **wrongly answers 4 of 12
unanswerable queries**. Seven of the eight correctly declined queries scored
0.26–0.29, just under the threshold, only because they share the question
bigram 怎么 with the Chinese meanings of *How was your weekend?* (周末过得怎么样)
or *How's your day going?*. Removing such function bigrams, or using an
embedding model, would be the next step; neither is implemented.

![Answered versus false answers across thresholds](results/retrieval_threshold.svg)

### Pronunciation score: sensitivity and failure cases

Synthetic transcripts of the 60 lesson sentences ([full table](results/scoring_sensitivity.csv)):

| Edit (confidence 1.0) | Sentences | Mean score | Range | Pass rate (≥ 60) |
| --- | --- | --- | --- | --- |
| Exact | 60 | 100 | 100 | 100% |
| Drop one word | 60 | 93.1 | 86–96 | 100% |
| Keep only the first half | 60 | 79.4 | 77–86 | 100% |
| Swap two adjacent words | 60 | 87.3 | 77–92 | 100% |
| One homophone (here → hear) | 34 | 87.7 | 77–92 | 100% |
| Contraction spoken in full (I'd → I would) | 13 | 82.2 | 77–89 | 100% |
| Reverse word order | 60 | 43.8 | 38–72 | 3.3% |
| Empty transcript | 60 | 30 | 30 | 0% |

- The pass mark is lenient. At confidence 1.0 a word similarity of **0.42** is
  enough to pass; at confidence 0.6 it is 0.59. Saying only the first half of
  a sentence passed for all 60 sentences, even at confidence 0.6.
- Correct speech can lose points: a fully spoken contraction, an ASR homophone,
  digits (*1 cappuccino*) or a respelled name (*jang* for *Zhang*) scored
  79–85 at the confidences listed in [scoring_cases.csv](results/scoring_cases.csv).
  Text comparison cannot separate these from mispronunciation.
- Confidence alone is worth 30 points: perfect text at confidence 0 scores 70,
  and an empty transcript at confidence 1 scores 30.
- One dropped word costs 14 points in a 3-word sentence and 4 in a 9-word one.

This score measures agreement between the transcript and the target. It is not
a validated measure of pronunciation quality; no listener ratings were collected.

![Score sensitivity](results/scoring_sensitivity.svg)

### Review-schedule simulation (assumed learner model)

`eval/schedule_sim.js` drives the real state machine for 60 days with a fake
clock. Simulated learners attend on 85% of days and forget with an **assumed**
exponential model (recall = exp(−days / strength); strength × 2.2 after a
successful delayed recall). 100 learners per schedule, same seeds across
schedules ([summary](results/schedule_summary.csv), [sensitivity](results/schedule_sensitivity.csv)).

| Intervals | Word attempts per learner | Mean recall at day 60 | Lesson slots spent on "weakest, not due" |
| --- | --- | --- | --- |
| Course [1, 3, 7, 15, 30] | 296.8 (267–331) | 0.283 (0.195–0.381) | 62% |
| Short [1, 1, 2, 3, 5] | 377.6 (310–448) | 0.623 (0.371–0.849) | 25% |
| Long [2, 6, 14, 30, 60] | 269.4 (242–300) | 0.197 (0.148–0.270) | 71% |

Ranges are 2.5–97.5% across simulated learners.

- The planner's mechanics matter more than the intervals suggest. Each lesson
  first takes due items, then always adds the **three lowest-scored items even
  when they are not due**. Under the course intervals 62% of all lesson slots
  went to such items.
- New items come only from the user's first topic. Under the course and long
  intervals every simulated *cafe* learner had met all 22 cafe items, after
  which lessons only recycle them.
- Under every assumed growth factor tested (1.6, 2.2, 3.0), shorter intervals
  gave higher simulated recall at a higher workload. This ordering follows from
  the assumed model. It says nothing about real learners.

![Schedule simulation](results/schedule_simulation.svg)

## Engineering changes from the course submission

- **Testable core.** Scoring, retrieval, scheduling, storage and the state
  machine moved out of browser globals into `src/core/`, with time, randomness
  and storage injected. The UI keeps its original function names, and the
  browser and the tests use the same modules.
- **49 dependency-free tests** (`node:test`): Python `difflib` parity, score
  bounds, retrieval ordering and ties, review boundaries (59/60, stage cap,
  leap days), state transitions, the back edge, resume within 24 hours,
  expiry after 24 hours, the hop limit, storage fallback and a deterministic
  build.
- **Honest timing.** The original tool cards reported a 380–700 ms artificial
  delay as tool duration, and graph tool cards showed a fixed 40 ms. Cards now
  show the measured computation time, or nothing.
- **Latent bug fixed.** A non-numeric confidence made the score `NaN`; it now
  counts as 1.0, the course default.
- **Exportable trace.** A JSON file (`english-coach-trace/1`) records state
  transitions with their edge conditions, waits and tool calls with arguments,
  results and compute time.
- **Accessibility and mobile.** Tool-card headers are buttons with
  `aria-expanded`; the chat log is a live region; the page has a skip link and
  visible focus outlines; it reduces motion when the system asks; the layout
  was checked at 1280, 375 and 320 px. Blocked storage now shows a notice.
- **No overclaiming.** The demo footer no longer mentions a local LLM backend,
  because none is included here.

## Reproduce

Requires Node.js 22 or newer; nothing is installed. From this directory:

```sh
node --test "tests/*.test.js"   # 49 tests
node build.js                   # rebuild app/english-coach.html
node eval/run_all.js            # regenerate results/ (about 40 s)
node build.js --check && node eval/run_all.js --check   # byte-for-byte reproduction
```

`python tests/make_difflib_fixture.py` regenerates the parity fixture from
Python's standard library. The repository-level `tools/check_delivery.py`
verifies `results/manifest.json`, and `tools/check_browser.py` opens the demo
with all network requests blocked.

## Verification on 2026-11-12

Windows, Node.js 22.18.0:

```text
node --test "tests/*.test.js"   → tests 49, pass 49, fail 0
node build.js --check           → app/english-coach.html matches a fresh build
node eval/run_all.js --check    → results/: 21 files reproduced byte-for-byte
```

The browser check ran in Chrome with HTTP(S) blocked. It completed onboarding,
a lesson, a conversation and a free-chat tool call, exported a trace, and found
no horizontal overflow at 1280, 375 or 320 px. Linux runs are delegated to the
project workflow. Microphone input and speech synthesis need a real browser
session and were not tested automatically.

## Limitations

- The query set is small, constructed by one annotator who had seen the corpus,
  and not drawn from learners. The intervals cover only that set.
- The corpus has 42 expressions and the lesson bank 60 items, so absolute
  scores are not comparable with public retrieval benchmarks.
- Pronunciation scoring uses text from the browser's speech recognizer and its
  confidence. It cannot assess phonemes, stress or intonation.
- The schedule simulation tests mechanics under an assumed forgetting model. It
  is not evidence that any schedule improves learning.
- Coach replies are templates; conversation quality was not evaluated.
- The course-supplied data files are redistributed without an explicit
  licence; see PROVENANCE.md.

## 中文说明

本项目在课程作业「英语口语小助手」离线演示版基础上扩展。教练回复由内置规则生成，
不调用大模型；发音评分、状态图训练路线、间隔复习、检索与工具卡片均为浏览器本地真实计算。
本版把核心逻辑拆成可在 Node 中测试的模块（49 项测试全部通过），并用固定随机种子做了三项可复现评估：

- **检索**：作者构造的 50 条可回答查询加 12 条不可回答查询。现行方法 nDCG@5 为 0.766，
  BM25 为 0.747，配对差 +0.019（95% CI [−0.011, +0.049]），整体无法区分；同义改写查询
  所有方法都只有约 0.30。阈值 0.3 下，12 条不可回答查询中有 4 条被错误作答。
- **发音评分**：置信度为 1 时词序列相似度 0.42 即可及格；只念前一半句子在 60 句中全部及格；
  完整说出缩写、同音词或数字等正确发音会被扣分。该分数衡量转写文本与目标句的一致程度，不是经过验证的发音质量指标。
- **间隔复习模拟**：基于假设的遗忘模型，驱动真实状态图运行 60 天。课程间隔下 62% 的课时
  用于“分数最低但未到期”的词，这是备课规则本身的机制；模拟结果不代表真实学习效果。

数据与课程材料来源、AI 工具使用说明见 [PROVENANCE.md](PROVENANCE.md)。
