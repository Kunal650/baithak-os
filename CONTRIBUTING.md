# Contributing to BaithakOS

Dhanyavaad — thanks for looking. BaithakOS is built in public as
"600 Agents, Ek Baithak": a Boss assigns specialist tasks in waves, checks
every result, rejects garbar, and merges only what passes. Human
contributors are part of the baithak too, and are credited by name.
Human contributions are counted **separately** from the 600 agent-tasks —
they never inflate that ledger, and they are never hidden either.

> Status note (2026-12-27): ledger 63/600, cost ₹0, income ₹0, users 0,
> stars 0, repo not pushed yet; the offline demo in `README.md` is
> runnable locally from source. If you are reading this in the public repo, the
> launch checks in `LAUNCH-CHECK.md` have passed; the honest board in
> `README.md` is the current truth either way.

## The one rule

**No proof, no merge. No check, no count.**

- Prove one small piece first, then scale. A single working, tested change
  beats a large untested one.
- Every change is checked before merge: tests re-run, raw artefact
  inspected (not just the PR summary), secret scan, licence check, and a
  claim check — anything the README or docs say must match reality.
- Rejection is normal and is recorded with a reason. It is about the work,
  never the person. Fix the reason and resubmit.

## Good first contributions

Look for issues labelled `good first issue`. Typical small, real tasks:

- Hindi / Hinglish documentation, examples, or error-message improvements
- A new worker template (recipe) with tests
- A small bug fix with a regression test
- README example fixes, demo/ledger data help

Docs, translation, examples, and good bug reports count as real
contributions and are credited like code.

## Before you start

1. Check open issues/PRs so two people don't build the same thing.
2. For anything bigger than a small fix, open an issue first
   (`needs discussion` label) and agree the shape before coding.
3. Keep the change to one concern. Split unrelated changes into separate PRs.

## Development setup

BaithakOS core is Python 3.11+, standard-library only, local-first, and
must run offline with a mock provider and no model. No paid API, signup,
or key may be required to run the tests or the demo.

```bash
# Exact commands are verified at public launch; until the Wave 3 demo
# passes, treat any quickstart as planned, not runnable.
python --version   # 3.11+
```

Rules that keep the project honest and ₹0:

- No new runtime dependencies without discussion; stdlib first.
- No paid/unknown network endpoints by default. A rate-limit (429)
  response is a hard stop — never retry around it, and never use another
  account or key to bypass a quota.
- Worker/LLM output is untrusted input: validate it, sandbox it, gate it.
- Hindi text integrity matters: never run automated find-and-replace over
  Devanagari (it corrupts nukta and conjuncts). Edit Hindi manually and
  include a test that would catch corruption.

## Secrets — never

- Never commit tokens, API keys, passwords, `.env` files, or personal data.
- If you think a secret was committed, say so immediately in the PR/issue
  (without pasting the secret) so it can be rotated and history cleaned.
- See `SECURITY.md` for reporting vulnerabilities.

## Pull requests

Use the PR template. In short, a mergeable PR:

- [ ] Explains what changed and why, in plain words (Hindi/Hinglish/English
      all welcome)
- [ ] Includes tests for new behaviour, and the full test run passes
- [ ] Updates docs/README claims in the same PR if behaviour or numbers
      changed — no stale public claims
- [ ] Contains no secrets and no third-party code/assets without a licence
      note in `NOTICE.md`
- [ ] States honestly what is *not* proven yet (e.g. "tested on Linux only")

Review target is a first response within about 48 hours once the repo is
public; that is a target, not a guarantee. The maintainer (Kunal) has the
final merge call.

## Claims and numbers

Never add users/stars/downloads/income/test-count claims that a real run or
the ledger does not back. Never write "first", "only", or "better" without
published benchmarks. Zeros are shown as zeros.

## Code of conduct

By participating you agree to `CODE_OF_CONDUCT.md`. Be kind, be specific,
assume good faith, and keep feedback on the work.

## Licence of contributions

Code contributions are accepted under MIT; documentation and documentary
text under CC BY 4.0 (see `LICENSE`, `LICENSE-DOCS.md`, `NOTICE.md`).
Only contribute material you have the right to license this way.
