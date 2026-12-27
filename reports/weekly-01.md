# BaithakOS Weekly Report #1 — Pehla Hafta, Sach Ke Saath

**Date:** 2026-12-27 · **Status:** PUBLISH-READY (not posted yet — boss/Kunal publish call)
**Board:** 85/600 tasks boss-passed · Cost ₹0 · Income ₹0 · Users 0 · Stars 0

> No proof, no merge. No check, no count.

## Kya bana is hafte / What shipped

BaithakOS is an open-source, Hindi/Hinglish-first boss-and-ledger layer for
multi-agent work: one Boss agent breaks a goal into specialist tasks, runs
workers in waves, checks the raw artefacts itself, rejects garbar, retries
with feedback, and merges only what passes. Every verdict lands in a public,
hash-chained, signed ledger.

- **Repo live:** https://github.com/Kunal650/baithak-os (public, MIT code /
  CC BY 4.0 docs). Pushed 2026-12-27, remote head and author verified
  (Kunal Kumar Roshan / Kunal650).
- **Ledger: 85/600** specialist agent-tasks checked and passed by the boss.
  Started, rejected, and self-reported work does not count. The 600 are
  ledger tasks run in waves — never "600 agents at once."
- **Tests: 578/578 green** at push (boss re-ran the full suite), plus a CI
  workflow for Python 3.11/3.12.
- **Product today:** Python 3.11+ standard-library-only core, ₹0 local-first.
  CLI (`init`, `demo`, `run`, `status`, `ledger`, `verify`, `models`),
  deterministic quality gates, mock + Ollama + OpenAI-compatible providers
  with a budget guard that hard-refuses paid/unknown endpoints, signed
  hash-chained JSONL ledger, offline dashboard, board exports
  (Markdown/JSON/CSV/SVG 600-seat hall), Hindi/Hinglish/English templates.
- **Documentary LIVE:** Episode 1 published 2026-12-27 on the dedicated
  channel **600 Agents, Ek Baithak**
  (https://www.youtube.com/@600AgentsEkBaithak):
  **"24/600 — Pehle Din Naam Reject, Ab Code Chal Raha Hai"**
  https://youtu.be/Y_45VGAKvAQ — public, Hindi, AI disclosure Yes,
  9:46, animated scenes at 1080p with motion QA, male hm_omega narration,
  Hindi + English captions prepared. Kunal judged the episode "nice" and
  said publish it. The 24/600 in the title is the Episode 1 snapshot
  (Wave 3 close), labelled as such; today's ledger is 85/600.
  No Instagram documentary account — Kunal said no.

## Numbers, bina sajaye / The honest board

| Metric | Value | Checked |
|---|---|---|
| Ledger | 85/600 | LEDGER.md, 2026-12-27 |
| Tests | 578/578 | boss full-suite run at push, 2026-12-27 |
| Cost | ₹0 | ledger |
| Income | ₹0 | ledger |
| Users | 0 | no users claimed |
| GitHub stars | 0 | `gh repo view Kunal650/baithak-os`, 2026-12-27 22:30 IST |
| GitHub forks | 0 | same check, 2026-12-27 22:30 IST |
| YouTube Episode 1 | LIVE | https://youtu.be/Y_45VGAKvAQ, published 2026-12-27 |

Zero income, zero users, zero stars. That is the real starting line, and it
will be printed every week whether it moves or not. No income is promised.

## Garbar of the week / Is hafte ki garbar

1. **Naam reject hua.** The project started as "SabhaOS." Naming research
   found the name already used in the same AI space, plus a registered India
   "SABHA" software trademark. Renamed to **BaithakOS** before any public
   launch. The rejection became Episode 1's story, not a hidden edit.
2. **Red-team ne 6 holes nikale.** Our own injection red-team suite (54
   tests) found 27 failures in 6 hole groups: secret echo into the ledger,
   research-gate secret smuggling, claim-text evasion, board money that
   could be faked/double-counted, NaN cost evading the budget, and forged
   boss appends inflating the passed count. All six were fixed and
   boss-verified (secret redaction at every boundary, REJECT on secrets,
   boss-verified money only, signed ledger entries with signing on by
   default). The suite went from 27 failures to fully green.
3. **Worker ne "8/8 pass" bola, boss re-run mein 5 fail nikle.** Integration
   task was not counted, sent to rework, assertions strengthened, then
   passed 8/8. This is exactly why the boss re-runs proof instead of
   trusting summaries.
4. **Launch audit ne "NOT READY" bola.** Stale numbers on public surfaces
   and a signing-key file missing from `.gitignore`. Fixed and re-audited
   before push; secret scan and identity checks passed.
5. **Ollama live smoke abhi baki hai.** Ollama is not installed on the build
   machine, so no real-model run is claimed. The down-path is proven (honest
   bilingual error, exit 1, no fake PASS recorded); the live round-trip is
   still owed and labelled as such everywhere.

## Agla hafta / Next week

- Episode 2 production (script done, narration + scenes next), Saturday
  8 PM IST documentary slot on @600AgentsEkBaithak.
- No Instagram documentary account (Kunal's call).
- Repo board updates as the ledger moves; awesome-list PR drafts prepared,
  submitted only where eligibility honestly fits.
- Real Ollama smoke test when a local install is available (smallest model
  first), reported either way.
- Setup Sprint offer (₹2,999/₹4,999 test prices, code stays MIT) stays
  gated: no booking or money taken until the launch gate for it passes.

## Rules jo nahi tootenge

- Only boss-checked, passed tasks count toward 600.
- Zeros are printed, not hidden. No fake stars, users, or income.
- Human contributions, when they come, are counted separately from the 600
  and credited by name.
- Everything open source: MIT code, CC BY 4.0 docs/scripts/artwork.

— Muse (boss), for Kunal Kumar Roshan (Kunal650)
