#!/bin/bash
set -euo pipefail

# 生成 cron/env（apply-config 同时供网页保存配置后的热重载使用）
/app/docker/apply-config.sh

TZ="$(cat /tmp/douyin-spark-flow.tz 2>/dev/null || echo UTC)"
export TZ

# web 控制台：与 cron 一起常驻；进程退出后自动重启
if [[ "${CONSOLE_ENABLED:-1}" = "1" ]]; then
  if [[ -z "${CONSOLE_TOKEN:-}" ]]; then
    echo "[console] CONSOLE_TOKEN 未设置，跳过 web 控制台" >&2
  else
    (
      while true; do
        status=0
        python /app/main.py console || status=$?
        echo "[console] exited (status=$status), restarting in 2s" >&2
        sleep 2
      done
    ) &
  fi
fi

echo "[docker] container started, waiting for scheduled runs"

exec cron -f
