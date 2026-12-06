# 生产运维手册

面向已经跑通 Docker Compose 的部署者，覆盖安全边界、可观测性、多副本、备份恢复与常见故障。

## 1. 上线前检查

- `APP_ENV=production`、`APP_DEBUG=false`、`AUTO_MIGRATE=false`。
- `JWT_SECRET` 与 `ENCRYPTION_KEY` 独立生成，均不得使用示例值；`ENCRYPTION_KEY` 用 Fernet key。
- `ADMIN_PASSWORD` 只用于首次创建管理员，登录后删除并调用管理员重置接口轮换。
- `ALLOW_REGISTRATION=false`；如需开放注册，设置 `REGISTRATION_INVITE_CODE` 并定期轮换。
- `TRUSTED_HOSTS` 填真实域名，`CORS_ORIGINS` 只填 HTTPS 前端地址。
- `RATE_LIMIT_BACKEND=redis`，保证多副本共享限流窗口。
- `METRICS_TOKEN` 非空，且 `deploy/metrics_token` 文件内容与之一致。
- 只暴露 Caddy 的 80/443；Postgres、Redis、Qdrant、API 不映射到公网。

检查命令：

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml config
curl -fsS https://$DOMAIN/api/v1/health/ready
curl -fsS -H "Authorization: Bearer $METRICS_TOKEN" https://$DOMAIN/metrics | head
```

## 2. 密钥与账号

### 轮换 JWT_SECRET

JWT 是无状态的，轮换会立即使所有 access/refresh token 失效。选低峰期：

1. 更新 `.env` 的 `JWT_SECRET`。
2. `docker compose up -d api worker`。
3. 通知用户重新登录。

### 轮换 ENCRYPTION_KEY

Provider API Key 以 Fernet 加密存储，轮换需要保留旧 key 才能解密历史值：

1. 把当前 key 写入 `ENCRYPTION_KEY_PREVIOUS`，新 key 写入 `ENCRYPTION_KEY`。
2. 重启 api/worker。
3. 在设置页重新保存一次 Provider 配置，或运行一次性重加密脚本（待补）后移除 `ENCRYPTION_KEY_PREVIOUS`。
4. 旧 key 保留期间不要删除。

### 失效某个用户的全部会话

管理员重置密码会把 `token_version + 1`，该用户所有 JWT 立即失效；API Key 不受影响，需要单独删除。

### API Key 权限

创建时选择 scope：`read`、`chat`、`documents`、`admin`。空 scope 等同全量，仅为兼容旧 Key；新 Key 建议最小权限 + 过期时间。

## 3. 可观测性

- `/metrics`：Prometheus 文本格式，需 `Authorization: Bearer $METRICS_TOKEN`（未配置 token 时端点返回 404）。
- `/api/v1/health/live`：进程存活。
- `/api/v1/health/ready`：数据库、Redis、Qdrant 就绪。
- 日志：`LOG_FORMAT=json` 输出结构化日志，含 `request_id`、方法、路径、状态码、耗时；反向代理透传 `X-Request-ID` 可串联 Caddy 与 API。
- 管理员仍可访问 `/api/v1/system/metrics` 获取进程内快照（兼容旧前端）。

Prometheus/Grafana 已包含在 `docker-compose.prod.yml`：

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d prometheus grafana
```

Grafana 默认不允许注册，使用 `GRAFANA_ADMIN_PASSWORD` 登录，`KnowAss overview` 仪表盘会自动加载。

关键告警建议：

| 告警 | 表达式示例 |
|---|---|
| 5xx 比例 | `sum(rate(knowass_http_requests_total{status=~"5.."}[5m])) / sum(rate(knowass_http_requests_total[5m])) > 0.05` |
| p95 延迟 | `histogram_quantile(0.95, sum(rate(knowass_http_request_duration_seconds_bucket[5m])) by (le)) > 5` |
| 限流激增 | `sum(rate(knowass_rate_limited_total[5m])) > 10` |
| Worker 失败 | `sum(rate(knowass_jobs_total{status="failed"}[15m])) > 0` |

## 4. 多副本与高可用

API 与 Worker 都可以水平扩展，但需要满足：

- 所有副本共享同一个 Postgres、Redis、Qdrant 与 `./storage`（NFS/对象存储挂载；本地磁盘会导致附件 404）。
- Redis 限流是跨副本一致的；不要使用 `RATE_LIMIT_BACKEND=memory` 跑多副本。
- 定时同步/清理任务用 Redis `SET NX` 选主，只有一个副本执行 cron；不要额外跑重复的 cron。
- SSE 是普通 HTTP 长连接，Caddy/Nginx 需要关闭响应缓冲；当前 Caddy 配置默认逐跳转发，无需 sticky session。
- `AUTO_MIGRATE=false`，迁移单独执行一次 `alembic upgrade head`，不要在滚动发布时并发迁移。
- Worker 的 `max_jobs` 按副本数调整；向量库与 Embedding 服务要能承受并发。

扩容示例：

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --scale api=3 --scale worker=2
```

## 5. 备份与恢复

`deploy/backup.sh` 会：

1. `pg_dump` 全库并 gzip。
2. 为每个 Qdrant collection 创建 snapshot 并下载。
3. 写 `manifest.txt` 与 `SHA256SUMS`。

```bash
deploy/backup.sh
# 把 backups/<timestamp>/ 复制到另一台机器或对象存储
```

恢复（会先停止写入；`restore.sh` 会删除并重建 Postgres 表与同名 Qdrant collection）：

```bash
docker compose stop api worker
deploy/restore.sh backups/<timestamp>
docker compose restart api worker
```

注意：

- Postgres 与 Qdrant 必须成对恢复，否则 `documents` 行与向量会不一致。
- 备份包含用户数据与加密后的 Provider 密钥；备份文件按敏感数据管理。
- 生产 Compose 把 Qdrant 只映射到 `127.0.0.1:6335`，`deploy/backup.sh` 默认通过 `QDRANT_BACKUP_URL` 访问；如改端口请同步修改。
- 建议用 systemd timer 每日执行 `deploy/knowass-backup.{service,timer}`，并监控备份目录增长与最近成功时间。
- 恢复前先停 api/worker，避免写入竞争；恢复后执行一次 `alembic upgrade head`。
- `backup.sh` / `restore.sh` 支持 `ENV_FILE=/path/to/env`，便于在隔离库上做恢复演练。

## 6. 数据治理

- 工作区配额：`max_documents`、`max_storage_mb`，可在工作区设置中调整；超限返回 409。
- 保留期：`retention_days > 0` 时，Worker 每日清理该工作区中超过保留期的文档。
- 审计保留：`AUDIT_RETENTION_DAYS` 控制审计日志清理；管理员可用 `GET /api/v1/admin/audit/export` 导出 CSV。
- 聊天图片：签名 URL 有效期 7 天；Worker 清理 30 天前的 `chat_uploads`，对应文件一并删除。
- 未被任何工作区引用的上传文档不会自动删除，避免误删用户“我的文档”；由用户手动删除或管理员按需清理。

## 7. 定时同步

采集类文档（网页/RSS/Sitemap/GitHub/GitLab/YouTube/Confluence）在文档库中打开“定时同步”：

- `sync_interval_minutes` 最小 15 分钟。
- `next_sync_at` 到期后由 Worker 重新抓取；正文哈希变化才重建向量。
- 立即同步把 `next_sync_at` 设为当前时间，由下一轮 cron 领取。
- 源站删除/改版会记录失败与错误信息，不会删除已有向量。

## 8. 视觉多模态

- `LLM_VISION_ENABLED=true` 且当前 LLM 模型支持图片。
- `CHAT_IMAGE_MAX_MB`、`CHAT_IMAGE_ALLOWED_TYPES` 控制上传限制。
- 图片只在 `query`/`chat` 模式生效；`agent`/`multi` 明确拒绝，避免工具循环里产生不可控的图片上下文。
- 图片通过签名 URL 提供给模型，不写入消息正文；`Message.images` 只保存元数据。

## 9. 常见故障

| 现象 | 排查 |
|---|---|
| 启动报 JWT_SECRET/ENCRYPTION_KEY 校验失败 | 检查 `.env` 是否为空或仍是示例值；生产检查 APP_DEBUG/TRUSTED_HOSTS/AUTO_MIGRATE |
| 多副本下限流不准 | 确认 `RATE_LIMIT_BACKEND=redis` 且所有副本连同一 Redis |
| `/metrics` 404 | 未设置 `METRICS_TOKEN` 时端点关闭；设置后需带 Bearer |
| 上传后另一副本 404 | `./storage` 不是共享存储 |
| 同步不执行 | 确认 worker 在跑、`SYNC_ENABLED=true`、`next_sync_at` 已到期、Redis 锁未被占用 |
| 图片 400 | 检查模型是否支持视觉、`LLM_VISION_ENABLED`、MIME/大小限制 |
| 恢复后引用错乱 | Postgres 与 Qdrant 不是同一时间点备份，需成对回滚 |
