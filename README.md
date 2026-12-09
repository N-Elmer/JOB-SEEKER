# JOB 💼🔎 SEEKER

A personal project by Elmer ([N-Elmer](https://github.com/N-Elmer)), MIT License. Source: https://github.com/N-Elmer/JOB-SEEKER

A local AI job-search agent for Linux. It searches for jobs on its own, on a schedule, in the
places you choose; tailors your own CV, in your CV's own style, to each good match; shows you the
job, why it matches, what you lack and every change it made; and, only after you approve, fills in
the application form for you to review and submit yourself. It never submits an application. After
you apply, it prepares mock interviews with model answers and keeps your application tracker up to
date from employer replies in your mail. The AI is the command line assistant you have installed
and signed in to (Claude Code by default, or Codex), run headless: no AI API keys.

| Part | What it uses | Where it runs |
|---|---|---|
| **The agents** (search, matching, CV tailoring, form filling, interview prep) | Claude Code (default) or Codex, headless, with only the tools each role needs | your computer; the CLI talks to its vendor |
| **The browser** | Google Chrome with its own profile, driven through browser-use | your computer, visible |
| **Mail** | Thunderbird's local files, header rules, the Laya decision model, local embeddings and a local judge model (Ollama, CPU or GPU) | your computer only; the cloud AI sees a job reply only if you allow it |
| **Your CV** | your Word file, edited in place; LibreOffice for the PDF | your computer |
| **Notifications** | desktop, Telegram (two-way), email | your computer and the channels you turn on |

Written in Python (Flask) and vanilla JavaScript, object-oriented throughout. Tested on Ubuntu
24.04 (GNOME, X11). The plan, with what is done and what is open, is in
[design/research/plan/plan.md](design/research/plan/plan.md).

## What it does

- **Searches by itself, on a schedule,** in the job boards of companies you choose (Greenhouse,
  Lever, Ashby, Workable, Oracle Recruiting Cloud, Teamtailor, Workday, Phenom, or their own career sites) and in
  public job boards with open feeds (Remotive, Arbeitnow, Remote OK, Himalayas, Jobicy, JobTech,
  We Work Remotely, Working Nomads, and for the Gulf: Dubai Careers, GulfJobs, Michael Page UAE).
  Only sources whose terms and robots.txt do
  not forbid automated access and that need no account or key: no LinkedIn, Indeed or Glassdoor.
- **Scores each match** with its reasons and your gaps, and flags ghost and scam postings.
- **Suggests, never surprises.** For each good match it suggests small rewordings of your CV and of
  your own sample cover letter, and asks you when it is not sure. Nothing changes until you accept a
  suggestion; your CV's and letter's layout never changes, and it never invents.
- **Keeps your private details private.** List in Settings what the online AI must never see (your
  name, phone, links, an employer; one button adds those from your profile): each is swapped for a
  placeholder before anything is sent and put back on your computer before you see the answer.
- **Fills the form, never submits it.** After your approval it fills the application in a visible
  Chrome window and hands it to you. Seven guard layers, in code, stop it from sending a form.
- **Keeps a record of every application:** the posting, its address, the CV and cover letter used
  and the answers given.
- **Prepares you for interviews:** easy, medium and hard questions with model answers from your own
  experience, and a practice mode that scores your answers.
- **Reads your mail privately.** Employer replies are found on your computer by header rules, a
  local decision model and local embeddings; nothing about other mail is kept or sent. It learns
  from your Like and Dislike feedback, and a Mail lab lets you inspect and tune it.
- **Keeps you informed** on the desktop, in Telegram (where you can also approve, reject and answer)
  and by email. It starts with your computer and runs in the system tray.

## Status

Design and Phase 0 (spikes): the risky parts are tested before the app is built. Done: Claude Code
and Codex headless with only our tools (S1, S2), the browser and the submit guard (S3), editing a
Word CV without losing its formatting (S4), reading Thunderbird's mail files incrementally and
privately (S5), and using Thunderbird whether it is open or closed (S5b, built), the tray icon and
starting with your computer (S6), mail accuracy (S7: on an invented set, then on a labelled
sample of real mail, which added a local judge model; no email about your own applications lost
and no wrong cloud pass on fresh mail), and the local embedding model (S8). Phase 0 is complete. The app
itself is being built: so far it starts, keeps its database in `data/` and accepts changes only
from its own pages (F1), finds your Claude Code and Codex with their models and effort levels
(F2), runs an agent role in an isolated, watched session (F3), and shows every run live or
replayed on the Console page, with buttons to test each CLI (F4), and lives in the tray, can
start with your computer and has a Settings page (F5), and sets up your profile from your CV:
the profile agent asks a few questions, drafts your profile, job searches and form answers, and
you approve each answer before it is ever used (F6), and talks to Ollama on this computer for
the local models, shown with their status in Settings (F7). Phase 1, the foundation, is
complete. Phase 2, finding jobs: the job sources are in, each with its terms on record and a
switch in Settings (D1), and your company watchlist: add a company by its name, website or
careers page, and Job Seeker finds its job board or reads its careers page with the discover agent
(D2), and suggests employers for your job searches, checking each website before you see it
(D3). What it finds is stored once, with repeats and the same job from two places found, and
filtered by your locations, your words and closeness to your CV, every filtered job kept with
its reason (D4). Each kept job is then scored against your CV by the match agent, with its
reasons, your gaps, and flags for likely ghost jobs, scams and places you cannot work from (D5).
All of this runs on its own every few hours (and catches up after the computer was off), or at
once with Search now in the tray or the Inbox; each job board is read no more often than its terms
allow. The Inbox shows your matches best first, each credited to the board it came from, and a
desktop notification tells you when new ones arrive (D6). Phase 2 is complete. Phase 3,
tailoring: your Word CV can be edited by paragraph while every bold label, date and bullet keeps
its formatting, turned into a PDF and checked to still fit its pages; an honesty check flags any
number, title, name, skill or word from the job that your CV does not already say (T1). For your
best matches the tailor agent then suggests rewordings of your CV and of your own sample cover
letter (uploaded on the Profile page) for the job, each with its reason and any flag to check, and
asks you what it is not sure of. You tick the suggestions you accept in the Inbox; only then are
the CV and letter made, from those alone. Your name, contact lines and letterhead never reach the
agent, and a suggestion that would add a date or number or change the layout is refused (T2).
Each job then has a Review page: the posting, why it matches and your gaps, every change (which
you may reword), your CV and letter as PDFs, and the answers a form may use. A change that says
something your CV does not waits until you confirm it is true; you can reject the job with a
reason or snooze it for a few days (T3). When all is right you approve it: the approval holds
for exactly those files and the answers you approved, and any later change to them cancels it, so
nothing is ever filled in with something you did not see (T4). New matches, questions and
problems reach you on the desktop, in Telegram and by email, as you choose in Settings: in
Telegram you can approve, reject (saying why) or snooze a job and answer the agent's questions by
replying; email brings a daily digest. Your private details are blanked in what Telegram and email
carry, and the bot token and app password stay in your system keyring (T5).

## Requirements

Linux with a system tray (GNOME needs the AppIndicator extension) and the system's Python GTK
bindings (`python3-gi`, installed with GNOME) with libsecret (`gir1.2-secret-1`, for the
keyring; installed with GNOME), Python 3.12, Google Chrome,
LibreOffice, `pdftotext` (poppler-utils, installed with GNOME), the fonts your CV and letter use
(the Profile page names any the PDF would replace; for Word's fonts:
`sudo apt install ttf-mscorefonts-installer fonts-crosextra-carlito fonts-crosextra-caladea`),
and Claude Code or Codex installed
and signed in. Optional: Thunderbird (mail; it does
not need to be open: when it is closed, the app runs it in the background for a minute to check
mail, and Open Thunderbird in the tray opens yours), Ollama with `ollama pull laya`,
`ollama pull gemma4:e4b` (the local mail judge, about 7 GB) and `ollama pull embeddinggemma` (the
local embedding model); fast with a GPU, minutes per mail check on a CPU only. Tested
versions are in
[design/research/reference/README.md](design/research/reference/README.md).

## Run from this checkout (development)

```
python3 -m venv --system-site-packages venv   # to see the system's GTK bindings (gi)
. venv/bin/activate
python -m pip install -r requirements.txt
cp .env.sample .env                           # optional: port and data folder
python app.py                                 # opens http://127.0.0.1:8765/ and puts an icon in the tray
python app.py --minimized                     # tray only, as at login (Settings: start with the computer)
python -m unittest discover -v -s tests -t .  # the tests, on invented data
```

Your own data (CV, profile, applications, the agent's Chrome profile, logs) goes in `data/`, which
is never committed.

## How the code is organised

Flask MVC, object-oriented: domain classes own their rules, repositories own the database, one
composition root builds everything.

| Folder | Role |
|---|---|
| `app.py` | entry point: starts `JobSeeker` (web app, scheduler and tray icon) |
| `src/job_seeker.py` | the composition root: builds every service once and wires them together |
| `src/model/` | domain classes and their rules (jobs, applications, CV, mail verdicts) |
| `src/database/` | SQLite schema and one repository class per aggregate |
| `src/API/` | JSON API and live streams |
| `src/controller/` | one controller per page |
| `src/service/` | tray, scheduler, notifications (desktop, Telegram, email), mail watcher |
| `src/agent/LLM/` | the AI engines: Claude Code and Codex (headless), and the local Ollama client |
| `src/agent/harness/` | running agent sessions: roles, prompts, output schemas, permissions, logs |
| `src/agent/tools/` | what the agents can use: MCP server, browser, job sources, CV, vector store, mail pipeline |
| `templates/`, `static/` | the pages: plain HTML, CSS and vanilla JavaScript |
| `tests/` | tests, with invented data only |
| `design/` | the objective, the plan, the binding contracts, the process, UI flow and UML |

## License

MIT License, copyright Elmer (N-Elmer, https://github.com/N-Elmer): free to use, copy, modify, redistribute and sell, as long as the
copyright notice crediting Elmer (N-Elmer) and the license text stay with every copy. See LICENSE.txt and NOTICE.md.
