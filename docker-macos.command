#!/bin/bash
# Finder 双击或 bash docker-macos.command [start|tunnel|stop|status|logs|settings|check]
set -euo pipefail
umask 077
cd "$(dirname "$0")"
export PATH="$HOME/.docker/bin:/Applications/Docker.app/Contents/Resources/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
[[ $(uname -s) == Darwin ]] || { echo "此启动器用于 macOS Docker Desktop" >&2; exit 1; }
action=${1:-start}
case "$action" in
  start|tunnel|status|stop|logs|check|settings) ;;
  *) echo "可选 start / tunnel / status / stop / logs / check / settings" >&2; exit 2 ;;
esac

# Apple 芯片上的 Rosetta 终端也应使用 arm64 Linux 容器。
if [[ $(sysctl -n hw.optional.arm64 2>/dev/null || true) == 1 || $(uname -m) == arm64 ]]; then
  export SPARK_PLATFORM=linux/arm64
elif [[ $(uname -m) == x86_64 ]]; then
  export SPARK_PLATFORM=linux/amd64
else
  echo "无法识别 Mac 架构" >&2; exit 1
fi
export SPARK_HOME="$HOME/Library/Application Support/DouyinSparkFlow-Docker"
SPARK_VERSION=$(tr -d '[:space:]' < VERSION)
export SPARK_VERSION
mkdir -p "$SPARK_HOME/config" "$SPARK_HOME/data"
settings="$SPARK_HOME/docker.env"
if [[ ! -e "$settings" ]]; then
  token=$(openssl rand -hex 24)
  tunnel_token=$(openssl rand -hex 24)
  (set -C; cat > "$settings" <<EOF
SPARK_CONSOLE_USER=admin
SPARK_CONSOLE_TOKEN=$token
SPARK_CONSOLE_PORT=18080
SPARK_GOST_TOKEN=$tunnel_token
SPARK_GOST_PORT=19000
EOF
  )
fi
if [[ ! -e "$SPARK_HOME/config/.env" ]]; then
  (set -C; printf 'TZ=Asia/Shanghai\nCRON_HOUR=9\nCRON_MINUTE=0\nCRON_SECOND=0\n' > "$SPARK_HOME/config/.env")
fi
if [[ $action == settings ]]; then
  open -t "$settings"
  exit
fi
command -v docker >/dev/null || { echo "请安装 Docker Desktop for Mac 后重试 https://docs.docker.com/desktop/setup/install/mac-install/" >&2; exit 1; }
# 固定本地上下文，避免用户当前 CLI 指向远端主机。check 仅解析配置。
unset DOCKER_HOST DOCKER_CONTEXT COMPOSE_PROFILES SPARK_CONSOLE_TOKEN SPARK_GOST_TOKEN
unset SPARK_CONSOLE_USER SPARK_CONSOLE_PORT SPARK_GOST_PORT
compose=(docker compose --project-name douyinsparkflow-macos --env-file "$settings" -f compose.macos.yml)
if [[ $action == check ]]; then
  "${compose[@]}" --profile tunnel config --quiet
  echo "Compose 配置有效 $SPARK_PLATFORM"
  exit
fi
endpoint=$(docker context inspect desktop-linux --format '{{.Endpoints.docker.Host}}' 2>/dev/null || true)
if [[ $endpoint != unix://* ]] || ! docker --context desktop-linux info >/dev/null 2>&1; then
  echo "请先启动本机 Docker Desktop，等待引擎就绪后重试。" >&2
  exit 1
fi
export DOCKER_CONTEXT=desktop-linux
case "$action" in
  stop) "${compose[@]}" --profile tunnel down ;;
  status) "${compose[@]}" --profile tunnel ps -a ;;
  logs) "${compose[@]}" logs --tail=100 douyin-spark-flow ;;
  start|tunnel)
    if [[ $action == tunnel ]]; then
      compose+=(--profile tunnel)
    else
      # 默认运行不保留上次显式开启的本地隧道。
      "${compose[@]}" --profile tunnel stop gost
    fi
    echo "正在构建 $SPARK_PLATFORM 并启动本机服务，首次构建需要联网。"
    "${compose[@]}" up --build -d --wait --wait-timeout 120
    url="http://$("${compose[@]}" port douyin-spark-flow 8080)"
    echo "控制台 $url"
    echo "查看登录信息请打开 $settings（请勿分享）"
    if [[ $action == tunnel ]]; then
      echo "本地隧道 ws://$("${compose[@]}" port gost 9000)?path=/ws，用户 spark，密码见 SPARK_GOST_TOKEN。"
    fi
    open -R "$settings"
    open "$url"
    ;;
esac
