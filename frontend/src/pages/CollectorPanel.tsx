import { useMemo, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import type { CollectPreview, Workspace } from "../lib/types";
import { Spinner } from "../components/Spinner";

export function CollectorPanel({
  workspace,
  onDone,
}: {
  workspace: Workspace;
  onDone: () => void;
}) {
  const [sourceType, setSourceType] = useState("web");
  const [url, setUrl] = useState("");
  const [options, setOptions] = useState<Record<string, unknown>>({});
  const [preview, setPreview] = useState<CollectPreview | null>(null);
  const [message, setMessage] = useState("");

  const { data: collectors } = useQuery({
    queryKey: ["collectors"],
    queryFn: api.listCollectors,
  });

  const active = useMemo(
    () => collectors?.find((item) => item.id === sourceType),
    [collectors, sourceType],
  );

  const previewMutation = useMutation({
    mutationFn: () =>
      api.previewCollect({
        source_type: sourceType,
        url: url.trim(),
        options,
      }),
    onSuccess: (data) => {
      setPreview(data);
      setMessage("");
    },
    onError: (err: Error) => setMessage(`预览失败：${err.message}`),
  });

  const ingestMutation = useMutation({
    mutationFn: () =>
      api.ingestCollect({
        source_type: sourceType,
        url: url.trim(),
        workspace_id: workspace.id,
        async_mode: true,
        options,
      }),
    onSuccess: (data) => {
      setPreview(null);
      setMessage(
        data.deduplicated
          ? `已复用内容相同的文档《${data.document.title}》，并重新加入当前工作区`
          : `已采集《${data.document.title}》，正在后台嵌入`,
      );
      onDone();
    },
    onError: (err: Error) => setMessage(`采集失败：${err.message}`),
  });

  const setOption = (key: string, value: unknown) =>
    setOptions((prev) => ({ ...prev, [key]: value }));

  const switchSource = (value: string) => {
    setSourceType(value);
    setOptions({});
    setPreview(null);
    setMessage("");
  };

  return (
    <section className="card mb-6 space-y-4 p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-ink-700">采集网页与在线文档</h3>
          <p className="mt-1 text-xs text-ink-500">
            采集结果会写入文档库并自动加入当前工作区；相同内容会自动去重。
          </p>
        </div>
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <label className="label">采集器</label>
          <select
            className="input"
            value={sourceType}
            onChange={(e) => switchSource(e.target.value)}
          >
            {(collectors ?? []).map((item) => (
              <option key={item.id} value={item.id}>
                {item.label}
              </option>
            ))}
          </select>
          {active && (
            <p className="mt-1 text-[11px] text-ink-400">{active.description}</p>
          )}
        </div>
        <div>
          <label className="label">链接</label>
          <input
            className="input"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder={active?.fields.find((f) => f.key === "url")?.placeholder}
          />
        </div>
      </div>

      {active && active.fields.filter((f) => f.key !== "url").length > 0 && (
        <div className="grid gap-4 sm:grid-cols-2">
          {active.fields
            .filter((field) => field.key !== "url")
            .map((field) => (
              <div key={field.key}>
                {field.type === "boolean" ? (
                  <label className="flex items-center gap-2 pt-6 text-sm text-ink-700">
                    <input
                      type="checkbox"
                      checked={Boolean(options[field.key] ?? field.default)}
                      onChange={(e) => setOption(field.key, e.target.checked)}
                    />
                    {field.label}
                  </label>
                ) : (
                  <>
                    <label className="label">
                      {field.label}
                      {field.required && (
                        <span className="ml-1 text-red-500">*</span>
                      )}
                    </label>
                    <input
                      className="input"
                      type={field.secret ? "password" : field.type === "number" ? "number" : "text"}
                      value={String(options[field.key] ?? "")}
                      placeholder={field.placeholder}
                      onChange={(e) =>
                        setOption(
                          field.key,
                          field.type === "number" && e.target.value !== ""
                            ? Number(e.target.value)
                            : e.target.value,
                        )
                      }
                    />
                  </>
                )}
                {field.help && (
                  <p className="mt-1 text-[11px] text-ink-400">{field.help}</p>
                )}
              </div>
            ))}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          className="btn-secondary"
          disabled={!url.trim() || previewMutation.isPending}
          onClick={() => previewMutation.mutate()}
        >
          {previewMutation.isPending && <Spinner />}
          预览正文
        </button>
        <button
          type="button"
          className="btn-primary"
          disabled={!url.trim() || ingestMutation.isPending}
          onClick={() => ingestMutation.mutate()}
        >
          {ingestMutation.isPending && (
            <Spinner className="border-white/40 border-t-white" />
          )}
          采集并加入工作区
        </button>
        {message && <span className="text-xs text-ink-600">{message}</span>}
      </div>

      {preview && (
        <div className="rounded-lg border border-ink-200 bg-ink-50 p-4">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-medium text-ink-800">{preview.title}</span>
            <span className="badge bg-ink-100 text-ink-600">
              {preview.char_count} 字符
            </span>
            {preview.truncated && (
              <span className="badge bg-amber-50 text-amber-700">已截断预览</span>
            )}
          </div>
          <p className="mt-1 break-all text-[11px] text-ink-400">
            {preview.source_uri}
          </p>
          {preview.warnings.length > 0 && (
            <ul className="mt-2 list-disc pl-5 text-[11px] text-amber-700">
              {preview.warnings.map((warning) => (
                <li key={warning}>{warning}</li>
              ))}
            </ul>
          )}
          <pre className="mt-2 max-h-48 overflow-y-auto whitespace-pre-wrap break-words text-xs leading-relaxed text-ink-600">
            {preview.text}
          </pre>
        </div>
      )}
    </section>
  );
}
