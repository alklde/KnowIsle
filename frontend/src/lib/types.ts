export interface User {
  id: string;
  username: string;
  email?: string | null;
  role: string;
  is_active: boolean;
  created_at: string;
}

export interface ApiKey {
  id: string;
  name: string;
  prefix: string;
  last_used_at?: string | null;
  created_at: string;
}

export interface ApiKeyCreated extends ApiKey {
  key: string;
}

export interface TokenPair {
  access_token: string;
  refresh_token: string;
  token_type: string;
}

export interface Member {
  id: string;
  workspace_id: string;
  user_id: string;
  role: string;
  username?: string | null;
  created_at: string;
}

export interface Workspace {
  id: string;
  name: string;
  slug: string;
  description: string;
  system_prompt: string;
  chat_mode: string;
  top_n: number;
  similarity_threshold: number;
  rerank_enabled: boolean;
  hybrid_enabled: boolean;
  chunk_size: number;
  chunk_overlap: number;
  max_context_tokens: number;
  history_max_tokens: number;
  hybrid_dense_weight: number;
  hybrid_keyword_weight: number;
  rerank_candidates: number;
  agent_supervisor_model: string;
  agent_worker_model: string;
  agent_max_rounds: number;
  agent_max_steps: number;
  agent_web_enabled: boolean;
  agent_review_enabled: boolean;
  memory_enabled: boolean;
  memory_top_n: number;
  max_documents: number;
  max_storage_mb: number;
  retention_days: number;
  owner_id: string;
  created_at: string;
}

export interface FlowNode {
  id: string;
  type: "start" | "retrieve" | "memory" | "llm" | "tool" | "condition" | "end";
  title: string;
  config: Record<string, any>;
}

export interface FlowEdge {
  source: string;
  target: string;
  source_handle?: string | null;
}

export interface AgentFlow {
  id: string;
  workspace_id: string;
  created_by: string;
  name: string;
  description: string;
  nodes: FlowNode[];
  edges: FlowEdge[];
  enabled: boolean;
  created_at: string;
  updated_at: string;
}

export interface FlowRunResult {
  run_id: string;
  answer: string;
  citations: Citation[];
  steps: {
    index: number;
    node_id: string;
    type: string;
    title: string;
    output: string;
  }[];
  latency_ms: number;
}

export interface EmbedSettings {
  enabled: boolean;
  hint: string;
  snippet: string;
}

export interface EmbedKey extends EmbedSettings {
  key: string;
}

export interface Memory {
  id: string;
  workspace_id: string;
  user_id: string;
  thread_id?: string | null;
  source_message_id?: string | null;
  scope: string;
  kind: string;
  content: string;
  importance: number;
  use_count: number;
  created_at: string;
}

export interface Document {
  id: string;
  title: string;
  filename: string;
  source_type: string;
  mime: string;
  content_hash: string;
  size_bytes: number;
  status: string;
  error?: string | null;
  doc_metadata: Record<string, unknown>;
  source_uri?: string | null;
  source_config?: Record<string, unknown>;
  sync_enabled?: boolean;
  sync_interval_minutes?: number;
  next_sync_at?: string | null;
  last_synced_at?: string | null;
  uploaded_by: string;
  created_at: string;
}

export interface WorkspaceDocument {
  id: string;
  workspace_id: string;
  document_id: string;
  status: string;
  chunk_count: number;
  error?: string | null;
  embedded_at?: string | null;
  created_at: string;
  document?: Document | null;
}

export interface Citation {
  source_id: number;
  document_id: string;
  title: string;
  chunk_index: number;
  page?: number | null;
  section?: string | null;
  score?: number | null;
}

export interface Message {
  id: string;
  thread_id: string;
  role: string;
  content: string;
  mode: string;
  model?: string | null;
  citations: Citation[];
  attachments: string[];
  images: ChatImage[];
  prompt_tokens: number;
  completion_tokens: number;
  latency_ms: number;
  created_at: string;
}

export interface ChatImage {
  id: string;
  filename: string;
  mime: string;
  size_bytes: number;
  url: string;
}

export interface SyncConfig {
  document_id: string;
  enabled: boolean;
  interval_minutes: number;
  next_sync_at?: string | null;
  last_synced_at?: string | null;
}

export interface WorkspaceUsage {
  workspace_id: string;
  document_count: number;
  storage_bytes: number;
  chunk_count: number;
  member_count: number;
  max_documents: number;
  max_storage_mb: number;
  retention_days: number;
}

export interface Thread {
  id: string;
  workspace_id: string;
  user_id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ProviderSettings {
  scope: string;
  workspace_id?: string | null;
  llm: Record<string, unknown>;
  embedding: Record<string, unknown>;
  vectorstore: Record<string, unknown>;
  reranker: Record<string, unknown>;
}

export interface AgentTool {
  name: string;
  description: string;
  parameters: Record<string, unknown>;
}

export interface AgentStep {
  id: string;
  run_id: string;
  step_index: number;
  step_type: string;
  name: string;
  payload: Record<string, unknown>;
  output: unknown;
  created_at: string;
}

export interface AgentRun {
  id: string;
  workspace_id: string;
  user_id: string;
  query: string;
  mode: string;
  status: string;
  final_answer: string;
  error?: string | null;
  created_at: string;
  steps: AgentStep[];
}

export interface McpHealth {
  ok: boolean;
  server: string;
  transport: string;
  latency_ms: number;
  tool_count: number;
  tools: string[];
  error: string | null;
}

export interface McpToolInfo {
  name: string;
  qualified_name: string;
  description: string;
  input_schema: Record<string, unknown>;
}

export interface McpToolGroup {
  server: string;
  server_id: string;
  transport: string;
  enabled: boolean;
  tools: McpToolInfo[];
}

export interface McpServer {
  id: string;
  name: string;
  transport: string;
  command: string;
  args: string[];
  url: string;
  env: Record<string, string>;
  enabled: boolean;
  created_at: string;
}

export interface RequestMetrics {
  uptime_seconds: number;
  requests_total: number;
  errors_total: number;
  avg_latency_ms: number;
  requests_by_status: Record<string, number>;
  top_paths: Array<{ path: string; count: number }>;
}

export interface Health {
  status: string;
  version: string;
  components: Record<string, string>;
}

export interface ProviderField {
  key: string;
  label: string;
  type: string;
  required: boolean;
  secret: boolean;
  placeholder: string;
  help: string;
  default?: unknown;
  choices?: string[];
}

export interface ProviderInfo {
  id: string;
  label: string;
  description: string;
  fields: ProviderField[];
  available: boolean;
  unavailable_reason?: string;
}

export interface ProviderCatalog {
  kinds: string[];
  providers: Record<string, ProviderInfo[]>;
}

export interface CollectorField {
  key: string;
  label: string;
  type: string;
  required: boolean;
  secret: boolean;
  placeholder: string;
  help: string;
  default?: unknown;
  choices?: string[];
}

export interface CollectorInfo {
  id: string;
  label: string;
  description: string;
  fields: CollectorField[];
}

export interface CollectPreview {
  source_type: string;
  source_uri: string;
  title: string;
  text: string;
  char_count: number;
  truncated: boolean;
  metadata: Record<string, unknown>;
  warnings: string[];
}

export interface CollectResult {
  document: Document;
  link?: WorkspaceDocument | null;
  deduplicated: boolean;
}
