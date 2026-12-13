#!/bin/bash
set -euo pipefail

CONFIG_ENV_PATH="/app/.env"
LOCK_FILE="/tmp/douyin-spark-flow-config.lock"

# cron 子进程不会继承 docker ENV；显式写入 env 文件，保证任务和日志都落在数据卷
export APP_DATA_DIR="${APP_DATA_DIR:-/app/data}"

if [[ ! -f "$CONFIG_ENV_PATH" ]]; then
  echo "Config file not found: $CONFIG_ENV_PATH" >&2
  exit 1
fi

# entrypoint / run-task / 网页保存可能同时触发 apply-config，串行化避免并发写
exec 9>"$LOCK_FILE"
if ! flock -w 10 9; then
  echo "apply-config: 等待配置锁超时（10s）" >&2
  exit 1
fi

# 把进程环境 + /app/.env 合并成 cron 可直接 source 的文件，避免 .env 里的
# 换行/引号被 shell 误解析。env 文件用临时文件 + os.replace 原子替换。
python - <<'PY'
import os
import shlex
import tempfile
from dotenv import dotenv_values

config_env_path = "/app/.env"
file_vars = {k: v for k, v in dotenv_values(config_env_path).items() if v is not None}
# 控制台凭据不写进 cron 环境，避免无关进程拿到密码
merged_vars = {k: v for k, v in os.environ.items() if not k.startswith("CONSOLE_")}
merged_vars.update(file_vars)

target = "/etc/douyin-spark-flow.env"
fd, tmp = tempfile.mkstemp(prefix=".douyin-spark-flow.env.", dir="/etc")
try:
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        for key, value in merged_vars.items():
            f.write(f"export {key}={shlex.quote(value)}\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, target)
finally:
    if os.path.exists(tmp):
        os.remove(tmp)

with open('/tmp/douyin-spark-flow.cron', 'w', encoding='utf-8') as f:
    f.write(file_vars.get('CRON_SCHEDULE', os.environ.get('CRON_SCHEDULE', '')))

with open('/tmp/douyin-spark-flow.tz', 'w', encoding='utf-8') as f:
    f.write(file_vars.get('TZ', os.environ.get('TZ', 'UTC')))
PY

CRON_HOUR="$(python - <<'PY'
from dotenv import dotenv_values
values = dotenv_values('/app/.env')
print(values.get('CRON_HOUR', '9'))
PY
)"
CRON_MINUTE="$(python - <<'PY'
from dotenv import dotenv_values
values = dotenv_values('/app/.env')
print(values.get('CRON_MINUTE', '0'))
PY
)"
CRON_SECOND="$(python - <<'PY'
from dotenv import dotenv_values
values = dotenv_values('/app/.env')
print(values.get('CRON_SECOND', '0'))
PY
)"
TZ="$(cat /tmp/douyin-spark-flow.tz)"
export TZ

if [[ -z "$CRON_HOUR" || -z "$CRON_MINUTE" || -z "$CRON_SECOND" ]]; then
  echo "CRON_HOUR, CRON_MINUTE and CRON_SECOND are required." >&2
  exit 1
fi

CRON_SCHEDULE="${CRON_MINUTE} ${CRON_HOUR} * * *"

cron_tmp="$(mktemp /etc/cron.d/.douyin-spark-flow.XXXXXX)"
trap 'rm -f "$cron_tmp"' EXIT
cat > "$cron_tmp" <<EOF
SHELL=/bin/bash
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
CRON_TZ=${TZ:-UTC}
${CRON_SCHEDULE} root /app/docker/run-task.sh >> /proc/1/fd/1 2>> /proc/1/fd/2
EOF
chmod 0644 "$cron_tmp"
mv -f "$cron_tmp" /etc/cron.d/douyin-spark-flow
trap - EXIT

echo "[docker] timezone: ${TZ:-UTC}"
echo "[docker] cron schedule: ${CRON_SCHEDULE} (+${CRON_SECOND}s)"

# 已经跑起来的 cron 重读 /etc/cron.d（部署/网页保存配置后生效）
if pgrep -x cron >/dev/null 2>&1; then
  kill -HUP "$(pgrep -x cron | head -n 1)" 2>/dev/null || true
fi
