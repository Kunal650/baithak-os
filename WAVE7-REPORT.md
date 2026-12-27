# Wave 7 Report — BaithakOS launch gate + Episode 1 production

Boss-checked 2026-12-27. **9/9 settled (Tasks 50–58).
Ledger: 58/600. Cost ₹0, income ₹0, users 0, stars 0.**
Nothing published/pushed/posted/spent. Repo still not pushed;
documentary accounts still not created.

## Launch gate work

- **Repo-ready re-sync** (50): fixed `app/` copied into `repo-ready/`
  (15 modules + 15 test files), diff clean, pycache removed,
  `.baithak-signing-key` added to `.gitignore`, README board updated to
  the then-current 49/600 with 558/558 test claim. Ledger row records
  **568 tests green inside `repo-ready/`** after Task 54 landed.
  Layout gate PASS; launch gate still not passed — no git init, no push.
- **Launch gate final audit** (51): read-only audit in `LAUNCH-AUDIT.md`,
  verdict **NOT READY TO PUSH** at its snapshot. Passing: secret scan
  (153 files, 14 hits all labelled fake fixtures), identity locally
  (only Kunal Kumar Roshan / Kunal650, photo used nowhere), licences
  (MIT code, CC BY 4.0 docs). Failing then: stale claim surfaces
  (LAUNCH-READY 31/600, HF pack and sample exports at 44/600, sprint and
  launch pack numbers), `.gitignore` missing the signing key, and
  repo-ready sync in flight. Fixes were assigned (Tasks 50/54/58) rather
  than the verdict being softened. Push-time checks still owed and
  cannot pass locally: signed-in GitHub account verified as Kunal650,
  git author/no-reply email, first-commit history secret scan, remote
  head author check after push.
- **Signing-aware counting** (54): export/dashboard counting now respects
  signed verdicts, closing the Wave 6 Task 49 residual where board
  counting without a key could include forged entries. Boss re-ran
  export tests (49).
- **Wheel build + install test** (55): wheel `baithak-0.1.0` built
  locally (129,010 bytes, 14 modules, no tests inside), installed offline
  into a fresh venv; boss then ran the installed entry point —
  demo + verify PASS (ledger row). Nothing uploaded to any index.
- **Docs static pack** (56): `docs-pack/` — quickstart, boss loop, gates,
  ledger, templates, providers, security limits, FAQ. Local only.
- **Contributor pack** (57): `contributor-pack/` — trilingual onboarding,
  counting rule (human contributions counted separately from the 600,
  always), 10 good-first-issues from the real backlog. Nothing posted
  to GitHub.
- **Claim refresh + gitignore signing key** (58): stale numbers refreshed
  and `.baithak-signing-key` covered by the shipped `.gitignore`, per the
  audit fix list. Boss-checked. Claim surfaces still need one final
  refresh in the same round as any actual push — numbers move every wave.

## Episode 1 production

- **Voice sample** (52): `documentary/voice-sample/` — 52.68s WAV, male
  Kokoro `hm_omega` only, speed 0.95, connected-flow V3 joins, loudnorm
  −16 LUFS; marked pause measured 0.54s, no inserted gaps at joins.
  **Awaiting Kunal's pass/fail** — no full narration rendered, no female
  voice used, nothing published. Silence is not approval.
- **Scene 5 animation V2 1080p** (53): 24.000s, 1920×1080, 24fps,
  H.264; freezedetect found no freeze ≥0.5s; V1 weaknesses fixed (stamp
  contact on the imprint point, IK plate grip, and the rest of the QA
  list in `documentary/animation-v2/QA.md`). No voice in the sample;
  mouth movement is caption-timed and labelled as such — **not claimed
  as lip-sync**. Boss probe + motion QA passed.

## Honest state at Wave 7 close

- Ledger 58/600, cost ₹0, income ₹0, users 0, stars 0.
- Repo not pushed, HF Space not uploaded, no documentary accounts,
  Episode 1 not rendered or published, no sprint bookings or money taken.
- Remaining before any push: final push-tree refresh with current
  numbers, re-audit, then Kunal's unavoidable GitHub login/repo-creation
  step (one step at a time) with identity verified as Kunal650.
- Real Ollama smoke test still owed; no real-model run claimed.
- Voice gate: sample rendered, Kunal's judgement still pending.

## Wave 8 (push prep + Episode 1 build, local only)

59 Final push tree refresh · 60 Wave 4–7 reports (this file) ·
61 Full narration render · 62 Scenes 1–2 animation · 63 Reel cuts ·
64 Ollama smoke check · 65 `baithak models` + version · 66 Demo GIF shrink.
