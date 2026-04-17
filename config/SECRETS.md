# 凭证管理指南

## 凭证总览

| 凭证 | 位置 | 权限 | 必须？ |
|------|------|------|-------|
| 富途 OpenD | 本地 App 登录，无文件 | - | 推荐 |
| IMA Client ID | `~/.config/ima/client_id` | 600 | 可选 |
| IMA API Key | `~/.config/ima/api_key` | 600 | 可选 |
| YouTube OAuth 客户端 | `~/.workbuddy/secrets/youtube_client_secret.json` | 600 | 可选 |
| YouTube OAuth token | `~/.workbuddy/secrets/youtube_token.json` | 600 | 自动生成 |

## 🔒 安全最佳实践

### 1. 文件权限

```bash
# 所有凭证文件都设为 600（仅自己可读写）
chmod 600 ~/.config/ima/*
chmod 600 ~/.workbuddy/secrets/*

# 目录 700
chmod 700 ~/.config/ima ~/.workbuddy/secrets
```

### 2. 不要提交到 git

`.gitignore` 里应该有：

```
.config/
secrets/
*secret*
*token*
client_secret*
api_key*
```

### 3. 凭证轮换

- **IMA API Key**：每 90 天在 https://ima.qq.com/agent-interface 重新生成一次
- **YouTube token**：自动刷新，无需手动处理
- **富途 OpenD**：本地登录，无静态凭证

## 🚫 千万不要做的事

❌ 把凭证粘贴到 git commit / PR 描述 / issue
❌ 把 `config.yaml` 提交到公开仓库（里面可能有路径信息）
❌ 在云端 AI 对话里贴完整的 token
❌ 把凭证存到 Dropbox/iCloud 等会自动同步的目录

## ✅ 泄漏应急处理

**发现凭证泄漏（提交到公开 git、截图里不小心露出）？**

1. **IMA**：立刻到 https://ima.qq.com/agent-interface 点"重置 API Key"
2. **YouTube OAuth**：Google Cloud Console 删除旧 client ID，创建新的
3. **富途**：修改账号密码（OpenD 本身无持久凭证，但账号要保护）

## 多用户场景（比如团队共享 skill）

- 不要共享凭证！每人申请自己的
- 可以共享 `config.yaml`（不含凭证路径外的敏感内容）
- 如果在团队 workspace 用，把凭证放在 `~/.config/` 而非 workspace 内

## 审计：查看谁访问了你的凭证

```bash
# macOS
ls -lta ~/.config/ima ~/.workbuddy/secrets

# 看文件最近访问时间
stat -f "%Sa %N" ~/.config/ima/api_key
```
