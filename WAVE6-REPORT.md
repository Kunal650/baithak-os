# Wave 6 Report — BaithakOS green suite + launch prep

Boss-checked 2026-12-27. **9/9 settled (Tasks 41–49).
Ledger: 49/600. Cost ₹0, income ₹0, users 0, stars 0.**
Boss re-ran the full suite at close: **558/558 tests, all pass**
(including the red-team suite). Nothing published/pushed/spent.

## Suite made green — honestly

- **Dashboard money hole** (41): dashboard now mirrors export semantics —
  only boss-verified money counts, `claimed_not_counted` shown separately,
  per-entry contributions sum to the board. Boss re-ran 31/31 tests;
  worker cross-checked 3,000 randomized entry sets against export with
  0 mismatches.
- **Red-team assertions** (42): 5 subtests updated REWORK → **REJECT**
  (strengthening, secret-absence assertions kept and extended).
  Result then: 54 tests, 53 pass, **1 failure named plainly** — forged
  boss PASS append still inflated the count in an unsigned ledger.
  That failure was not hidden or weakened away; it got its own fix task.
- **Offline import fix** (43): CLI imported providers eagerly, so
  `urllib`/`ssl` killed every command with sockets blocked. Provider
  import is now lazy; init/demo/status/verify run offline and never load
  `baithak.providers`. Worker ran 49 tests incl. the previously failing
  offline integration test; boss spot-checked.
- **Fractional claim follow-up** (44): export self-check now passes
  fractional money keys to the claim check and the gates exception is
  removed — an unverifiable fractional claim is REWORK, fail-closed.
  Boss re-ran export tests (44/44).
- **Signing key by default** (49): Boss/CLI create/load
  `.baithak-signing-key` (32 random bytes, mode 0600, gitignored, never
  ledgered/logged) and sign verdicts from genesis; forged PASS appends
  are excluded in the real flow, forged REJECT cannot un-count a real
  PASS. Legacy unsigned ledgers stay unsigned with a bilingual warning —
  no fake migration; signed entries with a missing/invalid key fail
  closed. Honest limits: a bare unsigned `Ledger(path)` reader still
  counts forged entries (counting must go through Boss/CLI), and whoever
  can read the key file is the boss — signing closes the unsigned-append
  hole, not key theft. This was the last red-team failure; after it the
  boss re-ran the **full suite: 558/558 green**.

## Launch + money prep (prepared, not launched)

- **Board exports refresh** (45): RESULT.md/board.json/csv/svg and the
  HF pack regenerated from a parse of `LEDGER.md` (numbers computed, not
  typed), snapshot 44/600 at that moment. Snapshots go stale as the
  ledger moves — refresh in the same round as any launch.
- **Episode 1 TTS narration script** (46): 11 scene-marked blocks,
  85 utterances, numbers in Hindi words, tech terms in Devanagari,
  zero digits/Latin in spoken lines, male hm_omega connected-flow format,
  sample-gate lines specified. No audio rendered in this task.
- **Launch draft pack** (47): `launch-pack/` — HN factual bullets only
  (Kunal writes his own words; LLM text is banned on HN, no drafted
  post), Product Hunt outline, Reddit/dev.to outline, awesome-list
  checklist staged by eligibility, launch-day metrics sheet with zeros
  shown. All counts are `[FILL AT LAUNCH]` fields. Nothing posted.
- **Setup Sprint offer pack** (48): `sprint-pack/` — test prices
  ₹2,999 / ₹4,999 for setup/support time only; code stays MIT, no locked
  features, no income promise. Launch gate written into the pack: until
  demo + green suite + public repo + Kunal payout/KYC, only the
  "not open yet" reply may be used and no booking or money is taken.

## Honest state at Wave 6 close

- Ledger 49/600, cost ₹0, income ₹0, users 0, stars 0. Repo not pushed.
- Suite green locally (558/558) is not a launch: `repo-ready/` still
  needed re-sync with the fixed code, claim surfaces refreshed, and the
  launch gate (identity Kunal650, secret scan incl. first-commit history,
  claim check, Kunal's GitHub login step) still stood.
- Real Ollama smoke test still owed; no real-model run claimed.
- Voice sample and Episode 1 render still gated on Kunal's judgement.

## Wave 7 (launch gate + Episode 1 production, local only)

50 Repo re-sync · 51 Launch audit · 52 Voice sample · 53 Scene 5 V2 ·
54 Signing-aware counting · 55 Wheel test · 56 Docs pack ·
57 Contributor pack · 58 Claim refresh + gitignore.
