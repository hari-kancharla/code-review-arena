#!/usr/bin/env bash
# Full study: review, judge, scan, label sheet, numbers. Safe to re-run: finished reviews
# are kept by `inspect eval-set`.
set -euo pipefail
cd "$(dirname "$0")/.."
# Colima only shares $HOME with containers. With macOS's default TMPDIR (/var/folders) the
# hidden tests run against an empty mount and every review silently scores "not fixed".
export TMPDIR="${ARENA_TMPDIR:-$PWD/../tmp}"
mkdir -p "$TMPDIR"

REVIEWERS=("$@")
[ ${#REVIEWERS[@]} -gt 0 ] || { echo "usage: run.sh REVIEWER_MODEL..."; exit 1; }
JUDGE="${JUDGE:-${REVIEWERS[-1]}}"
export PYTHONPATH=.
export LOCAL_BASE_URL="${LOCAL_BASE_URL:-http://localhost:11434/v1}"
export LOCAL_API_KEY="${LOCAL_API_KEY:-unused}"

docker build -t arena-bench:1 -f Dockerfile.bench .
docker build -t realfix-pilot:2 ../realfix-benchmark/docker/realfix_pilot

for model in "${REVIEWERS[@]}"; do
  name="${model//[^A-Za-z0-9._-]/-}"
  inspect eval-set inspect_arena/task.py --model "openai-api/local/$model" \
    --temperature 0 --max-tokens 1500 --reasoning-effort none --max-samples 1 --retry-attempts 2 \
    --log-dir "logs/review/$name" --display plain
done

inspect eval-set inspect_arena/judge.py -T reviews="$PWD/logs/review" --model "openai-api/local/$JUDGE" \
  --reasoning-effort none --max-connections 1 --retry-attempts 2 --log-dir "logs/judge/$(date +%Y%m%d-%H%M)" \
  --display plain

scout scan inspect_arena/scanners.py -T "$PWD/logs/review" --model "openai-api/local/$JUDGE" \
  --reasoning-effort none --max-connections 1 --scans "$PWD/logs/scans" --display plain

python -m inspect_arena.label_sheet logs/review labels/label_these.html
python -m inspect_arena.analyze logs/review logs/judge --scans logs/scans | tee logs/results.md
