# Job Seeker Binding Contracts

Updated: 2026-11-30. These rules bind every task in [the plan](plan.md) and every change made under
[the SDLC](../SDLC/cycle.md). They are requirements, not tasks. A rule changes only through an
explicit decision recorded in this file.

## 1. Project contract

- Stack: Python and Flask, SQLite, plain HTML, CSS and vanilla JavaScript. No frontend framework,
  no bundler.
- Paradigm: object-oriented. Domain classes own their rules (state changes only through their
  own methods); repositories own persistence; one composition root (`JobSeeker`) builds each
  service once and passes it through constructors; no global state or singletons. Abstract base
  classes only where there are several real implementations (engines, job sources, notifiers).
  The frontend follows suit: one ES class per page and shared ES modules, no framework.
- Layout: Flask MVC (`src/model`, `src/database`, `src/API`, `src/controller`, `templates`,
  `static`), plus `src/agent/{LLM,harness,tools}` for every agent module and `src/service/` for
  the tray, scheduler, notifications and mail watcher.
- AI: only the Claude Code or Codex CLI the user has installed and signed in to, run headless. No
  AI API keys. Claude Code is the default engine; the user may switch to Codex, for all roles or
  per role. browser-use is used as a browser library, never with its own LLM.
- Local AI (optional): Ollama, reached only on the loopback address, with models stored and run on
  the user's computer, on a supported GPU when Ollama finds one, else on the CPU. The app refuses a
  non-loopback Ollama address and any model that runs on a remote server. It is used for mail
  decisions (Laya), the mail judge (Gemma 4 E4B) and embeddings; the app works without it.
- Local only: the database, files, logs and Chrome profile stay on the user's computer under
  `data/`. Content leaves it only through the AI CLI, the job sites themselves, and the
  notification channels the user turned on.
- Every agent run is visible: streamed to the console and logged to `data/runs/<id>.jsonl`.
- Every agent run is isolated: it loads no user or project settings, hooks, CLAUDE.md or
  AGENTS.md files, inherits no `CLAUDE*` environment variables, may call only its role's tools by
  exact name, and has no shell, web or file-writing ability. Built-in tools are removed where the
  engine allows it (Claude Code: all of them); where it does not (Codex: a sandboxed code host, a
  patch tool, sub-agent tools), they are confined by the read-only sandbox and the run watchdog.
- The run watchdog stops a run at once on anything outside its role: an unexpected tool at
  start, a shell command, a file change, a web search, a sub-agent, a call to a tool or server not
  in the role, an unknown event, or a configuration warning.

## 2. Never submitting an application

The agent never submits an application. The user reviews the filled form and clicks Submit.
This is enforced in code, by all of these layers together:

1. No tool submits. No role has a submit, send or confirm tool.
2. The click tool refuses an element that can submit a form: `type=submit`, `input type=image`, a
   `<button>` in a form with no type (it submits by default), and any element whose label, text,
   value or ARIA name matches submit, apply, send, confirm, finish, complete or done (in the
   languages of the user's target countries). It also refuses a click whose point is covered by a
   different element.
3. Typing sets field values and never sends Enter, so a form is never submitted implicitly.
4. While the agent is in control, a page guard, installed before the page's own scripts, cancels
   form `submit` events, `HTMLFormElement.submit` / `requestSubmit` calls, and non-GET `fetch`,
   `XMLHttpRequest` and `sendBeacon` requests. It is switched off when control passes to the user.
5. A fill run starts only with a valid approval token (contract 3), only from the local app, never
   from Telegram or email, and ends by handing the visible window to the user with a banner.
6. If the page navigates to what looks like a confirmation page while the agent is in control, the
   run stops at once, alerts the user, and records the event.
7. While the agent is in control, the browser itself fails every request that is not GET, HEAD or
   OPTIONS (network interception through CDP), whatever the page does. Switched off with layer 4
   at hand-over.

Every layer has a test on the local test form that proves its attack reached the page and was
stopped (S3), not merely that no request arrived.

Multi-step forms: the agent fills the visible step only; the user advances it.

## 3. Honesty and approval

- CV and cover letter edits may reorder, rephrase and emphasise the master's content. They never
  add a skill, title, employer, qualification, date or number that the master does not support.
- The honesty check flags every new date, number, proper noun or skill term in edited text.
  Flagged changes block approval until the user accepts or removes each one.
- A requirement the user does not meet is reported as a gap, never written around.
- The AI suggests; the user decides (decided with the user 2026-12-05). A role that touches the
  user's CV or letter returns suggestions with their reasons, never applied edits; the user accepts
  each, and only accepted suggestions reach the files. The structure of the CV and the letter never
  changes: nothing is added, removed or moved, and no date or number is added where the user put
  none. A cover letter is the user's own sample letter with its job-specific paragraphs reworded.
- When in doubt, the AI asks the user and does not assume, above all about the user's own data.
- Sensitive answers (work authorisation, visa, salary, notice period, relocation, criminal record,
  disability, demographic and EEO questions) come only from the approved answers vault. A question
  with no approved answer is left empty and asked to the user. An answer the user gives becomes
  usable only once approved.
- An approval binds the job and the hashes of the CV, cover letter and answers. Any change voids it.

## 4. Sources

- Only sources whose terms and robots.txt do not forbid automated access (decided with the user,
  2026-12-05: a source is used unless it explicitly says no), each recorded in the source register
  with its terms URL, the date its terms were checked, and its attribution requirement.
- Excluded: LinkedIn, Indeed, Glassdoor, and any site whose terms or robots.txt forbid automated
  access (in the UAE so far: Bayt, Naukrigulf, Drjobpro, RemoteDXB, the federal portal).
- The app always names itself in its User-Agent; a site that blocks it is not read, never
  disguised past.
- Company career sites: respect robots.txt, at most one request every few seconds per site, and
  re-read pages at most daily.
- Every job keeps its source and its original URL.

## 5. Mail privacy

- Mail is read-only. The app never moves, marks, deletes or sends mail in the mail client's store,
  and never sends mail to employers.
- Only the accounts and folders the user chose are read.
- Header rules run first. A message they cannot settle is read in memory by local signals only
  (contract 1): the Laya decision model and local embeddings, then a local judge model that reads
  each candidate whole. No single signal decides alone, and the judge's "no" never forgets a
  message the other stages kept, nor one that names one of the user's applications: it is set
  aside for the user until replays over the labelled history show that "no" never hits job mail. Without a local model, the message is not read.
- To the judge, mail is untrusted text: it has no tools, it is told never to follow instructions
  inside the mail, it answers only in a fixed schema, and its answer can only narrow what reaches
  the cloud, never widen it or change what is sent.
- Thunderbird: the app reads the files of the user's Thunderbird and never quits, changes or
  configures a Thunderbird it did not start. When Thunderbird is closed, it may run it headless
  for a mail check (unless the user switched that off), with a remote-control port on 127.0.0.1
  open only for that check, and quits it cleanly afterwards.
- A message that is not job-related is forgotten: nothing about it (no text, no vector, not even
  its sender or subject) is stored, logged, shown or sent. Only the read position is kept: a
  byte offset per folder and a one-way fingerprint of the last message read (a hash, from which
  nothing can be read back). Only messages called job-related, possibly job-related or set aside are kept.
- The cloud gate is stricter than detection. Only a message the judge called job mail of a kind
  worth acting on and linked to exactly one of the user's applications (named in the mail, with no
  other application named there), or confirmed by the user, can pass; a possibly job-related message
  never passes before the user confirms it. It then passes only under the user's setting: Never,
  Ask (the default, one message at a time) or Automatically.
- What passes is minimised: quoted history, signatures, other recipients, phone numbers, postal
  addresses, tracking links and attachments (names kept) are removed. The cloud AI receives that
  one message and the linked application's summary, nothing else from the mailbox.
- Detection is tuned for recall and the cloud gate for precision. Both are measured on invented,
  labelled messages, and tested with the user before the mail pipeline is built: missed
  job-related messages and wrongly passed messages are both targeted at zero. Any evaluation on
  the user's own mailbox runs on their computer, and its messages and results never enter the
  repository.
- The Mail log shows every kept message, the stage and rule that settled it, and whether it went
  to the cloud AI. The user can delete any entry, and add the sender to the allow or block list.
- Feedback and teaching stay on the user's computer. A message the user marks "not about a job"
  is forgotten like any other; its vector is kept as a teaching example only if the user ticks
  that for that message. What is always kept from it is an anonymous row of signal scores with no
  text, sender, subject or id.
- Searching for a missed email reads headers only, on demand, and keeps nothing but the message
  the user picks.
- No change to the pipeline (thresholds, Laya questions, judge instructions, rules, sender
  register, models, redaction), whether proposed by the teacher or made by hand, is applied
  unless a replay over the test set and the labelled history shows no new miss and no new wrong
  pass. Every configuration is versioned and can be restored.
- A message reported as wrongly sent to the cloud is an incident: the cloud setting falls back to
  Ask until the user has reviewed it, and the user is notified at once.
- Exports of labelled examples and traces go to `data/exports/` only, never into the repository.
- Notifications about mail name the company, the job and the kind of reply, never the content.
- Follow-up drafts are written from the application record, not from mail content.

## 6. Privacy and data

- What goes to the online AI (Claude Code, Codex) is the least a role needs: the CV's and letter's
  name and contact lines and the letter's letterhead are left out, and every private detail the user
  lists in Settings is replaced by a placeholder before a run's task leaves the computer and put
  back in the answer on this computer (decided with the user 2026-12-05).
- Telegram accepts messages only from the paired chat (paired with a one-time code from Settings;
  other chats get no answer). Telegram and email messages carry the event and the job's title,
  company and place, never files or mail content; every private detail listed in Settings is
  blanked in them, as they pass through other companies' servers. From Telegram the user may
  approve, reject or snooze a job and answer the agent's questions; never fill or submit.
- Credentials (Telegram bot token, SMTP app password) live in the system keyring, never in the
  database, logs or `.env`.
- Voice practice in Chrome sends audio to Google's speech service: it is off by default and says so
  where it is switched on.
- Libraries that report usage are switched off: browser-use's telemetry and update check never
  run, and its files stay in `data/`.

## 7. Local web app safety

- Flask binds 127.0.0.1 only and rejects requests whose Host is not the app's own.
- Every state-changing request carries a per-install token from the page, so another website open
  in the browser cannot approve, fill or change settings.

## 8. Usage budget

- Background runs respect the daily run budget and quiet hours in Settings. Reaching the budget
  pauses background work and notifies the user; actions the user starts still run.

## 9. Open source and personal data

- MIT licence ([LICENSE.txt](../../../LICENSE.txt)), copyright Elmer (N-Elmer,
  https://github.com/N-Elmer). Reuse must keep that notice, as the licence requires. Third-party
  software and its licences are listed in [NOTICE.md](../../../NOTICE.md).
- The author's credit (Elmer, N-Elmer, https://github.com/N-Elmer) in the licence, the notices and
  the README is the one deliberate exception to the rule below (decided 2026-12-01).
- Local instruction files for AI coding assistants (`CLAUDE.md`, `.github/copilot-instructions.md`)
  are git-ignored: never committed or pushed. Commits and pull requests carry no AI attribution
  lines.
- The repository holds no personal data: no names, addresses, phone numbers, accounts, CVs,
  companies applied to, chat ids, profile ids or paths containing a user name. Everything personal
  is entered in the app and kept in `data/` (git-ignored) or the system keyring.
- Defaults and examples use placeholders: `<YOUR_NAME>`, `you@example.com`, `Example Corp`,
  `https://careers.example.com`. Paths are built at runtime from the home
  folder and the user's settings, never written out.
- Tests use invented fixtures only (a fictional CV, fictional companies and mail).
- No references to other projects. The project stands on its own documents.
