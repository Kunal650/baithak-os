<p align="center">
  <img src="logo.svg" alt="BaithakOS logo: one boss dot surrounded by a ring of worker dots, with one rejected dot" width="160">
</p>

# BaithakOS

**Ek boss, 600 workers.** An open-source, local-first multi-agent operating
system: a Boss agent breaks a goal into specialist tasks, worker agents run
them in waves, the Boss checks every result, rejects garbar (bad work), and
merges only what passes. Every task goes into a public ledger.

<p align="center">
  <img src="docs/demo.gif" alt="60-second BaithakOS demo: Hinglish goal, boss assigns Coder/Tester/Docs, REJECT garbar stamp, retry, PASS stamps, ledger board" width="560">
</p>

<p align="center">
  <strong>🎬 Documentary:</strong>
  <a href="https://youtu.be/Y_45VGAKvAQ">Episode 1 — 24/600: Pehle Din Naam Reject, Ab Code Chal Raha Hai</a>
  ·
  <a href="https://www.youtube.com/@600AgentsEkBaithak">600 Agents, Ek Baithak on YouTube</a>
</p>

> **Honest proof — read this first**
>
> | Ledger | Cost so far | Income so far | Users | Stars |
> |---|---|---|---|---|
> | **85 / 600** tasks boss-checked and passed | **₹0** | **₹0** | **0** | **0** |
>
> Status on 2026-12-27: Waves 1–10 complete plus Wave 11 in progress
> (100/600; see `LEDGER.md` — running tasks do not count yet). The full test suite was re-run in this
> exact repo-ready layout on 2026-12-27 — **578/578 tests passing**
> (Python standard
> library only), including the injection red-team suite whose Wave 4
> holes were fixed in Waves 5–6. **The public repo is live at github.com/Kunal650/baithak-os and
> there is no release to install**, but the offline demo below is runnable
> locally from source today (see Quickstart). Zeros are shown as zeros.
> When these numbers change, this table and the ledger change in the same
> round — never before.

## What BaithakOS is

- A **boss-and-ledger layer above agent runtimes** — assignment, checking,
  rejection, merge, and a public record of all of it. The Boss is
  deterministic (policy + state machine); language models are untrusted
  workers whose output must pass gates before it counts.
- **Local-first and ₹0 by design:** Python 3.11+ standard-library-only core,
  runs fully offline with a mock provider and no model; a local-model
  provider (Ollama) is wired into CLI `run --provider ollama`
  (see "Running your own goal"); a real Ollama smoke test is still owed. No paid API is required; paid/unknown
  endpoints are refused unless explicitly allowed.
- **Hindi / Hinglish / English goals**, with coding and research template
  teams whose contracts are written in Hinglish (the research template
  also gates on a Hindi summary and citations). This is shipped and
  test-covered locally; it is still not a "Hindi-first" marketing claim
  (see "What we will never claim" below).
- **Built in public by the system it describes:** this project is itself
  built as 600 specialist agent-tasks run in waves under Muse as boss,
  documented on YouTube and Instagram as **"600 Agents, Ek Baithak"**.
  600 means a ledger of tasks over time — not 600 agents at once.
- **Everything open source:** code under MIT, docs and documentary scripts
  under CC BY 4.0. No closed core.

## What BaithakOS is not (yet)

- Not a finished product, not production-ready, and not a hosted service.
  There is no release to install today; the demo runs from a local source
  checkout only.
- Not yet a general-purpose goal runner: `run` with an arbitrary goal and
  the built-in mock workers honestly **escalates/blocks** instead of
  faking a PASS (see "Running your own goal" below). A local-model
  provider (Ollama) is wired into the CLI `run --provider ollama`
  command and test-covered with a fake provider, but a real Ollama smoke
  test against a live local model is still owed — so no real-model run
  is claimed yet.
- Not another general agent framework competing feature-for-feature with
  mature frameworks — it does not try to replace their runtimes, tools, or
  ecosystems, and it is far less mature than they are.
- Not proven at scale: no users, no stars, no income, and no benchmark
  results exist yet. The current proof is the offline demo below, the
  boss loop and gates behind it, and the test suite (578/578 passing,
  re-run in this layout on 2026-12-27).
- Not a way to bypass provider limits: a rate-limit (429) response is a
  hard stop, and using another account or key to get around a quota is
  against this project's rules.

## How it works

```text
Goal (Hindi / Hinglish / English)
  -> Boss breaks it into specialist tasks with contracts
  -> Workers run tasks in a wave (each in its own jail/sandbox)
  -> Quality gates check every result (tests, secret scan, claim check)
  -> Garbar is REJECTED with a reason; the worker retries
  -> Only passed work merges
  -> Everything is written to the public, hash-chained ledger
```

Brand rule: **"No proof, no merge. No check, no count."** A task counts
toward the 600 only after the Boss re-runs its checks and inspects the raw
artefact — not the worker's summary of it. Corrections are new ledger
entries, never silent edits.

## Quickstart — runnable locally from source

Clone: `git clone https://github.com/Kunal650/baithak-os.git` — or
install command to give you today. From a local checkout of this project,
the demo runs offline — no signup, no API key, no network, ₹0. You need
Python 3.11 or newer; there is nothing to install (standard library only).

These exact commands were run and verified locally on 2026-12-27
(Python 3.12.3), in a fresh temporary project folder:

```bash
cd app
python3 -m baithak init /tmp/baithak-demo --goal "Hindi word counter banao"
python3 -m baithak demo --project /tmp/baithak-demo
python3 -m baithak status --project /tmp/baithak-demo
python3 -m baithak verify --project /tmp/baithak-demo
```

What happens: the Hinglish demo goal (a Hindi word-counter) is split
across Coder / Tester / Docs mock workers, each in its own jail. A
**disclosed seeded fault** — the first Coder attempt does not count
Devanagari words — fails a real gate and is rejected; the retry passes;
only passed work merges into `/tmp/baithak-demo/output/`
(`word_counter.py`, `test_word_counter.py`, `README.md`, `RESULT.md`).
Every step is written to the hash-chained ledger.

Output lines are bilingual (Hinglish / English), so real lines are
longer than the trimmed sample below. Re-running the quickstart needs a
fresh project folder — `init` refuses to overwrite an existing ledger.

Expected output (the ledger head hash will differ on your run):

```text
  REJECT (Coder): test failed: expected 3, got 1 (Devanagari words not counted)
Demo PASS: tasks 3, rejects 1, retries 1, passes 3, cost ₹0
Events 11 · Tasks 3 · PASS 3 · REJECT 1 · Retries 1 · Merges 1 · Cost ₹0
Verify PASS: 11 events, chain intact; boss-passed tasks 3
```

The mock workers are labelled as mock everywhere they speak — the demo
proves the boss loop, gates, rejection/retry, merge, and ledger, not a
real model's ability. Tamper with any line of
`/tmp/baithak-demo/ledger.jsonl` and `verify` fails, naming the line.

## Running your own goal — honest limits today

```bash
cd app
python3 -m baithak init /tmp/baithak-run --goal "apna goal yahan"
python3 -m baithak run --project /tmp/baithak-run "Ek chhota Hindi note-taking tool banao"
python3 -m baithak status --project /tmp/baithak-run
```

Verified locally on 2026-12-27: with the built-in mock workers, `run`
records the goal and template-team tasks in the ledger, the mock output
cannot fulfil a real arbitrary goal, and the boss loop **escalates**
(Coder escalated, Tester/Docs blocked, exit code 1, PASS 0, cost ₹0).
No fake PASS is ever recorded — a worker claiming "passed" is itself
rejected. That escalation is the honest current behaviour, not a bug
being hidden.

The path to real-model runs: `baithak/providers.py` already contains
mock, Ollama (local, `http://localhost:11434` by default), and
OpenAI-compatible providers behind one interface, with paid/unknown
endpoints refused by default, a 429 rate-limit treated as a hard stop,
and key redaction — all test-covered. The CLI `run` command accepts `--provider mock|ollama` (default mock);
with `--provider ollama` it health-checks the local Ollama first and
fails honestly, recording nothing, if Ollama is down. What is **not**
done yet: a real Ollama smoke test against a live local model. Until
that lands and passes boss re-run, this README claims no real-model run.

## The ledger

The ledger is the brand and the proof: task number, wave, worker, result,
pass/reject, cost, and proof. Rejections are listed, not hidden. Human
contributions, when they exist, are credited separately and never counted
toward the 600 agent-tasks.

Current board (2026-12-27): **100/600 passed · cost ₹0 · income ₹0 ·
users 0 · stars 0 at push (2026-12-27).**

## Roadmap (waves, not date promises)

- **Wave 1 — done (8/600):** competitors, architecture, MVP scope,
  documentary format, distribution, monetization, quality/security gates,
  naming/repo/demo plan.
- **Wave 2 — done (16/600):** ledger module, task-contract validator and
  gate runner, mock workers with per-task jail, CLI skeleton, offline
  dashboard, this repo launch pack, Episode 1 script, voice bake-off.
  Each piece shipped with tests; the Boss merged and re-ran everything.
- **Wave 3 — done (24/600):** boss loop (pilot-first waves, REWORK/REJECT
  retry, escalate, merge only PASS), CLI wiring with the offline demo
  above, coding + research templates, mock/Ollama/OpenAI-compatible
  providers, RESULT/board export, an Episode 1 animation sample, and
  integration tests (offline demo, tamper detection, fresh-folder runs).
  Boss re-ran the full suite: 348 tests, all passing.
- **Wave 4 — done (32/600), local only:** packaging, this runnable
  quickstart, a 60-second demo proof, a static Space pack, a Hindi
  template pack, an injection red-team suite (which found 6 real holes),
  a fresh-user README-only test, and the Episode 1 production board.
- **Wave 5 — done (40/600), local only:** all 6 red-team holes fixed
  (secret echo, research secret scan, claim evasion, board money, NaN
  cost, forged boss append), signed ledger entries, CLI provider wiring,
  and this repo-ready layout (README and `app/` in one repo root).
- **Wave 6 — done (49/600), local only:** green-suite fixes (dashboard
  money, offline import, boss signing key by default), board refresh,
  Episode 1 narration script, launch and setup-sprint packs. Boss
  re-ran the full suite: **558/558 tests passing**.
- **Wave 7 — done (58/600), local only:** repo-ready re-sync, launch-gate
  audit, Episode 1 voice sample and Scene 5 animation V2, signing-aware
  board counting, wheel build/install test, docs and contributor packs,
  claim refresh.
- **Wave 8 — done (67/600):** final push-tree refresh, Episode 1 build,
  and the public repo pushed live (author verified).
- **Wave 9 — done (75/600):** Episode 1 scenes, captions, thumbnails, CI.
- **Wave 10 — done (84/600):** Episode 1 final assembly and publish on
  the dedicated YouTube channel; Episode 2 script.
- **Wave 11 — in progress:** Episode 2 production and repo upkeep.
- **Later, only if proven:** a live Ollama smoke test; setup/support
  offers and template packs only after the launch gate passes. No
  income is promised at any stage.

## What we will never claim

- Never "first", "only", or "better" without published benchmarks.
- Never a Hindi-first marketing claim until Hindi templates and gate tests
  actually ship and pass.
- Never fake or rounded-up users, stars, downloads, income, or test counts.
  A number appears here only when the ledger or a real run backs it.
- Never a demo recording of a mockup presented as a real run; a seeded
  fault in a demo is disclosed as seeded.
- Never Kunal's photo as branding — the logo and ledger numbers are the
  identity; his photo is a profile picture only.

## Contributing

Contributions are welcome once the repo is public — see
[CONTRIBUTING.md](CONTRIBUTING.md). Short version: prove one small piece,
include tests, no secrets ever, and expect a boss-check before merge.
Docs, Hindi/Hinglish examples, and bug reports count as real contributions.

## Security

See [SECURITY.md](SECURITY.md). Never commit tokens, keys, or `.env` files.

## License

- **Code:** [MIT](LICENSE) © 2026 Kunal Kumar Roshan
- **Docs, documentary scripts, and this README's text:** CC BY 4.0 —
  see [LICENSE-DOCS.md](LICENSE-DOCS.md)
- What is which: [NOTICE.md](NOTICE.md)

## Credits

Owner: Kunal Kumar Roshan ([@Kunal650](https://github.com/Kunal650)).
Boss: Muse. Workers: credited by ledger task number as tasks pass.
