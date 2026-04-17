---
name: trading-briefing
description: |
  每日交易决策自动化引擎。整合富途持仓、A股涨停板、北向资金、Polymarket 预测市场、
  YouTube 订阅博主观点、i问财量化选股，自动生成每日交易决策报告（港股/A股/美股 三市建议 + 潜力标的发现）。
  
  当用户提到：每日复盘、交易建议、港股分析、A股涨停、潜力股挖掘、右侧交易、赛道分析、
  仓位建议、市值筛选、行业黑名单、博主观点汇总、开盘策略、合并推送、定期持仓分析、
  市场速递、财经简报、炒股助手、量化分析、投资日报、盘后分析、盘前策略 时触发此 skill。
  
  也可当用户说"给我做个每日投资简报"、"分析我的持仓"、"帮我看下三市走势"、
  "挖几个潜力股"、"排除消费股和大市值" 等意图模糊的需求时自动触发。
version: 1.0.0
author: caspar
homepage: https://github.com/casparzhong/trading-briefing
metadata:
  security:
    credentials_usage: |
      本 skill 需要用户自备以下凭证（可选）：
      - IMA OpenAPI (ClientID + APIKey)：用于同步报告到腾讯 IMA 知识库
      - YouTube Data API OAuth：用于读取订阅博主视频
      - 富途 OpenD：用于拉真实持仓（或改用 manual broker 跳过）
      所有凭证保存在用户本地（~/.config/ 或 ~/.workbuddy/secrets/），不上传任何外部服务。
---

# trading-briefing —— 每日交易决策自动化引擎

> 💎 **一句话定位**：每天早 6:00 帮你生成一份整合了持仓、宏观、潜力股、博主观点的交易决策报告，自动入 IMA 知识库。

## 🎯 能做什么

1. **三市交易建议**（港股/A股/美股）
   - 基于真实持仓自动生成加仓/减仓/止损建议
   - 根据美股昨夜走势生成港A开盘前策略

2. **潜力标的发现**（核心价值）
   - 热门赛道雷达（博主+涨停板+财联社三源验证）
   - 候选池扫描（i问财 ROE>10 + ETF 资金流 + 港股博主推荐）
   - 技术位置过滤（识别"右侧第一推动"/"左侧右半部"/"临近启动"）
   - 市值剪枝（>5000亿排除，<50亿排除，龙头通融）
   - 行业黑名单（申万一级 3 年表现自动识别"坑爹行业"）
   - 赛道龙头识别（博主提及≥3次 或 行业市值 Top5）

3. **数据整合**
   - 富途真实持仓 + 实时行情（支持港股/A股/美股）
   - A股涨停板复盘、北向资金、财联社电报
   - Polymarket 全球预测市场（Fed/访华/AI 等宏观信号）
   - YouTube 订阅博主最近视频（含标题/频道/日期/链接）

4. **报告推送**
   - 每日一份 Markdown 报告（6 章节结构化）
   - 自动同步到腾讯 IMA「定期持仓分析」知识库（可搜索）
   - 17:00 亚太收盘 + 6:00 美股合并 → 早上一次推送

## 🚀 快速开始（5 分钟）

### 前置要求

| 必须 | 可选但强烈推荐 |
|------|---------------|
| Python 3.10+ | 富途证券账号 + OpenD 客户端 |
| 能访问 GitHub + PyPI | 腾讯 IMA 账号 + OpenAPI 凭证 |
| 8 GB 内存 | Google 账号 + YouTube Data API |

### 一键安装

```bash
bash ~/.workbuddy/skills/trading-briefing/install/install.sh
```

安装脚本会：
1. 检查 Python 版本
2. 安装必要包（akshare、futu-api、google-api-python-client、qcloud-cos-sdk-v5、pywencai、pyyaml）
3. 创建配置目录 `~/.config/trading-briefing/`
4. 复制 `config.example.yaml` 到 `~/.config/trading-briefing/config.yaml`
5. 打印 TODO 清单（提示用户填凭证）

### 最小配置（30 秒能跑起来）

如果你**没有富途账号**，用 `manual` broker：

```yaml
# ~/.config/trading-briefing/config.yaml
broker:
  type: manual
  holdings:
    - {code: SH.600519, name: 贵州茅台, cost: 1500.0, qty: 10, currency: CNY}

credentials:
  ima:
    enabled: false    # 没 IMA 就关掉
  youtube:
    enabled: false    # 没 YouTube API 也关掉
```

跑一次：

```bash
cd ~/.workbuddy/skills/trading-briefing/scripts
python daily_pipeline.py --mode=asia_close
```

输出在 `./reports/asia_close_YYYYMMDD.md`。

## 📋 完整配置指南

### 1. 接富途（真实持仓）

```bash
# 1) 下载 Futu OpenD Mac 版
open https://www.futunn.com/download/OpenAPI

# 2) 安装后打开 OpenD.app，登录你的富途账号
# 3) 默认监听 127.0.0.1:11111

# 4) 装 Python SDK
pip install futu-api
```

配置：

```yaml
broker:
  type: futu
  host: 127.0.0.1
  port: 11111
```

### 2. 接 IMA 知识库（同步报告）

```bash
# 1) 访问 https://ima.qq.com/agent-interface 申请 OpenAPI
# 2) 复制 Client ID + API Key

mkdir -p ~/.config/ima
echo "YOUR_CLIENT_ID" > ~/.config/ima/client_id
echo "YOUR_API_KEY"   > ~/.config/ima/api_key
chmod 600 ~/.config/ima/api_key

# 3) 在 IMA 客户端手动创建知识库（比如叫"定期持仓分析"）
```

配置：

```yaml
credentials:
  ima:
    enabled: true
    target_kb_name: "定期持仓分析"  # 你在 IMA 里建的知识库名
```

### 3. 接 YouTube（订阅博主视频）

详见 `references/youtube_setup.md`，涉及 Google Cloud Console 创建 OAuth。

## 🕐 定时任务推荐

```
17:00 工作日 → asia_close（亚太复盘，仅入库不推送）
06:00 工作日 → us_morning（美股 + 合并昨夜亚太 → 推送）
```

详见 `install/automation_guide.md`。

## 🧩 插件式 Broker —— 接入新券商

想接入其他券商？继承 `BaseBroker` 即可：

```python
# brokers/my_broker.py
from broker_interface import BaseBroker, Position

class MyBroker(BaseBroker):
    name = "my_broker"
    
    def fetch_positions(self) -> list[Position]:
        # 从你的券商 API 拉持仓
        return [Position(code="HK.00700", name="腾讯", ...)]
```

然后在 `config.yaml` 里填 `broker.type: my_broker`。

## 📊 报告结构（6 章节）

```
📊 每日交易决策
├─ 🎯 一、宏观信号速览（Fed/AI/原油/地缘）
├─ ⚡ 二、三市操作建议（按持仓逐一给建议）
├─ 🔍 三、潜力标的发现（3 层漏斗：赛道→候选→技术过滤）
├─ 💼 四、当前持仓快照
├─ 📰 五、市场简报（财联社+Polymarket+涨停+博主+i问财）
└─ 👁️ 六、明日观察时点
```

## 🛠️ 故障排查

常见问题见 `references/troubleshooting.md`：

- 富途 OpenD 连不上
- YouTube API 配额耗尽
- AKShare 接口 404
- IMA 知识库关联返回 220030
- pywencai 查询慢/超时

## 📚 深入文档

- `references/architecture.md`：模块架构 + 数据流
- `references/algorithms.md`：右侧早期/左侧右半部/行业黑名单算法原理
- `references/config_reference.md`：全部配置项说明
- `install/automation_guide.md`：定时任务配置（cron / WorkBuddy Automation）

## ⚠️ 免责声明

本工具产出**仅供参考**，不构成投资建议。投资有风险，决策需谨慎。

## 📝 License

MIT License
