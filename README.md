# NewAPI 运维资产（LiMa / 京东云）

本仓库存放 **NewAPI 网关** 在京东云上的部署、备份、Kimi/Claude 缓存调优脚本与文档。  
**不含密钥**；密码与 token 只放服务器 `/opt/newapi/.env`（及本机私有配置）。

公网：`https://api.donglicao.com`  
节点：`117.72.118.95`（京东云）· 边缘：`47.112.162.80`（阿里云反代）

## 现网要点（2026-07）

- 数据：**MySQL** `newapi@127.0.0.1`（已从 SQLite 迁出）
- `new-api`：`network_mode: host` + 宿主机 Redis（compose Redis 已退役）
- Claude：nginx 将 `/v1/chat/completions`、`/v1/messages` → `claude-cache-proxy :3001`（无需 SSH 隧道）
- 备份：每日 cron + **异地 SCP 到阿里云**；可选 `NEWAPI_OSS_URI`

## 目录

| 路径 | 说明 |
|------|------|
| `deploy/` | 服务器脚本、compose 模板、nginx、迁移/备份 |
| `scripts/` | Windows 推送、健康检查（默认不烧 Claude 额度） |
| `docs/` | 部署 runbook、缓存方案、改善计划 |
| `config/` | Kimi Code CLI 示例（无密钥） |

## 常用命令

```powershell
# 快路径调优（服务器）
powershell -File scripts/apply_newapi_fast_tune.ps1

# 健康检查（不发 Claude chat；可选 --claude-cache）
python scripts/check_newapi_cache_health.py --host api.donglicao.com --skip-chat

# Claude 路径自检（仅 systemd/nginx，不耗额度）
python scripts/ensure_claude_cache_path.py

# 部署每日备份 + cron
powershell -File scripts/deploy_newapi_backup.ps1
```

SSH 密码请用环境变量，勿写入仓库：

```powershell
$env:LIMA_JDCLOUD_SSH_PASS = "..."
$env:LIMA_JDCLOUD_SERVER = "117.72.118.95"
```

## 安全

- 禁止提交 `.env`、API Key、VPS 密码
- `docker-compose` 中 **不要** 写 `SQL_DSN=${SQL_DSN}`（`&` 会被截断）；DSN 只放 `.env` + `env_file`
- Redis 密码含 `/+=` 时必须 URL-encode

## License

内部运维资产；与上游 [Calcium-Ion/new-api](https://github.com/Calcium-Ion/new-api) 无关，本仓不包含 NewAPI 源码。
