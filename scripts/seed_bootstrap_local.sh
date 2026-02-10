#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SEED_AGENT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
SEED_EMAIL_DIR="${SEED_EMAIL_DIR:-$(cd "${SEED_AGENT_DIR}/../seed-email-service" && pwd)}"
SEEDOPS_DIR="${SEED_EMAIL_DIR}/mcp-server"
CODEX_HOME="${CODEX_HOME:-./.codex-seed-agent}"
CODEX_CONFIG="${CODEX_HOME}/config.toml"

if [[ "$(cd "$(dirname "${CODEX_HOME}")" && pwd)/$(basename "${CODEX_HOME}")" == "${HOME}/.codex" ]]; then
  echo "[bootstrap] ERROR: CODEX_HOME must be Seed-Agent dedicated; ~/.codex is forbidden" >&2
  exit 1
fi

LOG_DIR="${SEED_BOOTSTRAP_LOG_DIR:-${SEED_AGENT_DIR}/.run_logs}"
mkdir -p "${LOG_DIR}"

: "${SEED_MCP_TOKEN:?SEED_MCP_TOKEN is required}"
: "${SEED_AGENT_MCP_TOKEN:?SEED_AGENT_MCP_TOKEN is required}"

SEED_MCP_HOST="${SEED_MCP_HOST:-127.0.0.1}"
SEED_MCP_PORT="${SEED_MCP_PORT:-8000}"
SEED_MCP_PATH="${SEED_MCP_PATH:-/mcp}"
SEED_MCP_URL="${SEED_MCP_URL:-http://${SEED_MCP_HOST}:${SEED_MCP_PORT}${SEED_MCP_PATH}}"

SEED_AGENT_MCP_HOST="${SEED_AGENT_MCP_HOST:-127.0.0.1}"
SEED_AGENT_MCP_PORT="${SEED_AGENT_MCP_PORT:-8100}"
SEED_AGENT_MCP_PATH="${SEED_AGENT_MCP_PATH:-/mcp}"
SEED_AGENT_MCP_PUBLIC_URL="${SEED_AGENT_MCP_PUBLIC_URL:-http://${SEED_AGENT_MCP_HOST}:${SEED_AGENT_MCP_PORT}}"

echo "[bootstrap] Starting SeedOps MCP at ${SEED_MCP_URL}"
(
  cd "${SEEDOPS_DIR}"
  FASTMCP_HOST="${SEED_MCP_HOST}" \
  FASTMCP_PORT="${SEED_MCP_PORT}" \
  FASTMCP_STREAMABLE_HTTP_PATH="${SEED_MCP_PATH}" \
  SEED_MCP_TOKEN="${SEED_MCP_TOKEN}" \
  SEED_MCP_PUBLIC_URL="http://${SEED_MCP_HOST}:${SEED_MCP_PORT}" \
  python serve_http.py >"${LOG_DIR}/seedops.log" 2>&1 &
  echo $! >"${LOG_DIR}/seedops.pid"
)

sleep 1

echo "[bootstrap] Starting SeedAgent MCP at http://${SEED_AGENT_MCP_HOST}:${SEED_AGENT_MCP_PORT}${SEED_AGENT_MCP_PATH}"
(
  cd "${SEED_AGENT_DIR}"
  SEED_AGENT_MCP_TOKEN="${SEED_AGENT_MCP_TOKEN}" \
  SEED_AGENT_MCP_HOST="${SEED_AGENT_MCP_HOST}" \
  SEED_AGENT_MCP_PORT="${SEED_AGENT_MCP_PORT}" \
  SEED_AGENT_MCP_PATH="${SEED_AGENT_MCP_PATH}" \
  SEED_AGENT_MCP_PUBLIC_URL="${SEED_AGENT_MCP_PUBLIC_URL}" \
  SEED_MCP_CLIENT_MODE="http" \
  SEED_MCP_URL="${SEED_MCP_URL}" \
  SEED_MCP_TOKEN="${SEED_MCP_TOKEN}" \
  python serve_seedagent_http.py >"${LOG_DIR}/seedagent.log" 2>&1 &
  echo $! >"${LOG_DIR}/seedagent.pid"
)

echo "[bootstrap] Started. PIDs:"
echo "  SeedOps:  $(cat "${LOG_DIR}/seedops.pid")"
echo "  SeedAgent: $(cat "${LOG_DIR}/seedagent.pid")"

mkdir -p "${CODEX_HOME}"
python "${SEED_AGENT_DIR}/scripts/render_codex_seed_config.py" \
  --seedagent-url "http://${SEED_AGENT_MCP_HOST}:${SEED_AGENT_MCP_PORT}${SEED_AGENT_MCP_PATH}" \
  --seedops-url "${SEED_MCP_URL}" \
  --write-codex-home \
  --codex-home "${CODEX_HOME}" >/dev/null
echo
echo "[bootstrap] Health checks:"
echo "  curl -i ${SEED_MCP_URL}"
echo "  curl -i http://${SEED_AGENT_MCP_HOST}:${SEED_AGENT_MCP_PORT}${SEED_AGENT_MCP_PATH}"
echo
echo "[bootstrap] Seed-Agent dedicated Codex config:"
echo "  export CODEX_HOME=${CODEX_HOME}"
echo "  cat ${CODEX_CONFIG}"
echo "  # default profile: seed_codex_ops"
echo "  # global ~/.codex is intentionally NOT used"
echo
echo "[bootstrap] Logs:"
echo "  tail -f ${LOG_DIR}/seedops.log"
echo "  tail -f ${LOG_DIR}/seedagent.log"
