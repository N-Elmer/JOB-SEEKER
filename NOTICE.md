# Notices

Job Seeker is a personal project by Elmer (N-Elmer, https://github.com/N-Elmer), released under the MIT
License (see LICENSE.txt). You may use, copy, modify, redistribute and sell it; every copy or
substantial part must keep the copyright notice crediting Elmer (N-Elmer) and the license text.

## What is in this repository

Everything here was written for this project: the code, the design documents and the test data.
The repository holds no personal data: every user enters their own CV, profile and accounts in the
app, and they stay in `data/` on their computer, never in the repository. Test CVs, companies and
mail are invented.

## Third-party software used at run time (not included in this repository)

| Component | Use | License |
|---|---|---|
| Flask | the web app | BSD-3-Clause |
| PyGObject, GLib and GIO (system) | tray icon and menu over D-Bus, notifications | LGPL-2.1-or-later |
| MCP Python SDK | the tools agent sessions can use | MIT |
| browser-use | driving the agent's Chrome | MIT |
| python-docx, lxml | reading and editing the CV in Word format | MIT, BSD-3-Clause |
| Claude Code | AI engine (default), installed and signed in by the user | Anthropic's terms |
| Codex CLI | AI engine (optional), installed and signed in by the user | Apache-2.0 |
| Google Chrome | the agent's browser | Google's terms |
| LibreOffice | CV and cover letter PDFs | MPL-2.0 |
| Thunderbird | the mail the app reads (read-only) | MPL-2.0 |
| Ollama | the local decision model, mail judge and embeddings (optional) | MIT |
| Laya (Convai Innovations) | the local mail decision model (optional) | Apache-2.0 |
| Gemma 4 E4B (Google) | the local mail judge (optional) | Apache-2.0 |
| EmbeddingGemma (Google) | the local embedding model (optional; pulled by the user, not distributed with the app) | Gemma Terms of Use |

## Job data sources

Jobs are read from public feeds whose terms do not forbid it, and from companies' own careers
pages as each site's robots.txt allows, and each job keeps its source and original
link. The job boards ask for credit, which the app gives next to each job: Remotive, Arbeitnow,
Remote OK, Himalayas and Jobicy. JobTech's ads are Arbetsförmedlingen's open data under CC0
(credited all the same). Dubai Careers is the Dubai Government's jobs portal, credited with a
link to each job. Company job boards are read through the public endpoints of Greenhouse, Lever,
Ashby, Workable, Oracle Recruiting Cloud and Teamtailor. Each source's terms URL and the date they were checked are
in the app's source register (Settings, Job sources).

Claude Code, Codex, Google Chrome, LibreOffice, Thunderbird, Ollama, Telegram and the job sources
are named only as tools and services the app works with. This project is not affiliated with or
endorsed by Anthropic, OpenAI, Google, The Document Foundation, Mozilla, Ollama, Convai
Innovations, Telegram or any job site or applicant tracking system.
