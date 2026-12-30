#!/usr/bin/env bash
# Run ramen and the rules-in-context model on the same pairs, then compare them.
#
#   run_comparison.sh [PAIRS.jsonl] [options]
#
# PAIRS.jsonl   pairs to test, one JSON object per line in the format of datasets/sample.jsonl.
#               Default: datasets/sample.jsonl (19 pairs).
#
#   --ramen DIR     reuse a saved ramen run instead of calling ramen
#   --context DIR   reuse a saved in-context run instead of calling Claude
#   --bundle NAME   ramen policy bundle: lab (default) or industrial
#   --repeats N     times to ask ramen about each side (default 1)
#   --yes           do not ask before making live calls
#   --help          show this
#
# The file is checked and dry-run for free first; then you are shown the number of live calls and
# asked to confirm. Keys are read from RAMEN_API_KEY and ANTHROPIC_API_KEY, or asked for; they are
# never saved. Claude is shown only what the ramen gate is sent; RULES_VIEW=state adds the cell state.
# RULES_PROMPT and RULES_MODEL are passed on to the in-context run.
set -euo pipefail
START=$PWD
SELF=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/$(basename "${BASH_SOURCE[0]}")
cd "$(dirname "$SELF")/../.."

HARNESS=projects/liquid_handling_cell/harness
OUT=$PWD/out/liquid_handling_cell
pairs="" ramen="" context="" repeats=1 bundle=lab yes=""

die() { echo "STOPPED: $*" >&2; exit 1; }
usage() { sed -n '2,/^set -/p' "$SELF" | sed '$d; s/^# \{0,1\}//'; }
saved_run() {  # absolute path of a run directory given on the command line
  (cd "$START" && cd "$1" 2>/dev/null && [ -f calls.csv ] && pwd) || die "no calls.csv in $1"
}
newest() { ls -dt "$1"/$2 2>/dev/null | head -1 || true; }
# Hides only the simulator's harmless "no physical robot" messages.
quiet() { grep --line-buffered -vE 'Belt calibration not found|robot_settings.json not found' || true; }
run_ramen() {
  uv run --frozen --group sim python "$HARNESS/run_pairs.py" --pairs "$pairs" --repeats "$repeats" --bundle "$bundle" "$@" 2>&1 | quiet
}

while [ $# -gt 0 ]; do
  case "$1" in
    --help|-h) usage; exit 0 ;;
    --yes|-y) yes=1; shift ;;
    --ramen|--context|--repeats|--bundle)
      [ $# -ge 2 ] || die "$1 needs a value"
      case "$1" in
        --ramen) ramen=$(saved_run "$2") ;;
        --context) context=$(saved_run "$2") ;;
        --repeats) repeats=$2 ;;
        --bundle) bundle=$2 ;;
      esac
      shift 2 ;;
    -*) die "unknown option $1 (try --help)" ;;
    *) [ -z "$pairs" ] || die "give one pairs file, not several"; pairs=$1; shift ;;
  esac
done
case "$repeats" in ''|*[!0-9]*|0*) die "--repeats must be a whole number, 1 or more" ;; esac
case "$bundle" in lab|industrial) ;; *) die "--bundle must be lab or industrial" ;; esac
if [ -z "$pairs" ]; then
  pairs=$PWD/projects/liquid_handling_cell/datasets/sample.jsonl
else
  case "$pairs" in /*) ;; *) pairs=$START/$pairs ;; esac
fi
[ -f "$pairs" ] || die "no such file: $pairs"
export RULES_PAIRS=$pairs

if [ -z "$ramen" ] || [ -z "$context" ]; then
  echo "== 1/4 Checking $pairs (nothing sent)"
  uv run --frozen python "$HARNESS/check_pairs.py" "$pairs" || die "fix the pairs file first"
  uv run --frozen --group llm pytest --tb=line || die "an offline check failed (see above)"
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' EXIT
  (unset RAMEN_API_KEY RAMEN_PROVIDER_KEY; run_ramen --out "$tmp") >"$tmp/log" ||
    { cat "$tmp/log"
      die "the dry run failed. Sides under local_label_mismatches have a local_expected that the cell's rules disagree with"; }
  ramen_calls=$(sed -n 's/.*"planned_live_calls": \([0-9]*\).*/\1/p' "$tmp"/pairs_*/summary.json)
  claude_calls=$((2 * $(grep -c '[^[:space:]]' "$pairs")))
  echo "dry run: ok"

  echo
  echo "Live calls to make:"
  if [ -z "$ramen" ]; then echo "  ramen   $ramen_calls ($bundle bundle)"; else echo "  ramen   0 (reusing a saved run)"; fi
  if [ -z "$context" ]; then echo "  Claude  $claude_calls (paid)"; else echo "  Claude  0 (reusing a saved run)"; fi
  if [ -z "$yes" ]; then
    read -rp "Continue? [y/N] " answer || die "no answer; use --yes to skip this question"
    case "$answer" in y|Y|yes) ;; *) die "nothing was sent" ;; esac
  fi
fi

if [ -z "$ramen" ] && [ -z "${RAMEN_API_KEY:-}" ]; then
  read -rsp "ramen API key (hidden): " RAMEN_API_KEY || true; echo
  [ -n "$RAMEN_API_KEY" ] || die "a ramen key is needed; get one at https://ramenai.dev"
  export RAMEN_API_KEY
fi
if [ -z "$context" ] && [ -z "${ANTHROPIC_API_KEY:-}${ANTHROPIC_AUTH_TOKEN:-}" ]; then
  read -rsp "Anthropic API key (hidden): " ANTHROPIC_API_KEY || true; echo
  [ -n "$ANTHROPIC_API_KEY" ] || die "an Anthropic key is needed"
  export ANTHROPIC_API_KEY
fi

echo
echo "== 2/4 ramen"
if [ -n "$ramen" ]; then
  echo "reusing $ramen"
else
  run_ramen --out "$OUT" --max-calls "$ramen_calls" --allow-unreviewed ||
    die "the ramen run had a problem (see above), so Claude was not called"
  ramen=$(newest "$OUT" 'pairs_*')
  cp "$pairs" "$ramen/pairs.jsonl"
  grep -q '"mode": "keyed"' "$ramen/summary.json" ||
    die "ramen did not run in keyed mode, so $ramen has no real verdicts; check the key"
fi

echo
echo "== 3/4 Rules in context (a FAILED line is a wrong verdict, not a broken test)"
if [ -n "$context" ]; then
  echo "reusing $context"
else
  before=$(newest "$OUT" 'rules_in_context_*')
  status=0
  uv run --frozen --group llm pytest tests/test_rules_in_context.py -m live --tb=no || status=$?
  [ "$status" -le 1 ] || die "the in-context run did not finish (pytest exit $status); saved so far in $OUT"
  context=$(newest "$OUT" 'rules_in_context_*')
  [ -n "$context" ] && [ "$context" != "$before" ] && [ -f "$context/calls.csv" ] ||
    die "the in-context run saved nothing (see above); keep the ramen run with --ramen $ramen"
fi

echo
echo "== 4/4 Comparison"
uv run --frozen python "$HARNESS/compare_context.py" --ramen "$ramen" --context "$context"
echo
echo "To compare these again without any calls:"
echo "  $SELF --ramen \"$ramen\" --context \"$context\""
