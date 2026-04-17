# YouTube Data API 配置指南

## 为什么需要

trading-briefing 会读取你 YouTube 账号的**订阅频道**最近 3 天的视频，用于：
- 赛道雷达加分（博主讨论某赛道 → 赛道热度 +10）
- 港股候选池补充（博主提到的公司）
- 龙头判断（提及 ≥3 次 = 龙头）
- 报告的「相关资料」段落附视频链接

## 步骤（约 5 分钟）

### 1. 创建 Google Cloud 项目

1. 打开 https://console.cloud.google.com/
2. 右上角「新建项目」
3. 项目名随便起（如 `trading-briefing`）

### 2. 启用 YouTube Data API v3

1. 左侧菜单 → 「APIs & Services」→「Library」
2. 搜 "YouTube Data API v3"
3. 点「Enable」

### 3. 创建 OAuth 客户端凭证

1. 左侧菜单 → 「APIs & Services」→「Credentials」
2. 「Create Credentials」→「OAuth client ID」
3. Application type: **Desktop app**（重要！必须是桌面类型）
4. Name: trading-briefing
5. 下载 JSON 文件（文件名类似 `client_secret_xxxx.json`）

### 4. 保存凭证到本地

```bash
mkdir -p ~/.workbuddy/secrets
mv ~/Downloads/client_secret_xxxx.json ~/.workbuddy/secrets/youtube_client_secret.json
chmod 600 ~/.workbuddy/secrets/youtube_client_secret.json
```

### 5. 添加测试用户（避开审核）

1. Google Cloud Console → 「OAuth consent screen」
2. 滑到「Test users」区块
3. 点「+ ADD USERS」
4. 输入你的 Google 账号（例如 `zhongchangjie@gmail.com`）
5. 保存

⚠️ **这一步必不可少！**不加测试用户，OAuth 会被 Google 拦截（unverified app 警告）。

### 6. 第一次授权

```bash
cd ~/.workbuddy/skills/trading-briefing/scripts
python3 yt_sub.py auth
```

浏览器会跳出授权页面，按提示：
1. 选择你的 Google 账号
2. 看到"Google hasn't verified this app"警告 → 点「Advanced」→「Go to trading-briefing (unsafe)」
3. 勾选"YouTube Data API v3 / See your YouTube account"
4. 完成后页面显示 "The authentication flow has completed."

token 会自动保存到 `~/.workbuddy/secrets/youtube_token.json`，之后会自动刷新，**你不需要再手动授权**。

### 7. 验证订阅列表

```bash
python3 yt_sub.py subs
```

应该能看到你订阅的所有频道列表。

## 配额管理

- 每日免费配额：10000 单位（**PT 00:00 = 北京时间 16:00 重置**）
- 每次 pipeline 消耗：约 300-500 单位
- 建议：
  - 定时任务跑 17:00（配额刚重置最充足）
  - 早 6:00 跑时配额通常还够（前提：昨日未过度调用）
  - 不要频繁手动测试

## 故障排查

### OAuth 授权后跳到 "This site can't be reached"

**原因**：redirect_uri 配置问题。

**解法**：桌面应用默认用 `http://localhost:随机端口`，Python SDK 会处理好，只要你装的是 `google-auth-oauthlib` ≥ 0.4 就行。

```bash
pip install -U google-auth-oauthlib
```

### HttpError 403 quotaExceeded

配额耗尽。等北京 16:00 后再跑。

### 私密 / 限定年龄视频拉不到

YouTube Data API 只返回公开视频。这是 API 限制，绕不开。

## 完全不想用 YouTube？

直接关掉：

```yaml
# config.yaml
credentials:
  youtube:
    enabled: false
```

pipeline 会自动跳过，所有需要视频证据的地方显示 "暂无视频数据"。

## 安全说明

- `client_secret.json` 和 `youtube_token.json` 都是你个人的
- 它们只在本地使用，只发给 `googleapis.com`
- 不要提交到 git（`.gitignore` 里默认已排除 `*secret*` / `*token*`）
