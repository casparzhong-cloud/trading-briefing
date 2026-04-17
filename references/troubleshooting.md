# 故障排查手册

## 🚨 常见错误与解法

### 1. 富途 OpenD 连不上

**症状**：
```
富途连接失败: [Errno 61] Connection refused
```

**解法**：
1. 确认 OpenD 客户端已启动并登录（菜单栏有小图标）
2. 检查端口：`lsof -i :11111` 应该看到 FutuOpenD 进程
3. 重启 OpenD：退出再开
4. 如果仍不行 → `config.yaml` 改成 `broker.type: manual` 跳过

### 2. YouTube API 配额耗尽

**症状**：
```
HttpError 403 ... quotaExceeded
```

**解法**：
- YouTube Data API 每日免费 10000 单位，PT 00:00（北京 16:00）重置
- 每次跑 pipeline 大约消耗 300-500 单位
- **避免在 16:00 前连跑多次测试**
- 临时解决：关掉 YouTube 模块（config.yaml: `credentials.youtube.enabled: false`）
- 永久解决：给你的 Google Cloud 项目申请提额

### 3. AKShare 接口 404 / Connection aborted

**症状**：
```
stock_hk_spot_em() RemoteDisconnected
stock_hk_hist() 404
```

**解法**：
- 这是 AKShare 服务端的临时波动（凌晨 1-5 点最频繁）
- pipeline 对关键接口做了 2 次重试 + 跳过机制
- **建议在 17:00 / 06:00 跑**（白天接口稳定）
- 如果连续几天都挂：`pip install -U akshare`

### 4. IMA 知识库关联返回 220030

**症状**：
```
add_knowledge 返回 code=220030 msg=没有权限
```

**原因**：
- 笔记创建成功但知识库关联限流（IMA 对同一客户端的写入有 QPS 限制）
- 多次短时间连续跑 pipeline 容易触发

**解法**：
- **等 5-30 分钟后手动重试**一次即可
- 知识库没关联不影响笔记本身（IMA 客户端的「笔记」tab 里能搜到）
- 如果长期返回 220030：去 `https://ima.qq.com/agent-interface` 看配额

### 5. pywencai 查询超时

**症状**：
```
pywencai 查询 'XX' 失败: timeout
```

**原因**：
- pywencai 背后调的同花顺 i问财网页版，受反爬保护
- Node.js 运行时偶尔慢

**解法**：
- pipeline 已做单条查询失败不阻塞整体
- 如果连续失败：`pip install -U pywencai`
- 查询语句越简单越快，避免超过 5 个条件

### 6. 富途 K 线返回字段不全

**症状**：
```
request_history_kline 返回空 或 ValueError
```

**原因**：富途接口有权限等级，L1 行情可能没全历史数据。

**解法**：
- 该候选会被 `technical_filter` 标为 `no_data` 并跳过
- technical_filter 会自动 fallback 到 AKShare（双路兜底）

### 7. IMA 找不到「定期持仓分析」知识库

**症状**：
```
⚠ 未找到知识库「定期持仓分析」，仅笔记已同步
```

**原因**：
- 知识库名称拼写不一致
- 知识库未被添加到 OpenAPI 应用的可访问列表

**解法**：
1. 在 IMA 客户端「知识库」tab 确认名称
2. 在 `config.yaml` 改 `credentials.ima.target_kb_name` 为实际名称
3. 到 https://ima.qq.com/agent-interface 把知识库添加到该 OpenAPI 应用的可访问列表

### 8. 报告里潜力标的是 0 个

**不是 bug，是正常**：

```
⚠️ 今日无符合'右侧早期/左侧右半部'的标的
```

**原因**：
- 市场处于震荡/过热/下跌段
- 算法严格（10+ 个阈值必须同时满足）

**如果长期 0 个**（>5 个交易日）：
- 查 `config.yaml` 里的 `filters.technical.right_early` 阈值
- 试着放宽 `ma_cross_days_max` 到 10、`volume_ratio_min` 到 1.2
- 参考 `algorithms.md` 了解每个阈值含义

### 9. 沪深300 基准 3 年涨幅显示 0%

**症状**：
```
沪深300 3年涨幅: +0.0%
```

**原因**：`ak.index_zh_a_hist` 偶尔返回空，但不影响"绝对跌幅 -30%"的硬门槛判断。

**解法**：3 天后自动重算缓存，通常下次就好。

### 10. 报告 md 乱码

**症状**：IMA 里的笔记显示乱码。

**原因**：PowerShell 5.1 下 UTF-8 编码问题。

**解法**：Mac/Linux 不会遇到。Windows 建议用 PowerShell 7+。

## 🛠️ 全面重置

如果整个 pipeline 坏了，干净重装：

```bash
# 1. 清所有缓存
rm -rf /tmp/daily_pipeline_cache/ /tmp/opportunity_cache/ /tmp/market_filter_cache/

# 2. 重装 Python 依赖
pip install -U akshare futu-api pywencai google-api-python-client

# 3. 跑 manual broker 最小配置验证
cd ~/.workbuddy/skills/trading-briefing/scripts
python3 daily_pipeline.py --mode=asia_close
```

## 📧 我找不到答案怎么办

1. 查 `references/architecture.md` 了解模块边界
2. 开 `print` debug：每个模块都用 `print(..., flush=True)` 输出中间状态
3. 在 github.com/casparzhong/trading-briefing/issues 提 issue（附完整错误日志）
