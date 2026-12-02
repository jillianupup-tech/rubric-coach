# Rubric Coach · Feedback into progress

A working, local, two-role classroom dashboard built from Zijia Luo's EDUC 6192 Rubric Coach. The original grading engine is reused; the original Gradio interface is preserved as `legacy_app.py`.

The core experience is **submit → teacher-reviewed feedback → actionable revision tasks → second draft → teacher-confirmed progress**.

## 快速打开

在 Mac 上双击 **Start Dashboard.command**。终端窗口保持打开，浏览器会自动打开 `http://127.0.0.1:7862`。登录页面可选择 Teacher 或 Student。

如果系统没有允许双击启动，也可以在本文件所在目录运行：

```sh
python3 app.py --open-browser
```

手动评分、作业发布、两轮提交、班级统计和 TXT/MD 导入只需要 Python 3.10+。首次启动自动生成虚构示例班级；提交和反馈保存到 `data/rubric-coach.sqlite3`，重启后保留。登录会话在服务重启后需要重新建立。

## Demo accounts

All default demo passwords: `learn-together`.

| Role | Email | Starting example |
|---|---|---|
| Teacher | teacher@rubric.local | Publish assignments, review work, check progress |
| Student | maya@rubric.local | First-draft feedback; ready to write a revision |
| Student | leo@rubric.local | First draft submitted; teacher review pending |
| Student | ava@rubric.local | Two drafts submitted; compare and review the revision |
| Student | noah@rubric.local | No submission; try a new first draft |

These descriptions refer to a freshly initialized classroom. Actions change the saved state. The working copy delivered with this project also contains an illustrative, manually reviewed and published second-draft review for Ava, created during browser verification. A source-only ZIP starts from the initial examples above.

## Try the full workflow

1. Sign in as the teacher and publish an assignment using **New assignment**. Build the rubric with the table editor: criterion names, score levels, and descriptions. No special markup is required.
2. Sign out and sign in as Noah. Open the assignment, paste a response or import a file, check the submission box, and submit.
3. Return as the teacher. Open **Review workspace**, choose scores, explain them, quote evidence, and write specific revision tasks. Save a private draft or publish it.
4. Return as Noah. Read **My feedback**, open the second draft, change the response, and explain what changed and why.
5. Return as the teacher. Compare **Second draft**, **Original draft**, and **What changed**. Grade the revision and mark each previous task as resolved, partially resolved, or still needing work. Publish.
6. Open **Class progress** as the teacher or **My progress** as Noah to see the published results.

You can switch between accounts by signing out. Same-browser tabs share the current account session; use separate browser profiles if you want two roles open simultaneously. Use the refresh button after another account changes classroom data.

## Features

- Separate teacher and student dashboards with authenticated, server-checked roles.
- Durable assignment, first-draft, second-draft, and feedback records in SQLite.
- Student-specific access: no other students' work, AI drafts, or unpublished teacher feedback in student API responses.
- Rubric table editor with editable criteria, maximum/step range controls, individual point values, score descriptions, shared guidance, and preview.
- Conservative Word/table import: explicit score columns or Criterion / Points / Description rows are arranged into the editor; ambiguous prose is preserved for teacher input rather than guessed.
- Teacher review with permitted-score validation and feedback for every rubric criterion.
- Evidence quotes are limited to 30 words and checked against the submitted answer. Scores above the minimum require a supporting quote. This verifies the quote's presence, not the quality of the grading judgment.
- Actionable revision tasks required for scores below the criterion maximum.
- Feedback publication separate from saving a private review. Submitted drafts remain unchanged. Published reviews can be corrected through an explicit reason-required action; every published version is retained for the teacher and the student, with the previous scores, feedback, actor, and time.
- Second attempt opens only after first feedback is published. A changed answer and revision reflection are required. Two attempts maximum per assignment.
- Side-by-side work/review layout, original-draft tab, and new or rewritten paragraph highlights. This is paragraph comparison, not a word-level diff or a claim that every highlighted word changed.
- Second-draft review includes teacher checks against every original revision task.
- Class rubric averages use the latest **published** review per student. Pending revisions retain the prior published grade. Students without a published review are excluded from averages and remain in the roster denominator.
- Student progress compares each assignment separately; unrelated rubrics are not combined into a single skill score.
- Published-grade CSV export, with spreadsheet formula-cell neutralization.
- Browser-local draft saving for student response/reflection, namespaced by account, assignment, and attempt. Submitted answers are saved on the server.
- Text, Word, and text-based PDF import for answers, task text, and rubrics. Scanned PDFs need pasted text. Files are read for their text and not retained as original attachments. Images, plots, diagrams, handwriting, code execution, and observed practical skills are not assessed. The teacher must assess these separately; they should stay outside this text-based rubric.
- Responsive desktop and mobile layouts; keyboard-accessible controls and form labels.

## Optional AI and document dependencies

To enable Word/PDF import and the existing OpenAI grading integration:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py --open-browser
```

The Mac launcher also recognizes the development virtual environment prepared alongside this delivered workspace. That development environment is not included in the source ZIP.

Set `OPENAI_API_KEY` in the server environment before starting to enable **AI draft**. Keep it out of frontend code and source control. The engine retains the original `gpt-5-mini` model configuration. AI generates suggested scores, feedback containing an improvement suggestion, and evidence. The teacher checks the suggestions and enters the separate actionable revision tasks before publishing. No AI response is automatically published. A saved teacher draft is protected from AI replacement.

No real AI requests were made during this implementation because no API key was configured. Workflow verification does not establish live grading quality.

Optional environment variables:

| Variable | Default | Purpose |
|---|---|---|
| `PUBLIC_ORIGIN` | unset | Exact public URL, e.g. `https://your-service.onrender.com`; enables same-origin requests behind HTTPS and Secure session cookies |
| `PORT` | `7862` | Local server port |
| `HOST` | `127.0.0.1` | Loopback-only by default |
| `RUBRIC_DB_PATH` | `data/rubric-coach.sqlite3` | Database location |
| `DAILY_REQUEST_LIMIT` | `200` | AI request attempts per UTC day per running process |
| `DEMO_PASSWORD` | `learn-together` | Password used only when accounts are first initialized |

AI usage limits and login sessions are in memory and reset when the process restarts. Changing `DEMO_PASSWORD` does not update accounts in an existing database.

## Verification

```sh
python3 -m unittest discover -p 'test_*.py' -v
```

The 21 tests use an isolated temporary database and a temporary local HTTP server. They cover access control, private review visibility, seed/rubric consistency, the complete two-attempt workflow, invalid score/evidence rejection, concurrent-review version checks, direct-overwrite rejection, append-only grade corrections and student-visible history, correction reasons and stale-version rejection, preservation of revision tasks after a later draft exists, non-destructive migration, rubric editor validation/import round trips, CSV export, file validation, Word import, blank-PDF rejection, and static-file route isolation. The Word/PDF group skips when optional libraries are not installed.

Additional review fixes include correct per-assignment/student aggregation, incomplete private teacher-review saves, browser-local new-assignment drafts, Business/Science example selection, and rubric preview without an AI request. Publication still requires complete grading, evidence, and revision checks.

If Node.js is available, run `node test_dashboard.cjs` for frontend regression checks across multiple assignments.

Browser checks additionally covered rubric table edits and preview, inline correction cancellation, correction publication, student-visible grading history, teacher sign-in, review drafting and publication, paragraph comparison, class progress, student feedback and revision entry, and mobile layout. These checks use fictional data.

## Project files

- `app.py`: standard-library HTTP server, sessions, database, role enforcement, review/publication workflow.
- `static/`: dashboard HTML, CSS, and JavaScript.
- `grading_core.py`: scoring engine synchronized with the existing live repository before deployment, retaining privacy screening and the 30-word evidence limit. `examples.py` and `file_reader.py`: reused original modules.
- `legacy_app.py`, `README-original.md`: preserved original interface and README.
- `rubric_editor.py`: rubric editor conversion and conservative score-table import.
- `test_workflow.py`, `test_rubric_editor.py`: isolated workflow and rubric-conversion tests.

## Scope

This is a local classroom prototype with one teacher, four fixed demo student accounts, one shared class, short text answers, two attempts, and no roster-enrollment UI. It is not an online deployment. Due dates are displayed; submissions remain open after the due date. Assignment rubrics stay fixed on publication. Feedback can be corrected with a reason and complete published-version history. Once a later draft exists, the revision tasks that the student acted on remain fixed, while scores and feedback can still be corrected.

Before using real student records or exposing it on the internet, replace demo account provisioning with institutional authentication, add HTTPS/production hosting and persistent storage/backups, and define enrollment, retention, and grade-correction policies. Keep fictional or de-identified work in this prototype.
