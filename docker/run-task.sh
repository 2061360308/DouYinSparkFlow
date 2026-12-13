#!/bin/bash
set -euo pipefail

# 每次执行前重新生成 env/cron，确保网页保存 .env 后无需重启容器
/app/docker/apply-config.sh || true
source /etc/douyin-spark-flow.env

echo "[docker] $(date '+%Y-%m-%d %H:%M:%S') start scheduled task"
if [[ -n "${CRON_SECOND:-}" && "${CRON_SECOND}" != "0" ]]; then
  sleep "${CRON_SECOND}"
fi
cd /app

set +e
python main.py task
code=$?
set -e

data_dir="${APP_DATA_DIR:-/app/data}"
mkdir -p "$data_dir/logs"
python - "$data_dir/logs/run-history.json" "$(date '+%Y-%m-%d')" "$(date '+%Y-%m-%d %H:%M:%S')" "$code" <<'PY'
import json
import sys

path, day, now, code = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
try:
    with open(path, encoding='utf-8') as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        data = {}
except Exception:
    data = {}
data[day] = {"success": code == 0, "last_at": now, "last_exit_code": code}
with open(path, 'w', encoding='utf-8') as fh:
    json.dump(data, fh, ensure_ascii=False, indent=2)
PY

echo "[docker] $(date '+%Y-%m-%d %H:%M:%S') scheduled task finished (exit=$code)"
exit "$code"
