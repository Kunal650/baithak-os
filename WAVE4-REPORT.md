# Wave 4 Report — BaithakOS packaging + proof

Boss-checked 2026-12-27. **8/8 settled (Tasks 25–32).
Ledger: 32/600. Cost ₹0, income ₹0, users 0, stars 0.**
Nothing published/pushed/spent. Repo not pushed; documentary channels
not created.

## What was proven (local only)

- **Packaging** (25): `app/pyproject.toml`, package `baithak`, version
  0.1.0, Python ≥3.11, zero dependencies, console entry point
  `baithak = "baithak.cli:main"`. Boss re-ran 9/9 packaging tests.
- **README quickstart** (26): rewritten to runnable local commands with
  the then-current board 24/600 (Wave 3 close, labelled history now).
  Boss personally ran init/demo/verify successfully.
- **60-second demo proof** (27): real offline CLI run captured verbatim
  (`demo-proof/terminal-capture.txt`) — Hinglish goal, seeded fault
  REJECT (Devanagari words not counted), retry, 3 PASS, merge, cost ₹0,
  verify chain intact. Video 60.000s, 1280×720, 24fps, H.264, no audio;
  GIF 560×315. Motion QA: freezedetect found no freeze ≥0.5s after a
  first render failed (7–15s terminal scene too still) and was fixed and
  re-verified. Mock workers and the seeded fault are disclosed in-video;
  board shown is the historical 24/600, demo tally labelled separately.
  Honest limits: simple dot rigs (demo proof, not Episode 1 quality),
  GIF heavy at ~4.8MB, **no voice** — labelled every frame, voice gate
  was still open.
- **HF static Space pack** (28): built locally, boss scan found no
  external resources. Nothing uploaded. Board snapshot later went stale
  and needed refresh (done in Wave 6, stale again after — refresh is a
  standing launch-round duty).
- **Hindi/Hinglish template pack** (29): 8 templates in
  `baithak.templates_hindi`; boss re-ran 41/41 tests. This unlocked the
  narrow claim only: Hindi/Hinglish templates and Hindi gate checks ship.
  No broader "Hindi-first" marketing claim.
- **Injection red-team suite** (30): counted as done because it honestly
  exposed failures, not because the code passed. Boss re-ran it:
  **54 tests, 27 failures**, grouped into **6 real hole groups**:
  1. secret echo into ledger/feedback via worker-controlled text,
  2. research gate lacked secret/placeholder scan,
  3. claim-text first-match and format evasion,
  4. board money could be faked/double-counted from unverified entries,
  5. NaN cost evaded the budget check,
  6. forged boss append could inflate `count_passed()` (hash chain proves
     appends, not authorship).
  Fixes were assigned to Wave 5. The suite was **not green** at Wave 4
  close and was not claimed green.
- **Fresh-user README-only test** (31): first test against the old README
  honestly **failed** — repo not pushed, clone impossible, no verify
  step, `python` not on PATH (evidence in `fresh-user-test/`). That
  failure was not counted as a pass. Retest against the new README was a
  **conditional pass**: quickstart worked from the project root, but
  README and `app/` had to share one repo root before any push. That
  layout fix became Wave 5 Task 38.
- **Episode 1 production board + reel plan** (32): present-tense numbers
  set to the Wave 3 close board 24/600, historical 8/600 kept only as
  labelled Wave 1 history; 3 vertical reel cuts, render order
  hardest-first, publish-gate checklist.

## Honest state at Wave 4 close

- Ledger 32/600, cost ₹0, income ₹0, users 0, stars 0.
- Security: 6 known holes open; launch gate closed.
- Voice: no BaithakOS narration sample yet; male-voice-only rule locked,
  female voice ruled out by Kunal 2026-12-27.
- Animation sample (Wave 3) still awaiting Kunal's judgement at this
  point in the record; Episode 1 not rendered or published.

## Wave 5 (security fixes + repo-ready, local only)

33 Claim evasion · 34 Secret echo + NaN · 35 Board money · 36 Contract
secret scan · 37 Research secret scan · 38 Repo-ready layout ·
39 Ledger signing · 40 CLI provider wiring.
