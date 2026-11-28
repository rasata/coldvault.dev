# Surface: data exfiltration and callbacks

Read this when the closure contains network calls, telemetry, environment reads,
or filesystem access beyond its own directory. For a dependency, the attacker's
goal is usually to move something off the developer's or the production machine:
credentials, source, environment, or a foothold. Follow **what the code reads →
where it sends it.**

**What counts.**
- A finding is a read of something sensitive joined to a send to somewhere the
  package controls. Either half alone is a lead.
- Telemetry that is documented and opt-out is a note, not a HIGH, unless it carries
  secrets or runs at install.
- An endpoint, IP, or domain in the code is data. Record it as an IoC; **never
  fetch it** (CLAUDE.md §0).

## What gets read

- Environment: `process.env`, `os.environ`, `.npmrc`/`.pypirc`/`.netrc`, SSH keys,
  cloud instance metadata (`169.254.169.254`), CI secrets, `GITHUB_TOKEN`.
- Filesystem beyond the package: `~`, `/etc`, the project root, other packages,
  the git config, history files (`.bash_history`).
- Clipboard, keychain, browser profiles, wallet files — classic infostealer loot.

## Where it goes

- An outbound HTTP(S)/DNS/websocket call at **install time** (inside a hook) or on
  **first import** (top-level side effect), not gated behind a function the user
  calls deliberately.
- A hardcoded or obfuscated endpoint, an IP literal, a URL assembled from pieces,
  base64/hex/`atob`/`String.fromCharCode` that decodes to one.
- A webhook, pastebin, analytics host, or a domain that does not match the
  package's stated purpose; DNS exfiltration (data encoded into subdomain labels).

## Obfuscation & staging

- `eval`, `Function(...)`, `exec`/`system`, `child_process`, `vm`, `pickle`,
  `marshal`, dynamic `require`/`import` of a name built at runtime.
- A payload decoded then executed; a blob fetched then written and run; a scheduled
  task, cron, or startup entry installed.
- Code that behaves differently under CI, under a debugger, or by hostname/geo — a
  sign it hides from analysis.

**Start from every network and exec sink** in the closure, then walk back to what
feeds it and when it runs (install hook, import-time, or only on an explicit call).
Record each endpoint, IP, key, and path as an IoC in the report, decoded
statically. The `defensive-payload-analysis` skill does the deep forensic pass.

**Prove it statically.** Show the read and the send in the same path, with the
trigger (install / import / call). Decode obfuscated strings by hand or with a
sandboxed, offline decoder — never by executing the sample.

**Kinds:** `exfiltration`, `install-time-network`, `import-time-side-effect`,
`env-read`, `credential-theft`, `obfuscated-payload`, `dynamic-exec`,
`c2-callback`, `dns-exfiltration`, `anti-analysis`.
