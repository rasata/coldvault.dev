#!/usr/bin/env bash
# coldvault.dev — declarative scanner runner (ZONOVA RESEARCH).
#
# Reads scripts/scanners.lock, selects the tools that fit target/ (by their
# `when` markers), runs each with network isolation when it declares `none`, and
# writes one file per tool plus reports/00-scan-manifest.json (what ran, what was
# skipped and why, how long each took, whether isolation held).
#
# This is the canonical scan entry point. It REPLACES the per-language logic that
# used to live hard-coded in scan-deps.sh / scan-sast.sh / scan-iac.sh /
# scan-malware.sh: those remain as thin fallbacks, but new tools belong in
# scanners.lock, not in a script.
#
# NEVER executes code from target/ — it only runs read-only analyzers over it.
#
# Usage:
#   scripts/scan-lock.sh                 # full: core + matching deep tools
#   scripts/scan-lock.sh --depth quick   # core tier only
#   scripts/scan-lock.sh --plan          # dry run: print the plan, run nothing
#   scripts/scan-lock.sh --only semgrep,gitleaks
#   scripts/scan-lock.sh --tier core     # restrict to one tier

source "$(dirname "$0")/_lib.sh"

LOCK="${COLDVAULT_SCANNERS_LOCK:-$REPO_ROOT/scripts/scanners.lock}"
CACHE_DIR="${COLDVAULT_SCAN_CACHE:-${TMPDIR:-/tmp}/coldvault-scan-cache}"
MANIFEST="$REPORTS_DIR/00-scan-manifest.json"

DEPTH="full"           # full | quick
PLAN_ONLY=0
ONLY_FILTER=""         # csv of tool names
TIER_FILTER=""         # core | deep | context

while [[ $# -gt 0 ]]; do
  case "$1" in
    --depth) DEPTH="${2:-full}"; shift 2 ;;
    --depth=*) DEPTH="${1#*=}"; shift ;;
    --plan) PLAN_ONLY=1; shift ;;
    --only) ONLY_FILTER="${2:-}"; shift 2 ;;
    --only=*) ONLY_FILTER="${1#*=}"; shift ;;
    --tier) TIER_FILTER="${2:-}"; shift 2 ;;
    --tier=*) TIER_FILTER="${1#*=}"; shift ;;
    -h|--help) grep -E '^#( |$)' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) err "unknown flag: $1"; exit 64 ;;
  esac
done

[[ -f "$LOCK" ]] || { err "missing $LOCK"; exit 2; }
require_target
enforce_usage_policy_ack
mkdir -p "$CACHE_DIR"

# ── target inventory (computed once) ──────────────────────────────────────────
INV="$(mktemp "${TMPDIR:-/tmp}/coldvault-inv.XXXXXX")"
trap 'rm -f "$INV"' EXIT
# Relative paths of every file under target/ (NEVER executed — just listed).
( cd "$TARGET_DIR" && find . -type f 2>/dev/null | sed 's|^\./||' ) > "$INV" || true

# ── network isolation capability ──────────────────────────────────────────────
NET_ISOLATION="unavailable"
if has unshare && unshare -rn true >/dev/null 2>&1; then
  NET_ISOLATION="unshare"
fi

# when_matches "<markers csv>" → 0 if any marker matches target/, else 1
when_matches() {
  local markers="$1" m kind val
  IFS=',' read -ra arr <<< "$markers"
  for m in "${arr[@]}"; do
    [[ "$m" == "always" ]] && return 0
    kind="${m%%:*}"; val="${m#*:}"
    case "$kind" in
      ext)  grep -qiE "\.${val//./\\.}$" "$INV" && return 0 ;;
      name) grep -qE "(^|/)${val//./\\.}$" "$INV" && return 0 ;;
      dir)  [[ -d "$TARGET_DIR/$val" ]] && return 0 ;;
      path) [[ -f "$TARGET_DIR/$val" ]] && return 0 ;;
    esac
  done
  return 1
}

# the binary a line needs on $PATH (handles TARGETCWD and `bash -c '…'` wrappers)
cmd_bin() {
  local c="$1" name="$2" first
  c="${c#TARGETCWD }"
  [[ "$c" == "bash -c '"* ]] && c="${c#bash -c \'}"
  first="${c%% *}"
  case "$first" in find|sh|bash|xargs|env|true) echo "$name" ;; *) echo "$first" ;; esac
}

subst() {
  local s="$1"
  s="${s//\{src\}/$TARGET_DIR}"
  s="${s//\{out\}/$REPORTS_DIR}"
  s="${s//\{cache\}/$CACHE_DIR}"
  s="${s//\{rules\}/$REPO_ROOT/rules}"
  s="${s//\{yara\}/$YARA_RULES_DIR}"
  printf '%s' "$s"
}

in_csv() { local n="$1" csv="$2" x; IFS=',' read -ra a <<< "$csv"; for x in "${a[@]}"; do [[ "$x" == "$n" ]] && return 0; done; return 1; }

json_escape() { local s="$1"; s="${s//\\/\\\\}"; s="${s//\"/\\\"}"; printf '%s' "$s"; }

# ── walk the lock ─────────────────────────────────────────────────────────────
declare -a ENTRIES=()
PLANNED=0; RAN=0; SKIPPED=0

run_one() {
  local name="$1" type="$2" tier="$3" when="$4" network="$5" command="$6"
  local decision="run" reason="" bin targetcwd=0 cmd log start dur status enforced="n/a"

  # filters
  if [[ -n "$ONLY_FILTER" ]] && ! in_csv "$name" "$ONLY_FILTER"; then return; fi
  if [[ -n "$TIER_FILTER" && "$tier" != "$TIER_FILTER" ]]; then return; fi
  if [[ "$DEPTH" == "quick" && "$tier" != "core" ]]; then
    decision="skip"; reason="depth=quick (deep/context tiers off)"
  fi

  if [[ "$decision" == "run" ]] && ! when_matches "$when"; then
    decision="skip"; reason="no target file matches '$when'"
  fi

  bin="$(cmd_bin "$command" "$name")"
  if [[ "$decision" == "run" ]] && ! has "$bin"; then
    decision="skip"; reason="'$bin' not on \$PATH (installs nothing)"
  fi

  PLANNED=$((PLANNED+1))

  if [[ "$PLAN_ONLY" == 1 ]]; then
    if [[ "$decision" == "run" ]]; then
      log "PLAN  $name ($type/$tier) network=$network — would run ($bin)"
    else
      log "PLAN  $name ($type/$tier) — SKIP: $reason"
    fi
    ENTRIES+=("$(printf '{"name":"%s","type":"%s","tier":"%s","network":"%s","decision":"%s","reason":"%s"}' \
      "$name" "$type" "$tier" "$network" "$decision" "$(json_escape "$reason")")")
    return
  fi

  if [[ "$decision" == "skip" ]]; then
    warn "skip  $name — $reason"
    SKIPPED=$((SKIPPED+1))
    ENTRIES+=("$(printf '{"name":"%s","type":"%s","tier":"%s","network":"%s","ran":false,"reason":"%s"}' \
      "$name" "$type" "$tier" "$network" "$(json_escape "$reason")")")
    return
  fi

  # build command
  cmd="$command"
  if [[ "$cmd" == TARGETCWD\ * ]]; then targetcwd=1; cmd="${cmd#TARGETCWD }"; fi
  cmd="$(subst "$cmd")"
  log="$REPORTS_DIR/${name}.log"

  # network isolation wrapper (only for network=none, best effort)
  local wrap=()
  if [[ "$network" == "none" ]]; then
    if [[ "$NET_ISOLATION" == "unshare" ]]; then wrap=(unshare -rn); enforced="yes"; else enforced="no"; fi
  else
    enforced="n/a (bridge: tool needs network)"
  fi

  log "run   $name ($type/$tier) network=$network isolated=$enforced"
  start=$(date +%s)
  set +e
  if [[ "$targetcwd" == 1 ]]; then
    ( cd "$TARGET_DIR" && scrubbed_env "${wrap[@]}" bash -c "$cmd" ) >"$log" 2>&1
  else
    scrubbed_env "${wrap[@]}" bash -c "$cmd" >"$log" 2>&1
  fi
  status=$?
  set -e
  dur=$(( $(date +%s) - start ))

  if [[ $status -eq 0 ]]; then
    RAN=$((RAN+1))
    log "done  $name in ${dur}s"
  else
    # Analyzers often exit non-zero when they find something; the file is what
    # matters. Record the code, keep going.
    RAN=$((RAN+1))
    warn "done  $name in ${dur}s (exit $status — see reports/${name}.log)"
  fi

  ENTRIES+=("$(printf '{"name":"%s","type":"%s","tier":"%s","network":"%s","ran":true,"isolated":"%s","exit":%d,"duration_s":%d,"log":"%s.log"}' \
    "$name" "$type" "$tier" "$network" "$enforced" "$status" "$dur" "$name")")
}

log "coldvault scanner run — depth=$DEPTH net-isolation=$NET_ISOLATION"
[[ "$NET_ISOLATION" != "unshare" ]] && warn "network isolation unavailable here (no rootless unshare); 'none' tools run un-isolated — see manifest"

while IFS='|' read -r name type tier when network command; do
  [[ -z "${name// }" ]] && continue
  [[ "${name:0:1}" == "#" ]] && continue
  run_one "$name" "$type" "$tier" "$when" "$network" "$command"
done < "$LOCK"

# ── manifest ──────────────────────────────────────────────────────────────────
{
  printf '{\n'
  printf '  "generated_at": "%s",\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  printf '  "depth": "%s",\n' "$DEPTH"
  printf '  "network_isolation": "%s",\n' "$NET_ISOLATION"
  printf '  "planned": %d, "ran": %d, "skipped": %d,\n' "$PLANNED" "$RAN" "$SKIPPED"
  printf '  "tools": [\n'
  for i in "${!ENTRIES[@]}"; do
    printf '    %s' "${ENTRIES[$i]}"
    [[ $i -lt $((${#ENTRIES[@]}-1)) ]] && printf ','
    printf '\n'
  done
  printf '  ]\n}\n'
} > "$MANIFEST"

if [[ "$PLAN_ONLY" == 1 ]]; then
  log "plan written — $PLANNED tool(s) considered. See $MANIFEST"
  exit 0
fi

# ── merge SAST SARIF for convenience (parity with the old pipeline) ───────────
if has jq; then
  shopt -s nullglob
  sast_files=( "$REPORTS_DIR"/sast-*.sarif )
  if (( ${#sast_files[@]} > 0 )); then
    jq -s '{version:"2.1.0","$schema":"https://json.schemastore.org/sarif-2.1.0.json", runs: ([.[].runs // []] | add)}' \
      "${sast_files[@]}" > "$REPORTS_DIR/sast-merged.sarif" 2>/dev/null || true
  fi
fi

log "scan complete — ran $RAN, skipped $SKIPPED. Manifest: reports/00-scan-manifest.json"
log "next: scripts/triage.py digest   (judge each finding against the closure)"
