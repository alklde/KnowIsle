import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../lib/api";
import type { Workspace } from "../lib/types";
import { Spinner } from "../components/Spinner";
import { useAuth } from "../stores/auth";
import { ProviderSettingsForm } from "../components/ProviderSettingsForm";

export function WorkspaceSettingsPanel({ workspace }: { workspace: Workspace }) {
  const queryClient = useQueryClient();
  const user = useAuth((s) => s.user);
  const [form, setForm] = useState({
    name: workspace.name,
    description: workspace.description,
    system_prompt: workspace.system_prompt,
    chat_mode: workspace.chat_mode,
    top_n: workspace.top_n,
    similarity_threshold: workspace.similarity_threshold,
    rerank_enabled: workspace.rerank_enabled,
    hybrid_enabled: workspace.hybrid_enabled,
    chunk_size: workspace.chunk_size,
    chunk_overlap: workspace.chunk_overlap,
    max_context_tokens: workspace.max_context_tokens,
    history_max_tokens: workspace.history_max_tokens,
    hybrid_dense_weight: workspace.hybrid_dense_weight ?? 0.7,
    hybrid_keyword_weight: workspace.hybrid_keyword_weight ?? 0.3,
    rerank_candidates: workspace.rerank_candidates ?? 20,
    agent_supervisor_model: workspace.agent_supervisor_model ?? "",
    agent_worker_model: workspace.agent_worker_model ?? "",
    agent_max_rounds: workspace.agent_max_rounds ?? 4,
    agent_max_steps: workspace.agent_max_steps ?? 4,
    agent_web_enabled: workspace.agent_web_enabled ?? true,
    agent_review_enabled: workspace.agent_review_enabled ?? false,
    memory_enabled: workspace.memory_enabled ?? true,
    memory_top_n: workspace.memory_top_n ?? 5,
  });
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState("");
  const [memberName, setMemberName] = useState("");
  const [memberRole, setMemberRole] = useState("member");

  useEffect(() => {
    setForm({
      name: workspace.name,
      description: workspace.description,
      system_prompt: workspace.system_prompt,
      chat_mode: workspace.chat_mode,
      top_n: workspace.top_n,
      similarity_threshold: workspace.similarity_threshold,
      rerank_enabled: workspace.rerank_enabled,
      hybrid_enabled: workspace.hybrid_enabled,
      chunk_size: workspace.chunk_size,
      chunk_overlap: workspace.chunk_overlap,
      max_context_tokens: workspace.max_context_tokens,
      history_max_tokens: workspace.history_max_tokens,
      hybrid_dense_weight: workspace.hybrid_dense_weight ?? 0.7,
      hybrid_keyword_weight: workspace.hybrid_keyword_weight ?? 0.3,
      rerank_candidates: workspace.rerank_candidates ?? 20,
      agent_supervisor_model: workspace.agent_supervisor_model ?? "",
      agent_worker_model: workspace.agent_worker_model ?? "",
      agent_max_rounds: workspace.agent_max_rounds ?? 4,
      agent_max_steps: workspace.agent_max_steps ?? 4,
      agent_web_enabled: workspace.agent_web_enabled ?? true,
      agent_review_enabled: workspace.agent_review_enabled ?? false,
      memory_enabled: workspace.memory_enabled ?? true,
      memory_top_n: workspace.memory_top_n ?? 5,
    });
  }, [workspace]);

  const save = useMutation({
    mutationFn: () => api.updateWorkspace(workspace.id, form),
    onSuccess: () => {
      setSaved(true);
      setError("");
      setTimeout(() => setSaved(false), 2000);
      queryClient.invalidateQueries({ queryKey: ["workspace", workspace.id] });
      queryClient.invalidateQueries({ queryKey: ["workspaces"] });
    },
    onError: (err: Error) => setError(err.message),
  });

  const set = <K extends keyof typeof form>(key: K, value: (typeof form)[K]) =>
    setForm((prev) => ({ ...prev, [key]: value }));

  const membersQuery = useQuery({
    queryKey: ["members", workspace.id],
    queryFn: () => api.listMembers(workspace.id),
  });
  const myMembership = membersQuery.data?.find((m) => m.user_id === user?.id);
  const canManage =
    user?.role === "admin" ||
    myMembership?.role === "owner" ||
    myMembership?.role === "admin";
  const [embedSnippet, setEmbedSnippet] = useState("");
  const embedQuery = useQuery({
    queryKey: ["embed", workspace.id],
    queryFn: () => api.getEmbedSettings(workspace.id),
    enabled: canManage,
  });
  const toggleEmbed = useMutation({
    mutationFn: (enabled: boolean) => api.updateEmbedSettings(workspace.id, enabled),
    onSuccess: (data) => {
      setEmbedSnippet(data.snippet);
      queryClient.invalidateQueries({ queryKey: ["embed", workspace.id] });
    },
  });
  const rotateEmbed = useMutation({
    mutationFn: () => api.rotateEmbedKey(workspace.id),
    onSuccess: (data) => {
      setEmbedSnippet(data.snippet);
      queryClient.invalidateQueries({ queryKey: ["embed", workspace.id] });
    },
  });


  const addMember = useMutation({
    mutationFn: () =>
      api.addMember(workspace.id, {
        username: memberName.trim(),
        role: memberRole,
      }),
    onSuccess: () => {
      setMemberName("");
      setError("");
      queryClient.invalidateQueries({ queryKey: ["members", workspace.id] });
    },
    onError: (err: Error) => setError(err.message),
  });

  const removeMember = useMutation({
    mutationFn: (userId: string) => api.removeMember(workspace.id, userId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["members", workspace.id] });
    },
    onError: (err: Error) => setError(err.message),
  });

  return (
    <div className="h-full overflow-y-auto">
      <form
        className="mx-auto max-w-3xl space-y-6 px-8 py-8"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <div>
          <h2 className="text-lg font-semibold text-ink-900">工作区设置</h2>
          <p className="mt-1 text-sm text-ink-500">
            这些参数只影响当前工作区。模型与向量库默认继承全局配置，也可在下方为当前工作区单独覆盖，
            {user?.role === "admin" && (
              <Link to="/settings" className="ml-1 text-brand-600 hover:underline">
                前往修改
              </Link>
            )}
          </p>
        </div>

        <section className="card space-y-4 p-5">
          <h3 className="text-sm font-semibold text-ink-700">基本信息</h3>
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="label">名称</label>
              <input
                className="input"
                value={form.name}
                onChange={(e) => set("name", e.target.value)}
              />
            </div>
            <div>
              <label className="label">默认对话模式</label>
              <select
                className="input"
                value={form.chat_mode}
                onChange={(e) => set("chat_mode", e.target.value)}
              >
                <option value="query">知识库问答</option>
                <option value="chat">自由对话</option>
                <option value="agent">Agent 模式</option>
                <option value="multi">多 Agent 协作</option>
              </select>
            </div>
          </div>
          <div>
            <label className="label">描述</label>
            <input
              className="input"
              value={form.description}
              onChange={(e) => set("description", e.target.value)}
            />
          </div>
          <div>
            <label className="label">系统提示词</label>
            <textarea
              className="input min-h-[110px]"
              value={form.system_prompt}
              onChange={(e) => set("system_prompt", e.target.value)}
              placeholder="留空则使用默认提示词。可描述角色、语气与领域约束。"
            />
          </div>
        </section>

        <section className="card space-y-4 p-5">
          <h3 className="text-sm font-semibold text-ink-700">成员</h3>
          {membersQuery.isLoading ? (
            <div className="flex justify-center py-3">
              <Spinner />
            </div>
          ) : (
            <div className="space-y-2">
              {(membersQuery.data ?? []).map((member) => (
                <div
                  key={member.id}
                  className="flex items-center gap-3 rounded-lg border border-ink-100 px-3 py-2"
                >
                  <div className="flex h-7 w-7 items-center justify-center rounded-full bg-brand-100 text-[11px] font-semibold text-brand-700">
                    {(member.username ?? "?").slice(0, 1).toUpperCase()}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-sm font-medium text-ink-800">
                      {member.username ?? member.user_id}
                    </div>
                    <div className="text-[11px] text-ink-400">{member.role}</div>
                  </div>
                  {canManage &&
                    member.role !== "owner" &&
                    member.user_id !== user?.id && (
                      <button
                        type="button"
                        className="btn-ghost text-xs text-red-500 hover:bg-red-50"
                        onClick={() => removeMember.mutate(member.user_id)}
                      >
                        移除
                      </button>
                    )}
                </div>
              ))}
              {!membersQuery.data?.length && (
                <div className="text-xs text-ink-400">暂无成员</div>
              )}
            </div>
          )}
          {canManage ? (
            <div className="flex flex-wrap items-end gap-2 border-t border-ink-100 pt-3">
              <div className="min-w-[160px] flex-1">
                <label className="label">用户名</label>
                <input
                  className="input"
                  value={memberName}
                  onChange={(e) => setMemberName(e.target.value)}
                  placeholder="输入已注册用户名"
                />
              </div>
              <div>
                <label className="label">角色</label>
                <select
                  className="input w-auto"
                  value={memberRole}
                  onChange={(e) => setMemberRole(e.target.value)}
                >
                  <option value="member">member</option>
                  <option value="admin">admin</option>
                </select>
              </div>
              <button
                type="button"
                className="btn-secondary"
                disabled={!memberName.trim() || addMember.isPending}
                onClick={() => addMember.mutate()}
              >
                添加成员
              </button>
            </div>
          ) : (
            <p className="text-xs text-ink-400">
              只有工作区 owner / admin 可以管理成员与设置。
            </p>
          )}
        </section>

        <section className="card space-y-4 p-5">
          <h3 className="text-sm font-semibold text-ink-700">检索参数</h3>
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="label">Top N（送入上下文的片段数）</label>
              <input
                type="number"
                min={1}
                max={50}
                className="input"
                value={form.top_n}
                onChange={(e) => set("top_n", Number(e.target.value))}
              />
            </div>
            <div>
              <label className="label">相似度阈值（0–1）</label>
              <input
                type="number"
                step="0.01"
                min={0}
                max={1}
                className="input"
                value={form.similarity_threshold}
                onChange={(e) => set("similarity_threshold", Number(e.target.value))}
              />
            </div>
            <div>
              <label className="label">分块大小（字符）</label>
              <input
                type="number"
                min={100}
                max={8000}
                className="input"
                value={form.chunk_size}
                onChange={(e) => set("chunk_size", Number(e.target.value))}
              />
            </div>
            <div>
              <label className="label">分块重叠（字符）</label>
              <input
                type="number"
                min={0}
                max={2000}
                className="input"
                value={form.chunk_overlap}
                onChange={(e) => set("chunk_overlap", Number(e.target.value))}
              />
            </div>
            <div>
              <label className="label">向量权重（混合检索）</label>
              <input
                type="number"
                min={0}
                max={1}
                step={0.05}
                className="input"
                value={form.hybrid_dense_weight}
                onChange={(e) => set("hybrid_dense_weight", Number(e.target.value))}
              />
            </div>
            <div>
              <label className="label">关键词权重（混合检索）</label>
              <input
                type="number"
                min={0}
                max={1}
                step={0.05}
                className="input"
                value={form.hybrid_keyword_weight}
                onChange={(e) => set("hybrid_keyword_weight", Number(e.target.value))}
              />
            </div>
            <div>
              <label className="label">重排候选数</label>
              <input
                type="number"
                min={1}
                max={100}
                className="input"
                value={form.rerank_candidates}
                onChange={(e) => set("rerank_candidates", Number(e.target.value))}
              />
            </div>
            <div>
              <label className="label">上下文 Token 预算</label>
              <input
                type="number"
                min={256}
                max={32000}
                className="input"
                value={form.max_context_tokens}
                onChange={(e) => set("max_context_tokens", Number(e.target.value))}
              />
            </div>
            <div>
              <label className="label">历史 Token 预算</label>
              <input
                type="number"
                min={0}
                max={32000}
                className="input"
                value={form.history_max_tokens}
                onChange={(e) => set("history_max_tokens", Number(e.target.value))}
              />
            </div>
          </div>
          <div className="flex flex-wrap gap-5 pt-1 text-sm text-ink-700">
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={form.rerank_enabled}
                onChange={(e) => set("rerank_enabled", e.target.checked)}
              />
              启用重排（Reranker）
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={form.hybrid_enabled}
                onChange={(e) => set("hybrid_enabled", e.target.checked)}
              />
              启用混合检索（BM25 + 向量，按上面权重融合）
            </label>
          </div>
          <p className="text-xs text-ink-400">
            修改分块参数只影响之后新嵌入的文档；如需对已有文档生效，请重新嵌入。
          </p>
        </section>

        <section className="card space-y-4 p-5">
          <div>
            <h3 className="text-sm font-semibold text-ink-700">Agent 协作</h3>
            <p className="mt-1 text-xs text-ink-400">
              仅“多 Agent”模式生效；模型名留空表示继承 Provider 默认模型，Provider
              与密钥仍使用下方覆盖或全局配置。
            </p>
          </div>
          <div className="grid gap-4 md:grid-cols-2">
            <div>
              <label className="label">调度 Agent 模型</label>
              <input
                className="input"
                placeholder="留空继承默认，如 qwen2.5:7b"
                value={form.agent_supervisor_model}
                onChange={(e) => set("agent_supervisor_model", e.target.value)}
              />
            </div>
            <div>
              <label className="label">子 Agent 模型</label>
              <input
                className="input"
                placeholder="留空继承默认，如 qwen2.5:3b"
                value={form.agent_worker_model}
                onChange={(e) => set("agent_worker_model", e.target.value)}
              />
            </div>
            <div>
              <label className="label">调度最大轮数（1–8）</label>
              <input
                type="number"
                min={1}
                max={8}
                className="input"
                value={form.agent_max_rounds}
                onChange={(e) => set("agent_max_rounds", Number(e.target.value))}
              />
            </div>
            <div>
              <label className="label">子 Agent 最大步数（1–8）</label>
              <input
                type="number"
                min={1}
                max={8}
                className="input"
                value={form.agent_max_steps}
                onChange={(e) => set("agent_max_steps", Number(e.target.value))}
              />
            </div>
          </div>
          <div className="flex flex-wrap gap-5 pt-1 text-sm text-ink-700">
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={form.agent_web_enabled}
                onChange={(e) => set("agent_web_enabled", e.target.checked)}
              />
              允许网页调查员（fetch_url）
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={form.agent_review_enabled}
                onChange={(e) => set("agent_review_enabled", e.target.checked)}
              />
              启用审稿 Agent（多一次模型调用）
            </label>
          </div>
        </section>

        <section className="space-y-4">
          <div>
            <h3 className="text-sm font-semibold text-ink-700">长期记忆</h3>
            <p className="mt-1 text-xs text-ink-500">
              回答前按语义检索记忆并注入提示词；关闭后不再读取，已有记忆仍保留。
            </p>
          </div>
          <div className="flex flex-wrap items-end gap-6">
            <label className="flex items-center gap-2 text-sm text-ink-700">
              <input
                type="checkbox"
                checked={form.memory_enabled}
                onChange={(e) => set("memory_enabled", e.target.checked)}
              />
              启用长期记忆
            </label>
            <div className="w-40">
              <label className="label">每次最多注入（1–20）</label>
              <input
                type="number"
                min={1}
                max={20}
                className="input"
                value={form.memory_top_n}
                onChange={(e) => set("memory_top_n", Number(e.target.value))}
              />
            </div>
          </div>
        </section>

        <section className="space-y-4">
          <div>
            <h3 className="text-sm font-semibold text-ink-700">工作区模型覆盖</h3>
            <p className="mt-1 text-xs text-ink-500">
              默认继承全局 Provider 配置；保存后会为当前工作区建立独立配置，只影响本工作区。
            </p>
          </div>
          <ProviderSettingsForm
            scope="workspace"
            workspaceId={workspace.id}
            canEdit={canManage}
          />
        </section>

        {error && (
          <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-600">
            {error}
          </div>
        )}

        <div className="flex items-center gap-3">
          <button className="btn-primary" disabled={!canManage || save.isPending}>
            {save.isPending && <Spinner className="border-white/40 border-t-white" />}
            保存设置
          </button>
          {saved && <span className="text-sm text-emerald-600">已保存</span>}
        </div>
      </form>

      {canManage && (
        <section className="mt-8 space-y-3 border-t border-ink-200 pt-6">
          <div className="flex flex-wrap items-center gap-3">
            <h3 className="text-sm font-semibold text-ink-700">嵌入挂件</h3>
            <span
              className={`rounded-full px-2 py-0.5 text-[11px] ${
                embedQuery.data?.enabled
                  ? "bg-emerald-50 text-emerald-700"
                  : "bg-ink-100 text-ink-500"
              }`}
            >
              {embedQuery.data?.enabled ? "已启用" : "未启用"}
            </span>
          </div>
          <p className="text-xs text-ink-500">
            把一段脚本放到任意网页，即可用当前工作区的文档提供悬浮问答。密钥只显示后 6 位，轮换后旧代码立即失效。
          </p>
          <label className="flex items-center gap-2 text-sm text-ink-700">
            <input
              type="checkbox"
              checked={Boolean(embedQuery.data?.enabled)}
              disabled={toggleEmbed.isPending}
              onChange={(e) => toggleEmbed.mutate(e.target.checked)}
            />
            启用网页挂件
          </label>
          {embedQuery.data?.hint && (
            <div className="flex flex-wrap items-center gap-3 text-xs text-ink-500">
              <span>
                当前密钥：<code className="rounded bg-ink-100 px-1.5 py-0.5">ka_embed_…{embedQuery.data.hint}</code>
              </span>
              <button
                type="button"
                className="btn-secondary px-2 py-1 text-xs"
                disabled={rotateEmbed.isPending}
                onClick={() => {
                  if (confirm("轮换后旧嵌入代码会立即失效，继续？")) rotateEmbed.mutate();
                }}
              >
                {rotateEmbed.isPending ? "生成中…" : "轮换密钥"}
              </button>
            </div>
          )}
          <textarea
            className="input min-h-[84px] font-mono text-[11px]"
            readOnly
            value={embedSnippet || embedQuery.data?.snippet || ""}
            placeholder="启用并轮换密钥后，这里会显示完整嵌入代码"
          />
          <div className="flex items-center gap-3">
            <button
              type="button"
              className="btn-secondary px-3 py-1.5 text-xs"
              disabled={!embedSnippet && !embedQuery.data?.snippet}
              onClick={() =>
                void navigator.clipboard.writeText(
                  embedSnippet || embedQuery.data?.snippet || "",
                )
              }
            >
              复制嵌入代码
            </button>
            <span className="text-[11px] text-ink-400">
              跨域站点需把来源加入后端 CORS_ORIGINS
            </span>
          </div>
        </section>
      )}
    </div>
  );
}
