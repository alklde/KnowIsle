import type {
  AgentFlow,
  AgentRun,
  AgentTool,
  ApiKey,
  ApiKeyCreated,
  CollectPreview,
  CollectResult,
  CollectorInfo,
  ChatImage,
  Document,
  FlowRunResult,
  Health,
  RequestMetrics,
  McpHealth,
  McpServer,
  Memory,
  McpToolGroup,
  Member,
  Message,
  ProviderCatalog,
  ProviderSettings,
  EmbedSettings,
  EmbedKey,
  Thread,
  TokenPair,
  SyncConfig,
  User,
  Workspace,
  WorkspaceDocument,
  WorkspaceUsage,
} from "./types";

const API_BASE = "/api/v1";
const TOKEN_KEY = "knowass_token";
const REFRESH_KEY = "knowass_refresh";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setTokens(access: string, refresh: string) {
  localStorage.setItem(TOKEN_KEY, access);
  localStorage.setItem(REFRESH_KEY, refresh);
}

export function clearTokens() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(REFRESH_KEY);
}

export function getRefreshToken(): string | null {
  return localStorage.getItem(REFRESH_KEY);
}

function headers(json = true): Record<string, string> {
  const h: Record<string, string> = {};
  const token = getToken();
  if (token) h["Authorization"] = `Bearer ${token}`;
  if (json) h["Content-Type"] = "application/json";
  return h;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { ...headers(!(init.body instanceof FormData)), ...(init.headers || {}) },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = await res.json();
      detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    } catch {
      /* ignore */
    }
    if (res.status === 401) clearTokens();
    throw new ApiError(res.status, detail);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export interface FlowBody {
  name: string;
  description?: string;
  nodes: AgentFlow["nodes"];
  edges: AgentFlow["edges"];
  enabled?: boolean;
}

export interface ChatBody {
  message: string;
  mode?: string;
  attachments?: string[];
  images?: string[];
  top_n?: number;
  use_memory?: boolean;
}

export type StreamHandler = (event: string, data: any) => void;

export async function streamChat(
  workspaceId: string,
  threadId: string,
  body: ChatBody,
  onEvent: StreamHandler,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch(
    `${API_BASE}/workspaces/${workspaceId}/threads/${threadId}/stream-chat`,
    {
      method: "POST",
      headers: headers(true),
      body: JSON.stringify(body),
      signal,
    },
  );
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = await res.json();
      detail = String(data.detail ?? detail);
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, detail);
  }
  if (!res.body) throw new Error("streaming not supported");

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const flush = (block: string) => {
    let event = "message";
    const dataLines: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
    }
    if (!dataLines.length) return;
    try {
      onEvent(event, JSON.parse(dataLines.join("\n")));
    } catch {
      onEvent(event, dataLines.join("\n"));
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop() ?? "";
    for (const block of blocks) {
      if (block.trim()) flush(block);
    }
  }
  if (buffer.trim()) flush(buffer);
}

export const api = {
  // auth
  login: (username: string, password: string) =>
    request<TokenPair>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  register: (username: string, password: string, email?: string) =>
    request<TokenPair>("/auth/register", {
      method: "POST",
      body: JSON.stringify({ username, password, email }),
    }),
  me: () => request<User>("/auth/me"),
  listApiKeys: () => request<ApiKey[]>("/auth/api-keys"),
  createApiKey: (name: string) =>
    request<ApiKeyCreated>("/auth/api-keys", {
      method: "POST",
      body: JSON.stringify({ name }),
    }),
  deleteApiKey: (id: string) =>
    request<void>(`/auth/api-keys/${id}`, { method: "DELETE" }),

  // workspaces
  listWorkspaces: () => request<Workspace[]>("/workspaces"),
  createWorkspace: (name: string, description = "") =>
    request<Workspace>("/workspaces", {
      method: "POST",
      body: JSON.stringify({ name, description }),
    }),
  getWorkspace: (id: string) => request<Workspace>(`/workspaces/${id}`),
  updateWorkspace: (id: string, patch: Partial<Workspace>) =>
    request<Workspace>(`/workspaces/${id}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    }),
  deleteWorkspace: (id: string) =>
    request<void>(`/workspaces/${id}`, { method: "DELETE" }),
  listMembers: (workspaceId: string) =>
    request<Member[]>(`/workspaces/${workspaceId}/members`),
  addMember: (
    workspaceId: string,
    payload: { username?: string; user_id?: string; role?: string },
  ) =>
    request<Member>(`/workspaces/${workspaceId}/members`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  removeMember: (workspaceId: string, userId: string) =>
    request<void>(`/workspaces/${workspaceId}/members/${userId}`, {
      method: "DELETE",
    }),

  // documents
  listDocuments: () => request<Document[]>("/documents"),
  uploadDocument: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<Document>("/documents/upload", { method: "POST", body: form });
  },
  deleteDocument: (id: string) =>
    request<void>(`/documents/${id}`, { method: "DELETE" }),
  listWorkspaceDocuments: (workspaceId: string) =>
    request<WorkspaceDocument[]>(`/workspaces/${workspaceId}/documents`),
  embedDocument: (workspaceId: string, documentId: string, asyncMode = true) =>
    request<WorkspaceDocument>(`/workspaces/${workspaceId}/documents`, {
      method: "POST",
      body: JSON.stringify({ document_id: documentId, async_mode: asyncMode }),
    }),
  unembedDocument: (workspaceId: string, documentId: string) =>
    request<void>(`/workspaces/${workspaceId}/documents/${documentId}`, {
      method: "DELETE",
    }),
  documentStatus: (workspaceId: string, documentId: string) =>
    request<WorkspaceDocument>(
      `/workspaces/${workspaceId}/documents/${documentId}/status`,
    ),
  configureSync: (documentId: string, enabled: boolean, intervalMinutes: number) =>
    request<SyncConfig>(`/documents/${documentId}/sync`, {
      method: "PATCH",
      body: JSON.stringify({ enabled, interval_minutes: intervalMinutes }),
    }),
  runSyncNow: (documentId: string) =>
    request<{ ok: boolean; queued: boolean }>(`/documents/${documentId}/sync/run`, {
      method: "POST",
    }),
  workspaceUsage: (workspaceId: string) =>
    request<WorkspaceUsage>(`/workspaces/${workspaceId}/usage`),
  uploadChatImage: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<ChatImage>("/chat/uploads", { method: "POST", body: form });
  },

  // threads
  listThreads: (workspaceId: string) =>
    request<Thread[]>(`/workspaces/${workspaceId}/threads`),
  createThread: (workspaceId: string, title = "新对话") =>
    request<Thread>(`/workspaces/${workspaceId}/threads`, {
      method: "POST",
      body: JSON.stringify({ title }),
    }),
  renameThread: (workspaceId: string, threadId: string, title: string) =>
    request<Thread>(`/workspaces/${workspaceId}/threads/${threadId}`, {
      method: "PATCH",
      body: JSON.stringify({ title }),
    }),
  deleteThread: (workspaceId: string, threadId: string) =>
    request<void>(`/workspaces/${workspaceId}/threads/${threadId}`, {
      method: "DELETE",
    }),
  listMessages: (workspaceId: string, threadId: string) =>
    request<Message[]>(`/workspaces/${workspaceId}/threads/${threadId}/messages`),

  // embed widget
  getEmbedSettings: (workspaceId: string) =>
    request<EmbedSettings>(`/workspaces/${workspaceId}/embed`),
  updateEmbedSettings: (workspaceId: string, enabled: boolean) =>
    request<EmbedSettings>(`/workspaces/${workspaceId}/embed`, {
      method: "PUT",
      body: JSON.stringify({ enabled }),
    }),
  rotateEmbedKey: (workspaceId: string) =>
    request<EmbedKey>(`/workspaces/${workspaceId}/embed/rotate`, {
      method: "POST",
    }),

  // settings
  getProviderCatalog: () => request<ProviderCatalog>("/settings/providers/catalog"),
  getProviders: (scope: "global" | "workspace" = "global", workspaceId?: string) => {
    const qs = scope === "workspace" ? `?scope=workspace&workspace_id=${workspaceId}` : "";
    return request<ProviderSettings>(`/settings/providers${qs}`);
  },
  saveProviders: (payload: Record<string, unknown>) =>
    request<ProviderSettings>("/settings/providers", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  testProvider: (kind: string, config: Record<string, unknown>) =>
    request<{ ok: boolean; detail: string; models: string[] }>(
      "/settings/providers/test",
      { method: "POST", body: JSON.stringify({ kind, config }) },
    ),
  listModels: (workspaceId?: string) =>
    request<{ llm: string[]; embedding: string[] }>(
      `/settings/models${workspaceId ? `?workspace_id=${workspaceId}` : ""}`,
    ),

  // collectors
  listCollectors: () => request<CollectorInfo[]>("/collectors"),
  previewCollect: (payload: {
    source_type: string;
    url: string;
    options?: Record<string, unknown>;
  }) =>
    request<CollectPreview>("/collectors/preview", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  ingestCollect: (payload: {
    source_type: string;
    url: string;
    workspace_id?: string;
    async_mode?: boolean;
    options?: Record<string, unknown>;
  }) =>
    request<CollectResult>("/collectors/ingest", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  // agent
  listAgentTools: (workspaceId: string) =>
    request<AgentTool[]>(`/workspaces/${workspaceId}/agent/tools`),
  listAgentRuns: (workspaceId?: string) =>
    request<AgentRun[]>(
      `/agent/runs${workspaceId ? `?workspace_id=${workspaceId}` : ""}`,
    ),
  getAgentRun: (runId: string) => request<AgentRun>(`/agent/runs/${runId}`),

  // memories
  listMemories: (workspaceId: string, kind?: string) =>
    request<Memory[]>(
      `/workspaces/${workspaceId}/memories${kind ? `?kind=${kind}` : ""}`,
    ),
  createMemory: (
    workspaceId: string,
    payload: { content: string; kind?: string; scope?: string; importance?: number },
  ) =>
    request<Memory>(`/workspaces/${workspaceId}/memories`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteMemory: (workspaceId: string, memoryId: string) =>
    request<void>(`/workspaces/${workspaceId}/memories/${memoryId}`, {
      method: "DELETE",
    }),
  reflectMemories: (workspaceId: string, threadId: string) =>
    request<Memory[]>(`/workspaces/${workspaceId}/memories/reflect`, {
      method: "POST",
      body: JSON.stringify({ thread_id: threadId }),
    }),

  // Agent Flows
  listFlows: (workspaceId: string) =>
    request<AgentFlow[]>(`/workspaces/${workspaceId}/flows`),
  createFlow: (workspaceId: string, body: FlowBody) =>
    request<AgentFlow>(`/workspaces/${workspaceId}/flows`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateFlow: (workspaceId: string, flowId: string, body: FlowBody) =>
    request<AgentFlow>(`/workspaces/${workspaceId}/flows/${flowId}`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  deleteFlow: (workspaceId: string, flowId: string) =>
    request<void>(`/workspaces/${workspaceId}/flows/${flowId}`, { method: "DELETE" }),
  runFlow: (workspaceId: string, flowId: string, body: { question: string; thread_id?: string }) =>
    request<FlowRunResult>(`/workspaces/${workspaceId}/flows/${flowId}/run`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  // mcp
  listMcpServers: () => request<McpServer[]>("/mcp/servers"),
  listMcpTools: (refresh = false) =>
    request<McpToolGroup[]>(`/mcp/tools?refresh=${refresh ? 1 : 0}`),
  testMcpServer: (id: string) =>
    request<McpHealth>(`/mcp/servers/${id}/test`, { method: "POST" }),
  createMcpServer: (payload: Record<string, unknown>) =>
    request<McpServer>("/mcp/servers", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteMcpServer: (id: string) =>
    request<void>(`/mcp/servers/${id}`, { method: "DELETE" }),
  discoverMcpTools: (id: string) =>
    request<Array<Record<string, unknown>>>(`/mcp/servers/${id}/tools`),

  // system/admin
  health: () => request<Health>("/health"),
  metrics: () => request<RequestMetrics>("/system/metrics"),
  listUsers: () => request<User[]>("/admin/users"),
  updateUser: (id: string, patch: Record<string, unknown>) =>
    request<User>(`/admin/users/${id}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    }),
  listAudit: () => request<Array<Record<string, unknown>>>("/admin/audit"),
  listJobs: () => request<Array<Record<string, unknown>>>("/admin/jobs"),
};
