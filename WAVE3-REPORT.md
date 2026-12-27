# Wave 3 Report — BaithakOS integration

Boss-checked 2026-12-27. **8/8 passed (Task 24 after rework).
Ledger: 24/600. Cost ₹0, income ₹0.**
Boss re-ran full suite: **348 tests, all pass.** Code 7,180 lines,
stdlib only. Nothing published/pushed/spent.

## What works now (local, proven)

- **Boss loop** (17): pilot-first waves, contract validation, raw-artefact
  checks, REWORK/REJECT retry with feedback, escalate after 2 rework,
  merge only PASS, every event ledgered. Worker claiming "passed" = REWORK.
- **CLI wiring** (18): real ledger/gates/workers/boss loop. Demo: seeded
  fault REJECT → retry → 3 PASS → merge, ₹0. `run` never fakes PASS —
  arbitrary goal with mock worker escalates honestly.
- **Templates** (19 coding, 20 research): Hinglish contracts, Hindi
  summary + citation gate for research, no network by default.
- **Providers** (21): mock/Ollama/OpenAI-compatible, paid endpoints
  hard-refused, 429 hard stop, key redaction. Real Ollama smoke still owed.
- **Export** (22): RESULT.md/board.json/csv/svg, 600-seat hall, claim
  self-check before writing.
- **Animation sample** (23): 24s hardest shot, motion-verified, no freeze
  ≥0.5s, no still zoom. Awaiting Kunal judgement. No voice in sample.
- **Integration** (24, rework): 8/8 boss re-run — offline demo, tamper
  detection, dashboard match, fresh-folder twice, airplane mode.
  Boss caught the first version failing (5 fails) after CLI schema change;
  rework strengthened assertions, then passed.

## Voice update (from Ek Dukaan track, same day)

Kunal ruled documentary narration **male voice only**; Kokoro hm_omega
timbre judged right, words-not-connected fix (V3) in progress there.
BaithakOS will reuse that male voice route if V3 passes Kunal, instead of
the HF-gated Indic Parler step. Voice gate still open until a sample passes.

## Wave 4 (packaging + proof, local only)

25 Packaging · 26 README quickstart runnable (board 24/600) ·
27 60-second demo proof · 28 HF static Space pack · 29 Hindi template
pack · 30 Injection red-team suite · 31 Fresh-user README-only test ·
32 Episode 1 production board + reel plan.

Repo push still gated: packaging + fresh-user test green, identity
(Kunal650) + secret + claim checks, Kunal login step. Documentary channel
still gated on voice + animation passing Kunal.
