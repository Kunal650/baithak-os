# Wave 5 Report — BaithakOS security fixes + repo-ready

Boss-checked 2026-12-27. **8/8 settled (Tasks 33–40).
Ledger: 40/600. Cost ₹0, income ₹0, users 0, stars 0.**
Nothing published/pushed/spent. Launch explicitly **NOT ready** at
Wave 5 close (see below).

## The 6 red-team holes — fix status

1. **Secret echo** (34 boss boundary + 36 contract text): worker
   error/crash text, metadata, test-command output, filenames, goal/
   title/task IDs, outputs, evidence, contract errors, feedback and
   result dicts are redacted at ledger/feedback/result boundaries;
   matched secrets become `[REDACTED]`, safe placeholders preserved.
   Contract scan covers all strings, nested values, unknown fields,
   aliases and keys; error code `secret_in_contract`, value never echoed.
   Boss re-ran 42/42 boss tests and 16/16 new contract tests.
2. **Research gate secret/placeholder scan** (37): full summary text is
   scanned — claim lines, HTML comments, sources, fenced code — bypassing
   claim-extraction exemptions. Secret → **REJECT**, placeholder →
   **REWORK**; findings and returned claims/citations redact secret lines.
   Boss re-ran 38/38 research tests. Note: 5 red-team subtests still
   asserted the old weaker REWORK verdict and failed on
   `'REJECT' != 'REWORK'` until Wave 6 Task 42 strengthened them.
3. **Claim-text evasion** (33): all claim matches checked, not just the
   first; Devanagari/Indic digits, fullwidth forms, fraction slash,
   rupee variants and zero-width characters normalized; `N/600`,
   `N of 600`, and ₹/Rs/INR/$ money formats recognized. Boss re-ran
   62/62 contract/gate tests. Residual found: fractional money claim with
   no ledger key could be ignored — closed in Wave 6 Task 44.
4. **Board money** (35, export): headline cost/income count only
   boss-verified money events (boss actor + verdict/merge + PASS),
   deduplicated per (task, attempt, kind); everything else is shown
   separately as `claimed_not_counted`. A rejected ₹5,000 claim now
   boards as cost ₹0, claimed_not_counted ₹5,000 (was ₹10,000 counted).
   Boss re-ran 43/43 export tests. The same hole in `dashboard.py` was
   flagged, not hidden — fixed in Wave 6 Task 41.
5. **NaN cost** (34): NaN, ±inf, bool, negative and string `cost_inr`
   rejected; invalid claims do not merge and ledger cost stays clean.
6. **Forged boss append** (39): optional HMAC-SHA256 signed ledger
   entries. With a key set, unsigned/forged boss verdicts fail `verify()`
   and are excluded from `count_passed()`; a forged REJECT/correction
   cannot un-count a real PASS. Boss re-ran 56/56 ledger tests. Honest
   limit at Wave 5 close: signing was **optional and not yet the Boss/CLI
   default**, so a forged append in an unsigned ledger still counted —
   closed in Wave 6 Task 49. Key holder = boss; no rotation; tail
   deletion still needs checkpoints.

## Repo-ready + CLI

- **Repo-ready layout** (38): README and `app/` now share one repo root
  in `repo-ready/`; quickstart literally worked from that root; secret
  scan clean apart from labelled fake fixtures; identity clean (only
  Kunal Kumar Roshan / Kunal650). Board snapshot then was 31/600.
  Verdict: layout pass, **launch NOT ready** — red-team failures remained
  and the tree needed re-sync after Wave 5 fixes.
- **CLI provider wiring** (40): `run --provider mock|ollama`. Ollama down
  gives an honest bilingual error, exit 1, no fake PASS, nothing recorded
  before the health check. Boss re-ran 46/46 CLI tests. Real live Ollama
  smoke test still owed — tests used a fake provider, no network.

## Honest state at Wave 5 close

- Ledger 40/600, cost ₹0, income ₹0, users 0, stars 0. Repo not pushed.
- Full suite **not green**: boss run showed 525 tests with 7 failures
  (5 red-team REWORK→REJECT assertion updates, 1 integration offline
  import, plus the flagged dashboard money hole). Named, not hidden.
- No users, no sales, no documentary accounts, Episode 1 not rendered.

## Wave 6 (green suite + launch prep, local only)

41 Dashboard money · 42 Red-team REJECT assertions · 43 Offline import ·
44 Fractional claim · 45 Board refresh · 46 TTS narration script ·
47 Launch pack · 48 Setup Sprint pack · 49 Signing by default.
