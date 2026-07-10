# NewAPI × Kimi Code CLI 改善方案（快路径版）

> **日期**：2026-07-10 · **状态**：快路径 A/A2/B/C 已落地（含 Kimi base_url 纠偏）  
> **现网事实**：`/opt/newapi` = **SQLite** `data/one-api.db` + **容器 Redis**（bridge，`:3000`）  
> **公网**：`https://api.donglicao.com` · **客户端**：Kimi Code CLI  
> **原则**：只改能立刻提命中/稳 SSE 的项；迁库、侧车、集群全部后置。  
> **坑**：Kimi 渠道 Base 填 `https://api.kimi.com/coding`（勿带 `/v1`），否则上游 404。

相关：`NEWAPI_KIMI_CODE_CACHE_CN.md`（操作细节）· `JDCLOUD_NEWAPI_DEPLOY.md`（部署）

---

## 一句话结论

现网 Redis 中继已开，缺的是 **`CRYPTO_SECRET` / `SESSION_SECRET`、SSE 超时、Claude 渠道 Header、Kimi CLI 固定走公网网关**。  
**不要先迁 MySQL、不要上 :3001、不要恢复 LiteLLM** —— 那三样都不挡「今天就能省钱/更稳」。

---

## 0. 现网快照（已核实）

```yaml
# /opt/newapi/docker-compose.yml（2026-07-10）
services:
  redis:   # redis:7-alpine, maxmemory 256mb, allkeys-lru ✅
  new-api: # calciumion/new-api:latest, ports 3000:3000
    environment:
      REDIS_CONN_STRING=redis://redis:6379   # ✅
      MEMORY_CACHE_ENABLED=true              # ✅
      STREAMING_TIMEOUT=300                  # ⚠️ → 600
      # 缺 CRYPTO_SECRET / SESSION_SECRET    # ❌
      # 无 SQL_DSN → 用 ./data/one-api.db    # 接受，P0 不迁
```

| 做 | 不做（本周） |
|----|----------------|
| patch compose + 重启 | SQLite→MySQL |
| Web UI 勾缓存 / 加 Header | Claude :3001 侧车 |
| Kimi CLI 改 base_url | LiteLLM / 集群 / WireGuard |

---

## 1. 快路径（约 15 分钟）— 按顺序做

### Step A · 服务器一键 patch（5 min）

在仓库根目录：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\apply_newapi_fast_tune.ps1
```

或手动：

```bash
scp deploy/jdcloud/apply_newapi_fast_tune.sh root@117.72.118.95:/tmp/
ssh root@117.72.118.95 'bash /tmp/apply_newapi_fast_tune.sh'
```

脚本只做：

1. 备份 `docker-compose.yml` + `one-api.db`  
2. 写入 `/opt/newapi/.env`（`CRYPTO_SECRET` / `SESSION_SECRET`，chmod 600）  
3. 给现网 compose 补：`env_file`、`CRYPTO_SECRET`、`SESSION_SECRET`、`STREAMING_TIMEOUT=600`、`STREAM_SCANNER_MAX_BUFFER_MB=128`、`REDIS_POOL_SIZE=24`  
4. `docker compose up -d`  
5. `curl 127.0.0.1:3000/api/status`

**不改**：渠道 key、用户密码、SQLite 结构、nginx。

> 注：SQLite 有写锁。同时会话很多或出现 `database is locked` 时，再做后置迁 MySQL。

### Step A2 · 阿里云 nginx 超时（必做，约 2 min）

> **AtomCode P0**：公网经 `47.112.162.80` 反代；若只改京东云 `STREAMING_TIMEOUT=600`，阿里云 `proxy_read_timeout 300s` 仍会在 5 分钟掐断 SSE（502/504）。

```bash
ssh root@47.112.162.80
# 按实际 conf 路径调整（常见 sites-enabled / conf.d）
grep -n proxy_read_timeout /etc/nginx/sites-enabled/* /etc/nginx/conf.d/* 2>/dev/null
# 将 api.donglicao.com 相关 location 的 proxy_read_timeout / proxy_send_timeout 改为 600s
nginx -t && nginx -s reload
```

京东云本机 nginx（若也有 300s）一并改为 600s。

### Step B · Web UI（5 min）

打开 https://api.donglicao.com （用户 `root`，密码以 SQLite 为准）：

| # | 操作 | 位置 |
|---|------|------|
| 1 | 确认「启用 Redis 缓存」= 开 | 系统设置 → 运营设置 |
| 2 | 失败重试次数 ≥ 2 | 同上 |
| 3 | 关闭用户注册 | 系统设置 |
| 4 | Claude 渠道 → 自定义 Header | `anthropic-beta: prompt-caching-2024-07-01` |
| 5 | Kimi 渠道（若无） | 类型 OpenAI；Base `https://api.kimi.com/coding`（**勿**写 `/v1` 后缀，否则 NewAPI 会拼成错误路径 404）；**密钥填 Kimi/月之暗面官方 key**；模型 `kimi-for-coding,kimi-for-coding-highspeed`；优先级 10 |
| 6 | 复制/确认 sk 令牌给 CLI | 令牌管理 |

模板：`deploy/jdcloud/kimi_code_channels.example.json`。

### Step C · Kimi Code CLI（3 min）

编辑 `~/.kimi-code/config.toml`（只改 provider，勿动 OAuth）：

```toml
default_model = "newapi/kimi-for-coding-highspeed"

[providers.newapi]
type = "openai"
base_url = "https://api.donglicao.com/v1"
api_key = "sk-你的令牌"

[models."newapi/kimi-for-coding-highspeed"]
provider = "newapi"
model = "kimi-for-coding-highspeed"
display_name = "Kimi via NewAPI"

[models."newapi/claude-opus-4-6"]
provider = "newapi"
model = "claude-opus-4-6"
display_name = "Claude via NewAPI (cache)"
```

**同会话不要换模型**（前缀一变，上游 cache 全废）。

### Step D · 验收（2 min）

```powershell
# 公网 status + SSH 验 CRYPTO/STREAMING/Redis + Kimi 冒烟 + Claude 双请求 cache_read
.\.venv\Scripts\python.exe scripts\check_newapi_cache_health.py --host api.donglicao.com
```

| 检查 | 通过 |
|------|------|
| `/api/status` | `success: true` |
| 容器 `CRYPTO_SECRET` | 非空（探针 SSH 自动验） |
| `STREAMING_TIMEOUT` | `600` |
| Redis | `PING=PONG` |
| Kimi `kimi-for-coding-highspeed` | HTTP 200 |
| Claude 同前缀第 2 次 | `cache_read_input_tokens>0`（无字段则 WARN，不硬失败） |
| `:3001` 侧车 | 默认 SKIP（`--require-sidecar` 才硬验） |

每日备份（后置-2 本地）：`powershell -File scripts\deploy_newapi_backup.ps1`

---

## 2. 为什么这样最快

```
L0 客户端固定 model/base_url     ← Step C（零服务端风险）
L1 CRYPTO + Redis 中继完整       ← Step A（已有 Redis，只差密钥）
L2 Claude anthropic-beta         ← Step B（纯 UI，立刻影响上游计费）
SSE 600s                         ← Step A（Kimi 长任务不断流）
```

迁 MySQL / 侧车 / 双层 nginx 改造：**不提升「今天」的 cache_read**，全部放到 §4 后置。

---

## 3. 回滚（30 秒）

```bash
cd /opt/newapi
ls -1 docker-compose.yml.bak.*
cp "$(ls -t docker-compose.yml.bak.* | head -1)" docker-compose.yml
docker compose up -d
# 数据一般无需回滚；若误操作：
# cp "$(ls -t data/one-api.db.bak.* | head -1)" data/one-api.db && docker compose restart new-api
```

若 Claude 验收无 `cache_read_input_tokens`：先确认 Header 已挂且请求走 `:3000`；上游不支持则去掉 Header 降级，或换会回传 cache 字段的上游。

---

## 4. 后置项（进度 2026-07-10）

| 优先级 | 项 | 状态 |
|--------|-----|------|
| 后置-1 | SQLite→MySQL | **已完成**：`network_mode: host` + `SQL_DSN`→`127.0.0.1:3306`；脚本 `deploy/jdcloud/pure_mysql_mig.py` |
| 后置-2 | 每日 OSS 备份 | **本地 cron 已有**；OSS 需先装 `ossutil64` 并设 `NEWAPI_OSS_URI`（现网无 CLI，暂未推远端） |
| 后置-3 | Claude `:3001` | **已有** `claude-cache-proxy.service`（Anthropic Messages 转换 + cache），不必再起 new-api 侧车 |
| 后置-4 | 文档对齐 MySQL | 本轮更新 runbook / 本文件 |
| 后置-5 | Attribution Header | 代理侧可剥动态戳；见 `claude-cache-proxy` 的 `cch=` 正则；完整 Header 剥离见运维说明 |
| 后置-6 | 剥离 cch | **已在代理完成**（内容里 `cch=` 视为动态噪声剥离）；勿再叠一层 |

### 现网拓扑（迁库后）

```
Kimi CLI → https://api.donglicao.com → 阿里云 nginx → 京东云 :3000
  new-api (host network) → MySQL 127.0.0.1:3306 + Redis 127.0.0.1:6379
Claude 优化路径 → :3001 claude-cache-proxy → 上游 Anthropic 兼容 / 回源 :3000
```

**坑**：Docker bridge 容器访问不了宿主机 `:3306`（`nc` 失败）→ 必须 `network_mode: host`。  
**坑**：Redis 密码含 `/+=` 时 `REDIS_CONN_STRING` 必须 URL-encode。  
**坑**：compose 里不要写 `SQL_DSN=${SQL_DSN}`（`&` 会被截断）；只放 `.env` + `env_file`。

完整背景与社区链接仍见本文件旧版论述归档：下文「附录」。

---

## 5. 明确不做

- ❌ 恢复 LiteLLM  
- ❌ Cursor 流量进 NewAPI  
- ❌ nginx 缓存 `/v1/*`  
- ❌ 未备份就迁库  
- ❌ 为「完美架构」拖延 Step A–C  

---

## 附录 A · 缓存分层（备忘）

| 层 | 机制 | 本周动作 |
|----|------|----------|
| L0 | 会话内固定模型/工具 | Step C |
| L1 | NewAPI Redis + CRYPTO | Step A |
| L2 | 上游 Prompt Cache | Step B Header |

## 附录 B · 社区要点（精简）

| 来源 | 要点 |
|------|------|
| [newapi 环境变量](https://docs.newapi.pro/zh/docs/installation/config-maintenance/environment-variables) | CRYPTO_SECRET + Redis |
| [linux.do/2049973](https://linux.do/t/topic/2049973) | Attribution 戳打爆 cache（Claude Code） |
| [linux.do/1613608](https://linux.do/t/topic/1613608) | 变化 header → 命中率骤降 |
| [linux.do/2043725](https://linux.do/t/topic/2043725) | 上游不回传 cache 字段则换渠道 |

## 附录 C · 资产

| 路径 | 用途 |
|------|------|
| `deploy/jdcloud/apply_newapi_fast_tune.sh` | 现网一键 patch |
| `scripts/apply_newapi_fast_tune.ps1` | Windows 推送执行 |
| `scripts/check_newapi_cache_health.py` | 健康检查（status/env/Redis/Kimi/Claude cache） |
| `deploy/jdcloud/newapi_backup.sh` | 每日 SQLite 备份 |
| `scripts/deploy_newapi_backup.ps1` | 推送备份脚本 + cron |
| `config/kimi_code_newapi.example.toml` | CLI 片段 |

## 变更记录

| 日期 | 内容 |
|------|------|
| 2026-07-10 | 初版详细方案 |
| 2026-07-10 | **快路径版**：按现网 SQLite+Redis 压缩为 15min Step A–D；迁库后置 |
| 2026-07-10 | **AtomCode A2A 审查**：纳入 Step A2（阿里云 nginx 600s）、回滚/渠道 key/脚本 NEWAPI_DIR；见 `ATOMCODE_REVIEW_NEWAPI_PLAN_20260710.md` |
| 2026-07-10 | **下一步**：强化 `check_newapi_cache_health.py`；落地 `newapi_backup.sh` 每日 SQLite 备份 |
| 2026-07-10 | **后置顺序落地**：MySQL 迁库（host network）+ mysqldump 备份 + 确认 :3001 proxy + Attribution Header 剥离 + 文档对齐 |
