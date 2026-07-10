# NewAPI × Kimi Code CLI 缓存调优（京东云）

> **节点**：`117.72.118.95`（京东云）· **公网**：`https://api.donglicao.com/v1`  
> **目标**：提高 Kimi Code CLI 长会话的缓存命中率，降低 Claude/Kimi 上游成本与延迟。  
> **详细改善方案（快路径 15min）**：`docs/ops/NEWAPI_KIMI_IMPROVEMENT_PLAN_CN.md`  
> **一键服务器 patch**：`scripts/apply_newapi_fast_tune.ps1` / `deploy/jdcloud/apply_newapi_fast_tune.sh`  
> **注意（2026-07-10）**：现网数据在 **SQLite** `/opt/newapi/data/one-api.db`，不是宿主机 MySQL。

---

## 1. 缓存分层

| 层级 | 机制 | 适用 |
|------|------|------|
| **NewAPI Redis 中继缓存** | `REDIS_CONN_STRING` + `MEMORY_CACHE_ENABLED` + `CRYPTO_SECRET` | 相同请求体重复提交（工具重试、重复 probe） |
| **Anthropic Prompt Cache** | 渠道 Header `anthropic-beta: prompt-caching-2024-07-01` | Claude Opus 长 system / tools（看 `cache_read_input_tokens`） |
| **Kimi 官方缓存** | `managed:kimi-code` 直连 | 默认编码模型，不经二次代理时最优 |
| **Nginx 静态** | 仅 Web UI 静态资源 | 不缓存 `/v1/chat/completions` |

**禁止**：对 Chat Completions 做 nginx `proxy_cache`（会破坏 SSE、重复旧答案）。

---

## 2. 一键调优（服务器）

```bash
# 在仓库根目录
scp deploy/jdcloud/tune_newapi_kimi_cache.sh \
    deploy/jdcloud/docker-compose.newapi-claude.yml \
    root@117.72.118.95:/tmp/
ssh root@117.72.118.95 'bash /tmp/tune_newapi_kimi_cache.sh'
```

脚本会：

1. 写入 `/opt/newapi/.env.kimi-cache`（`CRYPTO_SECRET`、Redis DB0/DB1）
2. 给主 `newapi` 注入 `MEMORY_CACHE_ENABLED`、`STREAMING_TIMEOUT=600` 等
3. Redis `maxmemory-policy allkeys-lru`
4. 可选启动 **newapi-claude** 侧车 `:3001`（Claude 专用，Redis DB1）
5. 尝试设置 DB `options.CacheEnabled=true`

---

## 3. Web UI 必做（渠道）

打开 `https://api.donglicao.com` → **渠道**：

### Kimi（主网关 :3000）

| 字段 | 值 |
|------|-----|
| 类型 | OpenAI |
| Base URL | `https://api.kimi.com/coding`（**不要**带尾部 `/v1`；NewAPI OpenAI 渠道会剥 `/v1` 再拼路径，写成 `.../coding/v1` 会打到 `.../coding/chat/completions` → 上游 404） |
| 模型 | `kimi-for-coding,kimi-for-coding-highspeed` |
| 优先级 | 10 |

### Claude（侧车 :3001 或同网关）

| 字段 | 值 |
|------|-----|
| 类型 | OpenAI 或 Anthropic（上游而定） |
| Base URL | `https://sub.100xlabs.space` 或 `/v1` 兼容路径 |
| 模型 | `claude-opus-4-6,claude-opus-4-7,claude-opus-4-8` |
| **自定义 Header** | `anthropic-beta: prompt-caching-2024-07-01` |
| 优先级 | 20 |

模板见 `deploy/jdcloud/kimi_code_channels.example.json`。

**系统设置 → 运营设置**：确认 **启用 Redis 缓存** 已打开。

---

## 4. Kimi Code CLI 配置

示例：`config/kimi_code_newapi.example.toml` → 合并到 `~/.kimi-code/config.toml`。

```toml
default_model = "kimi-code/kimi-for-coding-highspeed"

[providers.newapi]
type = "openai"
base_url = "https://api.donglicao.com/v1"
api_key = "sk-..."   # new-api 用户令牌

[providers.newapi-claude]
type = "openai"
base_url = "http://127.0.0.1:3001/v1"   # VPS 本机；外网用 SSH 隧道
api_key = "sk-..."
```

**外网开发机访问 :3001**：

```powershell
ssh -N -L 3001:127.0.0.1:3001 root@117.72.118.95
```

---

## 5. 验证缓存命中

```bash
# 网关健康
curl -s https://api.donglicao.com/api/status

# Claude 响应应含 usage.cache_read_input_tokens（第二次同上下文）
curl -s http://127.0.0.1:3001/v1/messages ...  # Anthropic 原生路径时

# Redis 中继（keys 数量随使用上升）
redis-cli -a '<password>' INFO stats | grep keyspace
```

本地探针：

```powershell
.\.venv\Scripts\python.exe scripts/check_newapi_cache_health.py --host api.donglicao.com
# 验：公网 status、CRYPTO/STREAMING/Redis、Kimi 冒烟、Claude cache_read
```

**Claude 全程自动（无隧道、无探活）**：

- 公网 `https://api.donglicao.com/v1/chat/completions`（及 `/v1/messages`）已由京东云 nginx 反代到 `claude-cache-proxy :3001`
- CLI：`providers.newapi-claude.base_url = "https://api.donglicao.com/v1"`；可按任务选 `claude-opus-4-8/4-7/4-6`（同会话尽量固定一个，缓存更好）
- 运维自检（**不发 chat、不耗额度**）：`python scripts/ensure_claude_cache_path.py`（仅 systemd + nginx 配置）
- **禁止**对 Claude 做 cache_read / chat 冒烟探活

---

## 6. 调优参数说明

| 变量 | 推荐 | 说明 |
|------|------|------|
| `MEMORY_CACHE_ENABLED` | `true` | 开启中继缓存 |
| `CRYPTO_SECRET` | 32B hex | Redis 缓存条目加密（必填） |
| `SYNC_FREQUENCY` | `30` | 缓存与 DB 同步秒数 |
| `STREAMING_TIMEOUT` | `600` | Kimi 长任务 SSE |
| `STREAM_SCANNER_MAX_BUFFER_MB` | `128` | 大图/长流缓冲 |
| Redis DB | `0` 主 / `1` Claude | 避免侧车 key 冲突 |

---

## 7. 相关文件

| 路径 | 用途 |
|------|------|
| `deploy/jdcloud/tune_newapi_kimi_cache.sh` | 一键调优 |
| `deploy/jdcloud/docker-compose.newapi-claude.yml` | Claude 侧车 |
| `deploy/jdcloud/docker-compose.newapi-kimi-cache.env.example` | 环境变量模板 |
| `docs/ops/JDCLOUD_NEWAPI_DEPLOY.md` | 基础部署 |
| `docs/ops/NEWAPI_ISSUES_AND_FIXES.md` | 安全债清单 |

---

## 变更记录

| 日期 | 内容 |
|------|------|
| 2026-07-10 | 初版：Kimi CLI 适配 + Redis/Anthropic 双层缓存 + :3001 侧车 |
