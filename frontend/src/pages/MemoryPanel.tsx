import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../lib/api";
import type { Thread, Workspace } from "../lib/types";
import { Spinner } from "../components/Spinner";
import { EmptyState } from "../components/EmptyState";

const KIND_LABELS: Record<string, string> = {
  fact: "事实",
  preference: "偏好",
  reflection: "反思",
};

const KIND_STYLES: Record<string, string> = {
  fact: "bg-sky-50 text-sky-700",
  preference: "bg-violet-50 text-violet-700",
  reflection: "bg-amber-50 text-amber-700",
};

export function MemoryPanel({
  workspace,
  thread,
}: {
  workspace: Workspace;
  thread: Thread | null;
}) {
  const queryClient = useQueryClient();
  const [content, setContent] = useState("");
  const [kind, setKind] = useState("fact");
  const [scope, setScope] = useState("user");
  const [importance, setImportance] = useState(0.6);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const memories = useQuery({
    queryKey: ["memories", workspace.id],
    queryFn: () => api.listMemories(workspace.id),
  });

  const invalidate = () =>
    queryClient.invalidateQueries({ queryKey: ["memories", workspace.id] });

  const create = useMutation({
    mutationFn: () =>
      api.createMemory(workspace.id, {
        content: content.trim(),
        kind,
        scope,
        importance,
      }),
    onSuccess: () => {
      setContent("");
      setError("");
      setNotice("已写入长期记忆");
      setTimeout(() => setNotice(""), 2000);
      invalidate();
    },
    onError: (err: Error) => setError(err.message),
  });

  const remove = useMutation({
    mutationFn: (id: string) => api.deleteMemory(workspace.id, id),
    onSuccess: invalidate,
  });

  const reflect = useMutation({
    mutationFn: () => api.reflectMemories(workspace.id, thread!.id),
    onSuccess: (created) => {
      setNotice(
        created.length
          ? `从对话中提炼了 ${created.length} 条记忆`
          : "本次对话没有值得长期保留的新信息",
      );
      setTimeout(() => setNotice(""), 3000);
      invalidate();
    },
    onError: (err: Error) => setError(err.message),
  });

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-3xl px-8 py-8">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h1 className="text-xl font-semibold text-ink-900">长期记忆</h1>
            <p className="mt-1 text-sm text-ink-500">
              记忆会在每次提问时被语义检索并注入提示词；只有与问题相关时模型才会使用。
            </p>
          </div>
          <button
            className="btn-secondary shrink-0"
            disabled={!thread || reflect.isPending}
            onClick={() => reflect.mutate()}
            title={thread ? "让模型从当前会话提炼记忆" : "先打开一个对话"}
          >
            {reflect.isPending && (
              <Spinner className="border-ink-300 border-t-ink-600" />
            )}
            从当前会话提炼
          </button>
        </div>

        <form
          className="card mt-6 space-y-3 p-5"
          onSubmit={(e) => {
            e.preventDefault();
            if (content.trim().length < 2) return;
            create.mutate();
          }}
        >
          <div>
            <label className="label">记忆内容</label>
            <textarea
              className="input min-h-20 resize-y"
              value={content}
              onChange={(e) => setContent(e.target.value)}
              placeholder="例如：我偏好用 TypeScript，回答里尽量给出可运行示例。"
              maxLength={4000}
            />
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <div>
              <label className="label">类型</label>
              <select
                className="input"
                value={kind}
                onChange={(e) => setKind(e.target.value)}
              >
                <option value="fact">事实</option>
                <option value="preference">偏好</option>
                <option value="reflection">反思</option>
              </select>
            </div>
            <div>
              <label className="label">可见范围</label>
              <select
                className="input"
                value={scope}
                onChange={(e) => setScope(e.target.value)}
              >
                <option value="user">仅自己</option>
                <option value="workspace">工作区共享</option>
              </select>
            </div>
            <div>
              <label className="label">重要度 {importance.toFixed(1)}</label>
              <input
                type="range"
                min={0}
                max={1}
                step={0.1}
                className="w-full"
                value={importance}
                onChange={(e) => setImportance(Number(e.target.value))}
              />
            </div>
          </div>
          {error && <div className="text-sm text-red-600">{error}</div>}
          {notice && <div className="text-sm text-emerald-600">{notice}</div>}
          <button className="btn-primary" disabled={create.isPending}>
            {create.isPending && (
              <Spinner className="border-white/40 border-t-white" />
            )}
            写入记忆
          </button>
        </form>

        <div className="mt-6 space-y-2">
          {memories.isLoading && (
            <div className="flex justify-center py-8">
              <Spinner />
            </div>
          )}
          {(memories.data ?? []).map((memory) => (
            <div key={memory.id} className="card flex items-start gap-3 p-4">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2 text-[11px]">
                  <span
                    className={`badge ${
                      KIND_STYLES[memory.kind] ?? "bg-ink-100 text-ink-600"
                    }`}
                  >
                    {KIND_LABELS[memory.kind] ?? memory.kind}
                  </span>
                  <span className="text-ink-400">
                    {memory.scope === "workspace" ? "工作区共享" : "仅自己"} · 重要度{" "}
                    {memory.importance.toFixed(1)}
                  </span>
                </div>
                <p className="mt-2 text-sm leading-relaxed text-ink-700">
                  {memory.content}
                </p>
              </div>
              <button
                className="btn-ghost shrink-0 text-xs text-red-500 hover:bg-red-50"
                onClick={() => {
                  if (confirm("删除这条记忆？")) remove.mutate(memory.id);
                }}
              >
                删除
              </button>
            </div>
          ))}
          {!memories.isLoading && !memories.data?.length && (
            <EmptyState
              title="还没有长期记忆"
              description="手动写入一条，或在对话后点击“从当前会话提炼”。"
            />
          )}
        </div>
      </div>
    </div>
  );
}
