# DouYin Spark Flow

![cover](docs/images/cover.png)

![Python](https://img.shields.io/badge/Python-3.8%2B-blue?logo=python)
![Playwright](https://img.shields.io/badge/Playwright-%E2%9C%94-green?logo=playwright)
![chrome-headless-shell](https://img.shields.io/badge/chrome--headless--shell-%E2%9C%94-brightgreen?logo=googlechrome)

## 贡献者

感谢所有为本项目做出贡献的开发者：

[![contributors](https://contrib.rocks/image?repo=2061360308/DouYinSparkFlow)](https://github.com/2061360308/DouYinSparkFlow/graphs/contributors)

## 📌 项目介绍

**抖音火花自动续火脚本**一款轻量实用的抖音互动脚本，可自动为你和抖音好友续火花，无需手动操作。

**工作原理**：使用`CloakBrowse`（基于PlayWright）自动化操作[抖音聊天网页版](https://www.douyin.com/chat)，进行定时发送抖音消息来续火花

![界面展示](docs/images/任务配置界面.png)

![界面展示](docs/images/消息模板界面.png)

✅ 支持 可视化应用，操作简单方便

✅ 支持 Docker 部署

✅ 可安装在挂机宝长期托管，也可安装到个人日常电脑日常开机静默执行

✅ 支持文本、动态表情、图片，视频四种消息类型，同时加入一言、天气、热点新闻、emoji表情拓展文本内容丰富度

### 特性/优势

| 特性/优势 | 说明 |
| --- | --- |
| 🖥 **可视化应用** | 提供Windows/Linux平台可执行程序，下载直接使用（小白友好） |
| 🐳 **可选Docker 一键部署** | 提供Docker镜像与Compose配置文件，自带密码保护的网页：改好友、改消息、换 Cookie、看日志、点按钮跑任务，不用碰命令行 |
| 👥 **多用户** | 同时批量支持多个账户，统一管理账号配置与续火花任务 |
| 🎯 **多目标** | 一个账户支持多个续火花目标，且可通过筛选条件为不同目标匹配不同消息 |
| 🧪 **可视化消息模板编辑** | 在网页中拖拽编辑消息块并预览聊天效果，支持图文、视频、表情和函数插入，可配置条件筛选并一键测试发送 |
| 🎬 **按类型转发热门视频** | 视频池来自**你自己点过赞的「我的喜欢」+ 抖音热点榜**，按类型随机挑：美食介绍 / 旅游攻略 / 宠物猫狗 / 拍照相关 / 我的喜欢；每类的关键词在网页里可自己加减 |
| 😄 **动态表情** | 支持插入并发送抖音原生动态表情，按名称与分类匹配，增强聊天活人感 |
| 📰 **热点新闻** | 接入 UAPI 热榜接口，支持 50 个平台多选，可在模板中按平台获取实时热点标题 |
| 💬 **一言支持** | 通过 `hitokoto()` 函数随机获取一言，支持按类型筛选和自定义超时，丰富消息内容 |
| 🌦️ **每日天气** | 通过 `weather(city="北京")` 查询指定城市的当前天气与当日温度范围，支持超时设置 |
| 🤖 **AI 陪聊** | 基于 DeepSeek / OpenAI 兼容接口，可对选定好友和群聊的新消息生成自然回复，支持角色提示词、上下文轮数、回复冷却与字数限制 |
| 🧩 **高度自由的消息模板** | 基于 Jinja2 语法，可使用变量、条件判断、循环及函数自由组合文本、图片、视频、表情和话题素材 |
| 🛡️ **CloakBrowser 自动化环境** | 使用 CloakBrowser（基于 Playwright）提供稳定的自动化操作环境，降低被判别为机器的风险 |

## 🚀 使用方法

保姆级教程见 [项目文档-https://oilu.cn/DouYinSparkFlow](https://oilu.cn/DouYinSparkFlow)

## 📢交流讨论

已开放讨论区，有疑问或展示相关成果，发布话题需求的可以加入讨论

[跳转讨论区](https://github.com/2061360308/DouYinSparkFlow/discussions)

此外创建了一个QQ群，用于收集反馈信息，交流讨论，[点此加入](https://qun.qq.com/universal-share/share?ac=1&authKey=r6QyQAfAdjDnardyxro5kycsnF%2BdsLBTGUPWh7gFxqutzbbVF2shbgmqNJyCRdbZ&busi_data=eyJncm91cENvZGUiOiIxMDkxNjUxNDYyIiwidG9rZW4iOiJPdlB6dDU2Y2RxMzZ3L2ZWU01LNWtxM0ZWSW56QzlpSmZ5dnZVYWI3dzJWY2hVQmROeHZHN3QwdEpvUGJsc0JnIiwidWluIjoiMjA2MTM2MDMwOCJ9&data=L-_Gkg2cVrzDBW6FWJnD31g0RDbq67_YR0WK17hkRrMetritPsn3gvtBMXpTmY8Y8UZDlwY9qz5liHbbG3YDlg&svctype=4&tempid=h5_group_info
)

## ⭐Star 趋势

[![Star History Chart](https://api.star-history.com/svg?repos=2061360308/DouYinSparkFlow&type=Date)](https://www.star-history.com/#2061360308/DouYinSparkFlow&Date)

## ⚠️ 免责声明

1. 本项目为**开源学习用途**，仅用于技术研究和个人自用，严禁用于商业用途、恶意刷量或违反抖音平台规则的行为。
2. 使用本脚本产生的一切风险（包括但不限于抖音账号限流、封禁、处罚等）均由使用者自行承担，项目开发者不承担任何责任。
3. 本项目仅调用公开的接口/模拟人工操作，不涉及破解、入侵抖音系统，使用者需遵守《抖音用户服务协议》及相关法律法规。
4. 请合理控制脚本运行频率，避免给抖音平台服务器造成压力，建议仅用于个人少量好友的火花维系。
5. 若你使用本项目即表示已阅读并同意本免责声明，如不同意请立即停止使用。

## 📄 开源协议

本项目基于 MIT 协议开源，你可以自由使用、修改和分发本项目代码，详见 [LICENSE](LICENSE) 文件。
