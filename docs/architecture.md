# 架构设计

## 1. 设计目标

KnowAss 借鉴 AnythingLLM 的核心思想，构建一个**完全私有、可插拔、可扩展**的知识助手：

1. **私有优先**：默认不向外部发送任何内容，推理、嵌入、向量检索全部本地化。
2. **工作区隔离**：文档、向量、提示词、模型参数、会话均以工作区为边界。
3. **可插拔**：LLM、Embedding、VectorDB、Reranker 通过统一接口抽象。
4. **可追溯**：回答必须携带来源引用；摄入、检索、Agent 运行全程可观测。
5. **工程规范**：分层清晰、配置化、测试覆盖、Docker 一键启动。

## 2. 总体架构

```
┌──────────────────────────────────────────────────────────────┐
│                    Client (React SPA + SSE)                   │
└───────────────────────────────┬──────────────────────────────┘
                                │ HTTPS / JSON / SSE
┌───────────────────────────────▼──────────────────────────────┐
│                        FastAPI API 网关                       │
│  鉴权/RBAC · 工作区 · 文档 · 线程 · 对话 · 设置 · 管理 · MCP   │
└───────┬──────────────────┬──────────────────┬────────────────┘
        │                  │                  │
┌───────▼───────┐  ┌───────▼────────┐  ┌──────▼───────────────┐
│  Service 层   │  │  Provider 层   │  │     Agent 子系统      │
│ ingestion     │  │ LLM            │  │ ReAct/FC loop        │
│ retrieval     │  │ Embedding      │  │ builtin tools        │
│ chat          │  │ VectorStore    │  │ MCP client           │
│ workspace     │  │ Reranker       │  │ run trace            │
│ auth          │  │ registry       │  └──────────────────────┘
└───────┬───────┘  └───────┬────────┘
        │                  │
┌───────▼───────┐  ┌───────▼────────┐  ┌──────────────────────┐
│ arq Worker    │  │ 本地/云模型     │  │ Qdrant / Chroma      │
│ 解析/分块/嵌入 │  │ llama.cpp/Ollama│  │ 每工作区 collection  │
└───────┬───────┘  └────────────────┘  └──────────────────────┘
        │
┌───────▼──────────────────────────────────────────────────────┐
│ PostgreSQL（业务元数据） · Redis（队列/缓存） · 文件存储        │
└──────────────────────────────────────────────────────────────┘
```

## 3. 分层职责

### 3.1 API 层（`app/api/v1`）

仅做：请求校验（Pydantic）→ 鉴权/权限 → 调用 Service → 序列化响应。
不直接访问向量库或模型。

### 3.2 Service 层（`app/services`）

- `auth`：注册、登录、JWT、密码哈希、API Key。
- `workspace`：工作区 CRUD、成员、设置。
- `ingestion`：文档状态机、解析调度、分块、嵌入、向量写入。
- `retrieval`：query 嵌入、向量检索、BM25 混合召回（加权 RRF，权重与重排候选数按工作区配置）、过滤、重排、上下文裁剪。
- `chat`：prompt 组装、流式生成、引用落库。
- `collector`：网页/YouTube/GitHub/Confluence 采集、正文提取、去重与文档入库。
- `agent`：工具循环编排。

### 3.3 Provider 层（`app/providers`）

统一接口 + 注册表 + 工厂：

```python
class LLMProvider(ABC):
    async def chat(self, messages, **opts) -> ChatResult: ...
    async def stream(self, messages, **opts) -> AsyncIterator[ChatDelta]: ...

class EmbeddingProvider(ABC):
    async def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    async def embed_query(self, text: str) -> list[float]: ...

class VectorStore(ABC):
    async def ensure_collection(self, name, dim): ...
    async def upsert(self, name, points): ...
    async def search(self, name, vector, top_k, filters): ...
    async def delete(self, name, filters): ...

class Reranker(ABC):
    async def rerank(self, query, documents, top_n) -> list[RerankResult]: ...
```

实现：
- LLM：`openai_compatible`（含 llama.cpp / vLLM / LM Studio）、`ollama`、`anthropic`、`gemini`、`azure_openai`、`deepseek`。
- Embedding：`ollama`、`openai_compatible`、`cohere`、`gemini`、`hashing`（离线/测试）。
- VectorStore：`qdrant`（默认）、`chroma`（可选，需安装 `chromadb`）、`memory`（测试）。
- Reranker：`none`、`bge`（本地 CrossEncoder）、`cohere`（云）。

Provider 元数据集中在 `app/providers/catalog.py`：前端设置页据此动态渲染字段，`GET /settings/providers/catalog` 返回每个 Provider 的字段、默认值、必填与可用性（例如 Chroma 是否安装）。

### 3.4 采集器（`app/collectors`）

采集器与上传共用同一套文档模型与摄入流水线：

```
URL → 采集器（web / youtube / github / confluence）
    → CollectedDocument{title, text, source_uri, metadata, warnings}
    → 去重（sha256(text) + uploaded_by）
    → storage/collected/<uuid>.md 文档记录
    → queue_embedding → Worker 分块/嵌入
```

- `net.py`：统一 HTTP 客户端，逐跳校验重定向与 SSRF，限制响应体大小。
- `web.py`：trafilatura 提取正文（失败回退 BeautifulSoup），可选同站一层爬取，PDF 链接复用解析器。
- `youtube.py`：oEmbed 取标题，`youtube-transcript-api` 取字幕。
- `github.py`：读取 README 与最多 20 个 Markdown/文本文件，支持 token 与分支/子目录。
- `confluence.py`：REST API + Basic Auth，自动识别页面 ID 与 `/wiki` 站点前缀。

### 3.5 Agent 子系统（`app/agent` + `services/agent_service.py`、`services/multi_agent_service.py`）

- `ToolRegistry`：工具名、描述、JSON Schema、执行函数。
- 内置工具：工作区文档检索、文档读取、网页抓取、文本摘要。
- `MCPManager`：管理 stdio/SSE MCP 服务器，按服务器配置指纹缓存工具列表（TTL 默认 300s，CRUD 后失效），
  每次调用带 60s 超时、默认 1 次重试，结果截断 6000 字符，错误统一为 JSON（含 `error_type`）；提供
  `GET /mcp/tools` 分组视图与 `POST /mcp/servers/{id}/test` 健康检查（延迟、工具数、错误）。
- **单 Agent**（`agent_service.py`）：function-calling 循环，`max_steps=8`。同一轮模型返回多个工具调用时，
  `run_tool_calls` 并发执行：DB 工具（检索/读文档）持锁串行，MCP/网页等网络工具并行；结果按完成顺序发
  `tool` 事件，最终仍按模型给出的顺序回填 `tool` 消息，避免打乱 tool_call_id 配对。
- trace 落库：`agent_runs`（含 `mode`、`flow_id`）与 `agent_steps`。
- **多 Agent**（`multi_agent_service.py`，`mode="multi"`）：
  - 调度 Agent（supervisor）只持有 `delegate_research` / `delegate_web` 两个委派工具，轮数由工作区 `agent_max_rounds` 控制（默认 4，上限 8）；
  - 资料研究员（researcher）可用检索/读文档/列文档，网页调查员（web）可用 `fetch_url`，步数由 `agent_max_steps` 控制；
  - 同一轮返回的多个委派会**并发执行**：每个子 Agent 有独立消息历史与预算，DB 操作串行、LLM 调用并行，事件汇入同一 SSE 流；
  - 工作区可分别覆盖 `agent_supervisor_model` / `agent_worker_model`（只换模型名，Provider 与密钥继续继承）；`agent_web_enabled=false` 时网页委派直接返回错误；
  - 可选审稿 Agent（`agent_review_enabled`）：在综合前检查引用支撑，`verdict=revise` 时用修订稿替换答案，并记录 `review` 步骤；
  - 跨 Agent 共用一个引用存储（按 `document_id + chunk_index` 去重、统一编号），最终答案沿用 `[来源 N]`；
  - `agent_steps` 记录 `step_type = tool_call | delegation | review | synthesis`，工具步名称带 Agent 前缀（如 `researcher:search_workspace_documents`）；
  - SSE 额外推送 `event: agent`（working/progress/completed），`tool` 事件带 `agent` 字段；
  - 稳健性：token 用量跨调度者与子 Agent 汇总后写入消息；单次模型调用 90s 超时；相同委派结果复用；单个子 Agent 失败/超时作为 observation 回填，不中断其他子 Agent 与整轮。

### 3.6 Worker（`app/workers`）

arq + Redis。当前任务：`ingest_document`（异步摄入并写入 `jobs` 表，记录 running/completed/failed 与结果）。
CPU 密集的解析/嵌入与 API 进程隔离，避免阻塞事件循环。

### 3.7 评测（`app/evaluation`）

离线评测不参与请求链路，复用 `services/retrieval.py` 与 `services/chat.py` 的 `build_context` /
`build_messages`，保证测到的就是线上链路。评测集为 JSONL（`evaluation/datasets/`），逐条计算
hit@k、recall@k、MRR、拒答通过率、关键词覆盖与引用支撑度（LLM judge，失败回退词项覆盖）。
`python -m app.evaluation.runner` 输出逐条明细与汇总，`--min-hit-rate` / `--min-mrr` /
`--min-groundedness` 任一不达标即以退出码 1 结束，可直接作为回归门槛。详见 `docs/evaluation.md`。

### 3.8 可观测性与限流

- 中间件记录每个请求的 method/path/状态码/耗时，写入进程内 `RequestMetrics`；
  `GET /api/v1/system/metrics`（仅管理员）返回运行时长、请求总数、5xx、平均延迟、状态分布与高频路径。
  UUID 会被折叠为 `:id`，避免维度爆炸；多副本部署时每个副本各自统计，需要聚合时应接入 Prometheus/OTel。
- `app/core/ratelimit.py` 提供按用户的内存滑动窗口：聊天默认 60 次/分钟、上传 20 次/分钟，
  超限返回 `429` 与 `Retry-After`；多副本部署应改由网关或 Redis 做全局限流。
- 请求日志、`jobs` 任务表、Agent 步骤表与健康检查保持不变，作为指标之外的排障手段。

### 3.9 长期记忆（`app/services/memory_service.py`）

- 独立于 RAG：记忆是跨对话提炼出的稳定事实/偏好/反思，不是文档片段，也不进入引用编号。
- 存储：`memories` 表 + 独立向量集合 `ws_<id>_mem`（payload 带 `memory_id`），删除时同时删行与向量。
- 写入：用户手动添加；或 `POST /workspaces/{id}/memories/reflect` 让模型从最近 20 条消息提炼（JSON 数组，
  最多 3 条，内容自包含、排除敏感信息，入库前按内容去重）。
- 读取：聊天前用问题做向量检索，默认阈值 0.2、取 `memory_top_n` 条，再按“本人或工作区共享”过滤，
  以 ≤600 token 的 system 段注入 `query`/`chat`/`agent`/`multi` 四种模式；`use_memory=false` 可关闭。
- `memory_enabled` 关闭后不再检索，但已有记忆保留；删除权限为本人或工作区管理员/所有者。

### 3.10 Agent Flows（`app/services/flow_service.py`）

- `agent_flows` 保存节点（start/retrieve/memory/llm/tool/condition/end）与连线；前端提供线性可视化编排，
  条件节点支持 true/false 两条出边（false 默认跳到 end）。
- 执行器按连线逐步运行，模板变量 `{{question}}`、`{{context}}`、`{{memory}}`、`{{last_output}}`；
  每步写 `agent_steps`（`step_type` 为节点类型），返回 answer/citations/steps/latency；
  最多 30 步并检测环；`thread_id` 存在时把问答写入会话（`mode="flow"`）。
- 写操作要求工作区 admin/owner，运行要求 member；`POST /workspaces/{id}/flows/{id}/run`。

### 3.11 嵌入挂件（`app/services/embed_service.py`）

工作区级别生成 `ka_embed_<random>` 密钥，只保存 SHA-256 与后 6 位提示；`embed_enabled=false` 时公开端点立即失效。`/api/v1/embed/widget.js` 返回无依赖脚本，脚本用 Shadow DOM 隔离样式，按 `session_id` 派生 uuid5 线程，复用检索、引用与限流；轮换密钥不会删除历史会话。

## 4. 工作区模型

```
Workspace
 ├── members[]              (RBAC)
 ├── documents[]            (workspace_documents 关联)
 ├── threads[]              (会话)
 │    └── messages[]        (含 citations)
 ├── system_prompt
 ├── settings (top_n, threshold, chunk_size, overlap, rerank, hybrid)
 └── vector collection: ws_<uuid>
```

- **文档池**：`documents` 表存全局文档元数据，`workspace_documents` 表示某文档已嵌入某工作区。
- **向量隔离**：Qdrant 每个工作区一个 collection，payload 含 `document_id` 等元数据。
- **删除语义**：删除工作区文档 = 删除该工作区 collection 中该 `document_id` 的向量 + 关联记录；原件仍可被其他工作区使用。

## 5. 数据模型（核心表）

| 表 | 说明 |
|---|---|
| `users` | 用户、角色、密码哈希 |
| `api_keys` | API Key（仅存哈希） |
| `workspaces` | 工作区与默认参数 |
| `workspace_members` | 工作区成员与角色 |
| `documents` | 文档元数据、内容 hash、状态 |
| `workspace_documents` | 文档-工作区关联、分块数 |
| `threads` | 会话线程 |
| `messages` | 消息、引用、token 用量 |
| `provider_configs` | 全局/工作区级 Provider 配置（密钥加密） |
| `jobs` | 异步任务记录 |
| `agent_runs` / `agent_steps` | Agent 运行追踪 |
| `mcp_servers` | MCP 服务配置 |
| `memories` | 长期记忆（事实/偏好/反思，用户或工作区可见） |
| `agent_flows` | 可视化流程定义（节点、连线、启用状态） |
| `audit_logs` | 审计日志 |

## 6. 安全设计

- 密码：Argon2id 哈希。
- JWT：短期 access + 长期 refresh；密钥来自环境变量。
- API Key：仅存 SHA-256 哈希，展示一次。
- Provider 密钥：Fernet 对称加密后入库，日志脱敏。
- 工作区权限：owner / admin / member 三级。
- 文件上传：扩展名 + 大小白名单（MIME 仅记录），存储路径使用 UUID，防目录穿越。
- Agent 工具：默认禁任意代码执行；`fetch_url` 做 SSRF 防护；文件工具限定 `storage/`。
- 审计：登录、上传、删除、设置变更、Agent 运行。

## 7. 可观测性

- 请求日志：method、path、状态码、耗时、request_id（响应头 `X-Request-ID`）。
- 任务记录：`jobs` 表记录摄入任务状态、错误与结果；Agent 步骤独立落库。
- 健康检查：`/api/v1/health`（DB/Redis/Qdrant/LLM 连通性）。
- 进程内指标：`/api/v1/system/metrics`（管理员）提供请求计数、5xx、平均延迟与高频路径；
  未内置 Prometheus 文本端点，如需长期存储可接入 OpenTelemetry 或反向代理日志。
- 限流：聊天/上传按用户滑动窗口限流，超限 429 + `Retry-After`。
- Agent trace：每一步 tool/observation 持久化，前端可回放。

## 8. 与 AnythingLLM 的对应关系

| AnythingLLM | KnowAss |
|---|---|
| React + Express + Prisma | React + FastAPI + SQLAlchemy |
| Collector (Node/Puppeteer/URL 连接器) | 独立 Python 采集器（web/YouTube/GitHub/Confluence）+ arq Worker |
| LanceDB 默认 | Qdrant 默认，可选 Chroma 适配器 |
| Workspace | Workspace |
| Thread/Chat | Thread/Chat |
| Attach vs Embed | Attach vs Embed |
| Provider 适配器 | Provider 注册表/工厂 |
| Agent / Agent Flows / MCP | 单 Agent 循环 + Supervisor/Worker 多 Agent + MCP |
| 多用户 RBAC | 多用户 RBAC |
