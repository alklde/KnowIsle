import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { ProviderSettingsForm } from "../components/ProviderSettingsForm";
import { useAuth } from "../stores/auth";

export function GlobalSettingsPage() {
  const user = useAuth((s) => s.user);
  const { data: health } = useQuery({ queryKey: ["health"], queryFn: api.health });
  const isAdmin = user?.role === "admin";

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-3xl space-y-6 px-8 py-8">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-xl font-semibold text-ink-900">模型与检索配置</h1>
            <p className="mt-1 text-sm text-ink-500">
              全局 Provider 配置。支持 OpenAI 兼容、Ollama、Anthropic、Gemini、Azure OpenAI、
              DeepSeek、Cohere、Qdrant 与 Chroma。
            </p>
          </div>
          {health && (
            <div className="flex flex-wrap gap-1.5 text-[11px]">
              {Object.entries(health.components).map(([key, value]) => (
                <span
                  key={key}
                  className={`badge ${
                    value === "ok"
                      ? "bg-emerald-50 text-emerald-700"
                      : "bg-amber-50 text-amber-700"
                  }`}
                  title={value}
                >
                  {key}: {value === "ok" ? "ok" : "error"}
                </span>
              ))}
            </div>
          )}
        </div>

        <ProviderSettingsForm scope="global" canEdit={Boolean(isAdmin)} />
      </div>
    </div>
  );
}
