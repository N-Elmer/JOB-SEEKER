# Software Development Life Cycle

Updated: 2026-11-30. This file owns the process and the current checkpoint. Tasks live in
[the plan](../plan/plan.md); the rules that bind every change live in
[the contracts](../plan/contracts.md).

## Model

Iterative vertical slices: take the next task in the plan, inspect the code path that owns it,
make a small verifiable change, record the evidence, update the plan.

## Workflow

1. Read the owning task and its contracts. Activate `venv` before any app or test command.
2. Establish a green baseline (`python -m unittest discover -v -s tests -t .`, and with
   `JOBSEEKER_LIVE=1` for tests that start real programs such as Thunderbird) and one focused check
   that fails before the change.
3. Make the smallest change in the owning module and validate it at once.
4. Anything touching contract 2 (never submitting) is tested against local test forms covering
   every refused element, implicit submission and script submission, before it is used on a real
   site. Anything touching contract 5 (mail privacy) is tested with invented mailboxes, including
   a check that forgotten (not job-related) messages leave no trace.
5. Before every commit, check the change against contract 9: no personal data, no references to
   other projects, placeholders where personal data is needed.
6. Update the task's marker in the plan and the checkpoint below.
7. Commits, pushes and real applications need the user's explicit approval.

## Checkpoint

2026-11-30: design written (objective, plan, contracts, reference, UI flow, UML including the class
diagram); repository skeleton in place (F0), object-oriented layout with `src/model/`
and `src/agent/tools/mail/`. Mail pipeline: header rules, Laya and local embeddings, cloud gate; 2026-12-01: feedback loop
(Like and Dislike, missed mail, incidents, replay before every change) and Mail lab added.
2026-12-01: S1 passed (Claude Code headless, isolated, our MCP tools only, schema output, live
events); `venv` created, `requirements.txt` started (mcp 2.3.0); spikes live in `spikes/`
(git-ignored) until Phase 0 ends. S2 passed (Codex headless with our MCP tools, the user's Codex config untouched; built-in tools
confined rather than removed, hence the run watchdog in contract 1). S3 passed (browser-use 1.0 helpers on a dedicated, visible Chrome; all
seven submit-guard layers' attacks proven to land and be stopped; network guard added as layer 7).
Claude Code made the default engine. Git repository started (first commit 98c657d), MIT licence with the
author's GitHub handle. S4 passed (CV edits that keep every character's formatting; PDF with
LibreOffice; fit check added to T1). The repository is on GitHub (private), commits versioned, local AI
instruction files out of git. S5 passed (incremental header-first mail reading, compaction-safe;
a counts-only pass over the user's real INBOX files matched Thunderbird exactly). No app code
yet. 2026-12-02: S5b passed (Thunderbird open or closed: headless checks with a clean Marionette quit,
Open Thunderbird; built as the first app module, `src/agent/tools/mail/thunderbird.py`, with its
tests). Next: S6 (tray and autostart), then S7 and S8; S7 (mail mining accuracy) is tested together with the
user before any mail code is built on it.
