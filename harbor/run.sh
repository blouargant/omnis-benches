#!/usr/bin/env bash
# Run omnis under Harbor on Terminal-Bench 2.1 / DeepSWE v1.1, Harness
# Leaderboard style (pinned task commits, same model for every agent, k attempts).
#
#   ./run.sh <tb|tb4|deepswe|gaia|dabstep> <full|lean|full-noreview|general|knowledge|advised> [subset] [extra harbor args...]
#
# subset: smoke (the leaderboard's 3-task smoke subset, default) | pilot |
#         full | a comma list of task names.
# Knobs (env): MODEL (default openai/deepseek-v4.1-flash-scaleway),
#   IN_PRICE / OUT_PRICE / CACHE_PRICE ($/M), CONTEXT_LENGTH, ATTEMPTS (k, default 1),
#   CONCURRENCY (default 2), OMNIS_REPO / OMNIS_REF (omnis build), JOBS_DIR, JOB_NAME,
#   TIERED=1 (shipped model tiers, priced per agent; -m is then only the label),
#   SHAPE=<squad-bench/shapes.json arm> (squad-shape overlay in the user layer),
#   PROMPT=<make_sysconf.PROMPT_ARMS arm> (concise / explore / batch: prompt_overrides.json),
#   STOP_JUDGE=1 (OMNIS_STOP_JUDGE: a judge model decides unattended early stops),
#   JUDGE_MODEL=<model id> JUDGE_PRICES=IN,OUT[,CACHE] (the judge's catalogue entry; default
#   16384 output cap) — PROMPT=stops names the four early-stop endings in the contract,
#   JUDGE_URL=<base url> JUDGE_KEY_VAR=<env var name> (judge on another endpoint than PROVIDER_URL),
#   COMPACT_WINDOW=<tokens> (models.json auto_compact_window: compact earlier),
#   TIME_NOTES=false (no time-left notes to omnis, ablation),
#   TIME_SIGNAL=continuous (OMNIS_TIME_SIGNAL: elapsed time on every model call, idea 4),
#   PROVIDER_URL=<base url> PROVIDER_KEY_VAR=<env var name> (another endpoint, e.g. Verda),
#   AGENT_TIMEOUT_MULT=<f> (scales the tasks' agent time limit, for Harbor and omnis;
#   TB4 gives 8 h per task).
# Credentials: OPENAI_BASE_URL / OPENAI_API_KEY from the repo-root .env (single
# mechanism, see ../CLAUDE.md).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
BENCH="${1:?usage: run.sh <tb|tb4|deepswe|gaia|dabstep> <full|lean|full-noreview|general|knowledge|advised> [subset] [harbor args...]}"
VARIANT="${2:?variant full|lean|full-noreview|general|knowledge|advised}"
SUBSET="${3:-smoke}"
shift $(( $# >= 3 ? 3 : $# ))

[[ -f "$ROOT/.env" ]] && { set -a; . "$ROOT/.env"; set +a; }
# Stop judge on its own endpoint (resolved BEFORE PROVIDER_URL overwrites OPENAI_*):
# JUDGE_URL + the NAME of the env var holding its key (JUDGE_KEY_VAR); both default to
# the gateway's OPENAI_BASE_URL / OPENAI_API_KEY as they are now. Own provider when
# JUDGE_MODEL is set and JUDGE_URL or PROVIDER_URL is.
JUDGE_OWN=""
if [[ -n "${JUDGE_MODEL:-}" && ( -n "${JUDGE_URL:-}" || -n "${PROVIDER_URL:-}" ) ]]; then
  export JUDGE_BASE_URL="${JUDGE_URL:-${OPENAI_BASE_URL:?OPENAI_BASE_URL missing for the judge}}"
  if [[ -n "${JUDGE_KEY_VAR:-}" ]]; then export JUDGE_API_KEY="${!JUDGE_KEY_VAR:?JUDGE_KEY_VAR must name a set env var}"
  else export JUDGE_API_KEY="${OPENAI_API_KEY:?OPENAI_API_KEY missing for the judge}"; fi
  JUDGE_OWN=1
fi
# Variant advised (DeepSeek leader + Sonnet advisors): the Sonnet entry reads the
# gateway from ADVISOR_BASE_URL / ADVISOR_API_KEY, taken from OPENAI_* BEFORE
# PROVIDER_URL overwrites them. ADVISORS=none|full|advice, LEADER=deepseek|sonnet.
if [[ "$VARIANT" == advised ]]; then
  export ADVISOR_BASE_URL="${OPENAI_BASE_URL:?OPENAI_BASE_URL missing for the advisors}"
  export ADVISOR_API_KEY="${OPENAI_API_KEY:?OPENAI_API_KEY missing for the advisors}"
  ADVISORS="${ADVISORS:-none}"; LEADER="${LEADER:-deepseek}"
fi
# Another OpenAI-compatible provider (e.g. Verda): PROVIDER_URL + the NAME of the
# env var holding its key (PROVIDER_KEY_VAR=VERDA_KEY), so the key stays off argv.
if [[ -n "${PROVIDER_URL:-}" ]]; then
  export OPENAI_BASE_URL="$PROVIDER_URL"
  export OPENAI_API_KEY="${!PROVIDER_KEY_VAR:?PROVIDER_KEY_VAR must name a set env var}"
fi
: "${OPENAI_BASE_URL:?OPENAI_BASE_URL missing (root .env)}"
: "${OPENAI_API_KEY:?OPENAI_API_KEY missing (root .env)}"
MODEL="${MODEL:-openai/deepseek-v4.1-flash-scaleway}"
IN_PRICE="${IN_PRICE:-0.63}"; OUT_PRICE="${OUT_PRICE:-1.89}"; CACHE_PRICE="${CACHE_PRICE:-0.126}"
CONTEXT_LENGTH="${CONTEXT_LENGTH:-229376}"
ATTEMPTS="${ATTEMPTS:-1}"; CONCURRENCY="${CONCURRENCY:-2}"
JOBS_DIR="${JOBS_DIR:-$HERE/jobs}"
CACHE="${OMNIS_HARBOR_CACHE:-$HOME/.cache/omnis-benches/harbor}"

command -v harbor >/dev/null || { echo "harbor not found: uv tool install 'harbor==0.24.0'" >&2; exit 2; }
docker compose version >/dev/null 2>&1 || { echo "docker compose (v2 plugin) is required by Harbor's docker environment" >&2; exit 2; }

TASKS_DIR="$("$HERE/fetch-tasks.sh" "$BENCH")"
mapfile -t NAMES < <(python3 "$HERE/subsets.py" "$BENCH" "$SUBSET")
INCLUDE=(); for n in "${NAMES[@]}"; do INCLUDE+=(-i "$n"); done

NET=()
if [[ "$BENCH" == deepswe ]]; then
  # DeepSWE's agent phase is no-network; let only the model gateway through
  # (the leaderboard does the same: offline except the inference route).
  HOST="$(python3 -c 'import sys,urllib.parse as u;print(u.urlparse(sys.argv[1]).hostname)' "$OPENAI_BASE_URL")"
  NET=(--allow-agent-host "$HOST")
  "$HERE/prebuild-sidecar.sh"   # the allowlist sidecar; no-op when buildx exists
fi

JOB_NAME="${JOB_NAME:-$BENCH-$VARIANT${ADVISORS:+-adv$ADVISORS-$LEADER}${RESUME:+-resume}${SHAPE:+-$SHAPE}${PROMPT:+-$PROMPT}${STOP_JUDGE:+-judge}${COMPACT_WINDOW:+-cw$COMPACT_WINDOW}${TIME_SIGNAL:+-ts$TIME_SIGNAL}${TIERED:+-tiered}-$SUBSET-$(date +%Y%m%d-%H%M%S)}"
export PYTHONPATH="$HERE${PYTHONPATH:+:$PYTHONPATH}" OMNIS_HARBOR_CACHE="$CACHE"
set -x
harbor run -p "$TASKS_DIR" "${INCLUDE[@]}" \
  -a omnis_harbor.agent:OmnisAgent \
  --ak "variant=$VARIANT" --ak "in_price=$IN_PRICE" --ak "out_price=$OUT_PRICE" \
  --ak "cache_price=$CACHE_PRICE" --ak "context_length=$CONTEXT_LENGTH" \
  ${AGENT_TIMEOUT_MULT:+--agent-timeout-multiplier "$AGENT_TIMEOUT_MULT" --ak "timeout_multiplier=$AGENT_TIMEOUT_MULT"} \
  ${ADVISORS:+--ak "advisors=$ADVISORS" --ak "leader_model=$LEADER"} ${RESUME:+--ak "force_resume=true"} ${TIERED:+--ak "tiered=true"} ${SHAPE:+--ak "shape=$SHAPE"} ${PROMPT:+--ak "prompt_arm=$PROMPT"} \
  ${STOP_JUDGE:+--ak "stop_judge=true"} ${JUDGE_MODEL:+--ak "judge_model=$JUDGE_MODEL"} ${JUDGE_PRICES:+--ak "judge_prices=$JUDGE_PRICES"} ${JUDGE_OWN:+--ak "judge_own_provider=true"} \
  ${TIME_NOTES:+--ak "time_notes=$TIME_NOTES"} ${TIME_SIGNAL:+--ak "time_signal=$TIME_SIGNAL"} ${COMPACT_WINDOW:+--ak "auto_compact_window=$COMPACT_WINDOW"} \
  ${OMNIS_REF:+--ak "omnis_ref=$OMNIS_REF"} ${OMNIS_REPO:+--ak "omnis_repo=$OMNIS_REPO"} \
  -m "$MODEL" -k "$ATTEMPTS" -n "$CONCURRENCY" "${NET[@]}" \
  -o "$JOBS_DIR" --job-name "$JOB_NAME" -y "$@"
set +x
python3 "$HERE/summarize.py" "$JOBS_DIR/$JOB_NAME"
