#!/usr/bin/env python3
"""coldvault.dev — reachability triage of scanner findings (ZONOVA RESEARCH).

A scanner reports a pattern. Whether *this* closure can be reached through it is a
judgement made by reading the code. The audit wants true positives, so every
finding gets a verdict: what the closure cannot reach is set aside with a reason,
what is left is what blocks and what the user fixes.

Adapted from CybeDefend's assess.md (triage discipline, verdict provenance) and
xalgorix's .govulncheck.yaml (waivers that MUST carry a sunset date).

Subcommands
-----------
  digest   Normalise every scanner output in reports/ into one list of findings
           (+ the package closure) and write reports/00-triage-digest.json.
  check    Validate a verdicts file against the digest: every finding judged?
           verdicts untampered? waivers dated and un-expired? Exit 0/2/64.
  apply    Merge verdicts, set aside what is not_exploitable/waived, and write
           reports/00-triage.json with the gate verdict.

Verdicts (per finding or group)
  not_exploitable  the closure cannot be reached that way here (set aside, with reason)
  theoretical      a true positive not shown reachable — stays open, counts
  confirmed        a true positive with a reachable path named (stays open, counts)
  waived           temporarily accepted via a dated waiver (set aside until sunset)

NEVER executes anything from target/. Reads files only.
"""
from __future__ import annotations
import argparse, datetime as dt, hashlib, json, os, re, sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
REPORTS = Path(os.environ.get("REPORTS_DIR", REPO_ROOT / "reports"))
DIGEST_FILE = REPORTS / "00-triage-digest.json"
TRIAGE_OUT = REPORTS / "00-triage.json"
ORIGIN_FILE = REPORTS / ".triage-origin"      # gitignored: sha256 of verdicts this run wrote
PROVENANCE = REPORTS / "00-provenance.json"
SBOM = REPORTS / "sbom.cdx.json"

VALID_VERDICTS = {"not_exploitable", "theoretical", "confirmed", "waived"}
SET_ASIDE = {"not_exploitable", "waived"}      # removed from the blocking count

# ── helpers ───────────────────────────────────────────────────────────────────
def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def _rel(p: Path) -> str:
    try:
        return str(p.relative_to(REPO_ROOT))
    except ValueError:
        return str(p)

def _load(path: Path):
    try:
        return json.loads(path.read_text())
    except Exception:
        return None

def _sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()

def _finding_id(tool: str, rule: str, file: str, line, msg: str) -> str:
    key = f"{tool}|{rule}|{file}|{line}|{(msg or '')[:80]}"
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]

def _resolve_inside_repo(p: Path) -> Path:
    """Refuse a verdicts path that is a symlink or resolves outside the repo
    (a repo can commit such a link to steer the triage at another file)."""
    rp = p.resolve()
    if p.is_symlink():
        sys.exit(f"[triage] refusing symlinked verdicts file: {p}")
    try:
        rp.relative_to(REPO_ROOT)
    except ValueError:
        sys.exit(f"[triage] refusing verdicts file outside the repo: {rp}")
    return rp

# ── SARIF / JSON normalisation ────────────────────────────────────────────────
def _parse_sarif(path: Path):
    doc = _load(path)
    out = []
    if not isinstance(doc, dict):
        return out
    for run in doc.get("runs", []) or []:
        driver = (((run.get("tool") or {}).get("driver")) or {})
        tool = driver.get("name") or path.stem
        for res in run.get("results", []) or []:
            rule = res.get("ruleId") or res.get("rule", {}).get("id") or "(no-rule)"
            level = res.get("level") or "warning"
            msg = ((res.get("message") or {}).get("text")) or ""
            file, line = "", 0
            locs = res.get("locations") or []
            if locs:
                pl = ((locs[0].get("physicalLocation")) or {})
                file = (((pl.get("artifactLocation")) or {}).get("uri")) or ""
                line = (((pl.get("region")) or {}).get("startLine")) or 0
            out.append({
                "id": _finding_id(tool, rule, file, line, msg),
                "tool": tool, "rule": rule, "severity": _norm_sev(level),
                "file": file, "line": line, "message": msg.strip()[:300],
                "family": _family_for(path.name),
            })
    return out

def _norm_sev(level: str) -> str:
    l = (level or "").lower()
    if l in ("error", "critical", "high"): return "high"
    if l in ("warning", "medium", "moderate"): return "medium"
    if l in ("note", "low", "info", "informational"): return "low"
    return "medium"

def _family_for(fname: str) -> str:
    for pfx, fam in (("sast-", "sast"), ("sca-", "sca"), ("secrets-", "secret"),
                     ("iac-", "iac"), ("cicd-", "cicd")):
        if fname.startswith(pfx):
            return fam
    return "other"

# ── package closure (from provenance + SBOM) ─────────────────────────────────
def _package_closure():
    pkgs = {}
    sbom = _load(SBOM)
    if isinstance(sbom, dict):
        for c in sbom.get("components", []) or []:
            name = c.get("name"); ver = c.get("version") or ""
            if not name:
                continue
            scope = c.get("scope") or "required"        # required|optional|excluded
            key = f"{name}@{ver}"
            pkgs[key] = {"package": key, "scope": scope, "type": c.get("type", "library")}
    return list(pkgs.values())

def _provenance_findings():
    prov = _load(PROVENANCE)
    out = []
    if isinstance(prov, dict):
        for f in prov.get("provenance_findings", []) or []:
            out.append({
                "id": _finding_id("provenance", f.get("category", "provenance"),
                                  f.get("file", ""), f.get("line", 0), f.get("description", "")),
                "tool": "provenance", "rule": f.get("category", "provenance"),
                "severity": (f.get("severity") or "medium").lower(),
                "file": f.get("file", ""), "line": f.get("line", 0),
                "message": (f.get("description") or "")[:300], "family": "provenance",
            })
    return out

# ── digest ────────────────────────────────────────────────────────────────────
def cmd_digest(_args):
    findings = []
    for p in sorted(REPORTS.glob("*.sarif")):
        findings.extend(_parse_sarif(p))
    findings.extend(_provenance_findings())
    # dedupe by id
    seen, uniq = set(), []
    for f in findings:
        if f["id"] in seen:
            continue
        seen.add(f["id"]); uniq.append(f)
    packages = _package_closure()
    digest = {
        "generated_at": _now(),
        "counts": {
            "findings": len(uniq),
            "high": sum(1 for f in uniq if f["severity"] == "high"),
            "medium": sum(1 for f in uniq if f["severity"] == "medium"),
            "low": sum(1 for f in uniq if f["severity"] == "low"),
            "packages": len(packages),
        },
        "findings": uniq,
        "packages": packages,
    }
    DIGEST_FILE.write_text(json.dumps(digest, indent=2))
    c = digest["counts"]
    print(f"[triage] digest: {c['findings']} findings "
          f"({c['high']} high / {c['medium']} med / {c['low']} low) "
          f"over {c['packages']} packages → {_rel(DIGEST_FILE)}")
    print("[triage] next: write verdicts (see references/triage-protocol.md), then: triage.py check <verdicts.json>")
    return 0

# ── waivers ───────────────────────────────────────────────────────────────────
def _load_waivers(path: Path | None):
    """Waivers from a verdicts doc or a standalone file. Each MUST have id,
    reason and a sunset date (xalgorix rule). Returns (waivers, errors)."""
    waivers, errors = [], []
    docs = []
    if path:
        d = _load(path)
        if isinstance(d, dict) and d.get("waivers"):
            docs.append(d)
    standalone = REPO_ROOT / "coldvault-waivers.json"
    if standalone.exists():
        d = _load(standalone)
        if isinstance(d, dict):
            docs.append(d)
    today = dt.date.today()
    for d in docs:
        for w in d.get("waivers", []) or []:
            wid = w.get("id")
            if not wid or not w.get("reason"):
                errors.append(f"waiver missing id/reason: {w!r}"); continue
            sunset = w.get("sunset")
            if not sunset:
                errors.append(f"waiver '{wid}' has no sunset date (mandatory)"); continue
            try:
                sd = dt.date.fromisoformat(str(sunset))
            except ValueError:
                errors.append(f"waiver '{wid}' sunset '{sunset}' is not ISO YYYY-MM-DD"); continue
            if sd < today:
                errors.append(f"waiver '{wid}' expired on {sunset} — remove it or re-justify")
                continue
            waivers.append({"id": wid, "reason": w["reason"], "sunset": sunset,
                            "scope": w.get("scope", "finding")})
    return waivers, errors

def _waiver_hits(finding, waivers):
    for w in waivers:
        wid = w["id"]
        if wid in (finding["rule"], finding["id"]):
            return w
        # a CVE / GHSA id mentioned in the message
        if re.search(re.escape(wid), finding.get("message", "")):
            return w
    return None

# ── verdicts file I/O + provenance ───────────────────────────────────────────
def _read_verdicts(path: Path):
    rp = _resolve_inside_repo(path)
    doc = _load(rp)
    if not isinstance(doc, dict) or "verdicts" not in doc:
        sys.exit(f"[triage] {path}: expected a JSON object with a 'verdicts' array")
    raw = rp.read_text()
    local = False
    if ORIGIN_FILE.exists():
        local = (_sha256_text(raw).strip() == ORIGIN_FILE.read_text().strip())
    return doc, _sha256_text(raw), local

def _stamp_origin(path: Path):
    ORIGIN_FILE.write_text(_sha256_text(path.read_text()))

# ── check ─────────────────────────────────────────────────────────────────────
def cmd_check(args):
    if not DIGEST_FILE.exists():
        sys.exit("[triage] run `triage.py digest` first")
    digest = _load(DIGEST_FILE)
    findings = {f["id"]: f for f in digest["findings"]}

    doc, _, local = _read_verdicts(Path(args.verdicts))
    waivers, werrors = _load_waivers(Path(args.verdicts))
    for e in werrors:
        print(f"[triage] WAIVER ERROR: {e}")

    judged, bad = {}, []
    for v in doc.get("verdicts", []):
        verdict = v.get("verdict")
        if verdict not in VALID_VERDICTS:
            bad.append(f"invalid verdict {verdict!r} on {v.get('id') or v.get('rule') or v.get('package')}")
            continue
        reason = (v.get("reason") or "").strip()
        if verdict in SET_ASIDE and len(reason) < 20:
            bad.append(f"set-aside verdict needs a real reason: {v.get('id') or v.get('rule')}")
            continue
        # scope: a single finding id, a rule everywhere, or a package
        if v.get("id"):
            judged[v["id"]] = verdict
        elif v.get("rule"):
            for fid, f in findings.items():
                if f["rule"] == v["rule"]:
                    judged.setdefault(fid, verdict)
        elif v.get("package"):
            # package verdicts apply to SCA findings whose message names it
            for fid, f in findings.items():
                if f["family"] == "sca" and v["package"].split("@")[0] in f.get("message", ""):
                    judged.setdefault(fid, verdict)

    # waivers judge whatever they hit
    for fid, f in findings.items():
        if fid in judged:
            continue
        if _waiver_hits(f, waivers):
            judged[fid] = "waived"

    unjudged = [fid for fid in findings if fid not in judged]

    print(f"[triage] verdicts file is {'LOCAL (this run wrote it)' if local else 'FOREIGN (not written here)'}")
    print(f"[triage] judged {len(judged)}/{len(findings)} findings; {len(waivers)} active waiver(s)")
    if bad:
        for b in bad:
            print(f"[triage] MALFORMED: {b}")
        print("TRIAGE: malformed (exit 64)")
        return 64
    if werrors:
        print("TRIAGE: waiver error (exit 64)")
        return 64
    if unjudged:
        for fid in unjudged[:30]:
            f = findings[fid]
            print(f"[triage]   unjudged {fid} [{f['severity']}] {f['tool']}:{f['rule']} {f['file']}:{f['line']}")
        more = len(unjudged) - 30
        if more > 0:
            print(f"[triage]   … and {more} more")
        print(f"TRIAGE: {len(unjudged)} unjudged (exit 2)")
        return 2
    if not local and not args.accept_foreign:
        print("[triage] all judged, but verdicts are FOREIGN. Re-run with --accept-foreign "
              "only after confirming they are yours.")
        print("TRIAGE: foreign verdicts not accepted (exit 2)")
        return 2
    print("TRIAGE: complete")
    return 0

# ── apply ─────────────────────────────────────────────────────────────────────
def cmd_apply(args):
    if not DIGEST_FILE.exists():
        sys.exit("[triage] run `triage.py digest` first")
    digest = _load(DIGEST_FILE)
    findings = {f["id"]: dict(f) for f in digest["findings"]}

    verdict_map = {}
    if args.verdicts:
        doc, _, local = _read_verdicts(Path(args.verdicts))
        waivers, werrors = _load_waivers(Path(args.verdicts))
        if werrors and not args.force:
            for e in werrors:
                print(f"[triage] WAIVER ERROR: {e}")
            sys.exit("[triage] fix waivers or pass --force")
        for v in doc.get("verdicts", []):
            if v.get("id"):
                verdict_map[v["id"]] = v
            elif v.get("rule"):
                for fid, f in findings.items():
                    if f["rule"] == v["rule"]:
                        verdict_map.setdefault(fid, v)
            elif v.get("package"):
                for fid, f in findings.items():
                    if f["family"] == "sca" and v["package"].split("@")[0] in f.get("message", ""):
                        verdict_map.setdefault(fid, v)
        for fid, f in findings.items():
            if fid in verdict_map:
                continue
            w = _waiver_hits(f, waivers)
            if w:
                verdict_map[fid] = {"verdict": "waived", "reason": f"waiver '{w['id']}' until {w['sunset']}: {w['reason']}"}
    else:
        local = True

    kept, set_aside = [], []
    for fid, f in findings.items():
        v = verdict_map.get(fid)
        f["verdict"] = (v or {}).get("verdict", "theoretical")  # unjudged defaults to open
        f["triage_reason"] = (v or {}).get("reason", "unjudged — treated as open")
        if f["verdict"] in SET_ASIDE:
            set_aside.append(f)
        else:
            kept.append(f)

    blocking_high = [f for f in kept if f["severity"] == "high"]
    # provenance NO verdict also blocks
    prov = _load(PROVENANCE) or {}
    scanned_equals_executed = prov.get("scanned_equals_executed", "UNKNOWN")
    gate = "NO-GO" if (blocking_high or scanned_equals_executed == "NO") else \
           ("REVIEW" if kept else "GO")

    result = {
        "generated_at": _now(),
        "verdicts_origin": "local" if local else "foreign",
        "scanned_equals_executed": scanned_equals_executed,
        "gate": gate,
        "counts": {"kept": len(kept), "set_aside": len(set_aside),
                   "blocking_high": len(blocking_high)},
        "kept": kept, "set_aside": set_aside,
    }
    TRIAGE_OUT.write_text(json.dumps(result, indent=2))
    print(f"[triage] applied: kept {len(kept)}, set aside {len(set_aside)}, "
          f"{len(blocking_high)} high blocking; scanned==executed: {scanned_equals_executed}")
    print(f"[triage] GATE: {gate} → {_rel(TRIAGE_OUT)}")
    return 1 if gate == "NO-GO" else 0

# ── stamp (mark a verdicts file as written by this run) ───────────────────────
def cmd_stamp(args):
    p = _resolve_inside_repo(Path(args.verdicts))
    _stamp_origin(p)
    print(f"[triage] stamped {args.verdicts} as local (origin recorded in {ORIGIN_FILE.name})")
    return 0

def main():
    ap = argparse.ArgumentParser(description="coldvault reachability triage")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("digest").set_defaults(func=cmd_digest)
    c = sub.add_parser("check"); c.add_argument("verdicts")
    c.add_argument("--accept-foreign", action="store_true")
    c.set_defaults(func=cmd_check)
    a = sub.add_parser("apply"); a.add_argument("verdicts", nargs="?")
    a.add_argument("--force", action="store_true")
    a.set_defaults(func=cmd_apply)
    s = sub.add_parser("stamp"); s.add_argument("verdicts"); s.set_defaults(func=cmd_stamp)
    args = ap.parse_args()
    sys.exit(args.func(args))

if __name__ == "__main__":
    main()
