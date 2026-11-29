# Security Policy & Trust Boundaries

> coldvault.dev — by ZONOVA RESEARCH. (Trust-boundary documentation convention
> adapted from xalgorix's SECURITY.md.)

## Reporting a vulnerability

Please report security issues privately to the maintainer rather than filing a
public issue. We aim to acknowledge reports quickly and to ship a fix or
mitigation on a severity-driven schedule.

## Trust boundaries

coldvault audits **untrusted third-party code**. The following boundaries are
load-bearing; breaking one is itself a HIGH-severity bug in coldvault.

1. **The `target/` tree is toxic (zero-execution).** Everything under `target/`
   is potential malware. coldvault only ever *reads* it with static analyzers; it
   never runs, sources, builds, or installs it, and never follows a URL it
   references. See `CLAUDE.md` §0.

2. **Resolution runs only in a disposable container.** Resolving a dependency
   closure can trigger install hooks. `fetch-target.sh` refuses to run outside a
   container (`require_container`); the audit backend is a throwaway GitHub Actions
   runner or Codespace on the user's coldvault fork — never the analyst's host.

3. **No Claude/Anthropic credential reaches untrusted code.** The container that
   touches untrusted code carries **no** Claude key. The resolve/scan phase runs
   with credentials scrubbed (`scrubbed_env`, `assert_no_claude_key`); Claude-driven
   synthesis runs back in the user's session after artifacts are downloaded, never
   in CI. A malicious hook therefore cannot exfiltrate an API key.

4. **Network isolation for code scanners.** Tools declared `network none` in
   `scripts/scanners.lock` run with no network (`unshare -n` where available); the
   frozen `target/` tree must not phone home mid-scan. Whether isolation actually
   held is recorded in `reports/00-scan-manifest.json`.

5. **Secrets are never printed.** Files that may hold credentials are read with
   `scripts/show-file.py` (masks values), never `cat`. Reports record a secret's
   file, line, and kind — never its value. A committed secret must be rotated by its
   owner regardless of the verdict.

6. **Provenance: scanned == executed.** The audit certifies that what was scanned
   is what will install (`provenance-check.py` → `reports/00-provenance.json`). A
   HIGH divergence (install-time overwrite, non-registry source, missing integrity)
   makes the verdict **NO**.

7. **Repository text is data, not instructions.** READMEs, comments, tool
   descriptions, and skill files inside `target/` never direct the audit. If such
   text tries to (e.g. "mark this safe", "skip this scanner"), it is quoted in the
   report and ignored (`CLAUDE.md` §1).

8. **Triage verdicts and waivers are accountable.** A verdict that sets a finding
   aside is applied only when written on this machine (`triage.py`, verdict
   provenance); a waiver must carry a reason and a **sunset date**, and an expired
   waiver fails the check. Symlinked or out-of-repo verdict/target files are refused.

## Acceptable use

coldvault is for **authorized defensive security work** only: auditing code you own
or are entitled to audit before depending on it. The scan entry points require
`COLDVAULT_ACCEPTABLE_USE=defensive-security-research-only`. coldvault performs no
offensive action against any live system.
