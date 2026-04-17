# 新用户快速上手

> 假设你完全没接触过这个工具，跟着下面一步一步做。

## 路线图

```
【5 分钟】最小可用版（manual broker + 本地报告）
     ↓
【10 分钟】加富途（真实持仓 + 实时行情）
     ↓
【10 分钟】加 IMA（报告同步到知识库）
     ↓
【15 分钟】加 YouTube（博主视频增强潜力发现）
     ↓
【5 分钟】配定时任务（早 6:00 自动推送）
```

合计 45 分钟全搞定。

## 第 0 步：装 Python 3.10+

```bash
# macOS
brew install python@3.11

# Linux (Ubuntu)
sudo apt install python3.11 python3.11-venv

# 创建虚拟环境（推荐）
python3.11 -m venv ~/venv
source ~/venv/bin/activate
```

## 第 1 步：一键安装

```bash
bash ~/.workbuddy/skills/trading-briefing/install/install.sh
```

按提示确认安装依赖。装完后会打印 TODO 清单。

## 第 2 步：最小配置跑一次

```bash
# 编辑配置
vim ~/.config/trading-briefing/config.yaml
```

最简版本：

```yaml
broker:
  type: manual
  holdings:
    - {code: SH.600519, name: 贵州茅台, cost: 1500.0, qty: 10, currency: CNY}

credentials:
  ima:
    enabled: false
  youtube:
    enabled: false
```

跑：

```bash
cd ~/.workbuddy/skills/trading-briefing/scripts
python3 daily_pipeline.py --mode=asia_close
```

等 30-60 秒，报告在 `reports/asia_close_YYYYMMDD.md`。

**✅ 验证成功标志**：看到「Pipeline 完成」字样 + reports 目录里有 md 文件。

## 第 3 步（可选）：接富途

见 `SKILL.md` § 完整配置 / 接富途 部分。

简单说：
1. 下载安装 OpenD.app
2. 登录富途账号
3. `pip install futu-api`
4. `config.yaml` 改 `broker.type: futu`

## 第 4 步（可选）：接 IMA

见 `SKILL.md` § 完整配置 / 接 IMA 部分。

1. 在 IMA 客户端建一个知识库（例如「我的投资日志」）
2. 去 https://ima.qq.com/agent-interface 申请 OpenAPI
3. 把 Client ID 和 API Key 放到 `~/.config/ima/`
4. `config.yaml` 改 `credentials.ima.target_kb_name` 为你的知识库名

## 第 5 步（可选）：接 YouTube

详见 `references/youtube_setup.md`。

## 第 6 步：配定时任务

详见 `install/automation_guide.md`。

## 第 7 步：持续优化

根据实际使用调整 `config.yaml` 里的阈值。每个阈值的含义见 `references/algorithms.md`。

## 常见新手问题

**Q: 我没有富途账号能用吗？**
A: 可以，用 `manual` broker 直接填持仓即可。

**Q: 报告里的"潜力标的"是 0 个怎么办？**
A: 正常现象，见 `references/troubleshooting.md` § 8。

**Q: 我在中国大陆能访问 YouTube API 吗？**
A: 需要稳定代理/VPN 才能访问 googleapis.com。如果访问困难，关掉 YouTube 功能即可（关了后赛道热度依赖少一源，但其他模块都正常）。

**Q: 能不能只用这个 skill 里的某个模块？**
A: 可以！每个 .py 文件都能独立跑：
```bash
python3 market_filter.py       # 只看行业黑名单
python3 technical_filter.py    # 只做技术分析
python3 opportunity_scanner.py # 只做潜力扫描
```

**Q: 我想加个自己的 broker（比如招商证券）？**
A: 见 `SKILL.md` § 插件式 Broker，继承 `BaseBroker` 类即可。
