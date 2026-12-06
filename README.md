# KnowAss · 私有知识助手

基于 [AnythingLLM](https://github.com/Mintplex-Labs/anything-llm) 的设计理论与工程实践，从零构建的**私有化知识助手**：

- **工作区（Workspace）隔离**：每个工作区拥有独立文档、向量命名空间、系统提示词与模型参数。
- **两种文档模式**：`Attach`（线程级全文附件）与 `Embed`（持久化 RAG）。
- **两阶段 RAG 流水线**：解析 → 清洗 → 分块 → 向量化 → 入库；向量 + BM25 混合召回 → 加权 RRF（工作区可调两路权重与重排候选数）→ CrossEncoder 重排 → 上下文组装 → 带引用生成。
- **多格式解析**：PDF/Office/Markdown/网页/图片 OCR/音频转写（faster-whisper）。
- **采集器生态**：网页/站点抓取、RSS、Sitemap、YouTube 字幕、GitHub / GitLab 仓库文档、Confluence 页面，预览后一键加入工作区并自动去重。
- **定时同步**：采集类文档可设置同步间隔，由 Worker 按到期时间重新抓取并原地重建向量；Redis 锁保证多副本只执行一次。
- **图片视觉对话**：知识库问答/自由对话可附带最多 4 张图片（上传或粘贴），按 Provider 转换为 OpenAI / Anthropic / Gemini 的多模态消息；Agent 模式暂不支持图片。
- **Provider-Agnostic**：LLM / Embedding / VectorDB / Reranker 统一适配器；支持 OpenAI 兼容、Ollama、Anthropic、Gemini、Azure OpenAI、DeepSeek、Cohere、Qdrant、Chroma，并可在工作区级覆盖全局配置。
- **Agent + MCP**：单 Agent 工具调用循环（同一轮并行执行多个工具），以及 Supervisor + 研究员/网页调查员的多 Agent 协作（并行委派、共享引用、审稿修订、轨迹回放）；MCP 外部工具带工具缓存、健康检查、超时与重试。
- **Agent Flows**：把检索、记忆、模型、工具与条件分支串成可复用流水线；可视化编排、逐步轨迹、可单独运行。
- **长期记忆**：从对话中提炼事实/偏好/反思，按语义检索后注入提示词；支持手动写入、查看、删除与关闭。
- **嵌入挂件**：工作区可生成嵌入脚本，把悬浮问答挂到任意站点；密钥哈希存储、可轮换、可随时停用，带会话限流。
- **斜杠命令**：`/query`、`/chat`、`/agent`、`/multi`、`/memory on|off`、`/help`，输入框内即时提示命令。
- **多用户与 RBAC**：工作区成员、API Key（scope + 过期时间）、token 版本失效、审计日志与 CSV 导出；公开注册默认关闭，支持邀请码。
- **数据治理**：工作区文档/存储配额、保留期自动清理、管理员用量视图。
- **可观测与限流**：Prometheus `/metrics`（Bearer token 保护）、请求 ID/结构化日志、`/health/live`、`/health/ready`；Redis 原子滑动窗口限流（多副本一致），超限返回 `429` 与 `Retry-After`。

## 技术栈

| 层 | 选型 |
|---|---|
| 前端 | React 18 · TypeScript · Vite · TanStack Query · Tailwind · SSE |
| 后端 | Python 3.12 · FastAPI · SQLAlchemy 2 · Alembic · Pydantic v2 |
| 任务 | Redis · arq Worker |
| 数据库 | PostgreSQL 16 |
| 向量库 | Qdrant（默认）/ Chroma（可选，安装 `chromadb` 后启用） |
| 推理 | 宿主机现有 llama.cpp / Ollama（`http://localhost:11434`）或 OpenAI 兼容云 API |
| 部署 | Docker Compose |

## 快速开始

### 1. 准备环境变量

```bash
cp .env.example .env
# 必填：生成两个独立密钥，不能留空
python -c "import secrets; print(secrets.token_urlsafe(48))"   # JWT_SECRET
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"  # ENCRYPTION_KEY
# 再设置 ADMIN_PASSWORD、数据库密码与 LLM / Embedding 地址
```

> 应用启动时会拒绝默认/过短的 `JWT_SECRET` 与空 `ENCRYPTION_KEY`；生产模式还会拒绝 `APP_DEBUG=true`、通配 `TRUSTED_HOSTS` 和 `AUTO_MIGRATE=true`。

### 2. 一键启动（Docker）

```bash
docker compose up -d --build
```

访问 `http://localhost:3000`，使用 `.env` 中的 `ADMIN_USERNAME` / `ADMIN_PASSWORD` 登录；首次启动后建议删除 `ADMIN_PASSWORD` 并改用管理员重置接口。

### 3. 本地开发（不使用 Docker）

`.env` 默认使用 Docker 服务名（`postgres` / `redis` / `qdrant`）。在宿主机直接运行时，先启动依赖并覆盖地址：

```bash
# 只启动依赖服务
docker compose up -d postgres redis qdrant

# 后端（在仓库根目录执行）
export DATABASE_URL=postgresql+asyncpg://knowass:<POSTGRES_PASSWORD>@localhost:5432/knowass
export REDIS_URL=redis://localhost:6381/0
export QDRANT_URL=http://localhost:6335
export LLM_BASE_URL=http://localhost:11434/v1
export EMBEDDING_BASE_URL=http://localhost:11434

cd backend
# CPU 版 torch（如本机已有 CUDA torch 可跳过）
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload --port 8000

# 前端
cd ../frontend
npm install
npm run dev
```

- API 文档：`http://localhost:8000/api/docs`
- 前端：`http://localhost:5173`
- 首次登录后可在个人 API Key 接口创建 `X-API-Key`，供脚本调用。

## 宿主机 llama.cpp / Ollama

项目默认连接宿主机 `http://localhost:11434` 的本地推理服务：

- **Ollama**：`LLM_PROVIDER=ollama`，`LLM_BASE_URL=http://localhost:11434`；或使用 OpenAI 兼容模式 `LLM_PROVIDER=openai_compatible`，`LLM_BASE_URL=http://localhost:11434/v1`（当前 `.env` 默认后者）。
- **llama.cpp / 任意 OpenAI 兼容服务**：`LLM_PROVIDER=openai_compatible`，`LLM_BASE_URL=http://localhost:11434/v1`。
- **Embedding**：`EMBEDDING_PROVIDER=ollama`，`EMBEDDING_BASE_URL=http://localhost:11434`，`EMBEDDING_MODEL=nomic-embed-text`。

> Ollama 本身基于 llama.cpp。若你直接运行 `llama-server`，把 `LLM_BASE_URL` 指向其 `/v1` 地址即可。
> 8GB 显存建议使用 7B/8B 的 Q4 量化模型（如 `qwen2.5:7b-instruct-q4_K_M`）。

## 采集网页与在线文档

工作区「文档库」页提供采集器，先预览正文再写入知识库：

| 采集器 | 输入 | 说明 |
|---|---|---|
| 网页 | 页面 URL | 支持同站一层爬取；静态 HTML 用 trafilatura/BeautifulSoup；PDF 链接走解析器 |
| YouTube | 视频 URL | 已内置 `youtube-transcript-api`，按语言优先级取字幕 |
| GitHub | 仓库 URL | 读取 README 与最多 20 个 Markdown/文本文件；`GITHUB_TOKEN` 可避免匿名限流 |
| Confluence | 页面 URL 或 pageId | 需要用户名 + API Token；自动补 `/wiki` 与 REST 路径 |
| RSS / Atom | Feed URL | 按条目抓取正文，可用 `RSS_MAX_ITEMS` 限制 |
| Sitemap | sitemap.xml / 站点首页 | 支持 sitemap index，逐条抓取正文 |
| GitLab | 仓库 URL | 读取 README 与最多 20 个 Markdown/文本文件；支持 `GITLAB_TOKEN` 与自建实例 |

采集内容以 Markdown 文档写入 `storage/collected/`，与上传文档走同一套分块/嵌入流程；相同正文按内容哈希去重。相关环境变量：

```dotenv
COLLECTOR_ALLOW_PRIVATE_URLS=false   # 允许采集内网/自建服务时设为 true
COLLECTOR_MAX_BYTES=5000000
COLLECTOR_MAX_PAGES=10
COLLECTOR_TIMEOUT_SECONDS=30
GITHUB_TOKEN=
GITLAB_TOKEN=
GITLAB_BASE_URL=https://gitlab.com
RSS_MAX_ITEMS=20
YOUTUBE_LANGUAGES=zh-Hans,zh,en
```

## 测试

```bash
cd backend
pip install -r requirements-dev.txt
pytest -q          # 72 个测试：API 流程、Provider 矩阵、采集器、多 Agent、Agent Flows、长期记忆、MCP、评测、解析/重排适配器
ruff check app tests
```

评测（需先有工作区与已嵌入文档）：

```bash
python -m app.evaluation.runner --dataset evaluation/datasets/example.jsonl \
  --workspace-id <id> --generation --min-groundedness 0.8
```

前端：

```bash
cd frontend
npm ci
npm run typecheck
npm test           # Vitest + Testing Library
npm run build      # tsc -b + vite build
```

## 目录结构

```
KnowAss/
├── backend/      FastAPI 服务、Provider、解析器、Agent、Worker
├── frontend/     React SPA
├── docs/         架构 / RAG / API / 部署文档
├── storage/      上传原件与缓存（gitignore）
├── docker-compose.yml
└── .env.example
```

## 生产部署

生产环境使用 Caddy 自动 HTTPS、Redis 限流、Prometheus + Grafana 监控，以及 Postgres/Qdrant 成对备份：

```bash
cp .env.production.example .env
# 填入 DOMAIN、密钥、METRICS_TOKEN、GRAFANA_ADMIN_PASSWORD
cp deploy/metrics_token.example deploy/metrics_token  # 内容与 METRICS_TOKEN 一致
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```

备份与恢复：

```bash
deploy/backup.sh                       # 输出 backups/<UTC 时间戳>/
deploy/restore.sh backups/<时间戳>
```

详见 [部署运维](docs/deployment.md) 与 [生产运维手册](docs/operations.md)。

## 文档

- [架构设计](docs/architecture.md)
- [RAG 流水线](docs/rag-pipeline.md)
- [API 参考](docs/api.md)
- [部署运维](docs/deployment.md)
- [评测与回归](docs/evaluation.md)
