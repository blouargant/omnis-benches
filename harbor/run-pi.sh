#!/usr/bin/env bash
# Run a pi agent class under Harbor (the comparison side of run.sh).
#
#   ./run-pi.sh <agent import path> <bench> [subset|t1,t2] [extra harbor args...]
#   e.g. ./run-pi.sh omnis_harbor.pi_hmm:Pi32kHarnessMM tb4 cargo-flight-dispatch
#
# Knobs (env): MODEL (default openai/deepseek-v4.1-flash-scaleway), ATTEMPTS (1),
#   CONCURRENCY (2), AGENT_TIMEOUT_MULT, JOBS_DIR, JOB_NAME, PI_MAX_RETRIES,
#   PROVIDER_URL + PROVIDER_KEY_VAR (another endpoint, e.g. Verda; key stays off argv).
# Credentials: OPENAI_BASE_URL / OPENAI_API_KEY from the repo-root .env.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
AGENT="${1:?usage: run-pi.sh <agent import path> <bench> [subset] [harbor args...]}"
BENCH="${2:?bench}"
SUBSET="${3:-smoke}"
shift $(( $# >= 3 ? 3 : $# ))

[[ -f "$ROOT/.env" ]] && { set -a; . "$ROOT/.env"; set +a; }
if [[ -n "${PROVIDER_URL:-}" ]]; then
  export OPENAI_BASE_URL="$PROVIDER_URL"
  export OPENAI_API_KEY="${!PROVIDER_KEY_VAR:?PROVIDER_KEY_VAR must name a set env var}"
fi
: "${OPENAI_BASE_URL:?OPENAI_BASE_URL missing (root .env)}"
: "${OPENAI_API_KEY:?OPENAI_API_KEY missing (root .env)}"
MODEL="${MODEL:-openai/deepseek-v4.1-flash-scaleway}"
ATTEMPTS="${ATTEMPTS:-1}"; CONCURRENCY="${CONCURRENCY:-2}"
JOBS_DIR="${JOBS_DIR:-$HERE/jobs}"

TASKS_DIR="$("$HERE/fetch-tasks.sh" "$BENCH")"
mapfile -t NAMES < <(python3 "$HERE/subsets.py" "$BENCH" "$SUBSET")
INCLUDE=(); for n in "${NAMES[@]}"; do INCLUDE+=(-i "$n"); done

JOB_NAME="${JOB_NAME:-$BENCH-${AGENT##*:}-$SUBSET-$(date +%Y%m%d-%H%M%S)}"
export PYTHONPATH="$HERE${PYTHONPATH:+:$PYTHONPATH}"
set -x
harbor run -p "$TASKS_DIR" "${INCLUDE[@]}" \
  -a "$AGENT" --ak "model_api=openai-completions" \
  ${AGENT_TIMEOUT_MULT:+--agent-timeout-multiplier "$AGENT_TIMEOUT_MULT"} \
  -m "$MODEL" -k "$ATTEMPTS" -n "$CONCURRENCY" \
  -o "$JOBS_DIR" --job-name "$JOB_NAME" -y "$@"
