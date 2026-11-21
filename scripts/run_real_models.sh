#!/usr/bin/env bash
# Run real AI reviewers on the audit pack through the existing OpenAI-compatible
# reviewer path (`arena run --reviewer openai:<base_url> --model <model>`), then
# regenerate the audit report.
#
#   scripts/run_real_models.sh --list-models
#   scripts/run_real_models.sh <model> [<model> ...]
#
# Defaults to Google's Gemini API through its OpenAI-compatible endpoint. Model
# names are never assumed: every requested model must appear in the endpoint's
# live /models listing for this key, so pick one from --list-models.
#
# The key is read from GEMINI_API_KEY in the repo-root .env (gitignored) and
# passed on only as ARENA_HTTP_API_KEY -- the variable arena/reviewers/http.py
# reads -- in the environment of the processes that call the API. It is never
# printed, never placed on a command line and never written to a file.
set -euo pipefail
# A caller's `bash -x` would otherwise trace the key as it is assigned below.
set +x

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${ARENA_ENV_FILE:-${ROOT}/.env}"
BASE_URL="${ARENA_REAL_BASE_URL:-https://generativelanguage.googleapis.com/v1beta/openai}"
REPORT_OUTPUT="${ARENA_AUDIT_REPORT_OUTPUT:-docs/reports/audit-v1-results.md}"
BENCHMARK_SET="benchmark_sets/audit_v1"
MAX_COST=2
MAX_WALL_SECONDS=3600
API_KEY=""

if [[ -z "${PYTHON:-}" ]]; then
  if [[ -x "${ROOT}/.venv/bin/python" ]]; then
    PYTHON="${ROOT}/.venv/bin/python"
  else
    PYTHON=python
  fi
fi

die() {
  echo "ERROR: $*" >&2
  exit 1
}

usage() {
  cat <<EOF
Usage: scripts/run_real_models.sh --list-models
       scripts/run_real_models.sh <model> [<model> ...]

Runs ${BENCHMARK_SET} in full mode against each model through
openai:${BASE_URL}, then regenerates the audit report.
EOF
}

# Read only the GEMINI_API_KEY line. The file is never sourced, so nothing in it
# is executed and no other variable enters this process.
load_api_key() {
  [[ -f "$ENV_FILE" ]] || die "${ENV_FILE} not found; it must define GEMINI_API_KEY"
  local line value="" found=0
  local assignment='^[[:space:]]*(export[[:space:]]+)?GEMINI_API_KEY[[:space:]]*=(.*)$'
  local printable='^[[:graph:]]+$'
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line%$'\r'}"
    if [[ "$line" =~ $assignment ]]; then
      value="${BASH_REMATCH[2]}"
      found=1
    fi
  done <"$ENV_FILE"
  [[ "$found" -eq 1 ]] || die "GEMINI_API_KEY is not defined in ${ENV_FILE}"
  value="${value#"${value%%[![:space:]]*}"}"
  value="${value%"${value##*[![:space:]]}"}"
  if [[ ${#value} -ge 2 ]]; then
    case "$value" in
      \"*\" | \'*\') value="${value:1:${#value}-2}" ;;
    esac
  fi
  [[ -n "$value" ]] || die "GEMINI_API_KEY in ${ENV_FILE} is empty"
  [[ "$value" =~ $printable ]] || die "GEMINI_API_KEY in ${ENV_FILE} is malformed"
  API_KEY="$value"
}

# Model ids the endpoint offers for this key, one per line.
list_models() {
  ARENA_HTTP_API_KEY="$API_KEY" "$PYTHON" - "$BASE_URL" <<'PY'
import os
import sys

import httpx

key = os.environ["ARENA_HTTP_API_KEY"]
url = sys.argv[1].rstrip("/") + "/models"
try:
    response = httpx.get(url, headers={"Authorization": f"Bearer {key}"}, timeout=30)
    response.raise_for_status()
    models = sorted(str(item["id"]) for item in response.json()["data"])
except httpx.HTTPStatusError as exc:
    body = exc.response.text[:512].replace(key, "<redacted>")
    sys.exit(f"ERROR: listing models failed with status {exc.response.status_code}: {body}")
except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
    detail = str(exc).replace(key, "<redacted>")
    sys.exit(f"ERROR: listing models failed: {type(exc).__name__}: {detail}")
print("\n".join(models))
PY
}

if [[ $# -lt 1 ]]; then
  usage >&2
  exit 2
fi
case "$1" in
  -h | --help)
    usage
    exit 0
    ;;
  --list-models)
    if [[ $# -ne 1 ]]; then
      usage >&2
      exit 2
    fi
    ;;
  -*)
    usage >&2
    exit 2
    ;;
esac

load_api_key
cd "$ROOT"
available="$(list_models)"

if [[ "$1" == "--list-models" ]]; then
  printf '%s\n' "$available"
  exit 0
fi

for model in "$@"; do
  # Gemini lists ids as models/<name> and accepts either form.
  grep -qxF -e "$model" -e "models/${model}" <<<"$available" ||
    die "model '${model}' is not offered by ${BASE_URL} for this key; see --list-models"
done

status=0
for model in "$@"; do
  echo "==> ${BENCHMARK_SET} via openai:${BASE_URL} --model ${model}"
  ARENA_HTTP_API_KEY="$API_KEY" "$PYTHON" -m arena run "$BENCHMARK_SET" \
    --reviewer "openai:${BASE_URL}" --model "$model" --mode full \
    --allow-local-execution --max-cost "$MAX_COST" --max-wall-seconds "$MAX_WALL_SECONDS" ||
    status=$?
done

"$PYTHON" -m arena audit-report "${ARENA_RUNS_DIR:-runs}" --output "$REPORT_OUTPUT" || status=$?
exit "$status"
