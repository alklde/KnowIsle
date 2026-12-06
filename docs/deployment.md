# 部署与运维

## 1. 依赖

- Docker 24+ / Docker Compose v2
- 宿主机本地推理服务（llama.cpp / Ollama）监听 `11434`
- GPU（可选）：8GB 显存建议 7B/8B Q4 量化模型

## 2. 环境变量

复制 `.env.example` 为 `.env`，关键项：

```dotenv
# 构建加速（可选，国内网络建议）
PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
NPM_REGISTRY=https://registry.npmmirror.com

# 数据库
POSTGRES_USER=knowass
POSTGRES_PASSWORD=change-me
POSTGRES_DB=knowass
POSTGRES_PORT=5432
DATABASE_URL=postgresql+asyncpg://knowass:change-me@postgres:5432/knowass

# Redis（REDIS_PORT 为宿主端口）
REDIS_URL=redis://redis:6379/0
REDIS_PORT=6381

# Qdrant（QDRANT_*_PORT 为宿主端口）
QDRANT_URL=http://qdrant:6333
QDRANT_API_KEY=
QDRANT_HTTP_PORT=6335
QDRANT_GRPC_PORT=6336

# 安全
JWT_SECRET=please-change-this-to-a-long-random-string
JWT_ACCESS_TTL_MINUTES=60
JWT_REFRESH_TTL_DAYS=14
ENCRYPTION_KEY=   # 32-byte base64，用于 Provider 密钥加密

# 初始管理员
ADMIN_USERNAME=admin
ADMIN_PASSWORD=changeme

# 本地推理（宿主机）
LLM_PROVIDER=openai_compatible
LLM_BASE_URL=http://host.docker.internal:11434/v1
LLM_MODEL=qwen2.5:3b   # 8GB 显存可用 3B；更大显存可换 7B
LLM_API_KEY=not-needed

EMBEDDING_PROVIDER=ollama
EMBEDDING_BASE_URL=http://host.docker.internal:11434
EMBEDDING_MODEL=nomic-embed-text
EMBEDDING_DIM=768

# 音频转写（faster-whisper；首次使用会下载模型）
WHISPER_MODEL=small
WHISPER_DEVICE=auto
WHISPER_COMPUTE_TYPE=int8
WHISPER_LANGUAGE=

# 重排（可选；镜像已安装 sentence-transformers + CPU torch）
RERANKER_PROVIDER=none
RERANKER_MODEL=BAAI/bge-reranker-base

# 文件存储
STORAGE_DIR=/app/storage
MAX_UPLOAD_MB=100

# 采集器（网页 / YouTube / GitHub / Confluence）
COLLECTOR_ALLOW_PRIVATE_URLS=false
COLLECTOR_MAX_BYTES=5000000
COLLECTOR_MAX_PAGES=10
COLLECTOR_TIMEOUT_SECONDS=30
GITHUB_TOKEN=                 # 可选，提高 GitHub API 限额
YOUTUBE_LANGUAGES=zh-Hans,zh,en

# 可观测性与限流（单进程内存；多副本请用网关/Redis 限流）
RATE_LIMIT_ENABLED=true
RATE_LIMIT_CHAT_PER_MINUTE=60
RATE_LIMIT_UPLOAD_PER_MINUTE=20
```

> Linux 下 `host.docker.internal` 需要 `extra_hosts: ["host.docker.internal:host-gateway"]`（compose 已配置）。

生成密钥：

```bash
openssl rand -hex 32        # JWT_SECRET
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"  # ENCRYPTION_KEY
```

## 3. Docker Compose 拓扑

| 服务 | 端口 | 说明 |
|---|---|---|
| `web` | 3000 | Nginx 托管 React 构建产物，反代 `/api` |
| `api` | 8000 | FastAPI |
| `worker` | - | arq 摄入任务 |
| `postgres` | `${POSTGRES_PORT:-5432}` → 5432 | PostgreSQL 16 |
| `redis` | `${REDIS_PORT:-6381}` → 6379 | 队列/缓存（宿主端口默认避让已有 Redis） |
| `qdrant` | `${QDRANT_HTTP_PORT:-6335}` → 6333 / `${QDRANT_GRPC_PORT:-6336}` → 6334 | 向量库（宿主端口默认避让已有 Qdrant） |

容器内服务仍通过 `postgres:5432`、`redis:6379`、`qdrant:6333` 互联；上表左侧为宿主机映射端口。
本地推理不放进 compose，直接使用宿主机服务；如需要可自行添加 `ollama` 服务并配置 GPU。

向量库默认 Qdrant。若改用 Chroma，在设置页把 VectorStore Provider 切到 `chroma`，并在 API/Worker 镜像安装 `chromadb`（可选依赖，未安装时设置页会标记为不可用），把地址填成 Chroma Server 的 HTTP 地址。
构建镜像时可通过 `PIP_INDEX_URL` / `NPM_REGISTRY` / `TORCH_INDEX_URL` 使用国内镜像加速；默认仍为官方源。CPU 版 torch 由 `TORCH_INDEX_URL` 安装，避免拉取 CUDA 依赖。音频/重排模型首次使用会从 Hugging Face 下载，国内可设置 `HF_ENDPOINT=https://hf-mirror.com`，并适当提高 `HF_HUB_ETAG_TIMEOUT` / `HF_HUB_DOWNLOAD_TIMEOUT`。

```bash
docker compose up -d --build
docker compose logs -f api worker
docker compose exec api alembic upgrade head   # 首次或升级
```

## 4. 数据库迁移

```bash
cd backend
alembic revision --autogenerate -m "add xxx"
alembic upgrade head
```

开发环境首次启动 API 会自动执行迁移与管理员初始化（`AUTO_MIGRATE=true`）。生产环境必须设为 `false`，并在发布流程中单独执行 `alembic upgrade head`。

## 5. 备份

Postgres 与 Qdrant 必须成对备份，否则文档行与向量会不一致。仓库提供脚本：

```bash
deploy/backup.sh
deploy/restore.sh backups/<timestamp>
```

脚本会 `pg_dump` 全库、为每个 Qdrant collection 创建并下载 snapshot，并输出 `manifest.txt` 与 `SHA256SUMS`。生产建议用 `deploy/knowass-backup.timer` 每日执行，并把备份复制到另一台机器或对象存储。详见 [生产运维手册](operations.md)。

## 6. 升级

1. 备份数据库与 `storage/`
2. 拉取新代码，`docker compose build`
3. `alembic upgrade head`
4. 滚动重启 `api`、`worker`、`web`

## 7. 监控与排障

- 健康检查：`curl http://localhost:8000/api/v1/health`
- 日志：`docker compose logs -f api worker`
- 常见问题：
  - **LLM 连接失败**：容器内 `curl http://host.docker.internal:11434/v1/models`
  - **嵌入维度不一致**：更换 embedding 模型后需重建工作区 collection
  - **worker 不消费**：检查 Redis 连通与 `arq` 启动日志
  - **构建很慢**：在 `.env` 设置 `PIP_INDEX_URL`、`NPM_REGISTRY` 后重新 `docker compose build`
  - **Qdrant 无结果**：确认 collection 名 `ws_<uuid>`、payload 过滤条件

## 8. 生产部署

使用 `docker-compose.prod.yml` 叠加基础编排：Caddy 自动 HTTPS、关闭 API/数据库直连端口、Redis 限流、Prometheus + Grafana。

```bash
cp .env.production.example .env
cp deploy/metrics_token.example deploy/metrics_token
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```

上线前必须：

- 生成独立的 `JWT_SECRET` 与 `ENCRYPTION_KEY`，设置 `ALLOW_REGISTRATION=false`。
- `TRUSTED_HOSTS` 填真实域名，`CORS_ORIGINS` 只含 HTTPS 前端。
- `AUTO_MIGRATE=false`，发布流程里单独迁移。
- 只暴露 80/443；数据库、Redis、Qdrant、API 不映射公网。
- 首次创建管理员后删除 `ADMIN_PASSWORD`，通过管理员重置接口轮换。

多副本、密钥轮换、告警、备份恢复与故障排查见 [生产运维手册](operations.md)。
