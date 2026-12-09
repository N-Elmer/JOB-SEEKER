# UI flow

Pages (one template, one stylesheet and one script each; shared header with the agent status and a
link to the console):

| Page | What it shows | Leads to |
|---|---|---|
| **Profile** (onboarding on the first start; the start page until a profile is saved) | 1. CV upload (Word, or PDF turned into Word once). 2. The profile agent's questions, in rounds (send answers, or go straight to the draft; the fourth round asks nothing). 3. The draft to check and save: about you, job searches, answers for application forms, each approved on its own (new wording needs a new approval; sensitive answers marked and never taken from the CV). 4. Your cover letter: a Word letter you wrote for another job, the model for every letter. Fonts the PDF would replace are named under the CV and the letter | Inbox |
| **Companies** | Watch a company: its name, and its website or careers page if known. Boards found under a name alone are offered to pick from (job count, first titles). Each watched company: how its jobs are read (its Greenhouse, Lever, Ashby, Workable, Oracle, Teamtailor, Workday or Phenom board, or its careers page, with a field to give another page), "Read jobs now" and Remove, and the last read: the job titles linked to their postings, what the job intake did (new, kept for matching, and how many were filtered out as not in your locations, the same job as one stored, or far from your CV and searches; a note when Ollama is not running), how many were left out, the discover run (to watch in the Console), and a link to more openings the agent found ("Use it"). Suggestions: "Suggest companies" asks the suggest role (live state with a link to the run); each suggestion shows its name linked to its homepage, why it fits, and the board or careers page found there, with Add and "Not for me" (never suggested again); how many were left out | Console (a discover or suggest run) |
| **Inbox** (the start page once a job search exists) | Search now, the last round (what each board gave, or why it was skipped) and the next. Tabs: Matches (best first), Suggestions to review, Ready for review, Waiting to be scored, Below your bar, Filtered out (with the reason). Each job as a card: title linking to the posting, company, location, score, reasons, gaps, flags, and "Found on" its source, linked to the job there (the source's terms in the tooltip). A match has Suggest CV and letter changes; every scored, tailored, ready, snoozed or rejected job has a Review link with what waits there (suggestions and questions, changes to confirm, the day a snoozed job comes back). Tabs also for Ready to fill, Snoozed and Rejected. A desktop notification for new matches opens it | Review |
| **Review** (`/review?job=<id>`, from a card's Review link) | Top: the linked title, company, place, score and source credit; the decision panel (what waits; Snooze for a day to 2 weeks; Reject with a reason, picked or typed). Left: the job description and the original link. Middle, To check: why it matches, gaps, warnings, the changes that say something new (a "true" tick each, Save what is true; each one unconfirmed blocks approval), fit problems, the answers a form may use (and a link to Profile for the rest). Right: tabs Changes (the agent's questions with answer boxes; each suggestion with its tick, the old text struck through and the new in a text box the user may reword; Tick all; Make CV and letter with the ticked changes, or Make them again; what the app left out), CV and Letter (the PDF inline, Open the PDF, Download the Word file). Approve (once every flagged change is confirmed; the job is then ready to fill, and the page says that new files, an unticked change or a changed approved answer cancel it) | Inbox; Applications (after Fill) |
| **Applications** | Tracker board: Ready to fill, Filled (waiting for the user), Submitted, In process, Interview, Offer, Closed | Application |
| **Application** | Posting snapshot, URL, CV and cover letter used, answers given, timeline (user and mail), Fill button (Ready only), follow-up draft, interview prep | Practice |
| **Practice** | One question at a time, difficulty filter, the user's answer, score, model answer | Application |
| **Mail log** | Every kept message: date, sender, subject, the stage and rule that settled it (header rule or local model), classification, linked application, cloud AI status (kept local / waiting for consent / sent). "Possibly job-related" messages to confirm (Yes / No). Actions: Like, Dislike (with what was wrong), Allow for the cloud AI, Keep local, Delete, Allow or Block sender, Find a missed email, Open in Mail lab | Application; Mail lab |
| **Mail lab** | Set aside: messages the fast stages kept and the local judge rejected, to confirm or dismiss; decision trace of any kept message (rule, Laya answers and probabilities, nearest examples, fusion, the judge's answer, gate, what was redacted, exact text sent to the cloud); metrics over time per stage, signal and configuration version; what-if tuning of thresholds, Laya questions, judge instructions, rules, sender register and redaction with a replay before saving; proposals from the teacher; configuration versions with restore; JSONL export and import | Mail log |
| **Console** | Runs list; live or replayed run in readable or raw view; cancel; a test button per CLI (runs the check role) | (none) |
| **Settings** | Engine (Claude Code by default, or Codex) for all roles or per role, model and effort per role; schedule, quiet hours, pause, budget; searches; sources; notifications and Telegram pairing; email (SMTP); mail accounts and folders, "Check mail while Thunderbird is closed" (on by default), allow and block lists, "Job-related emails and the cloud AI" (Never / Ask / Automatically); decision model, judge model, embedding model, local AI device (Automatic / CPU only) and Ollama status; "Apply mail improvements" (Ask / Automatically when the replay is clean); the agent's Chrome (open to sign in); autostart; console mode (the view the Console opens in). Built so far (F5): engine, model and effort for all roles with a Test button per CLI (opens the run in the Console); Private details (one per line; each replaced by a placeholder before anything goes to the online AI, and put back in its answer; Add my details from my profile fills in the profile's name, email, phone and links, kept only with Save); pause, search interval, quiet hours, daily budget, with what holds background work now; Job sources (each with its kind, terms link, the date its terms were checked and the credit it asks for, and a switch); Local AI (decision, judge and embedding models from what Ollama has installed, device, Ollama's version and where each loaded model runs); Telegram (bot token, kept in the keyring; a one-time pairing code shown until the chat sends it, then Paired; New pairing code; Disconnect; Send test notifications); Email (SMTP server, port, address, send to, app password kept in the keyring; saving sends a test mail first; Remove; Send test notifications); autostart; console mode | Console (Test) |

Tray menu: Open Job Seeker, Search for jobs now (Searching for jobs… while a round runs), Pause or
Resume background work,
Agent console, Open Thunderbird (when a profile is found), Quit. Only one copy runs: starting it
again opens the page. While a background mail check
runs Thunderbird headless, a desktop notification says "Checking mail"; Open Thunderbird stops the
check first and then opens the user's window.

## Main flow

```
PC starts ─► tray (minimised) ─► scheduler: discover ─► match ─► tailor ─► notify (desktop, Telegram, email)
                                                                      │
             phone (Telegram): Approve / Reject / Snooze ◄────────────┤
                                                                      ▼
             PC: Review page ─► Approve ─► Applications: "Ready to fill"
                                                │ the user clicks Fill (local app only)
                                                ▼
                     visible Chrome: agent fills step by step ─► banner "Your turn: review and submit"
                                                │ the user submits
                                                ▼
             "Did you submit?" / mail confirms ─► Submitted ─► interview prep ─► Practice
                                                │
             (Thunderbird closed: run headless for the check, then quit; tray "Open Thunderbird" stops it first)
             Thunderbird files ─► header rules ─► job-related for certain ───────────────┐
                                        │ unsettled                                     │
                                        ▼                                               │
             Laya + embeddings (Ollama, in memory) ─► low, no job words ─► forgotten, no trace
                                        │ kept, or forgotten with job words             │
                                        ▼                                               │
             local judge (Gemma, in memory, reads it whole) ─► no ─► set aside (Mail lab),
                                        │                          or forgotten if only job words
                                        │                          and no application named
                                        │ yes: job-related for certain                  │
                                        ▼                                               ▼
                         local classification ─► tracker, notifications, follow-up reminders
                                        │ cloud gate (judge yes + one application named) and setting: Ask ─► Allow
                                        ▼
                         minimised message ─► mail role (cloud): action needed, interview prep
```

The job and application states are in [the state machine](../../UML/code/stateMachine.puml).
