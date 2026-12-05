import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { api } from "../lib/api";
import type {
  ProviderCatalog,
  ProviderField,
  ProviderInfo,
  ProviderSettings,
} from "../lib/types";
import { Spinner } from "./Spinner";

type Kind = "llm" | "embedding" | "vectorstore" | "reranker";

const KINDS: Kind[] = ["llm", "embedding", "vectorstore", "reranker"];

const KIND_META: Record<Kind, { title: string; hint: string }> = {
  llm: { title: "LLM", hint: "对话与 Agent 使用的大模型" },
  embedding: { title: "Embedding", hint: "文档与问题向量化，更换模型后需重新嵌入" },
  vectorstore: { title: "向量库", hint: "存放片段向量与关键词索引" },
  reranker: { title: "Reranker", hint: "对召回结果做二次排序，可关闭" },
};

function providerInfo(
  catalog: ProviderCatalog | undefined,
  kind: Kind,
  providerId: unknown,
): ProviderInfo | undefined {
  return catalog?.providers[kind]?.find((item) => item.id === providerId);
}

function fieldDefaults(info: ProviderInfo | undefined): Record<string, unknown> {
  const values: Record<string, unknown> = {};
  for (const field of info?.fields ?? []) {
    if (field.default !== undefined) values[field.key] = field.default;
  }
  return values;
}

export function ProviderSettingsForm({
  scope,
  workspaceId,
  canEdit,
}: {
  scope: "global" | "workspace";
  workspaceId?: string;
  canEdit: boolean;
}) {
  const queryClient = useQueryClient();
  const [form, setForm] = useState<Record<Kind, Record<string, unknown>>>({
    llm: {},
    embedding: {},
    vectorstore: {},
    reranker: {},
  });
  const [testResults, setTestResults] = useState<Record<string, string>>({});
  const [testing, setTesting] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState("");

  const { data: catalog } = useQuery({
    queryKey: ["provider-catalog"],
    queryFn: api.getProviderCatalog,
    staleTime: 60_000,
  });

  const { data: settings, isLoading } = useQuery({
    queryKey: ["providers", scope, workspaceId],
    queryFn: () => api.getProviders(scope, workspaceId),
  });

  const { data: models } = useQuery({
    queryKey: ["models", scope, workspaceId],
    queryFn: () => api.listModels(workspaceId),
  });

  useEffect(() => {
    if (!settings || !catalog) return;
    const next = {} as Record<Kind, Record<string, unknown>>;
    for (const kind of KINDS) {
      const current = (settings[kind] ?? {}) as Record<string, unknown>;
      const providerId = String(
        current.provider ?? catalog.providers[kind]?.[0]?.id ?? "",
      );
      const info = providerInfo(catalog, kind, providerId);
      next[kind] = {
        ...fieldDefaults(info),
        ...current,
        provider: providerId,
        api_key: "",
      };
    }
    setForm(next);
  }, [settings, catalog]);

  const setField = (kind: Kind, key: string, value: unknown) =>
    setForm((prev) => ({ ...prev, [kind]: { ...prev[kind], [key]: value } }));

  const switchProvider = (kind: Kind, providerId: string) => {
    const info = providerInfo(catalog, kind, providerId);
    setForm((prev) => ({
      ...prev,
      [kind]: {
        ...fieldDefaults(info),
        provider: providerId,
        api_key: "",
      },
    }));
  };

  const buildConfig = (kind: Kind) => {
    const raw = form[kind];
    const info = providerInfo(catalog, kind, raw.provider);
    const extra: Record<string, unknown> = {};
    for (const field of info?.fields ?? []) {
      if (field.key === "base_url" || field.key === "url") continue;
      if (field.key === "model" || field.key === "api_key") continue;
      const value = raw[field.key];
      if (value === "" || value === undefined || value === null) continue;
      extra[field.key] =
        field.type === "number"
          ? Number(value)
          : field.type === "boolean"
            ? Boolean(value)
            : value;
    }
    return {
      provider: raw.provider,
      base_url: raw.base_url ?? raw.url ?? null,
      model: raw.model ?? null,
      api_key: raw.api_key ? String(raw.api_key) : null,
      extra,
    };
  };

  const save = useMutation({
    mutationFn: () => {
      const payload: Record<string, unknown> = { scope };
      if (scope === "workspace") payload.workspace_id = workspaceId;
      for (const kind of KINDS) payload[kind] = buildConfig(kind);
      return api.saveProviders(payload);
    },
    onSuccess: () => {
      setSaved(true);
      setError("");
      window.setTimeout(() => setSaved(false), 2000);
      queryClient.invalidateQueries({ queryKey: ["providers"] });
      queryClient.invalidateQueries({ queryKey: ["models"] });
    },
    onError: (err: Error) => setError(err.message),
  });

  const runTest = async (kind: Kind) => {
    setTesting(kind);
    setTestResults((prev) => ({ ...prev, [kind]: "" }));
    try {
      const result = await api.testProvider(kind, buildConfig(kind));
      setTestResults((prev) => ({
        ...prev,
        [kind]: `${result.ok ? "✓" : "✗"} ${result.detail}${
          result.models?.length ? ` · ${result.models.join(", ")}` : ""
        }`,
      }));
    } catch (err) {
      setTestResults((prev) => ({
        ...prev,
        [kind]: `✗ ${err instanceof Error ? err.message : "测试失败"}`,
      }));
    } finally {
      setTesting(null);
    }
  };

  const renderField = (kind: Kind, field: ProviderField) => {
    const raw = form[kind];
    const value = raw[field.key] ?? "";
    if (field.type === "boolean") {
      return (
        <label key={field.key} className="flex items-center gap-2 pt-6 text-sm text-ink-700">
          <input
            type="checkbox"
            checked={Boolean(value)}
            onChange={(e) => setField(kind, field.key, e.target.checked)}
          />
          {field.label}
        </label>
      );
    }
    const savedKey = settings?.[kind]?.api_key;
    return (
      <div key={field.key}>
        <label className="label">
          {field.label}
          {field.required && <span className="ml-1 text-red-500">*</span>}
        </label>
        {field.choices?.length ? (
          <select
            className="input"
            value={String(value)}
            onChange={(e) => setField(kind, field.key, e.target.value)}
          >
            {field.choices.map((choice) => (
              <option key={choice} value={choice}>
                {choice}
              </option>
            ))}
          </select>
        ) : (
          <input
            className="input"
            type={field.secret ? "password" : field.type === "number" ? "number" : "text"}
            value={String(value)}
            placeholder={
              field.secret && savedKey ? String(savedKey) : field.placeholder
            }
            onChange={(e) =>
              setField(
                kind,
                field.key,
                field.type === "number" && e.target.value !== ""
                  ? Number(e.target.value)
                  : e.target.value,
              )
            }
          />
        )}
        {field.help && <p className="mt-1 text-[11px] text-ink-400">{field.help}</p>}
      </div>
    );
  };

  if (isLoading || !catalog) {
    return (
      <div className="flex justify-center py-10">
        <Spinner />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {!canEdit && (
        <div className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-700">
          当前账号没有修改该作用域 Provider 配置的权限。
        </div>
      )}

      {KINDS.map((kind) => {
        const info = providerInfo(catalog, kind, form[kind].provider);
        const options = catalog.providers[kind] ?? [];
        const availableModels =
          kind === "llm" ? models?.llm : kind === "embedding" ? models?.embedding : undefined;
        return (
          <section key={kind} className="card space-y-4 p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold text-ink-700">
                  {KIND_META[kind].title}
                </h2>
                <p className="mt-0.5 text-[11px] text-ink-400">
                  {KIND_META[kind].hint}
                </p>
              </div>
              <button
                type="button"
                className="btn-ghost text-xs"
                onClick={() => void runTest(kind)}
                disabled={testing === kind}
              >
                {testing === kind ? <Spinner /> : "测试连接"}
              </button>
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <label className="label">Provider</label>
                <select
                  className="input"
                  value={String(form[kind].provider ?? "")}
                  onChange={(e) => switchProvider(kind, e.target.value)}
                >
                  {options.map((item) => (
                    <option
                      key={item.id}
                      value={item.id}
                      disabled={!item.available}
                    >
                      {item.label}
                      {!item.available ? "（未安装）" : ""}
                    </option>
                  ))}
                </select>
                {info && (
                  <p className="mt-1 text-[11px] text-ink-400">{info.description}</p>
                )}
                {info && !info.available && (
                  <p className="mt-1 text-[11px] text-amber-600">
                    {info.unavailable_reason}
                  </p>
                )}
              </div>
              {(info?.fields ?? []).map((field) => renderField(kind, field))}
            </div>

            {availableModels?.length ? (
              <p className="text-[11px] text-ink-400">
                可用模型：{availableModels.join(", ")}
              </p>
            ) : null}
            {testResults[kind] && (
              <p
                className={clsx(
                  "text-xs",
                  testResults[kind].startsWith("✓") ? "text-emerald-600" : "text-red-500",
                )}
              >
                {testResults[kind]}
              </p>
            )}
          </section>
        );
      })}

      {error && (
        <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-600">
          {error}
        </div>
      )}

      <div className="flex items-center gap-3 pb-2">
        <button
          type="button"
          className="btn-primary"
          disabled={!canEdit || save.isPending}
          onClick={() => save.mutate()}
        >
          {save.isPending && <Spinner className="border-white/40 border-t-white" />}
          保存{scope === "global" ? "全局" : "工作区"}配置
        </button>
        {saved && <span className="text-sm text-emerald-600">已保存</span>}
      </div>
    </div>
  );
}
