#!/usr/bin/env python3
"""coldvault.dev — masked file reader (ZONOVA RESEARCH).

Read a file that may hold credentials (an .env, a compose file, a Makefile, a
settings file, or any file a scan flagged for secrets) WITHOUT printing secret
values. Use this instead of `cat`/your own reader for such files, so a key never
reaches the transcript, the report, or an external service.

Discipline adapted from CybeDefend's `show` command (assess.md / SKILL.md rules).

  scripts/show-file.py target/package/.env
  scripts/show-file.py --max-lines 200 target/some/config.yaml

Safety:
  * Refuses a symlink whose real path leaves the repo (a repo can commit such a
    link to make a reader print a file elsewhere).
  * Masks key=value / key: value where the key name looks secret, Authorization
    headers, PEM private-key blocks, and long high-entropy tokens anywhere.
NEVER executes the file.
"""
from __future__ import annotations
import argparse, math, os, re, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

SECRET_KEY = re.compile(
    r'(?i)\b([\w.\-]*(?:key|token|secret|password|passwd|pwd|apikey|api[_-]?key|'
    r'auth|credential|access[_-]?key|private[_-]?key|client[_-]?secret|'
    r'session|cookie|bearer)[\w.\-]*)\s*([:=])\s*(.+)$')
AUTH_HEADER = re.compile(r'(?i)(authorization\s*:\s*)(\S.+)$')
URL_CRED = re.compile(r'(\w+://[^:/\s]+:)([^@/\s]+)(@)')
PEM_BEGIN = re.compile(r'-----BEGIN [^-]*PRIVATE KEY-----')
PEM_END = re.compile(r'-----END [^-]*PRIVATE KEY-----')
TOKENISH = re.compile(r'(?<![A-Za-z0-9+/._\-])([A-Za-z0-9+/._\-]{24,}={0,2})(?![A-Za-z0-9+/._\-])')

def _entropy(s: str) -> float:
    if not s:
        return 0.0
    freq = {c: s.count(c) for c in set(s)}
    n = len(s)
    return -sum((c / n) * math.log2(c / n) for c in freq.values())

def _mask(val: str) -> str:
    val = val.strip()
    if len(val) <= 4:
        return "****"
    return f"{val[:2]}…{val[-2:]} [MASKED {len(val)} chars]"

def _mask_tokens(line: str) -> str:
    def repl(m):
        tok = m.group(1)
        # mask only high-entropy tokens (avoids masking ordinary words/paths)
        return _mask(tok) if _entropy(tok) >= 3.5 else tok
    return TOKENISH.sub(repl, line)

def mask_line(line: str) -> str:
    m = SECRET_KEY.match(line.strip())
    if m:
        indent = line[:len(line) - len(line.lstrip())]
        return f"{indent}{m.group(1)}{m.group(2)} {_mask(m.group(3))}"
    line = AUTH_HEADER.sub(lambda m: m.group(1) + _mask(m.group(2)), line)
    line = URL_CRED.sub(lambda m: m.group(1) + _mask(m.group(2)) + m.group(3), line)
    return _mask_tokens(line)

def main():
    ap = argparse.ArgumentParser(description="masked file reader")
    ap.add_argument("file")
    ap.add_argument("--max-lines", type=int, default=500)
    args = ap.parse_args()

    p = Path(args.file)
    if p.is_symlink():
        real = p.resolve()
        try:
            real.relative_to(REPO_ROOT)
        except ValueError:
            sys.exit(f"[show] refusing symlink that leaves the repo: {p} -> {real}")
    if not p.is_file():
        sys.exit(f"[show] not a file: {p}")

    in_pem = False
    shown = 0
    print(f"# [show] {p} — secret values masked; never printed in clear\n")
    with p.open("r", errors="replace") as fh:
        for i, line in enumerate(fh, 1):
            if shown >= args.max_lines:
                print(f"# [show] … truncated at {args.max_lines} lines (--max-lines to raise)")
                break
            raw = line.rstrip("\n")
            if PEM_BEGIN.search(raw):
                in_pem = True
                print(f"{i:>5}  {raw}")
                print("      [MASKED PRIVATE KEY BODY]")
                continue
            if in_pem:
                if PEM_END.search(raw):
                    in_pem = False
                    print(f"{i:>5}  {raw}")
                continue
            print(f"{i:>5}  {mask_line(raw)}")
            shown += 1

if __name__ == "__main__":
    main()
