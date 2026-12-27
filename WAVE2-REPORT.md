# Wave 2 Report — BaithakOS building

Boss-checked 2026-12-27. **8/8 passed. Ledger: 16/600. Cost ₹0, income ₹0.**
Boss re-ran the full test suite himself: **164 tests, all pass** (6.1s).
Code: 3,255 lines Python, stdlib only. Nothing published/pushed/spent.

## What now exists (local)

- **Ledger** (Task 9, 40 tests): append-only hash-chained JSONL, tamper
  detection, worker self-PASS never counts, Hindi byte-exact incl. nukta.
- **Contracts + gates** (Task 10, 54 tests): task contract validation,
  secret/placeholder/Hindi-integrity/claim-vs-ledger checks, PASS/REWORK/
  REJECT verdicts, fail-closed.
- **Workers + jail** (Task 11, 23 tests): mock workers (pass / disclosed
  seeded fault / timeout), path jail blocking traversal + symlink escapes.
  Worker can never pass itself; self-report marked untrusted.
- **CLI** (Task 12, 27 tests): init/demo/run/status/ledger/verify,
  bilingual, demo really executes seeded fault → REJECT → retry → PASS.
  `run` honestly refuses fake PASS until Wave 3 wiring.
- **Dashboard** (Task 13, 20 tests): one offline HTML file, trilingual,
  XSS-safe, numbers computed from ledger data.
- **Repo pack** (Task 14): README with honest 8/600 board (will update to
  16/600 before any push), MIT + CC BY, health files, original logo,
  LAUNCH-CHECK gate. No repo created, nothing pushed.
- **Episode 1 script** (Task 15): ~11 min, 11 scenes, hardest shot marked.
- **Voice bake-off** (Task 16): script + licence report. **No audio yet:**
  Piper Hindi voices are non-commercial (disqualified), Indic Parler-TTS
  (Apache 2.0) is gated on Hugging Face — needs Kunal's one login/accept
  step as Kunal650; AIKosh A2TTS (MIT) needs his AIKosh download. Voice
  gate stays open; no fake sample sent.

## Wave 3 (integration, local only)

17 Boss loop core · 18 CLI wiring to real modules · 19 Coding template ·
20 Research template · 21 Ollama adapter with honest fallback ·
22 RESULT/board export · 23 Episode 1 hardest-shot animation sample ·
24 End-to-end integration tests (demo offline, fresh folder, twice).

Repo push + documentary channel creation still wait for: Wave 3 demo
green, identity/secret/claim checks, voice + animation samples passing
Kunal, and his unavoidable login steps one at a time.
