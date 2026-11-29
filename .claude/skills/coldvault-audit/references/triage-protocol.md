# Triage protocol — judge every finding against the closure

A scanner reports a pattern; whether *this* closure can be reached through it is a
judgement you make by reading the code. The report should carry true positives, so
every finding gets a verdict. (Adapted from CybeDefend's `assess.md`; waivers from
xalgorix's `.govulncheck.yaml`.)

Entry point: `scripts/triage.py`. It never executes anything from `target/`.

## Flow

1. **Digest.** After the scanners run, `python3 scripts/triage.py digest` reads
   every SARIF in `reports/`, the provenance findings, and the SBOM, and writes
   `reports/00-triage-digest.json`: one normalised list of findings (each with a
   stable 16-char `id`, tool, rule, severity, file:line, message, family) plus the
   package closure (name@version, scope). This is your worklist.

2. **Judge.** Write a verdicts file *inside the repo* (e.g. `reports/verdicts.json`):

   ```json
   { "verdicts": [
     { "id": "2c3b18aeab1e358c", "verdict": "confirmed",
       "reason": "exec() in postinstall is fed a URL from an env var the hook reads; reachable at install." },
     { "rule": "weak-hash", "verdict": "not_exploitable",
       "reason": "md5 used only for a cache key in util/hash.js (searched callers: no auth/signing path)." },
     { "package": "left-pad@1.0.0", "verdict": "theoretical",
       "reason": "Transitive, imported by the string helper; reachable but no attacker input shown." }
   ] }
   ```

   - **Scope**, most precise first: `id` (one finding), `rule` (that rule
     everywhere), `package` (SCA findings naming that package).
   - **Verdicts:** `not_exploitable` (set aside — the closure cannot reach it here,
     say what you checked), `theoretical` (true positive, not shown reachable —
     stays open, counts), `confirmed` (true positive with a reachable path named —
     stays open, counts), `waived` (a dated waiver set it aside).
   - A set-aside verdict (`not_exploitable`) needs a real reason (≥ 20 chars): what
     you checked and found, for someone who has never read this code.
   - coldvault never runs the subject: **"confirmed" is a statically-read reachable
     path or a recorded provenance divergence — never an exploit you executed.**

3. **Waivers (dated).** A temporary acceptance goes in `coldvault-waivers.json` in
   the audited project (schema: `coldvault-waivers.example.json`) or in the verdicts
   file under `"waivers"`. Each MUST have `id`, `reason`, and an ISO `sunset` date.
   An expired or undated waiver fails the check (exit 64).

4. **Check.** `python3 scripts/triage.py check reports/verdicts.json`:
   - exit 0 `TRIAGE: complete` — every finding judged, verdicts are local, waivers ok;
   - exit 2 — some findings unjudged (it names them), or verdicts are FOREIGN;
   - exit 64 — a malformed verdict or a bad/expired waiver.

5. **Verdict provenance (anti-tamper).** A verdict dismisses a finding in your name,
   so `triage.py` applies only verdicts written *on this machine*. After you author
   the file, run `triage.py stamp reports/verdicts.json` to record its hash in
   `reports/.triage-origin`. A file that does not match (came with a clone, a pull,
   or was edited elsewhere) is reported as FOREIGN and is accepted only with
   `--accept-foreign`, after you confirm it is yours. Symlinked or out-of-repo
   verdict files are refused outright.

6. **Apply.** `python3 scripts/triage.py apply reports/verdicts.json` writes
   `reports/00-triage.json`: findings set aside (`not_exploitable`/`waived`) vs kept,
   the blocking-high count, and a **gate** — `NO-GO` if any kept high finding exists
   or provenance says `scanned_equals_executed: NO`; else `REVIEW` if anything is
   kept; else `GO`. Exit 1 on `NO-GO`.

## Judging packages

The digest lists the closure with each package's `scope` (required/optional/…). One
judgement often covers a group: a dev-only toolchain package not shipped in
production is `not_exploitable` (say what shows it — the scope, the importer); a
package every call path goes through before any check is at least `theoretical`.
Read the vulnerable API's name: an advisory in a sub-module the closure never imports
is not exploitable, with the search that shows it. Never set aside a secret, and
never set aside a provenance HIGH divergence.
