<div align="center">

# 📚 寻书 · Book Finder Multi-Agent

**面向移动端的全渠道寻书与购借决策多智能体助手**  
*基于 LangGraph 多智能体编排 × 应用统计效用建模 × Agent Skills 架构 × 飞书长连接*

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-Multi--Agent-1C3C3C?style=flat-square)
![LLM](https://img.shields.io/badge/LLM-DeepSeek-4D6BFE?style=flat-square)
![Feishu](https://img.shields.io/badge/Feishu-WebSocket%20Bot-00D6B9?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-green?style=flat-square)

[产品简介](#-产品简介) · [核心功能全景](#-核心功能全景) · [多智能体架构](#-多智能体架构) · [统计与工程亮点](#-应用统计与工程亮点) · [快速开始](#-快速开始) · [云端部署](#-云端-724-小时部署ubuntu--systemd)

</div>

---

## ✨ 产品简介

在日常阅读与选书时，读者往往面临一个高频但繁琐的痛点：当你偶然种草一本书，想要真正“拿到手开始读”之前，通常需要在 **豆瓣查评分与简介 → 市政图书馆公众号查在架馆藏 → 地图软件查通勤路线 → 电商平台比价防盗版 → 线下书店查距离** 等四五个 App 之间来回切换，耗时费力，且极易受到小样本刷分、异常低价盗版书、或机关内部非开放借阅点等脏数据干扰。

**「寻书（Book Finder Multi-Agent）」** 正是为了彻底消除这一信息摩擦而设计的移动端个人 AI Agent。

你只需打开手机飞书，像和朋友聊天一样给机器人发送一次定位和一句书名（或作家名），系统便会在 **约 10 秒内** 自动唤醒后台由 **LangGraph 编排的多智能体协作团队**，实时串联公共图书馆 OPAC 馆藏系统、高德 LBS 多模态通勤引擎、跨平台书评书库与线上正版比价通道，并运用 **贝叶斯收缩平滑**、**码洋区间截尾清洗** 与 **MAUT 多属性效用模型** 对全渠道方案进行量化评分，最终向你的手机推送一张一屏可读、结论直给的 **飞书 Card Schema 2.0 决策看板**——让你一眼看清“去哪免费借最快、附近哪家书店能买、网上正版多少钱、现在怎么选最划算”。

---

## 🎯 核心功能全景

### 1. 📖 全渠道单书寻书与购借决策看板（蓝色卡片）
- **零城市预设，位置自动记忆**：在手机飞书发送一次原生位置消息即可永久记住你的坐标，后续查书无需重复定位；系统通过高德逆地理编码自动感知你当前所在的城市与商圈。
- **公共图书馆实时在架 + 脏网点静默过滤**：动态路由至当地公共图书馆 Interlib OPAC 系统，实时核验可借副本数与索书号，并在采集源头自动剔除部队、机关内部网点、社区微型书屋与保存本，仅保留面向公众开放的省/市/区级主要公共大馆。
- **四维通勤智能对比**：自动按距离由近到远排序最近的可借大馆与周边品牌实体书店，并行核算 **步行、骑行、公交地铁、驾车打车** 耗时，并针对手机窄屏浓缩为极简交通摘要。
- **多平台纯净口碑与官方原版梗概**：聚合豆瓣读书、微信读书等多平台评分与官方原版内容简介，不做模型幻觉编造。
- **5 大渠道量化拍板**：横向对比 **图书馆免费借阅 / 线上电子书 / 线下书店自提 / 同城外卖闪购 / 电商正版新书** 五大渠道的金钱成本与时间成本，给出最优首选与备选行动建议。

### 2. ✍️ 作家高分代表作推荐与同名热度消歧（青绿色卡片）
- **入口意图自动分流**：直接发送作家名时，系统自动识别为“搜作者”意图并跳过地图、馆藏与比价环节，毫秒级进入轻量分支。
- **简称自动补全与同名客观消歧**：输入简称（如 `黑塞`）自动补全为规范全称（`赫尔曼·黑塞`）；输入存在多位知名作家的常见名（如 `赫尔曼`）时，先列举其他知名同名作家供切换，再按 **中文读者真实评价总人数** 客观热度标准优先推荐热度最高的一位。
- **纯净阅读体验**：仅展示评分靠前的 3~4 部经典代表作与 1~2 句精炼简介，绝不混杂购买链接或冗余推销。

### 3. 📌 0 Token 个人想读清单（Wish List）
- 随时在手机飞书发送 `收藏 书名`、`删除 书名` 或 `/书单`，按用户 `open_id` 独立持久化管理个人想读书单；全程本地读写、**0 LLM Token 消耗**，想看时直接回复书单里的书名即可一键发起全渠道查询。

### 4. 📊 AgentOps 运行日志与 Token 成本监控
- 每一次查询的意图类型、目标对象、所在城市、端到端耗时、LLM 调用次数及精确输入/输出 Token 费用均自动落盘至 `logs/agent_runs.jsonl`。
- 手机飞书随时发送 `/日志`，即刻查看累计查询统计、平均响应耗时与估算花费。

---

## 🏗️ 多智能体架构

系统采用 **入口双意图条件分流 + 四路并发 Fan-out / Fan-in + 异常半径条件回环** 的状态图架构：

```mermaid
flowchart TD
    Start(["📱 手机飞书消息"]) --> Entry{"0-Token 快捷指令?"}
    Entry -->|"位置 / 收藏 / 书单 / 日志"| FastPath["⚡ 本地持久化响应 (0 Token)"]
    Entry -->|"书名或作家名"| Resolver["🧭 Resolver 入口路由与意图识别"]

    Resolver -->|"intent = author"| AuthorNode["✍️ 作家全称消歧与高分代表作推荐"]
    AuthorNode --> AuthorCard(["🟢 推送青绿色作家推荐卡"])

    Resolver -->|"intent = book"| Dispatch["🔀 Book Dispatch 四路并发分发"]
    Dispatch --> Lib["🏛️ 馆藏专员 (OPAC 实时在架)"]
    Dispatch --> Offline["🏪 实体书店专员 (高德 POI + 四维通勤)"]
    Dispatch --> Review["⭐ 口碑鉴书官 (多平台评分 + 贝叶斯平滑)"]
    Dispatch --> Online["📦 线上比价专员 (正版离群清洗 + 物流时效)"]

    Lib & Offline & Review & Online --> Auditor["⚖️ 质检与 MAUT 多属性效用精算官"]
    Auditor -->|"6km 内无书店 → 扩至 15km"| Offline
    Auditor -->|"质检通过"| Advisor["🎯 首席决策顾问 (极简行动拍板)"]
    Advisor --> BookCard(["🔵 推送蓝色全渠道购借看板"])
```

---

## 📐 应用统计与工程亮点

| 维度 | 核心设计 | 解决的实际问题 |
| :--- | :--- | :--- |
| **统计口碑建模** | 贝叶斯收缩平滑公式 $WR = \frac{v}{v+m}R + \frac{m}{v+m}C$ | 避免小众冷门书因几十条高分评价虚高排在经典高分书前面 |
| **价格离群清洗** | 基于官方标准码洋的 `[22%, 160%]` 截尾统计区间 + 中位数估计 | 自动拦截线上电商 `¥6.0 / ¥9.9` 等疑似盗版、残卷或引流异常报价 |
| **多属性效用排序** | MAUT 模型（对数时间贴现效用 × 金钱节省效用 × 用户偏好权重） | 将“省钱”与“省时”统一映射至 `0~100` 量化得分，支持均衡/省钱/求快动态排序 |
| **极速低成本工程** | 确定性采集节点 0 Token + SQLite 7 天口碑缓存 + `max_tokens` 熔断 | 单次全流程平均耗时约 `8~12s`，Token 成本低至数厘钱 |
| **零端口安全部署** | 飞书 `lark-oapi` WebSocket 长连接 + 后台线程异步防超时 + 幂等去重 | 无需域名、无需 ICP 备案、无需开放服务器入站端口，天然规避公网攻击面 |

---

## 📂 目录结构

```text
book-finder-agent/
├── feishu_bot.py                          # 飞书 WebSocket 长连接服务与 Card Schema 2.0 渲染入口
├── langgraph.json                         # LangGraph 标准图定义配置
├── requirements.txt                       # Python 依赖清单
├── .env.example                           # 环境变量配置模板（实际密钥置于 .env，严禁入库）
├── LICENSE                                # MIT 开源协议
├── src/book_agent/
│   ├── configuration.py                   # 环境变量加载与 DeepSeek LLM 客户端工厂
│   ├── state.py                           # LangGraph 全局共享状态 Schema
│   ├── prompts.py                         # 入口路由、作家推荐与终审决策提示词
│   ├── nodes.py                           # 多智能体节点执行层
│   ├── graph.py                           # 条件分流 + 四路并发 + 条件回环状态图编排
│   ├── wishlist.py                        # 0 Token 个人想读清单持久化模块
│   └── logger.py                          # JSONL 结构化运行日志与 Token 成本账单
└── skills/                                # 可复用 Agent Skills 独立工具层
    ├── cn-library-opac-scout/             # 公共图书馆 OPAC 馆藏检索与编目提取
    ├── amap-commute-poi-planner/          # 高德动态定位、距离排序与四维通勤核算
    ├── book-reputation-auditor/           # 跨平台口碑采集、贝叶斯平滑与作家消歧
    └── omni-channel-acquire-advisor/      # 线上正版比价清洗与 MAUT 多属性效用建模
```

---

## 🚀 快速开始

### 1. 环境准备

要求 **Python 3.10+**（推荐 3.12）：

```bash
git clone https://github.com/kashiwa0237/book-finder-agent.git
cd book-finder-agent
python3 -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. 配置密钥

复制 `.env.example` 为 `.env` 并填入你自己的 API 凭证：

```bash
cp .env.example .env
```

```env
DEEPSEEK_API_KEY=sk-your-deepseek-api-key
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-chat
AMAP_API_KEY=your-amap-web-service-key
FEISHU_APP_ID=cli_your-feishu-app-id
FEISHU_APP_SECRET=your-feishu-app-secret
```

### 3. 飞书开放平台配置

1. 在 [飞书开放平台](https://open.feishu.cn/) 创建企业自建应用并开启 **机器人** 能力；
2. 权限管理中开通 `im:message`、`im:message.p2p_msg:readonly`、`im:message:send_as_bot`；
3. 事件与回调中将订阅方式设为 **「使用长连接接收事件」**，并添加 `im.v1.message.receive_v1` 事件；
4. 发布应用版本后，启动服务即可在手机飞书对话：

```bash
python -X utf8 -u feishu_bot.py
```

---

## 📱 手机飞书交互指令

| 发送内容 | 功能说明 | Token 消耗 |
| :--- | :--- | :--- |
| 发送原生「位置」消息 | 永久记忆当前精确位置（后续查书无需重复发送） | 0 Token |
| 直接发送书名（如 `悉达多`） | 启动四路并发多智能体，返回全渠道寻书与购借决策看板 | 极低 |
| 直接发送作家名（如 `黑塞` / `赫尔曼`） | 自动全称补全与热度消歧，返回热门高分代表作推荐 | 极低 |
| `收藏 书名` / `删除 书名` / `/书单` | 管理个人想读清单（按用户隔离持久化） | 0 Token |
| `/日志` | 查看累计查询次数、平均耗时与 Token 成本账单 | 0 Token |

---

## ☁️ 云端 7×24 小时部署（Ubuntu + systemd）

在云服务器（如 2核 2G Ubuntu 轻量应用服务器）配置好 `.venv` 与 `.env` 后，可注册为系统级后台守护进程，实现开机自启与异常 5 秒自动拉起：

```bash
sudo tee /etc/systemd/system/xunshu-bot.service > /dev/null << EOF
[Unit]
Description=Xunshu Feishu Book Finder Multi-Agent Bot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$(whoami)
WorkingDirectory=$HOME/book-finder-agent
Environment="PYTHONUTF8=1"
ExecStart=$HOME/book-finder-agent/.venv/bin/python -X utf8 -u $HOME/book-finder-agent/feishu_bot.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now xunshu-bot
```

---

## 📄 License

本项目基于 [MIT License](./LICENSE) 开源。
