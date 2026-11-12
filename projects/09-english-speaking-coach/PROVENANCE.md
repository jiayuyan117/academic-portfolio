# Source, rights and authorship

## Course origin

This project started as the author's submission for a course assignment,
"英语口语小助手" (English speaking assistant), filed as
`3224003025-闫佳玉-英语口语小助手-网页源代码.zip`. The submission was an offline
single-file demo with modular sources (`src/*.js`, CSS, an HTML template and a
Python `build.py`).

The course was taught as six lessons of step-by-step briefs written as prompts
for the Trae AI coding assistant. The briefs fixed several design decisions
that this project keeps:

- the pronunciation formula `round(100 × (0.7 × difflib word similarity + 0.3 × confidence))`;
- review intervals `[1, 3, 7, 15, 30]` and the pass mark of 60;
- the onboarding and daily-training graph, including the back edge below 60
  that keeps the lesson plan and clears progress;
- resumption within 24 hours and the six tool names.

The course version used a FastAPI backend, a local Ollama model, `bge-m3`
embeddings and ChromaDB. None of that is included here, and nothing in this
repository was measured with it. The offline demo replaced those parts with
rules and sparse vectors, and this project evaluates only the offline code.

Course slides, PDFs, lesson briefs and images are **not** redistributed.

## Data files

`src/data/expressions.json` (42 expressions) has the same parsed content as
the file distributed with lesson 4. `src/data/seed_items.json` (60 lesson
items) is the instructor-supplied word list referred to in lesson 3. Both are
included unchanged because the demo cannot run without them. They contain
short everyday phrases, Chinese glosses, phonetic transcriptions and example
sentences.

The `source` labels in the expression file (for example 《走遍美国》 or BBC
Learning English) were assigned by the course materials and were not checked
against the original works. No licence for redistributing either file was
stated. They will be removed or replaced on request. Repository MIT terms
apply to the new code, not to these files.

`eval/queries.json` was written for this portfolio. Its queries and relevance
grades are constructed, not collected from learners.

## What changed in this repository

Compared with the course submission: the core logic was rewritten into
injectable modules (`src/core/`), the Python build script was replaced by
`build.js`, and the following were added: the test suite, the `difflib` parity
fixture, the evaluation scripts and results, trace export, the storage notice,
accessibility and mobile fixes, the timing correction for tool cards and the
project pages. The UI files in `src/ui/` keep the submission's structure and
Chinese interface text with targeted edits.

## Authorship and AI assistance

- **Author:** 闫佳玉 / Jiayu Yan.
- The course workflow used an AI coding assistant (Trae) to implement the
  instructor's briefs. How much of the original submission was generated that
  way was not separately recorded.
- AI tools were used substantially for coding, testing, evaluation design and
  English editing in this portfolio extension. Automated tests and the
  reproduction checks verify the software's behaviour; they do not establish
  authorship or validate every conclusion.
- **Not claimed:** a language-model coach, a deployed service, real users,
  measured learning outcomes or validated pronunciation assessment.

## 来源与署名（中文）

本项目源自闫佳玉的课程作业「英语口语小助手」离线演示版。课程以写给 Trae AI 编程助手的分步提示词授课，
评分公式、复习间隔、及格线、状态图路线和 24 小时续练规则由课程规定；两份数据文件由课程提供，
原样保留，课程未说明转载许可，如有需要可删除或替换。课程讲义、PPT、PDF 和图片均未放入仓库。
课程原版使用的 FastAPI、Ollama、bge-m3 与 ChromaDB 不在本仓库中，也未据此测量任何结果。
本次作品集扩展大量借助 AI 工具完成编程、测试、评估设计与英文润色；自动化测试只验证软件行为，不证明作者身份。
