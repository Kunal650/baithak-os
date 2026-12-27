# Wave 1 Report — 600 Agents, Ek Baithak (BaithakOS)

Boss-checked 2026-12-27. **8/8 passed. Ledger: 8/600. Cost ₹0, income ₹0.**
Nothing published, pushed, posted, or spent.

## Locked boss decisions

1. **Name: BaithakOS**, show **"600 Agents, Ek Baithak"**. "SabhaOS" is taken
   in the same AI space + registered India SABHA software trademark (Task 8).
2. **Positioning:** Hindi/Hinglish-first **boss-and-ledger layer above agent
   runtimes**, not another CrewAI/LangGraph (Task 1). Never claim
   first/only/better without benchmarks; no "Hindi-first" marketing until
   Hindi templates + gate tests ship.
3. **Architecture:** Python 3.11+ stdlib-only core; deterministic boss
   (policy + state machine), LLMs are untrusted workers; runs fully with
   mock provider and no model; SQLite runtime + hash-chained JSONL public
   ledger; paid/unknown endpoints hard-refused unless explicitly allowed;
   429 = hard stop, no key tricks (Task 2).
4. **MVP demo:** one offline command, Hinglish goal (Hindi word-counter),
   Boss assigns Coder/Tester/Docs, disclosed seeded fault fails Devanagari
   test, gate rejects, retry passes, only passed work merges, ledger +
   dashboard + RESULT.md numbers match exactly. Templates: Coding first,
   Research second (Task 3).
5. **Documentary:** dedicated YouTube channel + Instagram (switcher only,
   never logout), created only after voice + animation samples pass Kunal.
   YouTube Saturday 8 PM IST weekly; IG 3 reels/week. Every episode: real
   proof + honest failure (Garbar report) + ledger board generated from
   data, never hand-typed. Truly animated only; Kokoro voice excluded
   as-is, Bhashini not re-added; voice bake-off Indic Parler → AIKosh
   A2TTS → Piper, one sample, Kunal pass-gate (Task 4).
6. **Distribution:** documentary = distribution, repo = landing page,
   demo = proof; no HN/PH launch before tryable. HN text must be Kunal's
   own words (LLM text banned there). Static HF Space for ledger replay.
   Awesome-list PRs staged by eligibility, disclosed, 1–2/week (Task 5).
7. **Money, honest:** BaithakOS will not carry $300/month alone in Q1.
   Fastest: setup/support sprint ₹2,999/₹4,999 after working demo →
   template packs via Polar → FOSS Hack Feb 2027 → GitHub Sponsors
   (same Kunal650 profile). February FOSS Hack project pick (Baithak vs
   Dost Hindi Voice vs Dukaan) decided in January, before 15 Jan
   registration. Baithak stays out of Open Agentic Web (Dost's entry)
   (Task 6).
8. **Quality brand:** "No proof, no merge. No check, no count."
   Prove-one-then-scale 1→3→10→wave; boss re-runs tests, inspects raw
   artefact not worker summary; secret/licence/identity/claim checks;
   Hindi nukta integrity, no automated Devanagari find-replace;
   hash-chained ledger, corrections as new entries (Task 7).

## Wave 2 (building, local only)

Skeleton that cannot lie, each piece with tests, separate files so workers
don't collide; boss merges and re-runs everything:

- 9. Ledger module (hash-chained JSONL + verify) + tests
- 10. Task contract validator + quality-gate runner + tests
- 11. Mock workers + per-task jail sandbox + tests
- 12. CLI skeleton (init/demo/run/status/ledger/verify) + tests
- 13. Single-file offline dashboard from ledger data + tests
- 14. Repo launch pack (README, MIT, CC BY docs, health files) — no push
- 15. Episode 1 full script (Ek Baithak, honest board 8/600)
- 16. Voice bake-off sample 1 (licence-checked, TTS-correct Hinglish text)

Wave 3 (boss loop + gates + full demo) starts only after Wave 2 pieces
pass boss re-run. Repo push and channel creation wait for identity check,
secret scan, and Kunal's unavoidable login step.
