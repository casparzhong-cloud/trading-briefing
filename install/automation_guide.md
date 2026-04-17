# 定时任务配置指南

## 推荐节奏：两个任务 + 一次推送

```
17:00 工作日 ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  📝 asia_close 模式 → 入 IMA 知识库（不推送）
  - 港股/A股收盘复盘
  - 完整潜力扫描（赛道→候选→技术过滤→龙头）
  - YouTube 配额此时最足

06:00 工作日 ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  🔔 us_morning 模式 → 合并昨晚 + 推送
  - 美股夜间行情
  - 自动合并 17:00 的 asia_close 报告
  - 三市开盘策略
  - 推送给用户（唯一推送）
```

## 方式 A：WorkBuddy Automation（推荐）

### 任务 1：亚太收盘（17:00）

```yaml
name: 亚太收盘复盘（入库准备，不推送）
cwds: ["<你的 workspace>"]
rrule: FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR;BYHOUR=17;BYMINUTE=0
status: ACTIVE
prompt: |
  执行亚太市场收盘复盘（asia_close 模式）。只入知识库，不推送给用户——
  明早 6:00 的任务会合并推送。
  
  命令：
  cd <workspace> && python3 ~/.workbuddy/skills/trading-briefing/scripts/daily_pipeline.py --mode=asia_close
  
  不要调用 deliver_attachments。
```

### 任务 2：美股合并推送（06:00）

```yaml
name: 每日交易决策（合并推送）
cwds: ["<你的 workspace>"]
rrule: FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR;BYHOUR=6;BYMINUTE=0
status: ACTIVE
prompt: |
  执行 us_morning 模式，自动合并昨晚亚太复盘。
  
  命令：
  cd <workspace> && python3 ~/.workbuddy/skills/trading-briefing/scripts/daily_pipeline.py --mode=us_morning
  
  跑完后用 deliver_attachments 交付 reports/us_morning_YYYYMMDD.md。
  
  最后 3-5 行简要总结：
  - 美股昨夜涨跌
  - 港A 开盘策略
  - 持仓要注意的 1 只
  - 昨夜潜力标的中值得盯的 1 个
```

## 方式 B：macOS launchd

```bash
# 创建 launchd plist
cat > ~/Library/LaunchAgents/com.caspar.trading-briefing-17.plist << 'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.caspar.trading-briefing-17</string>
  <key>ProgramArguments</key>
  <array>
    <string>/Users/YOURNAME/path/to/venv/bin/python3</string>
    <string>/Users/YOURNAME/.workbuddy/skills/trading-briefing/scripts/daily_pipeline.py</string>
    <string>--mode=asia_close</string>
  </array>
  <key>WorkingDirectory</key><string>/Users/YOURNAME/WorkBuddy/your-workspace</string>
  <key>StartCalendarInterval</key>
  <array>
    <dict><key>Weekday</key><integer>1</integer><key>Hour</key><integer>17</integer><key>Minute</key><integer>0</integer></dict>
    <dict><key>Weekday</key><integer>2</integer><key>Hour</key><integer>17</integer><key>Minute</key><integer>0</integer></dict>
    <dict><key>Weekday</key><integer>3</integer><key>Hour</key><integer>17</integer><key>Minute</key><integer>0</integer></dict>
    <dict><key>Weekday</key><integer>4</integer><key>Hour</key><integer>17</integer><key>Minute</key><integer>0</integer></dict>
    <dict><key>Weekday</key><integer>5</integer><key>Hour</key><integer>17</integer><key>Minute</key><integer>0</integer></dict>
  </array>
  <key>StandardOutPath</key><string>/tmp/trading-briefing-17.log</string>
  <key>StandardErrorPath</key><string>/tmp/trading-briefing-17.err</string>
</dict>
</plist>
EOF

# 加载
launchctl load ~/Library/LaunchAgents/com.caspar.trading-briefing-17.plist
```

## 方式 C：Linux cron

```bash
crontab -e
```

加入：

```cron
# 工作日 17:00 亚太收盘
0 17 * * 1-5 /path/to/python3 ~/.workbuddy/skills/trading-briefing/scripts/daily_pipeline.py --mode=asia_close >> /tmp/trading-briefing-17.log 2>&1

# 工作日 06:00 美股 + 合并推送
0 6 * * 1-5 /path/to/python3 ~/.workbuddy/skills/trading-briefing/scripts/daily_pipeline.py --mode=us_morning >> /tmp/trading-briefing-06.log 2>&1
```

## 前置条件 Checklist

不论哪种方式，运行前必须：

- [ ] 富途 OpenD 24 小时运行（或 manual broker）
- [ ] `config.yaml` 里持仓配置正确
- [ ] IMA 凭证已配（如启用）
- [ ] YouTube OAuth token 已授权（如启用）
- [ ] Python 虚拟环境路径正确（cron/launchd 不要用相对路径！）

## 监控

**如何知道任务跑没跑？**

1. 报告文件：`reports/asia_close_YYYYMMDD.md` 或 `reports/us_morning_YYYYMMDD.md`
2. IMA 知识库：打开 App 看「定期持仓分析」里有没有当天的笔记
3. WorkBuddy Automation：查 inbox
4. launchd/cron：查 `/tmp/trading-briefing-*.log`

**任务失败怎么办？**

- 查日志最后 30 行：`tail -30 /tmp/trading-briefing-17.err`
- 对照 `references/troubleshooting.md` 排查
- 手动跑一次验证：`python3 daily_pipeline.py --mode=asia_close`

## 节假日处理

pipeline 会**继续跑**节假日（A股休市但港股/美股可能开），仅 `ashare` 模块可能返回昨日数据。

如果想节假日完全不跑：

```python
# 在脚本开头加
import datetime
today = datetime.date.today()
# 这里可以加你自己的节假日判断（如使用 chinese_calendar 库）
if is_trading_day(today) is False:
    print("今日休市，跳过")
    sys.exit(0)
```
