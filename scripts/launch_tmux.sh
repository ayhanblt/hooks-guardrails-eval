#!/usr/bin/env bash
set -euo pipefail

if [ $# -lt 1 ]; then
  echo "Usage: $0 <study_id> [extra evalcore run flags...]" >&2
  exit 1
fi

STUDY_ID="$1"
shift

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"

# Gate 0: strict environment pin check
uv run python experiment.py --verify-env

# Freeze study if not already frozen
LOCK_FILE="${ROOT_DIR}/artifacts/${STUDY_ID}/freeze.lock.json"
if [ ! -f "${LOCK_FILE}" ]; then
  uv run evalcore freeze --study "${STUDY_ID}"
fi

SESSION="hg-${STUDY_ID}"
LOG_DIR="${ROOT_DIR}/artifacts/${STUDY_ID}"
mkdir -p "${LOG_DIR}"
LOG_FILE="${LOG_DIR}/tmux.log"

if tmux has-session -t "${SESSION}" 2>/dev/null; then
  echo "[ERROR] tmux session '${SESSION}' is already running." >&2
  echo "Attach with: tmux attach -t ${SESSION}" >&2
  exit 1
fi

EXTRA_FLAGS=""
for arg in "$@"; do
  EXTRA_FLAGS="${EXTRA_FLAGS} $(printf '%q' "${arg}")"
done

CMD="cd $(printf '%q' "${ROOT_DIR}") && caffeinate -i uv run evalcore run --study $(printf '%q' "${STUDY_ID}") --auto-wait --retry-infra-errors --resume${EXTRA_FLAGS} 2>&1 | tee -a $(printf '%q' "${LOG_FILE}")"

tmux new-session -d -s "${SESSION}" "bash -lc $(printf '%q' "${CMD}")"

echo "[LAUNCHED] tmux session: ${SESSION}"
echo "  Attach : tmux attach -t ${SESSION}"
echo "  Logs   : tail -f ${LOG_FILE}"
echo "  Status : uv run evalcore status --study ${STUDY_ID}"
