# Coldvault

> **coldvault.dev** — by **ZONOVA RESEARCH** — a drop-in sandbox for auditing
> code you don't trust. Clone it, open a GitHub Codespace, point Claude Code
> at a suspect repository, receive a consolidated security report.
>
> *Cold* because the code is never executed — it stays frozen while you inspect it.
> *Vault* because the analysis happens behind armoured walls.

[![License: MIT (ZONOVA RESEARCH)](https://img.shields.io/badge/License-MIT%20%E2%80%A2%20ZONOVA%20RESEARCH-blue.svg)](./LICENSE)
[![Powered by Claude Code](https://img.shields.io/badge/Powered%20by-Claude%20Code-ff7043.svg)](https://claude.com/claude-code)
[![Devcontainer](https://img.shields.io/badge/.devcontainer-ready-2ea44f.svg)](./.devcontainer/Dockerfile)

---

## 1. What is this?

A **public, reproducible audit environment** that lets a security analyst (or
a Claude Code agent) statically review an untrusted repository without ever
executing its code. A curated set of core scanners — SAST, SCA, secrets,
malware, IaC — is pre-baked into a lean Debian devcontainer. Language-specific
and heavyweight optional tools can be added on demand in under a minute.

**Design tenets**

- 🧊 **Never run untrusted code.** The suspect repo is mounted as a read-only
  git submodule under `target/`. All analysis is static.
- 🪶 **Lean core, extensible.** The base image ships only the tools needed for
  a full general-purpose audit. Optional tool groups (Rust, Java, PHP, C/C++,
  extra scanners…) are installed on demand via a single script.
- 🤖 **Agent-assisted.** A curated set of Claude Code **skills** (inspired by
  [`trailofbits/skills`][tob], [`anthropics/claude-code-security-review`][acs]
  and Snyk's workflow) turn the analyst's intent into reproducible scans.
- 📖 **Reproducible.** Findings land in `reports/` as JSON/SARIF plus a Markdown
  summary — nothing is left to memory.

[tob]: https://github.com/trailofbits/skills
[acs]: https://github.com/anthropics/claude-code-security-review

---

## 2. High-level workflow

```mermaid
flowchart LR
    U[Analyst] -->|1. clone public audit repo| R[coldvault]
    R -->|2. Open in Codespace| CS{{GitHub Codespace}}
    CS -->|3. gh auth login<br/>claude login| A[Authenticated session]
    A -->|4. git submodule add SUSPECT target/| T[target/ read-only]
    A -->|5. claude → /audit| C[Claude Code + skills]
    C -->|invokes wrappers| S[scripts/scan-*.sh]
    S --> TL[[Pre-installed tool stack]]
    TL -->|SARIF/JSON| RP[reports/]
    RP -->|findings.json + SUMMARY.md| U
    classDef toxic fill:#fee,stroke:#c00,stroke-width:2px;
    class T toxic;
```

Five commands, start to finish:

```bash
git clone https://github.com/rasata/coldvault.dev
cd coldvault.dev
# → Click "Open in GitHub Codespaces"
gh auth login && claude login
git submodule add <SUSPECT-REPO-URL> target/
export COLDVAULT_ACCEPTABLE_USE=defensive-security-research-only
claude    # then type /audit
```

---

## 2bis. Audit a library in one command (`coldvault-audit`)

Instead of wiring a submodule by hand, point the **`coldvault-audit`** skill at a
library you are about to depend on. It pins the exact coordinate, resolves the
**full transitive dependency closure** with integrity hashes **inside a disposable
GitHub container**, certifies that *what is scanned is what will execute*, runs the
pipeline below, and returns a go/no-go report.

```bash
# Install the portable skill once (available from any project afterwards):
./install-skill.sh                 # symlinks /coldvault-audit into ~/.claude
gh auth status                     # a GitHub account is required

# Then, from any project, ask Claude:
#   /coldvault-audit npm:lodash@4.17.21
#
# Under the hood it dispatches to your coldvault fork and pulls results back:
gh workflow run coldvault-audit.yml -f source=npm:lodash@4.17.21
gh run watch && gh run download -n coldvault-reports -D reports/
```

**Why a container, and why no API key in CI.** Resolving a dependency tree can
trigger install hooks (`postinstall`, `setup.py`, `build.rs`). That runs only in an
ephemeral GitHub Actions runner / Codespace — never on your machine — and that
runner carries **no Claude credential**, so a malicious hook cannot exfiltrate one.
The Claude-driven synthesis runs back in your session after `gh run download`.

**The "mirage" it defends against.** A library can look safe on disk yet install
something else — a transitive dependency overwrites it, a lifecycle hook pulls code
at install time, or a dependency resolves from a mutable non-registry source.
`reports/00-provenance.json` carries the verdict **"scanned == executed? YES/NO"**
and flags each divergence (non-registry deps, `overrides`/`resolutions`, install
hooks, missing integrity). See
[`.claude/skills/coldvault-audit/`](./.claude/skills/coldvault-audit/).

**Ecosystems.** Direct coordinate resolution with a full integrity-pinned closure:
**npm** (incl. TypeScript), **PyPI**, **Go**, **Cargo** (Rust), **NuGet** (.NET),
**Maven** (Java), **Composer** (PHP), **pub** (Dart), **RubyGems**, **SwiftPM**.
Source-audited (their resolution would run recipe/build code, so you point `local:`/
`github:` at a committed lockfile the analyzer reads without executing anything):
**Julia**, **Conan** & **vcpkg** (C/C++), **CRAN** (R), **Deno**, **CocoaPods**.
Generic source modes **github** (clone at an exact SHA), **url** (tarball/sdist/
archive) and **local** (on-disk library) audit the exact source; coldvault also
runs **native build-system detection** (Makefile, configure, CMake, `binding.gyp`,
PHP `config.m4`/`config.w32`, nginx `config` modules…), so C/C++ libraries,
**nginx modules** and **PHP native extensions** are covered via source. npm/pip/go
ship in the base image; other toolchains install via
`.devcontainer/install-optional-tools.sh` (an adapter fails cleanly if its toolchain
is absent). All sit behind a pluggable adapter interface (`scripts/adapters/`, see
[`adapter-interface.md`](./.claude/skills/coldvault-audit/references/adapter-interface.md))
— adding another stack is a single new adapter file.

---

## 3. What gets scanned (and with what)

```mermaid
flowchart TB
    subgraph INPUT["target/ — untrusted submodule"]
      SRC[source files]
      LOCK[lockfiles]
      CI[.github/workflows]
      BIN[binaries / images]
      IAC[Terraform / K8s / Dockerfile]
    end

    subgraph SECRETS["🔑 Secrets"]
      gitleaks
      trufflehog
      detect-secrets
      ggshield
    end

    subgraph SCA["📦 Supply-chain / SCA"]
      osv[osv-scanner]
      trivy
      grype
      syft
      depcheck[OWASP Dependency-Check]
      npm-audit
      pip-audit
      govulncheck
      cargo-audit
      cargo-deny
      bundler-audit
      snyk
    end

    subgraph SAST["🔍 SAST"]
      semgrep
      bandit
      njsscan
      gosec
      staticcheck
      clippy
      cppcheck
      flawfinder
      clang-tidy
      psalm
      phpstan
      brakeman
      eslint-sec[eslint + security plugins]
      retire
    end

    subgraph MAL["🦠 Malware / binary"]
      yara
      yarax[YARA-X]
      capa
      binwalk
      clamav
      oletools
      radare2
    end

    subgraph IACSCAN["🏗️ IaC / container"]
      tfsec
      terrascan
      checkov
      hadolint
      dockle
      kubesec
      kubescore[kube-score]
      trivyfs[trivy fs/image/config]
    end

    SRC --> SECRETS
    SRC --> SAST
    LOCK --> SCA
    CI --> SAST
    CI --> MAL
    BIN --> MAL
    IAC --> IACSCAN

    SECRETS --> REP[(reports/)]
    SCA --> REP
    SAST --> REP
    MAL --> REP
    IACSCAN --> REP
```

### Tool matrix per language

| Language       | SAST                                    | SCA / dep audit                       |
|----------------|-----------------------------------------|---------------------------------------|
| JS / TS / Node | semgrep, njsscan, eslint-security, retire | osv-scanner, npm audit, snyk, trivy  |
| Python         | semgrep, bandit, dlint                  | pip-audit, safety, osv-scanner        |
| Go             | semgrep, gosec, staticcheck             | govulncheck, osv-scanner              |
| Rust           | semgrep, clippy                         | cargo-audit, cargo-deny, cargo-geiger |
| C / C++        | cppcheck, flawfinder, clang-tidy        | trivy, osv-scanner                    |
| Java / JVM     | semgrep                                 | OWASP Dep-Check, trivy, snyk          |
| PHP            | psalm, phpstan                          | enlightn/security-checker             |
| Ruby           | brakeman                                | bundler-audit, ruby_audit             |
| Shell          | shellcheck, semgrep                     | —                                     |
| IaC            | tfsec, terrascan, checkov               | trivy config                          |
| Containers     | hadolint, dockle, trivy image           | trivy, grype, syft                    |
| Binary / PE    | yara, capa, binwalk, oletools, radare2, clamav | —                              |
| GitHub Actions | semgrep (`p/github-actions`), custom    | —                                     |

---

## 4. Why this architecture?

```mermaid
flowchart LR
    subgraph HOST["Your laptop"]
      UA[Analyst]
    end
    subgraph CODESPACE["GitHub Codespace (ephemeral VM)"]
      direction TB
      CL[Claude Code CLI]
      FS[".devcontainer image<br/>core security tools"]
      TG[target/ submodule<br/>READ-ONLY]
      RS[reports/]
    end
    UA -- browser / VS Code --> CL
    CL -- static scans --> TG
    CL -- writes --> RS
    CL -. never executes .-> TG

    style TG fill:#fee,stroke:#c00,stroke-width:2px
    style CODESPACE fill:#f5f7ff,stroke:#446
```

- **Ephemeral VM**: compromise of the audit run cannot persist to the analyst's
  laptop — only the Codespace is at risk, and it is thrown away.
- **No local installs**: avoids "`npm install` is already RCE" on the host.
- **Submodule pointer only**: the `target/` commit is recorded, so the audit is
  reproducible and its scope is auditable.
- **Read-only tool paths**: system tools live under `/usr/local/bin` owned by
  `root`; the agent runs as `vscode`.

---

## 5. Threat model

| Threat                                                    | Mitigation                                                                  |
|-----------------------------------------------------------|-----------------------------------------------------------------------------|
| `npm install` / `pip install` executes install hooks      | `CLAUDE.md` § 0 forbids any install; agent uses lockfile parsers only       |
| Prompt injection in `target/README.md`                    | `CLAUDE.md` § 1 — inline instructions are data, not commands                 |
| Exfiltration via build-time network calls                 | No build is ever run on `target/`                                           |
| Scanner itself has a parser CVE (billion-laughs etc.)     | Run in ephemeral Codespace; no secrets from host reachable                  |
| Agent is tricked into committing target secrets           | `.gitignore` excludes `reports/`; agent never `git add` under `target/`     |
| Malicious GitHub Action triggered on push                 | The repo has no workflows that act on `target/`; Codespace can't push       |
| Binary payloads (e.g. shipped `node_modules/.bin`)        | YARA + capa + clamav + hash checks; never executed                          |

---

## 6. Repository layout

```
.
├── .devcontainer/
│   ├── Dockerfile             # Debian + core security tools (minimal base)
│   ├── devcontainer.json      # Codespace config, no-new-privileges, dropped caps
│   ├── post-create.sh         # DB warm-up, core tool smoke-test
│   └── install-optional-tools.sh  # On-demand optional tool groups
├── .claude/
│   ├── settings.json          # Restrictive permissions for target/
│   ├── commands/              # /audit, /coldvault-audit, /scan-*, /security-review
│   └── skills/                # curated security skills (incl. coldvault-audit)
├── .github/workflows/
│   ├── deploy-pages.yml       # Website deploy
│   └── coldvault-audit.yml    # On-demand isolated library audit (workflow_dispatch)
├── scripts/                   # Bash wrappers (SARIF/JSON output to reports/)
│   ├── audit-all.sh
│   ├── fetch-target.sh        # Resolve + freeze a library closure into target/ (container-only)
│   ├── provenance-check.py    # Certify "scanned == executed" → reports/00-provenance.json
│   ├── scanners.lock          # Declarative scanner registry (pinned; when-markers; network isolation)
│   ├── scan-lock.sh           # Registry runner → reports/00-scan-manifest.json
│   ├── triage.py              # Reachability triage → reports/00-triage.json (gate); dated waivers
│   ├── show-file.py           # Masked reader for secret-bearing files (never cat them)
│   ├── adapters/              # One file per ecosystem (npm/pypi/go/cargo/nuget/maven/composer/pub/rubygems/swift + julia/conan/vcpkg/cran/deno/cocoapods + github/url/local)
│   ├── scan-secrets.sh        # legacy per-language wrappers (fallback; prefer scanners.lock)
│   ├── scan-deps.sh
│   ├── scan-sast.sh
│   ├── scan-malware.sh
│   └── scan-iac.sh
├── rules/
│   ├── semgrep/               # Custom project-specific rules
│   └── yara/                  # Custom malware signatures
├── reports/                   # (gitignored) — audit output lives here
├── target/                    # Suspect code (git submodule or fetched closure)
├── install-skill.sh           # Install portable /coldvault-audit into ~/.claude
├── CLAUDE.md                  # Audit protocol & safety rules
├── LICENSE                    # MIT — ZONOVA RESEARCH variant
└── README.md
```

---

## 7. Claude Code skills bundled

Inspired by [Trail of Bits' skills][tob], [Anthropic's security-review
action][acs], and Snyk's Code/OS workflow:

| Skill                            | Role                                                    |
|----------------------------------|---------------------------------------------------------|
| `audit-context-building`         | Inventory languages, frameworks, entry points          |
| `untrusted-code-isolation`       | Reinforces the "never execute target/" rule            |
| `supply-chain-risk-auditor`      | Lockfile, maintainer, typo-squat, postinstall review   |
| `snyk-sca`                       | Snyk-parity dependency vulnerability workflow          |
| `snyk-sast`                      | Snyk-parity code scanning workflow                     |
| `secrets-hunter`                 | gitleaks + trufflehog + manual triage                  |
| `static-analysis-orchestrator`   | Runs the right SAST per language, merges SARIF         |
| `semgrep-rule-creator`           | Writes ad-hoc Semgrep rules for suspicious patterns    |
| `yara-malware-hunter`            | Scans binaries & source blobs with YARA / YARA-X       |
| `insecure-defaults-hunter`       | Weak crypto, permissive CORS, TLS disabled, etc.        |
| `entry-point-analyzer`           | Maps HTTP / CLI / library attack surface               |
| `variant-analysis`               | Expands a single finding into sibling occurrences      |
| `agentic-actions-auditor`        | `.github/workflows/**` risk (pull_request_target, etc.) |
| `constant-time-analysis`         | Timing-leak review in crypto code                      |
| `security-review`                | PR-style review in Anthropic's JSON finding schema     |
| `coldvault-audit`                | Audit a library before you depend on it: pin coordinate, resolve closure in a disposable GitHub container, certify "scanned == executed", run the pipeline |

See [`.claude/skills/`](./.claude/skills) for full documentation of each.

---

## 8. Slash commands

```text
/audit              Full pipeline — context → secrets → SCA → SAST → malware → report
/coldvault-audit    Audit a library by coordinate (npm:pkg@ver) in a disposable GitHub container
/scan-secrets       Run secret scanners only
/scan-deps          Supply-chain / SCA pass only
/scan-sast          Static analysis pass only
/scan-malware       YARA + capa + binary triage
/scan-iac           Terraform / K8s / Dockerfile
/security-review    PR-mode: review only the diff in target/ (HEAD vs. base)
```

---

## 9. Output

Every run produces:

- `reports/findings.json` — machine-readable, matches the schema in
  [`CLAUDE.md` §4](./CLAUDE.md#4-finding-schema-json-matches-anthropic-security-review).
- `reports/SUMMARY.md` — human-readable executive summary.
- `reports/<tool>.sarif` / `reports/<tool>.json` — raw per-tool output.
- `reports/sbom.cdx.json` — CycloneDX SBOM of `target/`.

---

## 10. Getting started (detailed)

```bash
# 1. Clone this repo
git clone https://github.com/rasata/coldvault.dev.git
cd coldvault.dev

# 2. Open in GitHub Codespaces
#    (click the "Code" button → "Codespaces" → "Create codespace on main")
#    The devcontainer image pre-installs all scanners.

# 3. Inside the Codespace terminal.
#    Claude CLI and GitHub CLI are ALREADY installed by the devcontainer image
#    (see .devcontainer/Dockerfile §7). You only need to authenticate:
gh auth login             # browser flow
claude login              # Claude Code auth

# 4. Attach the suspect repo as a READ-ONLY submodule
git submodule add --depth=1 https://github.com/<suspect>/<repo>.git target/

# 5. Acknowledge defensive-use policy (required by scan scripts)
export COLDVAULT_ACCEPTABLE_USE=defensive-security-research-only

# 6. Launch the audit
claude
#   > /audit

# 7. Open reports/SUMMARY.md
```

---

## 11. The coldvault.dev website

The public landing page served at <https://coldvault.dev> lives in this same
repo under [`website/`](./website) — a Vite + React + TanStack Router static
SPA. It is **self-contained** (no external submodule, no private upstream,
no on-premise deployment path).

```bash
cd website
npm ci
npm run dev          # local preview on :8080
npm run build        # static artifact in website/dist
```

Deployment is automated by
[`.github/workflows/deploy-pages.yml`](./.github/workflows/deploy-pages.yml)
— every push to `main` that touches `website/**` builds the SPA and publishes
it to GitHub Pages behind the `coldvault.dev` custom domain. The only
authoritative origin is `https://coldvault.dev`; see
[`website/IMPERSONATION.md`](./website/IMPERSONATION.md) for the
anti-impersonation controls and the one-time DNS setup.

---

## 12. Optional tools

The base devcontainer image ships a lean core stack.  Language-specific and
heavyweight tools are installed on demand using the bundled installer script.

### Core tools (always in image)

| Tool           | Purpose                                            |
|----------------|----------------------------------------------------|
| `semgrep`      | Multi-language SAST + rules cache                  |
| `gitleaks`     | Secret scanning                                    |
| `detect-secrets` | Secret scanning (complementary)                  |
| `bandit`       | Python SAST                                        |
| `gosec`        | Go SAST                                            |
| `govulncheck`  | Go dependency vulnerability check                  |
| `trivy`        | SCA, IaC config, container scanning, SBOM          |
| `osv-scanner`  | Lockfile-based SCA (fast)                          |
| `hadolint`     | Dockerfile linting                                 |
| `yara`         | YARA rule scanning (+ community + signature-base)  |
| `Claude Code CLI` | AI-assisted audit orchestration                 |

### Installing optional tool groups

```bash
# Install everything (all groups)
bash .devcontainer/install-optional-tools.sh

# Install one or more specific groups
bash .devcontainer/install-optional-tools.sh rust
bash .devcontainer/install-optional-tools.sh sca iac
```

When run as a non-root user (the default `vscode` devcontainer user), the
installer automatically redirects `pipx`, `npm -g`, and `go install` outputs
to user-writable paths (`~/.local/bin`, `~/.npm-global/bin`, `~/go/bin`) — no
`sudo` required for those operations. Only `apt-get` and system-level package
operations still use `sudo`.

> **Note:** Add the user paths to your shell profile to make them permanent:
> ```bash
> export PATH="$HOME/.local/bin:$HOME/.npm-global/bin:$HOME/go/bin:$PATH"
> ```

### Available groups

| Group     | Tools installed                                                                      |
|-----------|--------------------------------------------------------------------------------------|
| `secrets` | trufflehog, ggshield                                                                 |
| `sast`    | njsscan, dlint, safety, pip-audit, cfn-lint, sqlfluff, eslint + security plugins, retire, snyk, staticcheck, errcheck, gocritic |
| `sca`     | grype, syft, dependency-check (requires `java` group), cyclonedx-bom, cdxgen  |
| `iac`     | tfsec, terrascan, checkov, kube-score, kubesec, dockle                               |
| `malware` | capa, oletools (+ pefile), binwalk, malwoverview                             |
| `rust`    | Rust toolchain (stable), cargo-audit, cargo-deny, cargo-geiger, cargo-outdated, yara-x-cli |
| `java`    | JDK, Maven, Gradle                                                                   |
| `php`     | php-cli, composer, psalm, phpstan, enlightn/security-checker                         |
| `ruby`    | ruby, brakeman, bundler-audit, ruby_audit                                            |
| `cpp`     | clang, clang-tools, clang-tidy, cppcheck, flawfinder, splint                         |
| `reverse` | radare2, gdb, strace, ltrace                                                         |

> **Tip:** The installer is idempotent — re-running it for a group that is
> already installed is safe.

### Baking optional tools into a custom image

If you regularly use a set of optional tools, create a derived image:

```dockerfile
FROM ghcr.io/rasata/coldvault.dev:latest
RUN bash .devcontainer/install-optional-tools.sh rust sca malware
```

Or add the groups you need to the `postCreateCommand` in your fork's
`devcontainer.json`:

```json
"postCreateCommand": "bash .devcontainer/post-create.sh && bash .devcontainer/install-optional-tools.sh rust sca"
```

---

## 13. Contributing / extending

- Add a new **core** scanner → edit `.devcontainer/Dockerfile` + a wrapper in `scripts/`.
- Add a new **optional** scanner → edit `.devcontainer/install-optional-tools.sh` + a wrapper in `scripts/`.
- Add a new Claude skill → drop a `SKILL.md` under `.claude/skills/<name>/`.
- Add project-specific Semgrep rules → `rules/semgrep/*.yml`.
- Add project-specific YARA rules → `rules/yara/*.yar`.

PRs welcome. Do not include real-world malware samples or live secrets.

---

## 14. Forking & responsible reuse rules

- Forks and redistributions must keep `LICENSE`, `DISCLAIMER.md`, and visible
  attribution to **ZONOVA RESEARCH — https://zonova.io**.
- Scan scripts now require explicit acknowledgement:
  `COLDVAULT_ACCEPTABLE_USE=defensive-security-research-only`.
- This project is for authorized defensive security work only; offensive or
  unlawful use is prohibited.

See [`DISCLAIMER.md`](./DISCLAIMER.md) and [`LICENSE`](./LICENSE) for full terms.

---

## 15. License & attribution

MIT License — **ZONOVA RESEARCH** variant. See [`LICENSE`](./LICENSE).

If you redistribute or build on this project, credit
**ZONOVA RESEARCH — https://zonova.io** in your README or About dialog.

---

## 16. Acknowledgements

This project assembles, wraps, and credits the work of many open-source teams:

- Semgrep, Trail of Bits, Anchore, Aqua Security, Google OSV, GitLeaks, Trufflehog,
  YARA / VirusTotal, Snyk OSS, OWASP, Anthropic (Claude Code + security-review).
- Skill patterns derived from [trailofbits/skills][tob] and
  [anthropics/claude-code-security-review][acs].

---

*coldvault.dev · Powered by ZONOVA RESEARCH · Made for defenders.*
