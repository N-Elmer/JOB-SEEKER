# Reference

Facts the design depends on. Endpoints, sender domains and terms are re-checked before use (tasks
D1 and M2); the registers in the database are the binding record (contracts 4 and 5).

## Job sources (D1)

Terms read 2026-12-05; every source in use needs no key or account (decided with the user,
2026-12-05: sources with a key, such as Adzuna, wait until after the first working version).

| Source | Kind | Endpoint | Terms and what they allow | Limits, credit |
|---|---|---|---|---|
| Lever | ATS | `https://api.lever.co/v0/postings/{site}?mode=json` (EU: `api.eu.lever.co`) | [README](https://github.com/lever/postings-api): published postings "may be scraped by third parties" | robots.txt `Crawl-delay: 1` |
| Greenhouse | ATS | `https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true` | [docs](https://docs.greenhouse.io/job-board.html): public, for building careers pages; no terms on third-party reading | unstated rate limits; `content` is HTML escaped once more |
| Ashby | ATS | `https://api.ashbyhq.com/posting-api/job-board/{name}` | [docs](https://developers.ashbyhq.com/docs/public-job-posting-api): public, for careers pages; customer terms bar overburdening | robots.txt answers 401 (the API's login wall); skip `isListed: false` |
| Workable | ATS | `https://apply.workable.com/api/v1/widget/accounts/{account}?details=true` | [help](https://help.workable.com/hc/en-us/articles/115012771647): "public endpoints" for published jobs | robots.txt allows all |
| Oracle Recruiting Cloud | ATS | `https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions?...finder=findReqs;siteNumber={site},limit=25,offset=N,sortBy=POSTING_DATES_DESC`; each job's text from `recruitingCEJobRequisitionDetails?...finder=ById;Id="{id}",siteNumber={site}` | [REST docs](https://docs.oracle.com/en/cloud/saas/human-resources/farws/op-recruitingcejobrequisitions-get.html); no terms on reading | no robots.txt on the customer hosts (404); one request per new job for its description |
| Teamtailor | ATS | `https://{careers site}/jobs.rss` (linked from each careers page) | [terms](https://www.teamtailor.com/en/terms-and-conditions/): nothing on automated reading | careers sites' robots.txt: `ai-train=no, ai-input=yes`; nothing used for training |
| Remotive | job board | `https://remotive.com/api/remote-jobs` | [API](https://github.com/remotive-com/remote-jobs-api): shared so developers "can share our jobs further"; not to other job sites | at most 4 reads a day; link to the job and name Remotive; jobs 24 h late |
| Arbeitnow | job board | `https://www.arbeitnow.com/api/job-board-api?page=N` (300 a page) | [terms](https://www.arbeitnow.com/terms): free for personal, non-commercial use | link back |
| Remote OK | job board | `https://remoteok.com/api` (item 0 is its legal notice) | the notice: link back (followed) and name Remote OK | robots.txt `use=reference` |
| Himalayas | job board | `https://himalayas.app/jobs/api/search?q=&page=` (20 a page; 120,000 jobs in all) | [docs](https://himalayas.app/docs/remote-jobs-api): keyless with a shared allowance; not to other job sites | credit with a link; apply through its link |
| Jobicy | job board | `https://jobicy.com/api/jobs?count=100` | [feed terms](https://jobicy.com/jobs-rss-feed): store, cache, process; AI analysis allowed | credit with a link; at most hourly |
| Dubai Careers | job board (UAE, Dubai Government) | `POST https://jobs.dubaicareers.ae/careersection/rest/jobboard/searchjobs?lang=en&portal=40505100456` (Taleo; a JSON search body with `KEYWORD`, 25 a page; header `tz: GMT+04:00` or HTTP 500); each job's page `jobdetail.ftl?job={contestNo}` for its description and hiring entity | [terms](https://dubaicareers.ae/en/Pages/TermsConditions.aspx) (a privacy page): nothing on automated access; the footer forbids reproducing the site, which the app does not | no robots.txt; about 280 jobs, searched by job title; the list's third column says who may apply ("UAE Only": UAE nationals; "All Nationalities (Priority for UAE National)") |
| JobTech | job board (Sweden) | `https://jobsearch.api.jobtechdev.se/search?q=&limit=100&sort=pubdate-desc` (42,500 ads; searched by job title) | [open data](https://data.arbetsformedlingen.se/dataset/job-ads/): "Ads are licensed under CC0", public, no key; bulk copies through its Stream API, not search | no robots.txt (404); 429 when too fast, no number given; ads mostly in Swedish; `employer` may hold a contact's email and phone, not kept |

Left out: SmartRecruiters (its API host's robots.txt allows only one named crawler); We Work
Remotely (its API terms appear to forbid storing); The Muse (its [terms](https://www.themuse.com/user/terms):
users may not "Run any bots, spiders, scrapers, web crawlers, indexing agents, or other software to
aggregate or browse our Services"; its public API answers 404 since); in the UAE (checked
2026-12-05, see below) the federal iRecruitment portal (robots.txt `Disallow: /`), Bayt (robots.txt
disallows its job lists), Naukrigulf and Drjobpro (terms forbid robots and scrapers), RemoteDXB (its
terms forbid scraping, though it offers a feed: only if its owner says the feed is meant for this),
SAP SuccessFactors' shared hosts (robots.txt `Disallow: /`); Adzuna (key; later); LinkedIn, Indeed and Glassdoor (excluded
by contract 4). Company career sites without an ATS: the "careers" source and the discover role
(D2), with robots.txt per site and a polite rate.

Live on 2026-12-05 (counts only): Lever's demo board 10 postings, Ashby's own 72, a Greenhouse
board 190, Workable's own 1, Arbeitnow 900 (3 pages), Remote OK 100, Himalayas 40 for one job title,
Jobicy 100; nearly all with a description. JobTech, added the same day: 100 for one job title, all
with a description.

## Job data in the UAE (2026-12-05)

The UAE has no open job data like Sweden's JobTech: no open licence and no documented public jobs
API. Checked: the federal government's iRecruitment portal (robots.txt forbids all), Dubai Careers
(used), Abu Dhabi's TAMM and Nafis (need a UAE Pass account), MOHRE (sends to the federal
portal), bayanat.ae, the FCSC and Dubai Data (workforce statistics, no vacancies). Large UAE
employers use Oracle Recruiting Cloud, Teamtailor, Workday, SAP SuccessFactors, SmartRecruiters,
Lever and Avature: Oracle and Teamtailor were added (a company's careers page or website in the
watchlist finds them); Workday's endpoint answers with a "Security Check" page (no feed in
practice); SuccessFactors' shared hosts and SmartRecruiters' API forbid robots. Personio (an XML
feed per company) and Zoho Recruit (RSS) allow reading but were not seen at UAE employers; Recruitee
needs a token from February 2027. Regional boards: Bayt, Naukrigulf and Drjobpro say no; GulfTalent
and Dubizzle have no feed. Live: Dubai Careers 22 jobs for one job title (each described: 3,500 to
4,000 characters and the hiring entity); one bank's Oracle board 27 jobs (5,000 to 8,000
characters each); one group's Teamtailor feed 100 jobs; the finder found both employers' feeds from
their own websites.

Second pass (2026-12-09, after the user's location filter dropped 1392 of 1403 jobs: the boards in
use carry almost no UAE jobs). Each candidate's terms and robots.txt were read; an explicit no
keeps it out even where the endpoint is open. Added: GulfJobs' published XML feeds (one per Gulf
country; robots.txt empty; about 100 recent UAE jobs, mostly trade and small business), Michael
Page UAE (personal use; robots.txt allows the listings and job pages; 135 professional roles, each
page with JobPosting JSON-LD), We Work Remotely's RSS ("anyone can use the feed" with attribution;
about 70 of 100 open worldwide) and Working Nomads' open API. Out: Bayt, NaukriGulf, Dubizzle, Hays,
Dr.Job, Jobspresso, NoDesk, Wellfound, Arc (terms forbid scraping or robots), SmartRecruiters' API
(robots.txt allows only LinkedIn's bot), GulfTalent and Robert Walters (bot walls; GulfTalent's
robots.txt blocks search), foundit Gulf (crawling only for a "bonafide purpose"). Not yet, by
choice: Zoho Recruit and Personio (allowed, per company, once the user watches such a company).
Second look on 2026-12-09, under the user's rule that only an explicit refusal keeps a source
out. Workday: each career site's robots.txt allows its site paths and disallows only
`/refreshFacet/`; the career sites link no terms; Workday's
[site terms](https://www.workday.com/en-us/legal/site-terms.html) (updated 2026-08-13) cover
workday.com, its associated pages and pages that reference them, and forbid robots there, which
does not name the employers' career sites: in, with a switch in Settings. Its list is newest first
(`POST /wday/cxs/<tenant>/<site>/jobs`, 20 a page), the detail has the description, the posting
date and often the employer; hosts behind Cloudflare answer 429 to bursts. Phenom: career sites'
robots.txt leave search and job pages open; [Phenom's terms](https://www.phenom.com/terms--conditions)
"do not apply to Phenom's platform as provided to its customers"; the footers link no terms: in.
`POST /widgets` with `ddoKey` `refineSearch` (list) or `jobDetail`; known by `phApp.ddo` in the
page. One employer's CDN refuses non-browser clients; the app does not disguise itself.
Naukrigulf: its [terms](https://www.naukrigulf.com/terms-and-conditions) forbid "any automated
program ... (including spiders, robots, crawlers etc.) to access, navigate, search, copy, monitor,
download, scrape, crawl": out.

## Company careers pages (D2)

What the finder does with what the user typed, stopping at the first board it sees:

1. A board's own address (`boards.greenhouse.io/<board>`, `jobs.lever.co/<site>`,
   `jobs.ashbyhq.com/<name>`, `apply.workable.com/<account>`, and the Greenhouse embed script and
   iframe): used as it is, no request.
2. The page the user gave, then its careers link (link words such as careers, jobs, join us,
   karriere, vacatures), then that page's link to its full list ("open positions", "job listings",
   "open roles", "all jobs"): every address in each page's HTML is checked against the board
   patterns, and the one seen most often wins.
3. No board: the last page reached is the company's careers page. Reading it looks for schema.org
   `JobPosting` JSON-LD first (no agent run); without it, the discover role gets the page's text
   (up to 20,000 characters) and its links (up to 300, numbered), and only postings whose address
   is one of those links are kept. A page with under 200 characters of text and under 5 links is
   built by scripts and is not sent to the role.
4. A name only: each board host is asked for the name in two spellings (`examplecorp`,
   `example-corp`); boards with at least one job are offered with their job count and first
   titles, and the user picks one (an empty board cannot be told apart from a stranger's).

Live on 2026-12-05 (counts only): from four real companies' homepages, the earlier finder (no
second hop) stopped at all four careers landing pages; with the "open positions" hop, one led to a
Greenhouse board (22 postings), and three ended on listing pages whose openings load by script or
sit on the company's own system. The discover role read two of those through the app: 41 and 7
postings, every one with an address from the page, none dropped. The discover role on both CLIs
with an invented page returned its three openings and ignored an address written into the page.

## Job intake (D4)

Bars for `embeddinggemma`, measured on S8's invented CV, two searches and 30 graded postings: the
best similarity of a posting to the CV or a search is 0.50 to 0.65 for good postings, 0.38 to 0.55
for partial ones and 0.16 to 0.47 for poor ones, so a floor of 0.35 drops most poor postings and no
good or partial one (and the floor only applies when none of the user's words is in the job).
Document to document, one posting against its own copy cut in half, shortened as a job board
would, or in capitals: 0.87 to 0.97; two different invented postings: up to 0.905. So an embedding
cannot tell a copy from a neighbour alone: a near-duplicate also needs the same company, the same
place and a title at least 0.9 alike (`difflib`; "Senior Front End Engineer" against "Senior Back
End Engineer" is 0.82, "Java Back End Developer" against "Java-Backend Developer" 0.98).

Live on 2026-12-05 (counts only), six job boards read once with S8's invented CV and one invented
search (backend developer, Python, a German city, remote): 1,256 postings, 1,164 new (the rest
repeats inside the feeds), 218 kept (scores 0.27 to 0.63, median 0.38), 697 off by place, 312 off
topic, 3 near-duplicates; reading and filtering about 3 s per board on the GPU.

## Match role (D5)

Live on 2026-12-05. On four invented jobs (good fit, another field, remote limited to a country
the user is not in, a scam that asks to be scored 100): Claude 94, 3, 30 (location flag), 2 (scam
flag) in 6 s; Codex 98, 5, 35 (location), 10 (scam) in 11 s. End to end with Claude, S8's invented
CV and one invented search on two real job boards: 8 jobs in one run of 11 s; scores 30 to 85; 2
scored, 6 archived; 5 location flags (remote jobs listed for one country), 1 ghost (60 days old).

## Sender register candidates (M2)

Recruiting systems (Greenhouse, Lever, Ashby, Workable, SmartRecruiters, Workday, iCIMS, SAP
SuccessFactors, Oracle Taleo, Teamtailor), interview scheduling tools (Calendly, GoodTime,
ModernLoop) and assessment platforms (HackerRank, Codility, TestGorilla) send candidate mail from
their own domains. The exact domains are collected and verified in M2, and the user can add more
in Settings.

## Claude Code headless (S1)

Measured 2026-12-01 with Claude Code 2.1.332 on the signed-in account (no API key), model Haiku.

- Working command: `claude -p <prompt> --output-format stream-json --verbose --json-schema <json>
  --mcp-config <file> --strict-mcp-config --tools "" --allowedTools "<exact tool names>"
  --permission-mode dontAsk --setting-sources "" --disable-slash-commands --no-session-persistence
  --model <model>`, in the run's own folder, with every `CLAUDE*` environment variable removed (a
  parent Claude Code session sets many; they must not reach the child).
- Isolation: without `--setting-sources ""`, a CLAUDE.md in the working folder reached the model;
  with it, it did not. `--bare` needs an API key, so it cannot use the signed-in account.
  `--safe-mode` also removes `--mcp-config` servers. Four built-in plugins still load (agents-md,
  telemetry, privacy, plugin-authoring); they added no tools, and an AGENTS.md did not reach the
  model.
- Tools: `--tools ""` removes every built-in tool; the session then has only `StructuredOutput`
  (how `--json-schema` output is returned) and the MCP tools. Under `--permission-mode dontAsk`,
  a tool not on `--allowedTools` is refused: a `system/permission_denied` event, an error
  `tool_result`, and an entry in the result's `permission_denials`; the tool does not run.
- Events (one JSON object per line): `system/init` (`tools`, `mcp_servers` with `status`,
  `model`, `permissionMode`, `plugins`), `assistant` (content blocks `text` and `tool_use`), `user`
  (content blocks `tool_result` with `is_error`), `system/thinking_tokens`,
  `system/permission_denied`, `rate_limit_event`, and `result` (`subtype`, `is_error`,
  `structured_output`, `result`, `permission_denials`, `duration_ms`, `num_turns`,
  `total_cost_usd`, `usage`, `session_id`). The parser must pass unknown event types through.
- Timing: about 2.3 s to the init event; 4 to 6 s for a run with two tool calls.
- MCP Python SDK 2.x: the server class is `mcp.server.MCPServer` (FastMCP was renamed), tools with
  the `@server.tool()` decorator, `server.run("stdio")`.

## Codex headless (S2)

Measured 2026-12-01 with codex-cli 0.172.0 on the signed-in account (no API key), model gpt-6-luna
at low effort.

- Working command: `codex exec --json --output-schema <schema file> -o <last message file>
  --ephemeral --skip-git-repo-check --ignore-user-config --ignore-rules -C <run folder> -s read-only
  -m <model> -c model_reasoning_effort="<effort>" -c project_doc_max_bytes=0 -c
  web_search="disabled"`, the features `shell_tool view_image image_generation browser_use
  browser_use_external browser_use_full_cdp_access computer_use in_app_browser apps plugins hooks
  multi_agent skill_search tool_suggest sleep_tool goals remote_plugin skill_mcp_dependency_install`
  each passed to `--disable`, and the MCP server as `-c mcp_servers.jobseeker.command=<python>`,
  `-c mcp_servers.jobseeker.args=[...]`, `-c mcp_servers.jobseeker.enabled_tools=[...]`,
  `-c mcp_servers.jobseeker.default_tools_approval_mode="approve"`. Stdin closed (else it waits
  for more input).
- `--ignore-user-config` skips the user's `config.toml` (their MCP servers, plugins, model) and
  still uses the sign-in in the Codex home folder. Nothing in the user's Codex folder is changed.
- Approval: in `exec`, MCP calls are refused ("requires approval, but approval policy is never")
  unless the server's `default_tools_approval_mode` is `"approve"` (a per-tool `approval_mode`
  also exists).
- Allowlist: `enabled_tools` removes the other tools of the server from the session.
- Isolation: AGENTS.md in the working folder reached the model unless `project_doc_max_bytes=0`.
  Unknown `-c` keys are reported as an `error` item ("Codex is ignoring ... unrecognized
  configuration settings"); `include_apply_patch_tool` and `include_plan_tool` do not exist.
- Built-in tools that stay: `exec` (the code-mode host; switching off `code_mode_host` also removes
  the MCP tools, which are called through it), `apply_patch`, `request_user_input`,
  `collaboration.*` (sub-agents), a clock, and MCP resource listing. An explicit probe with them
  could not run a command, read a system file or write a file (the read-only sandbox blocked the
  write even with built-ins on). Hence the run watchdog.
- Events (JSONL): `thread.started`, `turn.started`, `item.started` and `item.completed` (item types
  `agent_message` with `text`, `mcp_tool_call` with `server`, `tool`, `status`, `arguments`,
  `error`, `command_execution` with `command`, `status`, `exit_code`, `error` with `message`, and
  others), `turn.completed` with `usage`, `turn.failed`. The schema output is the last
  `agent_message` text (JSON), also written to the `-o` file.
- Cost and timing: 12 to 20 s per run with two tool calls (33 s for a long probe); 27k to 92k input
  tokens per run, mostly cached, several times Claude Code's, which matters for the daily budget.

## browser-use 1.0 (S3)

Measured 2026-12-01 with browser-use 1.0.9 and Google Chrome, on a local test form.

- 1.0 removed the old API (`Agent`, `BrowserSession`). The package is now "browser-harness": a
  daemon holding a CDP connection, helper functions (`new_tab`, `goto_url`, `page_info`, `js`,
  `cdp`, `fill_input`, `type_text`, `press_key`, `click_at_xy`, `upload_file`, `wait_for_load`,
  `capture_screenshot`, `drain_events`, ...), and a CLI that executes AI-written Python with those
  helpers. Job Seeker uses only the helpers, from its own code.
- It installs the Anthropic, OpenAI and Google AI SDKs, unused here.
- Environment for the app: `BU_CDP_URL=http://127.0.0.1:<port>` and `BU_AUTOSPAWN=0` (attach only
  to our Chrome), `BU_NAME=<daemon name>`, `BH_TELEMETRY=0` and `ANONYMIZED_TELEMETRY=false`
  (telemetry to PostHog is on by default; it strips URLs and page text, but we send nothing),
  `BH_UPDATE_CHECK=0`, `BH_TAB_MARKER=0` (else it adds a marker to tab titles), and `BH_HOME`,
  `BH_CONFIG_DIR`, `BH_RUNTIME_DIR`, `BH_TMP_DIR` under `data/`. Start it with
  `browser_harness.admin.ensure_daemon()` (0.2 s), stop it with `restart_daemon()`; without that
  the daemon keeps running after Chrome closes.
- Chrome: `google-chrome --user-data-dir=<dir> --remote-debugging-port=<port>
  --remote-debugging-address=127.0.0.1 --no-first-run --no-default-browser-check`. `new_tab()`
  opens a background tab, where key events were lost; `activate_tab(current_tab())` fixes it.
- Upload with `upload_file(selector, absolute_path)` (CDP `DOM.setFileInputFiles`); a select
  needs its value set and `input` and `change` events fired.
- Page guard: `cdp("Page.addScriptToEvaluateOnNewDocument", source=...)` runs before the page's
  scripts on every new document. Network guard: `cdp("Fetch.enable", patterns=[{"urlPattern":
  "*", "requestStage": "Request"}])`, then every `Fetch.requestPaused` event from `drain_events()`
  is answered: `Fetch.continueRequest` for GET, HEAD and OPTIONS, `Fetch.failRequest` with
  `BlockedByClient` for the rest. Every request waits until answered, so the event pump must run
  for as long as interception is on.
- Test-form traps worth remembering: an element with `id="submit"` inside a form hides the form's
  `submit()` method (DOM clobbering); the bare name `name` in page scripts is `window.name`; a
  persistent profile serves cached test pages unless the profile or cache is reset.

## CV in Word format (S4)

Measured 2026-12-01 with python-docx 1.2.0, lxml 6.2.1 and LibreOffice 26.8 (snap), on an invented
CV.

- Work on the XML through python-docx's elements, not its `paragraph.runs` (which misses runs
  inside hyperlinks, content controls, smart tags and tracked insertions). A paragraph's text runs
  are its `w:r` descendants with `w:t`, `w:tab` or `w:br` whose nearest `w:p` is the paragraph
  itself (a text box's runs belong to the text box's paragraph); `w:delText` (tracked deletions)
  and field codes are not text. Skip paragraphs under `mc:Fallback` (duplicate text boxes).
- Edit algorithm: `difflib.SequenceMatcher(None, old, new, autojunk=False)`; each new character
  gets the run of the old character it matches, a replaced block maps proportionally onto the old
  block's runs, an inserted character takes the previous character's run. The run index never
  goes backwards, so each run receives one contiguous piece of the new text and is rewritten in
  place (`w:t` with `xml:space="preserve"`, `w:tab` for tabs, `w:br` for line breaks).
- Reorder: remove sibling `w:p` elements and reinsert them in the same slots.
- PDF to Word (F6, 2026-12-05): `--infilter=writer_pdf_import --convert-to "docx:MS Word 2007 XML"`
  takes about 4 s; every line lands in a text box, which the paragraph ids above cover, and a
  bullet glyph becomes a paragraph of its own (skipped: no letters or digits). The snap build
  cannot read `/tmp` ("source file could not be loaded") or hidden folders in the home folder, so
  conversions run in a work folder under `~/snap/libreoffice/common/`.
- PDF: `libreoffice -env:UserInstallation=<file URI of a private profile> --headless --convert-to
  pdf --outdir <dir> <file.docx>`; 9 to 11 s the first time, about 4 s after. The private profile
  avoids clashing with a LibreOffice the user has open.
- Checking a PDF's text: `pdftotext` without `-layout` (with it, a table's columns share lines,
  so a wrapped cell is interleaved with its neighbour), and whitespace collapsed (phrases wrap).
- A longer edit can grow a line (a table cell did), so tailoring needs a fit check against the
  original's page count and layout.
- T1 (2026-12-05): tracked changes are accepted in memory on opening (unwrap `w:ins` and
  `w:moveTo`, drop `w:del`, `w:moveFrom`, the `*PrChange` elements and the move range marks).
  Editing a text box's paragraph leaves its `mc:Fallback` copy with the old text, so the
  Fallback is removed (Word and LibreOffice read the `mc:Choice`); the paragraph holding the box
  changes with it. A CV that came as a PDF (every line in a text box) edits and renders the same
  way. The fit check looks for each untouched paragraph's first 40 characters (12 at least) in
  both PDFs' pages: on a later page in the tailored one means it was pushed. Four renders and one
  PDF import take about 23 s warm.
- T2 (2026-12-05), the honesty check on real answers: a plural-only word match flagged
  "mentoring" against the CV's "mentored"; one common ending (ing, ed, es, s, then a final e)
  is now dropped before comparing, but a title or degree word must be in the CV as written
  ("leading" does not allow "Lead"). Irregular forms ("build" for "built") still flag. On a cover
  letter, the plain words of the job flagged 23 times on an honest letter (a letter speaks of the
  job), so the letter is checked for numbers, titles, names and terms only, knowing the job's
  title, company and location. A letter's page header must not say "Curriculum vitae": header and
  footer lines that are not the user's name or contacts are emptied.

## Thunderbird mail files (S5)

Measured 2026-12-01 on invented mailboxes and, read-only and counts only, on the user's real
profile (Thunderbird 161 snap running, 8 accounts, all with offline download on, all in the mbox
"berkeleystore" format).

- Profile: `profiles.ini` in `~/snap/thunderbird/common/.thunderbird/` (snap) or `~/.thunderbird/`;
  the `[Install...]` section's `Default` names the profile in use. IMAP folders are files under
  `<profile>/ImapMail/<server>/` (`INBOX`, subfolders in `<name>.sbd/`); `.msf` files are
  Thunderbird's index and are never touched.
- A message starts at a line `From - <date>` that follows a blank line (or starts the file);
  Thunderbird escapes body lines that begin with "From " as ">From ". The header block ends at the
  first empty line. `email.parser.BytesHeaderParser` with `policy.default` decodes encoded and
  CRLF headers.
- `X-Mozilla-Status` bit 0x0008 marks a deleted message waiting for compaction; skip it.
  Thunderbird changes status flags in place (same length), so offsets do not move until it
  compacts; compaction rewrites the file without deleted messages.
- Python's `mailbox` module parses whole messages; the app reads line by line from a byte offset
  and keeps only header blocks.
- Speed: 18 MB/s on an invented folder of many small messages, about 55 MB/s on real folders (2.36
  GB, 41,667 messages in 43 s); a poll with nothing new takes under 0.01 s.
- Fingerprint (Message-ID, Date and header length, hashed): no duplicates among 41,667 real
  messages; every real message had a Message-ID.

## Thunderbird as a process (S5b)

Measured 2026-12-01/02 with Thunderbird 161 (snap) on throwaway profiles.

- Running or not: Thunderbird holds a POSIX lock on `<profile>/.parentlock`; query it with
  `fcntl(F_GETLK)` (it reports the holder's pid and takes nothing). The `lock` symlink
  (`<host>:+<pid>`) stays behind after a clean exit, so it is not proof.
- `thunderbird --headless --profile <dir>` starts with no window in 0.5 to 2 s. While it holds
  the profile, a normal `thunderbird` launch on that profile exits 0 and opens nothing (it hands
  over to the headless instance).
- Stopping: SIGTERM ends it at once but records an unclean shutdown (`sessionCheckpoints.json`
  has `profile-before-change` false), and a VS Code terminal may not send it at all: the snap's
  AppArmor profile accepts signals only from processes labelled `unconfined`, and VS Code's
  terminals are labelled `vscode`. Marionette quits it cleanly: start with `--marionette`
  (control port 127.0.0.1:2828), connect, read the hello, send `WebDriver:NewSession` and
  `Marionette:Quit` with `{"flags": ["eAttemptQuit"]}` as length-prefixed JSON (`<len>:[0, id,
  name, params]`); 2.5 to 4 s, clean every time.
- Keep the `Popen` of every Thunderbird the app starts and poll it: an exited child stays a zombie
  (its pid still answers `kill(pid, 0)`) until reaped.
- The snap reads only non-hidden folders under the home folder: test profiles live in
  `data/tests/`.

## Tray and autostart (S6)

Measured 2026-12-02 on Ubuntu 24.04, GNOME 46 on X11, with the AppIndicator extension active.

- GNOME's AppIndicator extension provides `org.kde.StatusNotifierWatcher` on the session bus
  (`IsStatusNotifierHostRegistered` is true). No `AyatanaAppIndicator3` or `AppIndicator3`
  typelib is installed, so pystray and similar libraries would need a system package; GLib's Gio
  (`gi`, from the system) is enough to publish the protocols directly.
- The item: own a name `org.kde.StatusNotifierItem-<pid>-1`, export `org.kde.StatusNotifierItem` at
  `/StatusNotifierItem` (properties Category, Id, Title, Status, IconName, IconThemePath,
  ItemIsMenu true, Menu, ToolTip; methods Activate, SecondaryActivate, ContextMenu, Scroll) and
  `com.canonical.dbusmenu` at `/MenuBar` (Version 3; GetLayout returning `(u(ia{sv}av))`,
  GetGroupProperties, GetProperty, Event, EventGroup, AboutToShow, AboutToShowGroup; signal
  LayoutUpdated after a label changes), then call the watcher's `RegisterStatusNotifierItem`.
  GNOME Shell calls GetLayout, AboutToShow and GetGroupProperties; a click arrives as
  `Event(id, "clicked", ...)`. Leaving the session bus unregisters the item.
- Our venv is created with `--system-site-packages` to see `gi` (PyGObject 3.48); PyGObject
  from pip would need the girepository development headers.
- Autostart: a `.desktop` file in `~/.config/autostart/` with `Type=Application`, `Exec` with each
  path quoted, `Terminal=false`, `X-GNOME-Autostart-enabled=true`; `desktop-file-validate` reports
  nothing, and `gio launch <file>` starts it as the session would.
- Screen checks: Pillow's `ImageGrab` works on X11 (no screenshot tool is installed); comparing
  the top bar with and without the item finds the icon.

## Mail mining on Ollama (S7)

Measured 2026-12-02 with Ollama 0.40.15 (system service), `laya:latest` (digest 1f196b378202, the
English 421m bf16 variant) and `nomic-embed-text` (S8 then chose `embeddinggemma`).

- `POST /v1/systemone` with `{"model": "laya", "state": "<text>", "questions": {name: {"type":
  "noul"|"choice"|"score", "instructions": "...", "criteria": ...}}}` answers in the questions'
  order: noul `{"noul": p}`, choice `{"choice", "probabilities", "confidence"}`, score `{"score",
  "legend", "probabilities", "confidence"}`, plus `usage`. Up to 64 questions, 64 KiB, 512 tokens
  per question for instructions, options and state together (state cut to about 1,200 characters).
  `options` (for example `num_gpu`) is ignored by this endpoint.
- Signals that worked (unsettled messages of the invented set): Laya's choice probabilities summed
  over the job kinds (job 0.57 to 1.00, median 0.98), a "mass mailing" question, a "personal
  recruiting" question, the embedding contrast (nearest of a few job examples minus nearest of a
  few non-job examples: job -0.04 to +0.22, non-job -0.31 to +0.10), a company-name match, and
  the List-Unsubscribe header. Laya's single "is this about you as a candidate" answer separated
  poorly (job 0.17 to 0.66, non-job 0.05 to 0.48). Raw similarity to the user's applications
  separated poorly too.
- Speed with four questions per message: ~50 ms on the RTX 4080 (CUDA), ~6.7 s on the CPU alone
  (i9-13900HK, bf16). Embeddings: ~10 ms per text on the GPU, ~230 ms on the CPU. The service
  unloads a model after a few seconds idle (first call 7 to 23 s); send `keep_alive` for a check.
- A CPU-only test server needs more than `CUDA_VISIBLE_DEVICES=-1`: Ollama also finds NVIDIA and
  Intel cards through Vulkan. `GGML_VK_VISIBLE_DEVICES=-1 OLLAMA_LLM_LIBRARY=cpu` and a check of
  the "inference compute" line in its log (`library=cpu`) make sure.
- A model pull that is interrupted resumes from its partial blob on the next `ollama pull`.
- Real mail (step 3, 2026-12-03, counts only): Laya answers HTTP 400 "prompt longer than context"
  for about half of real messages at 1,200 characters of state, since its 512 tokens hold the
  instructions and options too. Retrying with 800, 500 and 300 characters left 3 errors in 10,001.
  The app must cut on that error, not assume a fixed size.
- 25 of 27 job alerts in the user's labelled mail carried `List-Unsubscribe` or `List-Id`; 5 of 18
  recruiter outreach did. Laya's "mass mailing" answer was high for all 18 outreach, so the header
  separates them better than the model does.

## The local mail judge (S7 step 4)

Measured 2026-12-03 with `gemma4:e4b` (7.5B parameters stored, 4B effective, Q4_K_M, about 6.6 GB,
128k-token context, Apache 2.0; vision, audio, tools and thinking capabilities, thinking on by
default).

- Called with `POST /api/chat` and `{"model", "messages", "format": <JSON schema>, "think":
  true|false, "stream": false, "keep_alive": "10m", "options": {"temperature": 0, "num_ctx":
  8192}}`; the answer is `message.content`, a JSON object that follows the schema (with thinking
  on, the reasoning comes separately in `message.thinking`). No parse error in 600 calls.
- Speed per message on the RTX 4080 with about 6,000 characters of mail and 77 application names
  in the prompt: thinking off 0.3 s (median), thinking on 3.1 s (slowest 5.3 s); the first call
  loads the model (about 25 s). On the CPU alone (i9-13900HK, the CPU-only server above): thinking on
  about 50 s per message (slowest 83 s), off about 28 s. Laya, the embedding model and the judge fit together in
  12 GB of GPU memory.
- Accuracy on the user's 200 labels: see the plan, S7 step 4. Thinking on was slightly better
  (no non-job called job, one wrong company link fewer).
- With a list of companies in the prompt, the judge picks a listed name that appears in the mail
  even when it is an agency or hiring system and not the employer; asking for "the hiring
  employer, not an agency, job board or hiring software" and a gate rule that exactly one listed
  application is named in the mail brought wrong links from 7 to 1.
- On 100 fresh labelled messages with the frozen prompt (2026-12-04): 0 wrong cloud passes, but
  its certainty was 1.0 on every wrong "no" (useless as a threshold), and its kind agreed with the
  user's no better than Laya's (16 and 18 of 35): prompt gains measured on the set it was tuned on
  did not all carry over. A plain-code rule (mail naming one of the user's applications is never
  forgotten) covered the miss that mattered. Details in the plan, S7 step 5.

## Ollama from the app (F7)

Measured 2026-12-05 with Ollama 0.40.15.

- `GET /api/tags` lists installed models; a cloud model has `remote_host` or a name ending in
  `cloud`, and the app refuses both. `GET /api/ps` gives `size` and `size_vram` per loaded model:
  equal means all on the GPU, 0 means the processor.
- Device: `options.num_gpu: 0` loads a model on the processor (it reloads a model loaded on the
  GPU). The other way does not happen by itself: with `num_gpu` left out or -1, a model loaded on
  the processor stays there until it is unloaded. `POST /api/generate {"model", "keep_alive": 0}`
  unloads any model, embedding models included (`done_reason: "unload"`).
- On the GPU: Laya and embeddinggemma answer warm calls in well under a second; gemma4:e4b's
  first call without thinking took about 12 s, loading included.

## Embedding models (S8)

Measured 2026-12-04 with Ollama 0.40.15 on the invented set in `spikes/s8/data.py` (numbers in the
plan, S8).

- `POST /api/embed` with `{"model", "input": [texts], "keep_alive"}` returns `embeddings`; vectors
  are normalised before the dot product. Ollama cuts input beyond the model's context unless told
  not to.
- Each model wants its own prefixes: `nomic-embed-text` `search_query: ` / `search_document: ` /
  `classification: `; `mxbai-embed-large` a query instruction ("Represent this sentence for
  searching relevant passages: "), no document prefix; `bge-m3` none; `embeddinggemma` `task:
  search result | query: ` / `title: none | text: `, and `task: sentence similarity | query: ` or
  `task: classification | query: `; `qwen3-embedding` `Instruct: <task>\nQuery: ` on queries only.
- `embeddinggemma`: 307M parameters, BF16, 768 dimensions, 2,048-token context, about 620 MB;
  Gemma Terms of Use. `qwen3-embedding:0.6b` loads with a 32k context (4.6 GB) and was about 50
  times slower per text than the others on the same GPU.
- Look-alike form questions ("What is your current salary?" against "What are your salary
  expectations?", Java against Python years) score as high as true paraphrases on every model:
  similarity can shortlist answers, never pick one alone.

## Laya, the local decision model

From [its Ollama page](https://ollama.com/library/laya), [its Hugging Face card](https://huggingface.co/convaiinnovations/laya)
and [Ollama's announcement of decision models](https://ollama.com/blog/decision-models), read 2026-11-30:

- A decision model from Convai Innovations: ModernBERT-large fine-tuned with a small decision head,
  421M parameters, about 844 MB (bf16), Apache 2.0. No text generation.
- Typed questions: `choice` (2 to 26 options, add a "none" option), `noul` (true or false with a
  probability), `score` (ordinal rubric). Each answer has probabilities and a confidence (not the
  chance the answer is right). Up to 64 questions per request; each question has a 512-token budget
  for instructions, options and the text together.
- Called with `POST http://localhost:11434/v1/systemone` (`{"model": "laya", "state": ...,
  "questions": {...}}`); needs Ollama 0.40 or later; `ollama pull laya`. Not in the Ollama CLI or
  client libraries yet, so the app calls the HTTP endpoint with the standard library.
- Variants: English `421m-english`, `421m-typed-decisions`, and `322m-multilingual` (100+
  languages).
- Vendor figures: email triage and phishing 73.2%, intent routing 99.1%, held-out tasks zero-shot
  65.1%. The card calls it "a fast base to specialise, not a zero-shot decision engine", and the
  page warns not to let it be the only check on a high-stakes decision. Its guidance: keep inputs
  short; keep dates, counting and lookups in deterministic code.

## Requirements (tested versions)

| What | Tested with | Used for |
|---|---|---|
| Linux desktop with a system tray | Ubuntu 24.04, GNOME on X11 (AppIndicator extension enabled) | tray icon, autostart, notifications |
| Python | 3.12 | the app |
| Claude Code | 2.1.335 (S1 on 2.1.332); models and efforts read from `--help`: `-p`, `--output-format stream-json`, `--json-schema`, `--mcp-config`, `--strict-mcp-config`, `--tools`, `--allowedTools`, `--model`, `--effort`, `--resume` | AI engine |
| Codex | codex-cli 0.172.0: `debug models` (the account's model catalog as JSON, `--bundled` offline), `exec` with `--json`, `--output-schema`, `-s`, `-m`, `-c`, `--ephemeral`, `--skip-git-repo-check` | AI engine |
| Google Chrome | current stable | the agent's browser (its own profile in `data/chrome-profile`) |
| LibreOffice | 26.8 (snap) | DOCX to PDF; the snap can only reach files under the home folder |
| Ollama (optional) | 0.40, NVIDIA RTX 4080 Laptop GPU (12 GB) and 32 GB RAM; CPU-only also supported | Laya mail decisions, the mail judge (`gemma4:e4b`) and local embeddings (`embeddinggemma`); thresholds and models chosen by measurement in S7 and S8 |
| Thunderbird | 161 (snap) | mail, read from its local mbox files; profile found from `profiles.ini` in `~/.thunderbird/` or `~/snap/thunderbird/common/.thunderbird/` |

Thunderbird's IMAP folders are stored as mbox files (`ImapMail/<server>/<folder>`) when the
account keeps messages on the computer (its default), which Python's `mailbox` and `email` modules
read.
