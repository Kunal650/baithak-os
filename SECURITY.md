# Security Policy

BaithakOS is an early, open-source, local-first project. Current honest
status (2026-12-27): ledger 63/600 (see `LEDGER.md`), no public release, no users yet. There
are **no supported released versions** until the first tagged release;
until then, only the latest `main` is looked at, on a best-effort basis by
a zero-budget maintainer. This policy will be updated when that changes.

## Reporting a vulnerability

Please do **not** open a public issue for a security vulnerability, and
never paste secrets, tokens, or exploit details for a live system in
public.

- Preferred: use GitHub's **private vulnerability reporting** for this
  repository (Security tab → "Report a vulnerability"), if enabled.
- If that is not available, open a minimal public issue titled
  "Security: private channel requested" with **no details**, and the
  maintainer will arrange a private channel.

Include, privately: what the issue is, how to reproduce it, the affected
version/commit, and the impact you believe it has. A proof of concept
against your own local copy is welcome; testing against other people's
systems without permission is not.

You will get an acknowledgement as promptly as a small project honestly
can. Please allow reasonable time for a fix before public disclosure;
coordinated disclosure will be credited unless you ask otherwise.

## Security design rules (what contributors must keep)

- **Workers are untrusted.** LLM/worker output is validated against a task
  contract and run through quality gates before anything merges. Worker
  code runs in a per-task jail/sandbox, never with the Boss's privileges.
- **Local-first, ₹0, no surprise network.** No paid or unknown endpoints
  are contacted by default; any external call must be explicit and
  documented. A 429 rate-limit response is a hard stop.
- **No secrets in the repo, ever.** Tokens, keys, passwords, and `.env`
  files are git-ignored and secret-scanned before merge/push. If a secret
  is ever committed, it is treated as compromised: rotate first, then
  clean history.
- **Ledger integrity.** The public ledger is append-only and hash-chained;
  corrections are new entries, so tampering with history is detectable.
- **Identity check before push.** Commits must credit the real maintainer
  account (GitHub `Kunal650`); author identity is verified locally before
  push and on the remote after push.
- **No quota tricks.** Using another account or key to bypass a provider
  quota is prohibited in this project, including in examples and docs.

## Out of scope

- Vulnerabilities in third-party models, providers, or tools that BaithakOS
  merely connects to (report those to their owners; tell us too if our
  integration makes it worse).
- Social-engineering the maintainer or contributors.
- Denial of service against your own local machine by running your own
  tasks — the jail limits damage, but you own your hardware.
