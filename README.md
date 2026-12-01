# Job Seeker

A local AI job-search agent for Linux. It searches for jobs on its own, on a schedule, in the
places you choose; tailors your own CV (in your CV's own style) to each good match; shows you the
job, the reasons it matches, what you lack, and every change it made; and, only after you approve,
fills in the application form for you to review and submit yourself. It never submits an
application. After you apply, it prepares mock interviews (easy, medium and hard, with model
answers) and keeps your application tracker up to date from employer replies in your mail.

The AI is the Claude Code or Codex command line assistant you have installed and signed in to,
run headless: Claude Code by default, Codex if you switch to it in Settings. No AI API keys.
Everything stays on your computer except what the AI CLI, the job
sites and the notification channels you turn on need.

Written in Python (Flask) and vanilla JavaScript, object-oriented throughout.

**Status:** design. Nothing runs yet. Start with [the objective](design/objective.txt),
[the plan](design/research/plan/plan.md) and [the contracts](design/research/plan/contracts.md).

## Principles

- **You submit, never the agent.** Enforced in code, not in prompts.
- **Honest CVs.** Reorder, rephrase, emphasise; never invent. Gaps are shown, not hidden.
- **Only sources that permit automation:** public job APIs, ATS job board feeds, company career
  sites. No LinkedIn, Indeed or Glassdoor.
- **Your mail stays yours.** Employer replies are picked out on your computer, by header rules,
  the Laya decision model and local embeddings (optional, through Ollama, CPU or GPU); the cloud AI
  sees a job-related reply, stripped to what it needs, only if you allow it. It learns from your
  Like and Dislike feedback, and a Mail lab lets you inspect and tune it.
- **Your data is not in this repository.** Everything personal is entered in the app and kept in
  `data/` (git-ignored) or your system keyring.

## Layout

| Folder | Role |
|---|---|
| `app.py` | entry point: starts `JobSeeker` (web app, scheduler and tray icon) |
| `src/job_seeker.py` | the composition root: builds every service once and wires them together |
| `src/model/` | domain classes and their rules (jobs, applications, CV, mail verdicts) |
| `src/API/` | JSON API and live streams |
| `src/controller/` | one controller per page |
| `src/database/` | SQLite schema and one repository class per aggregate |
| `src/service/` | tray, scheduler, notifications (desktop, Telegram, email), mail watcher |
| `src/agent/LLM/` | the AI engines: Claude Code and Codex (headless), and the local Ollama client |
| `src/agent/harness/` | running agent sessions: roles, prompts, output schemas, permissions, logs |
| `src/agent/tools/` | what the agents can use: MCP server, browser, job sources, CV, vector store, mail pipeline |
| `templates/`, `static/` | the pages: plain HTML, CSS and vanilla JavaScript |
| `tests/` | tests, with invented fixtures only |
| `design/` | objective, plan, contracts, process, UI flow, UML |

## License

MIT, copyright N-Elmer ([github.com/N-Elmer](https://github.com/N-Elmer)); see
[LICENSE.txt](LICENSE.txt). Anyone may use, modify and redistribute it, keeping that copyright
notice, as the licence requires.
