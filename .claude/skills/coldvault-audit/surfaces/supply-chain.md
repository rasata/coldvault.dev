# Surface: the supply chain (the mirage)

Read this first for every library audit. The subject is code you are about to
*depend on*, so the realistic attacker is the package author, a compromised
maintainer account, or a transitive dependency that rewrites what installs. The
method is to follow **what actually installs and runs, not what the README
shows** — see `references/provenance-protocol.md` for the certification.

**What counts.**
- A finding is a path by which the *installed* closure does something the author's
  visible source did not. Name the exact mechanism: a hook, an override, a
  non-registry source, a version that resolves differently tomorrow.
- "Looks obfuscated" is a lead, not a finding, until you point to what it reaches
  (an exec, a network call, a file write, a credential read).
- The on-disk source of the named package is the *least* trusted artifact, not the
  most: the closure around it is where mirages live.

## Install-time execution

- Lifecycle hooks that run on install: `preinstall`/`install`/`postinstall`
  (npm), `setup.py`/`pyproject` build backends with side effects (PyPI sdist),
  `build.rs` (Cargo), `extconf.rb`/native `gem` builds, Composer scripts/plugins,
  `scripts` in a Dart/pub hook, Gradle/Maven build plugins. Each is code that runs
  with the developer's rights before the package is ever imported.
- A native build step (`binding.gyp`, Makefile, `configure`, CMake, `config.m4`
  for a PHP C extension, an nginx module `config`) that compiles and can run
  arbitrary commands at install.
- What the hook does: downloads a second-stage payload, reads the environment
  (tokens, `~/.npmrc`, cloud metadata), writes outside the package dir, phones a
  beacon. The provenance report flags the *presence*; you read the *intent*.

## The mirage: scanned ≠ executed

- `overrides` / `resolutions` / `replace` directives that swap a nested dependency
  for a different version or a different source than the lockfile shows.
- A dependency pulled from git, an http(s) URL, `file:`/`link:`, or a private
  registry — not the public registry the name implies. Integrity hash missing or
  not matching the registry artifact.
- A version range that is not pinned: what resolves today is not what resolves on
  the user's machine next week. A floating range is itself a provenance risk.
- A dependency name one edit away from a popular package (typosquat), or one that
  recently changed maintainer or publisher.

## Maintainer & release signals

- A brand-new package or a dormant one that suddenly ships a release with hooks or
  new network behaviour. A maintainer added just before that release.
- A published artifact whose contents differ from the tagged source in the repo
  (the tarball carries files the git tag does not). No provenance/attestation.
- Minified or generated code committed with no matching source; a binary blob in a
  source package.

**Start from the closure, not the name.** Resolve the full transitive closure with
integrity hashes, scripts OFF, in the container (`fetch-target.sh`). Read
`reports/00-provenance.json`: every divergence is a candidate. Then, for each
package with a hook or a non-registry source, read what that code actually does.

**Do not prove by running it.** Unlike application audits, coldvault never executes
the subject. "Confirmed" here means a reachable path read statically (the hook
calls `exec`/`fetch` on a value it controls), or a provenance divergence the
resolver recorded — never an exploit you ran.

**Kinds:** `install-hook-exec`, `second-stage-download`, `credential-read-at-install`,
`override-mirage`, `non-registry-source`, `integrity-missing`, `floating-version`,
`typosquat`, `maintainer-change`, `artifact-source-mismatch`, `native-build-exec`.
