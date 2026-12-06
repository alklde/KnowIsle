from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- Auth ----------
class RegisterIn(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=8, max_length=128)
    email: str | None = None
    invite_code: str | None = None


class LoginIn(BaseModel):
    username: str
    password: str


class RefreshIn(BaseModel):
    refresh_token: str


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class PasswordChangeIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class UserOut(ORMModel):
    id: str
    username: str
    email: str | None = None
    role: str
    is_active: bool
    created_at: datetime


class ApiKeyCreate(BaseModel):
    name: str = "default"
    scopes: list[Literal["read", "chat", "documents", "admin"]] = Field(default_factory=list)
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)


class ApiKeyOut(ORMModel):
    id: str
    name: str
    prefix: str
    scopes: list[str] = []
    expires_at: datetime | None = None
    last_used_at: datetime | None = None
    created_at: datetime


class ApiKeyCreated(ApiKeyOut):
    key: str


# ---------- Workspace ----------
class WorkspaceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    slug: str | None = None
    description: str = ""


class WorkspaceUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    system_prompt: str | None = None
    chat_mode: str | None = None
    top_n: int | None = Field(default=None, ge=1, le=50)
    similarity_threshold: float | None = Field(default=None, ge=0, le=1)
    rerank_enabled: bool | None = None
    hybrid_enabled: bool | None = None
    chunk_size: int | None = Field(default=None, ge=100, le=8000)
    chunk_overlap: int | None = Field(default=None, ge=0, le=2000)
    max_context_tokens: int | None = Field(default=None, ge=256, le=32000)
    history_max_tokens: int | None = Field(default=None, ge=0, le=32000)
    hybrid_dense_weight: float | None = Field(default=None, ge=0, le=1)
    hybrid_keyword_weight: float | None = Field(default=None, ge=0, le=1)
    rerank_candidates: int | None = Field(default=None, ge=1, le=100)
    agent_supervisor_model: str | None = Field(default=None, max_length=128)
    agent_worker_model: str | None = Field(default=None, max_length=128)
    agent_max_rounds: int | None = Field(default=None, ge=1, le=8)
    agent_max_steps: int | None = Field(default=None, ge=1, le=8)
    agent_web_enabled: bool | None = None
    agent_review_enabled: bool | None = None
    memory_enabled: bool | None = None
    memory_top_n: int | None = Field(default=None, ge=1, le=20)
    max_documents: int | None = Field(default=None, ge=0, le=100000)
    max_storage_mb: int | None = Field(default=None, ge=0, le=1048576)
    retention_days: int | None = Field(default=None, ge=0, le=3650)


class WorkspaceOut(ORMModel):
    id: str
    name: str
    slug: str
    description: str
    system_prompt: str
    chat_mode: str
    top_n: int
    similarity_threshold: float
    rerank_enabled: bool
    hybrid_enabled: bool
    chunk_size: int
    chunk_overlap: int
    max_context_tokens: int
    history_max_tokens: int
    hybrid_dense_weight: float
    hybrid_keyword_weight: float
    rerank_candidates: int
    max_documents: int
    max_storage_mb: int
    retention_days: int
    agent_supervisor_model: str
    agent_worker_model: str
    agent_max_rounds: int
    agent_max_steps: int
    agent_web_enabled: bool
    agent_review_enabled: bool
    memory_enabled: bool
    memory_top_n: int
    owner_id: str
    created_at: datetime


class MemoryIn(BaseModel):
    content: str = Field(min_length=2, max_length=4000)
    kind: Literal["fact", "preference", "reflection"] = "fact"
    scope: Literal["user", "workspace"] = "user"
    importance: float = Field(default=0.5, ge=0, le=1)


class MemoryOut(ORMModel):
    id: str
    workspace_id: str
    user_id: str
    thread_id: str | None = None
    source_message_id: str | None = None
    scope: str
    kind: str
    content: str
    importance: float
    use_count: int
    created_at: datetime


class MemoryReflectIn(BaseModel):
    thread_id: str


class MemorySearchOut(BaseModel):
    memories: list[dict]


class MemberIn(BaseModel):
    user_id: str | None = None
    username: str | None = None
    role: str = "member"


class MemberOut(ORMModel):
    id: str
    workspace_id: str
    user_id: str
    role: str
    username: str | None = None
    created_at: datetime


# ---------- Documents ----------
class DocumentOut(ORMModel):
    id: str
    title: str
    filename: str
    source_type: str
    source_uri: str = ""
    mime: str
    content_hash: str
    size_bytes: int
    status: str
    error: str | None = None
    doc_metadata: dict[str, Any] = {}
    source_config: dict[str, Any] = {}
    sync_enabled: bool = False
    sync_interval_minutes: int = 0
    next_sync_at: datetime | None = None
    last_synced_at: datetime | None = None
    uploaded_by: str
    created_at: datetime


class WorkspaceDocumentOut(ORMModel):
    id: str
    workspace_id: str
    document_id: str
    status: str
    chunk_count: int
    error: str | None = None
    embedded_at: datetime | None = None
    created_at: datetime
    document: DocumentOut | None = None


class EmbedRequest(BaseModel):
    document_id: str
    async_mode: bool = True


# ---------- Chat ----------
class Citation(BaseModel):
    source_id: int
    document_id: str
    title: str
    chunk_index: int = 0
    page: int | None = None
    section: str | None = None
    score: float | None = None


class ThreadCreate(BaseModel):
    title: str = "新对话"


class ThreadUpdate(BaseModel):
    title: str


class ThreadOut(ORMModel):
    id: str
    workspace_id: str
    user_id: str
    title: str
    created_at: datetime
    updated_at: datetime


class MessageOut(ORMModel):
    id: str
    thread_id: str
    role: str
    content: str
    mode: str
    model: str | None = None
    citations: list[dict[str, Any]] = []
    attachments: list[str] = []
    images: list[dict[str, Any]] = []
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int
    created_at: datetime


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    mode: str = "query"
    attachments: list[str] = Field(default_factory=list)
    images: list[str] = Field(default_factory=list, max_length=4)
    top_n: int | None = None
    system_prompt: str | None = None
    use_memory: bool = True


class FlowNode(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    type: Literal["start", "retrieve", "memory", "llm", "tool", "condition", "end"]
    title: str = Field(default="", max_length=80)
    config: dict[str, Any] = Field(default_factory=dict)


class FlowEdge(BaseModel):
    source: str
    target: str
    source_handle: str | None = None


class AgentFlowIn(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=2000)
    nodes: list[FlowNode] = Field(default_factory=list)
    edges: list[FlowEdge] = Field(default_factory=list)
    enabled: bool = True


class AgentFlowOut(ORMModel):
    id: str
    workspace_id: str
    created_by: str
    name: str
    description: str
    nodes: list[dict[str, Any]]
    edges: list[dict[str, Any]]
    enabled: bool
    created_at: datetime
    updated_at: datetime


class FlowRunIn(BaseModel):
    question: str = Field(min_length=1, max_length=8000)
    thread_id: str | None = None


class FlowStepOut(BaseModel):
    index: int
    node_id: str
    type: str
    title: str
    output: str


class FlowRunOut(BaseModel):
    run_id: str
    answer: str
    citations: list[dict[str, Any]]
    steps: list[FlowStepOut]
    latency_ms: int


class EmbedSettingsOut(BaseModel):
    enabled: bool
    hint: str = ""
    snippet: str = ""


class EmbedKeyOut(EmbedSettingsOut):
    key: str = ""


class EmbedToggleIn(BaseModel):
    enabled: bool


class EmbedChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    session_id: str | None = Field(default=None, max_length=64)


class EmbedChatOut(BaseModel):
    answer: str
    citations: list[dict[str, Any]] = Field(default_factory=list)


# ---------- Settings ----------
class ProviderKindConfig(BaseModel):
    provider: str
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class ProviderSettingsIn(BaseModel):
    scope: str = "global"
    workspace_id: str | None = None
    llm: ProviderKindConfig | None = None
    embedding: ProviderKindConfig | None = None
    vectorstore: ProviderKindConfig | None = None
    reranker: ProviderKindConfig | None = None


class ProviderSettingsOut(BaseModel):
    scope: str
    workspace_id: str | None = None
    llm: dict[str, Any] = {}
    embedding: dict[str, Any] = {}
    vectorstore: dict[str, Any] = {}
    reranker: dict[str, Any] = {}


class ProviderTestIn(BaseModel):
    kind: str
    config: ProviderKindConfig


class ProviderTestOut(BaseModel):
    ok: bool
    detail: str
    models: list[str] = Field(default_factory=list)


# ---------- Agent / MCP ----------
class AgentToolOut(BaseModel):
    name: str
    description: str
    parameters: dict[str, Any] = {}


class AgentStepOut(ORMModel):
    id: str
    run_id: str
    step_index: int
    step_type: str
    name: str
    payload: dict[str, Any] = {}
    output: Any = None
    created_at: datetime


class AgentRunOut(ORMModel):
    id: str
    workspace_id: str
    user_id: str
    query: str
    mode: str = "agent"
    status: str
    final_answer: str
    error: str | None = None
    created_at: datetime
    steps: list[AgentStepOut] = []


class McpServerIn(BaseModel):
    name: str
    transport: str = "stdio"
    command: str = ""
    args: list[str] = Field(default_factory=list)
    url: str = ""
    env: dict[str, str] = Field(default_factory=dict)
    enabled: bool = True


class McpServerOut(ORMModel):
    id: str
    name: str
    transport: str
    command: str
    args: list[str] = []
    url: str
    env: dict[str, str] = {}
    enabled: bool
    created_at: datetime


# ---------- Admin / System ----------
class JobOut(ORMModel):
    id: str
    type: str
    status: str
    payload: dict[str, Any] = {}
    result: dict[str, Any] = {}
    error: str | None = None
    attempts: int = 0
    max_attempts: int = 3
    created_at: datetime
    updated_at: datetime


class AuditLogOut(ORMModel):
    id: str
    user_id: str | None = None
    action: str
    target: str
    detail: dict[str, Any] = {}
    ip: str
    created_at: datetime


class UserAdminUpdate(BaseModel):
    role: str | None = None
    is_active: bool | None = None


class AdminUserCreateIn(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=8, max_length=128)
    email: str | None = None
    role: Literal["admin", "member"] = "member"


class AdminPasswordResetIn(BaseModel):
    new_password: str = Field(min_length=8, max_length=128)


class SyncConfigIn(BaseModel):
    enabled: bool
    interval_minutes: int = Field(default=1440, ge=15, le=525600)


class SyncConfigOut(BaseModel):
    document_id: str
    enabled: bool
    interval_minutes: int
    next_sync_at: datetime | None = None
    last_synced_at: datetime | None = None


class UsageOut(BaseModel):
    workspace_id: str
    document_count: int
    storage_bytes: int
    chunk_count: int
    member_count: int
    max_documents: int
    max_storage_mb: int
    retention_days: int


class ChatUploadOut(BaseModel):
    id: str
    filename: str
    mime: str
    size_bytes: int
    url: str


class HealthOut(BaseModel):
    status: str
    version: str
    components: dict[str, str]


# ---------- Collectors ----------
class CollectorFieldOut(BaseModel):
    key: str
    label: str
    type: str = "string"
    required: bool = False
    secret: bool = False
    placeholder: str = ""
    help: str = ""
    default: Any = None
    choices: list[str] = []


class CollectorInfoOut(BaseModel):
    id: str
    label: str
    description: str
    fields: list[CollectorFieldOut] = []


class CollectRequest(BaseModel):
    source_type: str
    url: str
    workspace_id: str | None = None
    async_mode: bool = True
    options: dict[str, Any] = Field(default_factory=dict)


class CollectPreviewOut(BaseModel):
    source_type: str
    source_uri: str
    title: str
    text: str
    char_count: int
    truncated: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class CollectResultOut(BaseModel):
    document: DocumentOut
    link: WorkspaceDocumentOut | None = None
    deduplicated: bool = False
