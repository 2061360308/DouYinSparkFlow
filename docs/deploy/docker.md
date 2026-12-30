# Docker 部署

在个人服务器、NAS 或任何支持 Docker 的设备上部署。适用于能力强熟悉Docker的用户。

## 1. 准备

1. 安装 Docker 和 Docker Compose
2. 用 发行的app 生成 `.env`（见 [DouyinSparkFlow 发行包使用](deploy/release.md)）。

## 2. 两个容器

项目用 docker-compose.yml 一次启动两个容器 【[下载 Compose 模板`docker-compose.yml`](https://github.com/2061360308/DouYinSparkFlow/blob/main/docker-compose.yml)】：

| 容器 | 作用 |
| --- | --- |
| `douyin-spark-flow` | 任务执行器，容器内 cron 到点跑续火花 |
| `gost` | 配套代理，给本地 app 抓 Cookie 时借道 |

### 关于 `douyin-spark-flow` 容器镜像

默认发布地址为：`ghcr.io/2061360308/douyinsparkflow:<tag>`

`<latest>`、`<sha>`、`<version>`、`<release-version>`均合法，例如：
- ghcr.io/2061360308/douyinsparkflow:latest
- ghcr.io/2061360308/douyinsparkflow:sha-a21b9bc
- ghcr.io/2061360308/douyinsparkflow:3.3.3
- ghcr.io/2061360308/douyinsparkflow:release-v3.3.3

镜像支持 manifest list / OCI index，docker pull 时按主机架构(arm与x64)自动选择。
>**国内拉取加速**
>1. 提供 阿里云 ACR加速镜像地址 crpi-yagm0mg4gyj902wq.cn-hangzhou.personal.cr.aliyuncs.com/oilu/douyinsparkflow:`<tag>`
>2. ACR 上镜像tag：“latest”指向最新push的构建，可能不稳定，建议改用具体版本号,例如：`crpi-yagm0mg4gyj902wq.cn-hangzhou.personal.cr.aliyuncs.com/oilu/douyinsparkflow:3.3.3`
>3. ACR 上不支持arm架构，需要arm架构请使用GHCR

### 关于 `Gost` 容器镜像

Gost官方镜像为；`gogost/gost:3.3.0`

国内加速可选：`crpi-yagm0mg4gyj902wq.cn-hangzhou.personal.cr.aliyuncs.com/oilu/gost:latest`

### Web 控制台

容器会同时启动一个 HTTP 控制台（与 cron 常驻），复用桌面 app 的界面：

- 访问：`http://<宿主机>:8080`（可用 `CONSOLE_PORT` 修改）
- 登录：使用网页表单，用户名为 `CONSOLE_USER`（默认 `admin`），密码为 `CONSOLE_TOKEN`（必填）。升级后可沿用原有配置。
- 自动填充：在 Bitwarden 中保存控制台的实际访问地址、用户名和密码，打开该地址后选择对应的登录项。
- 会话：登录后 12 小时到期，重启控制台也会使会话失效。点击右上角「退出登录」可立即注销当前会话，不影响后台定时任务。脚本仍可向 API 显式发送 Basic 凭据。
- 功能：配置修改、账号登录（headless 截图 + 鼠标/键盘转发）、拉取会话、日志查看、AI 陪聊、手动/定时任务
- 数据持久化：`profiles/`、`profiles.json`、`local.json`、`logs/` 都在 `APP_DATA_DIR=/app/data`，对应 `./config/data`
- 修改 `.env` / 执行时间后保存，会自动重新生成容器 cron

> 控制台能看到账号 Cookie 和任务控制权，务必设置足够强的 `CONSOLE_TOKEN`，不要裸暴露公网；建议放在 HTTPS 反代之后。反向代理需保留外部 Host（含非默认端口）和 Origin，并设置 `X-Forwarded-Proto: https`。若代理额外启用了 Basic 认证，浏览器仍会弹出代理的登录框。

## 3. 准备配置目录

```bash
mkdir -p ./config ./config/data ./logs
```

Compose 挂载整个配置目录，以便保存时原子替换文件。默认路径不变。原先自定义了 CONFIG_ENV_FILE 的部署请改用 CONFIG_ENV_DIR 指定专用目录，文件名固定为 .env。请勿挂载包含其他敏感文件的目录。

把 app 生成的 `.env` 放到 `./config/.env`，并设置控制台密码：

```bash
export CONSOLE_TOKEN='换成一个足够长的随机串'
```

## 4. 启动

```bash
docker compose up -d --build
```

## 5. 常用命令

```bash
docker compose logs -f      # 看日志
docker compose down         # 停止
docker compose restart      # 重启（改配置后）
```

## 6. 给 app 配配套代理

本地 app 抓 Cookie 时，需要走服务器上的 gost 容器，让出口 IP 与任务一致。在 app 的「工具配置」页签填：

| 项 | 值 |
| --- | --- |
| 隧道地址 | `ws://<服务器公网IP>:9000?path=/ws` |
| 隧道账号 | 与 `docker-compose.yml` 里 gost 命令的账号一致（默认 `gostuser`） |
| 隧道密码 | 与 `docker-compose.yml` 里 gost 命令的密码一致（默认 `gostpassword`） |

> 端口别省 —— app 不会给 `ws://` 补默认端口。

## 7. 安全提醒

- `docker-compose.yml` 里 gost 命令的密码要设成足够长的随机串
- 建议在云服务器安全组里限制 9000 端口的来源 IP（只放你本机出口）
- 想要加密，把 gost 换成 `http+wss://` 并挂载证书，本地地址相应改成 `wss://`
