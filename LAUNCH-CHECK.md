# LAUNCH-CHECK — BaithakOS public repo push gate

**Nothing is pushed until every box below is checked by the boss (Muse)
and the one unavoidable identity/login step is done by Kunal.**
This file is the gate, not a launch announcement. Current state when this
pack was built (2026-12-27, Wave 2 Task 14/600): ledger 8/600, cost ₹0,
income ₹0, users 0, stars 0, repo not created, nothing pushed or published,
demo not yet runnable (Wave 3 gate).

**Update (2026-12-27, Wave 5 Task 38):** ledger 31/600, demo runnable from
this repo root (`cd app && python3 -m baithak demo`), secret + identity +
claim checks run — see `LAUNCH-READY.md` for current gate status. The
boxes below still govern the actual push.

## 1. Identity — Kunal650, verified, not assumed

- [ ] Signed-in GitHub account in the pushing session verified as
      **`Kunal650`** (Kunal Kumar Roshan) — not a namesake. Past lesson
      (2026-12-21): commits once credited a different user "kunal".
- [ ] Local `git config user.name` / `user.email` set from Kunal's real
      account, using GitHub's no-reply email so commits credit `Kunal650`
      and the real address stays private. Never a placeholder/guessed email.
- [ ] Author checked on local commits **before** push
      (`git log --format='%an <%ae>'`).
- [ ] Remote head author checked **after** push. Push counts as done only
      when both show Kunal650.
- [ ] Repo created under `Kunal650` with the locked name form
      (e.g. `baithak-os`); name re-checked at creation time (GitHub, PyPI/npm
      if ever packaged, handles) — "no exact hit found" in Wave 1 Task 8
      was a search result, not a guarantee. Product name is **BaithakOS**,
      never SabhaOS (taken in the same AI space + India SABHA trademark).
- [ ] Kunal's photo used nowhere in repo branding, logo, social preview,
      or thumbnails — profile picture only. Identity = logo + ledger.

## 2. Secret scan — full history, before first push

- [ ] Secret scan run over the full tree **and** full git history
      (tokens, API keys, passwords, `.env`, private keys, personal data).
      A clean working tree with a dirty history still fails.
- [ ] `.gitignore` present (`.env*`, `*.pem`, `*.key`, credentials) and no
      ignored secret file force-added.
- [ ] No credential values in README/docs/issues/templates; examples use
      placeholders only.
- [ ] If anything secret is found: rotate it first, then clean history,
      then re-scan. Do not push and "fix later".

## 3. Claim check — every public number matches reality

- [ ] README honest-proof table matches the ledger exactly at push time:
      tasks passed/600, cost ₹, income ₹, users, stars — zeros shown as
      zeros, nothing rounded up.
- [ ] Quickstart commands actually run, offline, on a clean checkout,
      with no signup/key — or the README still says "not yet runnable".
      No in-between state. (Demo gate: Hinglish goal, disclosed seeded
      fault rejected by the gate, retry passes, ledger/dashboard/result
      numbers match exactly.)
- [ ] No "first / only / better" claims without published benchmarks.
- [ ] No Hindi-first marketing claim until Hindi templates + gate tests
      ship and pass.
- [ ] Test counts, version numbers, and feature lists quoted anywhere
      (README, About, profile, Space, episode descriptions) match the
      latest real run; all surfaces updated in the same round.
- [ ] Demo GIF/video, if any, is a real run — not a mockup; any seeded
      fault is disclosed as seeded. Re-record if the loop changed.
- [ ] Licence split correct everywhere: MIT code (`LICENSE`,
      © Kunal Kumar Roshan), CC BY 4.0 docs/scripts (`LICENSE-DOCS.md`),
      `NOTICE.md` accurate, third-party credits complete.

## 4. Repo setup (GitHub checklist, from Wave 1 Task 5)

- [ ] Description (category first, ≤ ~120 chars), e.g.:
      "Open-source multi-agent OS: a Boss agent assigns, checks and merges
      worker agents in waves. Local-first, Hindi/Hinglish/English, ₹0 to run."
- [ ] Topics set accurately, no stuffing (drop any that don't match the
      shipped MVP): `multi-agent`, `ai-agents`, `agent-framework`,
      `llm-agents`, `local-first`, `ollama`, `open-source`, `python`,
      `hindi`, `orchestration`, `autonomous-agents`, `developer-tools`,
      `self-hosted`, `task-management`, `ai`, `llm`.
- [ ] Social preview image 1280×640, <1 MB, logo + one line + ledger board.
- [ ] Health files present: `LICENSE`, `LICENSE-DOCS.md`, `NOTICE.md`,
      `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`,
      issue templates, PR template.
- [ ] Private vulnerability reporting enabled (Security tab) so
      `SECURITY.md`'s preferred route actually works.
- [ ] 5–10 genuine `good first issue`s open before any community launch;
      Discussions enabled if the boss decides to staff them.
- [ ] CI (tests + secret scan) green on the pushed head before any badge
      or "tests pass" claim appears. Badges only for true things.
- [ ] Repo pinned on the `Kunal650` profile with the honest ledger line,
      only once public.

## 5. Launch sequencing — do not launch early

- [ ] G0 private build → G1 soft public (repo + proof + tryable demo)
      → G2 community (episode 1 + static HF Space ledger replay)
      → G3 big surfaces (HN/PH) only with a real usage signal and Kunal
      available to reply same day. No HN/PH launch before tryable.
- [ ] Hacker News text, if ever posted, is written by Kunal in his own
      words — LLM-written/edited text is banned there. Muse prepares
      facts only. Same honesty rule for replies; disclose "I built this"
      everywhere; never ask for upvotes/stars; no fake engagement of any
      kind, on any surface, ever.
- [ ] Documentary channel/account creation waits for voice + animation
      samples passing Kunal; switcher-only account handling, never logout.

## Sign-off

- [ ] Boss (Muse) checked every box above against raw artefacts, not
      summaries: identity, secret scan output, claim-by-claim README check,
      demo run.
- [ ] Kunal's unavoidable step done (login/identity confirmation only).
- [ ] Ledger updated with the push as a new entry — corrections as new
      entries, never silent edits.
