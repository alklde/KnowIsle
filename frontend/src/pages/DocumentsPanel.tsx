import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { api } from "../lib/api";
import type { Document, Workspace } from "../lib/types";
import { Spinner } from "../components/Spinner";
import { EmptyState } from "../components/EmptyState";
import { CollectorPanel } from "./CollectorPanel";

function statusBadge(status: string) {
  const map: Record<string, string> = {
    embedded: "bg-emerald-50 text-emerald-700",
    processing: "bg-amber-50 text-amber-700",
    pending: "bg-amber-50 text-amber-700",
    queued: "bg-amber-50 text-amber-700",
    uploaded: "bg-ink-100 text-ink-600",
    failed: "bg-red-50 text-red-600",
  };
  const label: Record<string, string> = {
    embedded: "已嵌入",
    processing: "处理中",
    pending: "排队中",
    queued: "排队中",
    uploaded: "已上传",
    failed: "失败",
  };
  return (
    <span className={clsx("badge", map[status] ?? "bg-ink-100 text-ink-600")}>
      {label[status] ?? status}
    </span>
  );
}

function formatSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function SyncControl({ document }: { document: Document }) {
  const queryClient = useQueryClient();
  const [interval, setIntervalMinutes] = useState(
    document.sync_interval_minutes ?? 1440,
  );
  const configure = useMutation({
    mutationFn: (enabled: boolean) =>
      api.configureSync(document.id, enabled, interval),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["documents"] });
    },
  });
  const runNow = useMutation({
    mutationFn: () => api.runSyncNow(document.id),
  });
  return (
    <div className="flex items-center gap-2 text-[11px] text-ink-500">
      <label className="flex items-center gap-1">
        <input
          type="checkbox"
          checked={Boolean(document.sync_enabled)}
          disabled={configure.isPending}
          onChange={(e) => configure.mutate(e.target.checked)}
        />
        定时同步
      </label>
      <select
        className="rounded border border-ink-200 bg-white px-1 py-0.5"
        value={interval}
        onChange={(e) => setIntervalMinutes(Number(e.target.value))}
      >
        <option value={60}>每小时</option>
        <option value={360}>每 6 小时</option>
        <option value={1440}>每天</option>
        <option value={10080}>每周</option>
      </select>
      {document.sync_enabled && (
        <button
          type="button"
          className="underline"
          disabled={runNow.isPending}
          onClick={() => runNow.mutate()}
        >
          立即同步
        </button>
      )}
      {document.next_sync_at && (
        <span>下次 {new Date(document.next_sync_at).toLocaleString()}</span>
      )}
    </div>
  );
}

export function DocumentsPanel({ workspace }: { workspace: Workspace }) {
  const queryClient = useQueryClient();
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [error, setError] = useState("");
  const [collectorOpen, setCollectorOpen] = useState(false);

  const workspaceDocs = useQuery({
    queryKey: ["workspace-documents", workspace.id],
    queryFn: () => api.listWorkspaceDocuments(workspace.id),
    refetchInterval: (query) => {
      const data = query.state.data as
        | Array<{ status: string }>
        | undefined;
      return data?.some((d) => d.status === "pending" || d.status === "processing")
        ? 2500
        : false;
    },
  });

  const myDocs = useQuery({ queryKey: ["documents"], queryFn: api.listDocuments });
  const usage = useQuery({
    queryKey: ["workspace-usage", workspace.id],
    queryFn: () => api.workspaceUsage(workspace.id),
  });

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ["workspace-documents", workspace.id] });
    queryClient.invalidateQueries({ queryKey: ["documents"] });
    queryClient.invalidateQueries({ queryKey: ["workspace-usage", workspace.id] });
  };

  const upload = useMutation({
    mutationFn: (file: File) => api.uploadDocument(file),
    onSuccess: invalidate,
    onError: (err: Error) => setError(err.message),
  });

  const embed = useMutation({
    mutationFn: (docId: string) => api.embedDocument(workspace.id, docId, true),
    onSuccess: invalidate,
    onError: (err: Error) => setError(err.message),
  });

  const unembed = useMutation({
    mutationFn: (docId: string) => api.unembedDocument(workspace.id, docId),
    onSuccess: invalidate,
    onError: (err: Error) => setError(err.message),
  });

  const removeDoc = useMutation({
    mutationFn: (docId: string) => api.deleteDocument(docId),
    onSuccess: invalidate,
    onError: (err: Error) => setError(err.message),
  });

  const embeddedIds = new Set(
    (workspaceDocs.data ?? [])
      .filter((d) => d.status === "embedded")
      .map((d) => d.document_id),
  );

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-5xl px-8 py-8">
        <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold text-ink-900">文档库</h2>
            <p className="mt-1 text-sm text-ink-500">
              上传文档后点击“嵌入”进入当前工作区，之后即可在对话中检索。
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              className="btn-secondary"
              onClick={() => setCollectorOpen((prev) => !prev)}
            >
              {collectorOpen ? "收起采集器" : "采集网页 / 仓库"}
            </button>
            <input
              ref={inputRef}
              type="file"
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) upload.mutate(file);
                e.target.value = "";
              }}
            />
            <button
              className="btn-primary"
              onClick={() => inputRef.current?.click()}
              disabled={upload.isPending}
            >
              {upload.isPending && <Spinner className="border-white/40 border-t-white" />}
              上传文档
            </button>
          </div>
        </div>

        {usage.data && (
          <div className="mb-4 flex flex-wrap items-center gap-4 rounded-xl border border-ink-200 bg-ink-50 px-4 py-2 text-[11px] text-ink-500">
            <span>
              文档 {usage.data.document_count}/{usage.data.max_documents}
            </span>
            <span>
              存储 {formatSize(usage.data.storage_bytes)}/
              {usage.data.max_storage_mb >= 1024
                ? `${Math.round(usage.data.max_storage_mb / 1024)} GB`
                : `${usage.data.max_storage_mb} MB`}
            </span>
            <span>{usage.data.chunk_count} 片段</span>
            {usage.data.document_count >= usage.data.max_documents && (
              <span className="text-amber-600">已达到文档配额</span>
            )}
          </div>
        )}

        {collectorOpen && <CollectorPanel workspace={workspace} onDone={invalidate} />}

        {error && (
          <div className="mb-4 flex items-center justify-between rounded-lg bg-red-50 px-3 py-2 text-sm text-red-600">
            <span>{error}</span>
            <button className="text-xs underline" onClick={() => setError("")}>
              关闭
            </button>
          </div>
        )}

        <section className="mb-8">
          <h3 className="mb-3 text-sm font-semibold text-ink-700">
            已嵌入本工作区
            <span className="ml-2 font-normal text-ink-400">
              {workspaceDocs.data?.length ?? 0} 个
            </span>
          </h3>
          {workspaceDocs.isLoading ? (
            <div className="flex justify-center py-8">
              <Spinner />
            </div>
          ) : workspaceDocs.data?.length ? (
            <div className="space-y-2">
              {workspaceDocs.data.map((link) => (
                <div
                  key={link.id}
                  className="card flex items-center gap-3 px-4 py-3"
                >
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-sm font-medium text-ink-800">
                      {link.document?.title ?? link.document_id}
                    </div>
                    <div className="mt-0.5 flex flex-wrap items-center gap-2 text-[11px] text-ink-400">
                      {statusBadge(link.status)}
                      <span>{link.chunk_count} 片段</span>
                      {link.document && (
                        <span>{formatSize(link.document.size_bytes)}</span>
                      )}
                      {link.error && (
                        <span className="text-red-500">{link.error}</span>
                      )}
                    </div>
                  </div>
                  <button
                    className="btn-ghost text-xs"
                    onClick={() => unembed.mutate(link.document_id)}
                  >
                    移除嵌入
                  </button>
                </div>
              ))}
            </div>
          ) : (
            <EmptyState
              title="还没有嵌入文档"
              description="从下方“我的文档”中选择文件并点击“嵌入”。"
            />
          )}
        </section>

        <section>
          <h3 className="mb-3 text-sm font-semibold text-ink-700">我的文档</h3>
          {myDocs.isLoading ? (
            <div className="flex justify-center py-8">
              <Spinner />
            </div>
          ) : myDocs.data?.length ? (
            <div className="space-y-2">
              {myDocs.data.map((doc: Document) => (
                <div
                  key={doc.id}
                  className="card flex items-center gap-3 px-4 py-3"
                >
                  <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-ink-100 text-[10px] font-semibold uppercase text-ink-500">
                    {doc.filename.split(".").pop()?.slice(0, 4)}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-sm font-medium text-ink-800">
                      {doc.title}
                    </div>
                    <div className="mt-0.5 flex flex-wrap items-center gap-2 text-[11px] text-ink-400">
                      {statusBadge(doc.status)}
                      <span>{formatSize(doc.size_bytes)}</span>
                      <span>{new Date(doc.created_at).toLocaleString()}</span>
                    </div>
                    {doc.source_uri && <SyncControl document={doc} />}
                  </div>
                  {embeddedIds.has(doc.id) ? (
                    <span className="text-xs text-emerald-600">已嵌入</span>
                  ) : (
                    <button
                      className="btn-secondary text-xs"
                      onClick={() => embed.mutate(doc.id)}
                      disabled={embed.isPending}
                    >
                      嵌入
                    </button>
                  )}
                  <button
                    className="btn-ghost text-xs text-red-500 hover:bg-red-50"
                    onClick={() => {
                      if (confirm(`确定删除《${doc.title}》及其所有嵌入？`)) {
                        removeDoc.mutate(doc.id);
                      }
                    }}
                  >
                    删除
                  </button>
                </div>
              ))}
            </div>
          ) : (
            <EmptyState title="还没有上传文档" description="支持 PDF、DOCX、XLSX、PPTX、Markdown、HTML、代码与音频等格式。" />
          )}
        </section>
      </div>
    </div>
  );
}
