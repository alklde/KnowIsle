import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import { EmptyState } from "../components/EmptyState";
import { Spinner } from "../components/Spinner";

export function WorkspacesPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [error, setError] = useState("");

  const { data: workspaces, isLoading } = useQuery({
    queryKey: ["workspaces"],
    queryFn: api.listWorkspaces,
  });
  const { data: health } = useQuery({
    queryKey: ["health"],
    queryFn: api.health,
    refetchInterval: 30000,
  });

  const createMutation = useMutation({
    mutationFn: () => api.createWorkspace(name.trim(), description.trim()),
    onSuccess: (ws) => {
      setName("");
      setDescription("");
      queryClient.invalidateQueries({ queryKey: ["workspaces"] });
      navigate(`/workspaces/${ws.id}`);
    },
    onError: (err: Error) => setError(err.message),
  });

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-5xl px-8 py-10">
        <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold text-ink-900">工作区</h1>
            <p className="mt-1 text-sm text-ink-500">
              每个工作区拥有独立的文档、向量索引、提示词与模型参数。
            </p>
          </div>
          <div className="flex items-center gap-2 text-xs text-ink-500">
            <span
              className={`h-2 w-2 rounded-full ${
                health?.status === "ok" ? "bg-emerald-500" : "bg-amber-500"
              }`}
            />
            {health?.status === "ok" ? "服务正常" : "部分依赖不可用"}
          </div>
        </div>

        <form
          className="card mb-8 grid gap-3 p-5 sm:grid-cols-[1fr_1.4fr_auto]"
          onSubmit={(e) => {
            e.preventDefault();
            if (!name.trim()) return;
            setError("");
            createMutation.mutate();
          }}
        >
          <div>
            <label className="label">工作区名称</label>
            <input
              className="input"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="例如：产品文档"
            />
          </div>
          <div>
            <label className="label">描述（可选）</label>
            <input
              className="input"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="这个工作区用来做什么"
            />
          </div>
          <div className="flex items-end">
            <button className="btn-primary w-full" disabled={createMutation.isPending}>
              {createMutation.isPending && (
                <Spinner className="border-white/40 border-t-white" />
              )}
              新建工作区
            </button>
          </div>
          {error && (
            <div className="text-sm text-red-600 sm:col-span-3">{error}</div>
          )}
        </form>

        {isLoading ? (
          <div className="flex justify-center py-16">
            <Spinner />
          </div>
        ) : workspaces?.length ? (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {workspaces.map((ws) => (
              <button
                key={ws.id}
                onClick={() => navigate(`/workspaces/${ws.id}`)}
                className="card group p-5 text-left transition hover:-translate-y-0.5 hover:border-brand-300 hover:shadow-md"
              >
                <div className="mb-3 flex h-9 w-9 items-center justify-center rounded-lg bg-brand-50 text-sm font-semibold text-brand-700">
                  {ws.name.slice(0, 1).toUpperCase()}
                </div>
                <div className="font-medium text-ink-900 group-hover:text-brand-700">
                  {ws.name}
                </div>
                <div className="mt-1 line-clamp-2 min-h-[2.5rem] text-sm text-ink-500">
                  {ws.description || "暂无描述"}
                </div>
                <div className="mt-4 flex items-center gap-3 text-[11px] text-ink-400">
                  <span>topN {ws.top_n}</span>
                  <span>阈值 {ws.similarity_threshold}</span>
                  <span className="ml-auto rounded bg-ink-100 px-1.5 py-0.5">
                    {ws.chat_mode === "multi" ? "多 Agent" : ws.chat_mode}
                  </span>
                </div>
              </button>
            ))}
          </div>
        ) : (
          <EmptyState
            title="还没有工作区"
            description="创建一个工作区，上传文档并开始构建你的私有知识库。"
          />
        )}
      </div>
    </div>
  );
}
