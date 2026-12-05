import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../lib/api";
import type { ApiKeyCreated } from "../lib/types";
import { Spinner } from "../components/Spinner";
import { EmptyState } from "../components/EmptyState";

export function ApiKeysPage() {
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [created, setCreated] = useState<ApiKeyCreated | null>(null);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState("");

  const keys = useQuery({ queryKey: ["api-keys"], queryFn: api.listApiKeys });

  const create = useMutation({
    mutationFn: () => api.createApiKey(name.trim() || "default"),
    onSuccess: (data) => {
      setCreated(data);
      setName("");
      setCopied(false);
      setError("");
      queryClient.invalidateQueries({ queryKey: ["api-keys"] });
    },
    onError: (err: Error) => setError(err.message),
  });

  const remove = useMutation({
    mutationFn: (id: string) => api.deleteApiKey(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["api-keys"] }),
    onError: (err: Error) => setError(err.message),
  });

  const copy = async () => {
    if (!created) return;
    await navigator.clipboard.writeText(created.key);
    setCopied(true);
  };

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-3xl px-8 py-8">
        <h1 className="text-xl font-semibold text-ink-900">API Key</h1>
        <p className="mt-1 text-sm text-ink-500">
          供脚本、CI 或外部客户端调用 API。请求时使用
          <code className="mx-1 rounded bg-ink-100 px-1.5 py-0.5 font-mono text-xs">
            X-API-Key
          </code>
          请求头；明文仅在创建时显示一次。
        </p>

        <form
          className="card mt-6 flex flex-col gap-3 p-5 sm:flex-row sm:items-end"
          onSubmit={(event) => {
            event.preventDefault();
            create.mutate();
          }}
        >
          <div className="flex-1">
            <label className="label">名称</label>
            <input
              className="input"
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="例如：本地脚本"
              maxLength={128}
            />
          </div>
          <button className="btn-primary" disabled={create.isPending}>
            {create.isPending && <Spinner className="border-white/40 border-t-white" />}
            创建 API Key
          </button>
        </form>

        {error && <div className="mt-3 text-sm text-red-600">{error}</div>}

        {created && (
          <div className="card mt-4 border-brand-200 bg-brand-50/50 p-5">
            <div className="text-sm font-medium text-ink-900">
              已创建「{created.name}」，请立即保存
            </div>
            <div className="mt-2 flex flex-col gap-2 sm:flex-row">
              <code className="min-w-0 flex-1 break-all rounded-lg border border-brand-200 bg-white px-3 py-2 font-mono text-xs text-ink-800">
                {created.key}
              </code>
              <button className="btn-secondary shrink-0" onClick={copy} type="button">
                {copied ? "已复制" : "复制"}
              </button>
              <button
                className="btn-ghost shrink-0"
                onClick={() => setCreated(null)}
                type="button"
              >
                关闭
              </button>
            </div>
            <p className="mt-2 text-xs text-ink-500">
              关闭后将无法再次查看完整 Key，只能看到前缀。
            </p>
          </div>
        )}

        <div className="mt-6 space-y-2">
          {keys.isLoading && (
            <div className="flex justify-center py-8">
              <Spinner />
            </div>
          )}
          {keys.data?.map((key) => (
            <div key={key.id} className="card flex items-center gap-4 p-4">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium text-ink-900">{key.name}</span>
                  <code className="rounded bg-ink-100 px-1.5 py-0.5 font-mono text-[11px] text-ink-500">
                    {key.prefix}...
                  </code>
                </div>
                <div className="mt-1 text-xs text-ink-400">
                  创建于 {new Date(key.created_at).toLocaleString()}
                  {key.last_used_at
                    ? ` · 最近使用 ${new Date(key.last_used_at).toLocaleString()}`
                    : " · 尚未使用"}
                </div>
              </div>
              <button
                className="btn-danger text-xs"
                disabled={remove.isPending}
                onClick={() => {
                  if (confirm(`撤销 API Key「${key.name}」？`)) remove.mutate(key.id);
                }}
              >
                撤销
              </button>
            </div>
          ))}
          {keys.data?.length === 0 && (
            <EmptyState
              title="还没有 API Key"
              description="创建一个 API Key，即可从脚本或外部服务访问 KnowAss API。"
            />
          )}
        </div>
      </div>
    </div>
  );
}
