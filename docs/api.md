# API 参考

基础路径：`/api/v1`，Swagger：`/api/docs`。
除 `/auth/login`、`/auth/register`、`/health` 外，均需 `Authorization: Bearer <token>`；也可用 `X-API-Key: <key>` 认证。

## 认证

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/auth/register` | 注册（首个用户自动为 admin） |
| POST | `/auth/login` | 登录，返回 access/refresh token |
| POST | `/auth/refresh` | 刷新 access token |
| GET | `/auth/me` | 当前用户 |
| GET | `/auth/api-keys` | 当前用户的 API Key |
| POST | `/auth/api-keys` | 创建 API Key（明文仅返回一次） |
| DELETE | `/auth/api-keys/{id}` | 撤销 API Key |

```jsonc
// POST /auth/login
{"username": "admin", "password": "changeme"}
// 200
{"access_token": "...", "refresh_token": "...", "token_type": "bearer"}
```

## 工作区

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/workspaces` | 当前用户可见工作区 |
| POST | `/workspaces` | 创建工作区 |
| GET | `/workspaces/{id}` | 详情 |
| PATCH | `/workspaces/{id}` | 更新名称/系统提示/参数 |
| DELETE | `/workspaces/{id}` | 删除（owner） |
| GET | `/workspaces/{id}/members` | 成员列表 |
| POST | `/workspaces/{id}/members` | 添加成员 |
| DELETE | `/workspaces/{id}/members/{uid}` | 移除成员 |

```jsonc
// POST /workspaces
{"name": "产品文档", "slug": "product-docs"}

// PATCH /workspaces/{id}（节选：检索与多 Agent 配置）
{
  "top_n": 5,
  "similarity_threshold": 0.2,
  "agent_supervisor_model": "",   // 留空继承 Provider 默认模型
  "agent_worker_model": "",       // 仅覆盖模型名，Provider/密钥仍继承
  "hybrid_dense_weight": 0.7,     // 混合检索两路权重，0–1
  "hybrid_keyword_weight": 0.3,
  "rerank_candidates": 20,        // 重排前候选数，1–100
  "agent_max_rounds": 4,          // 1–8
  "agent_max_steps": 4,           // 1–8
  "agent_web_enabled": true,      // false 时 delegate_web 直接返回错误
  "agent_review_enabled": false   // true 时综合前多一次审稿调用
}
```

## 文档

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/documents/upload` | 上传（multipart），返回 document |
| GET | `/documents` | 用户上传的文档 |
| GET | `/documents/{id}` | 详情与状态 |
| DELETE | `/documents/{id}` | 删除原件与所有嵌入 |
| POST | `/workspaces/{id}/documents` | 将文档嵌入工作区 |
| GET | `/workspaces/{id}/documents` | 工作区已嵌入文档 |
| DELETE | `/workspaces/{id}/documents/{doc_id}` | 从工作区移除嵌入 |
| GET | `/workspaces/{id}/documents/{doc_id}/status` | 嵌入状态 |

```jsonc
// POST /workspaces/{id}/documents
{"document_id": "uuid", "async_mode": true}  // false 时同步嵌入，便于脚本/测试
```

## 会话与对话

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/workspaces/{id}/threads` | 线程列表 |
| POST | `/workspaces/{id}/threads` | 新建线程 |
| PATCH | `/threads/{tid}` | 重命名 |
| DELETE | `/threads/{tid}` | 删除 |
| GET | `/threads/{tid}/messages` | 消息历史 |
| POST | `/workspaces/{id}/threads/{tid}/chat` | 同步对话 |
| POST | `/workspaces/{id}/threads/{tid}/stream-chat` | SSE 流式对话 |

```jsonc
// POST chat
{
  "message": "报销流程是什么？",
  "mode": "query",          // query | chat | agent | multi
  "attachments": ["doc-uuid"], // 可选，线程级 Attach
  "top_n": 5,
  "use_memory": true           // 是否检索长期记忆并注入（默认 true）
}
// SSE 事件
// event: meta       data: {"mode":"multi","agents":[...],"run_id":"...","memory_count":2}
// event: agent      data: {"agent":"researcher","status":"working|progress|completed","detail":"..."}
//                   status=progress 表示子 Agent 完成了一次工具调用
// event: tool       data: {"agent":"researcher","step":1,"name":"search_workspace_documents", ...}
// 多 Agent 的 agent_steps 还会出现 delegation / review / synthesis 三类步骤
// event: token      data: {"delta": "根据"}
// event: citations  data: [{"source_id":1,"document_id":"...","title":"...","page":3}]
// event: done       data: {"message_id":"...","usage":{...}}
// 限流：聊天 60 次/分钟、上传 20 次/分钟（默认，可配）；超限返回 429 + Retry-After
```

## 设置

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/settings/providers` | 当前生效的 Provider 配置（脱敏；workspace scope 合并全局后返回） |
| PUT | `/settings/providers` | 更新全局/工作区配置 |
| GET | `/settings/providers/catalog` | Provider 目录：字段、默认值、必填、是否已安装 |
| POST | `/settings/providers/test` | 连通性测试 |
| GET | `/settings/models` | 列出可用模型 |

```jsonc
// PUT /settings/providers
{
  "scope": "global",
  "llm": {"provider": "openai_compatible", "base_url": "http://localhost:11434/v1", "model": "qwen2.5:7b"},
  "embedding": {"provider": "ollama", "base_url": "http://localhost:11434", "model": "nomic-embed-text"},
  "vectorstore": {"provider": "qdrant", "url": "http://localhost:6333"},
  "reranker": {"provider": "none"}
}
```

工作区级覆盖：`PUT /settings/providers` 时传 `scope: "workspace"` 与 `workspace_id`，需要工作区 admin/owner；未覆盖的字段继续继承全局值。

```jsonc
// GET /settings/providers/catalog -> providers.llm / embedding / vectorstore / reranker
{
  "kinds": ["llm", "embedding", "vectorstore", "reranker"],
  "providers": {
    "llm": [
      {
        "id": "anthropic",
        "label": "Anthropic",
        "description": "Claude 系列模型",
        "fields": [
          {"key": "model", "label": "模型", "type": "string", "default": "claude-sonnet-4-5"},
          {"key": "api_key", "label": "API Key", "type": "string", "secret": true, "required": true}
        ],
        "available": true
      }
    ]
  }
}
```

## 采集器

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/collectors` | 采集器列表与字段定义 |
| POST | `/collectors/preview` | 抓取并预览正文，不写库 |
| POST | `/collectors/ingest` | 采集并写入知识库（可同时加入工作区） |

```jsonc
// POST /collectors/preview
{
  "source_type": "web",          // web | youtube | github | confluence
  "url": "https://example.com/docs",
  "options": {"crawl": false}
}
// 200
{"title": "...", "text": "正文（最多 12000 字）", "truncated": false,
 "char_count": 5321, "source_type": "web", "source_uri": "...",
 "metadata": {"pages": ["..."]}, "warnings": []}

// POST /collectors/ingest
{
  "source_type": "github",
  "url": "https://github.com/owner/repo",
  "workspace_id": "uuid",        // 可选；传则立即加入工作区
  "async_mode": true,
  "options": {"branch": "main", "path": "docs"}
}
// 201
{"document": {...}, "link": {...}, "deduplicated": false}
```

采集需要登录；`workspace_id` 存在时要求至少 member 角色。内网地址默认拒绝，需服务端设置 `COLLECTOR_ALLOW_PRIVATE_URLS=true`。

## Agent 与 MCP

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/workspaces/{id}/agent/tools` | 工作区可用工具 |
| GET | `/system/metrics` | 进程内请求指标（仅管理员） |
| GET | `/agent/runs` | 运行记录 |
| GET | `/agent/runs/{id}` | 运行详情（步骤回放） |
| GET | `/mcp/servers` | MCP 服务列表 |
| POST | `/mcp/servers` | 添加 MCP 服务 |
| PATCH | `/mcp/servers/{id}` | 更新/启停 |
| DELETE | `/mcp/servers/{id}` | 删除 |
| GET | `/mcp/servers/{id}/tools` | 发现工具（`?refresh=1` 绕过缓存） |
| GET | `/mcp/tools` | 按服务器分组的全部工具 |
| POST | `/mcp/servers/{id}/test` | 健康检查（延迟、工具数、错误） |

### 长期记忆

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/workspaces/{id}/memories` | 本人可见的记忆（`?kind=fact|preference|reflection`） |
| POST | `/workspaces/{id}/memories` | 手动写入（`content`、`kind`、`scope=user|workspace`、`importance`） |
| DELETE | `/workspaces/{id}/memories/{mid}` | 删除（本人或工作区 admin/owner） |
| POST | `/workspaces/{id}/memories/reflect` | 从会话提炼记忆（body: `{"thread_id":"..."}`，最多 3 条） |

### Agent Flows

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/workspaces/{id}/flows` | 流程列表 |
| POST | `/workspaces/{id}/flows` | 创建（需 admin/owner） |
| PUT | `/workspaces/{id}/flows/{fid}` | 更新节点/连线 |
| DELETE | `/workspaces/{id}/flows/{fid}` | 删除 |
| POST | `/workspaces/{id}/flows/{fid}/run` | 运行（body: `question`、可选 `thread_id`） |

节点类型：`start` / `retrieve` / `memory` / `llm` / `tool` / `condition` / `end`；模板变量
`{{question}}`、`{{context}}`、`{{memory}}`、`{{last_output}}`。运行返回 `answer`、`citations`、
`steps`（逐步输出）与 `latency_ms`。

## 嵌入挂件

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/workspaces/{workspace_id}/embed` | 读取挂件状态与代码模板（admin） |
| PUT | `/workspaces/{workspace_id}/embed` | 启用/停用挂件（admin） |
| POST | `/workspaces/{workspace_id}/embed/rotate` | 轮换密钥，返回一次明文 key 与完整脚本（admin） |
| GET | `/embed/widget.js` | 公开的挂件脚本 |
| GET | `/embed/{key}/config` | 公开，校验密钥并返回工作区名称 |
| POST | `/embed/{key}/chat` | 公开问答，body `{message, session_id?}`，返回 `answer/citations` |

密钥以 SHA-256 存储，只在轮换时返回一次明文；停用后公开端点立即 404。跨域站点需把来源加入 `CORS_ORIGINS`。

## 管理

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/admin/users` | 用户列表 |
| PATCH | `/admin/users/{id}` | 修改角色/状态 |
| GET | `/admin/audit` | 审计日志 |
| GET | `/admin/jobs` | 后台任务 |

## 系统

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 服务与依赖健康检查 |
| GET | `/version` | 版本信息 |

## 错误格式

```jsonc
{"detail": "workspace not found", "code": "workspace_not_found"}
```

| 状态码 | 说明 |
|---|---|
| 400 | 参数错误 |
| 401 | 未认证 |
| 403 | 无权限 |
| 404 | 资源不存在 |
| 409 | 冲突（重复用户名等） |
| 422 | 校验失败 |
| 429 | 限流 |
| 500 | 服务内部错误 |
