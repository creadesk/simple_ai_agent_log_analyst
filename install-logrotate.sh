#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "Bitte mit sudo ausführen: sudo $0" >&2
  exit 1
fi

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
LOG_DIR="${PROJECT_DIR}/logs"
CONFIG_PATH="/etc/logrotate.d/it-log-analyst"

install -d -m 0755 "${LOG_DIR}"
cat > "${CONFIG_PATH}" <<EOF
${LOG_DIR}/gunicorn-access.log ${LOG_DIR}/gunicorn-error.log ${LOG_DIR}/celery.log {
    daily
    maxsize 20M
    rotate 14
    compress
    delaycompress
    missingok
    notifempty
    copytruncate
}
EOF
chmod 0644 "${CONFIG_PATH}"
echo "Logrotate-Regel installiert: ${CONFIG_PATH}"
echo "Rotation: täglich oder ab 20 MiB, 14 Archive, komprimiert."
