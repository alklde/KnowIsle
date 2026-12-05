import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import type { Workspace } from "../lib/types";
import { Spinner } from "../components/Spinner";
import { EmptyState } from "../components/EmptyState";

export function AgentPanel({ workspace }: { workspace: Workspace }) {
  const [openRun, setOpenRun] = useState<string | null>(null);
  const tools = useQuery({
    queryKey: ["agent-tools", workspace.id],
    queryFn: () => api.listAgentTools(workspace.id),
  });
  const runs = useQuery({
    queryKey: ["agent-runs", workspace.id],
    queryFn: () => api.listAgentRuns(workspace.id),
  });
  const runDetail = useQuery({
    queryKey: ["agent-run", openRun],
    queryFn: () => api.getAgentRun(openRun!),
    enabled: !!openRun,
  });

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-5xl space-y-8 px-8 py-8">
        <section>
          <h2 className="text-lg font-semibold text-ink-900">Agent 工具</h2>
          <p className="mt-1 text-sm text-ink-500">
            在对话中选择“Agent 模式”或“多 Agent”模式，模型会根据需要调用工具。
            多 Agent 模式下，调度 Agent 会把任务委派给资料研究员或网页调查员，
            每次委派与工具调用都会写入下方运行记录。MCP 工具在管理页配置后会动态注入。
          </p>
          {tools.isLoading ? (
            <div className="flex justify-center py-8">
              <Spinner />
            </div>
          ) : (
            <div className="mt-4 grid gap-3 sm:grid-cols-2">
              {(tools.data ?? []).map((tool) => (
                <div key={tool.name} className="card p-4">
                  <div className="font-mono text-sm font-medium text-brand-700">
                    {tool.name}
                  </div>
                  <div className="mt-1 text-sm text-ink-500">{tool.description}</div>
                </div>
              ))}
            </div>
          )}
        </section>

        <section>
          <h2 className="text-lg font-semibold text-ink-900">运行记录</h2>
          {runs.isLoading ? (
            <div className="flex justify-center py-8">
              <Spinner />
            </div>
          ) : runs.data?.length ? (
            <div className="mt-4 space-y-2">
              {runs.data.map((run) => (
                <div key={run.id} className="card overflow-hidden">
                  <button
                    className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-ink-50"
                    onClick={() => setOpenRun(openRun === run.id ? null : run.id)}
                  >
                    <span
                      className={`badge ${
                        run.status === "completed"
                          ? "bg-emerald-50 text-emerald-700"
                          : run.status === "failed"
                            ? "bg-red-50 text-red-600"
                            : "bg-amber-50 text-amber-700"
                      }`}
                    >
                      {run.status}
                    </span>
                    <span className="badge bg-ink-100 text-ink-600">
                      {run.mode === "multi" ? "多 Agent" : "Agent"}
                    </span>
                    <span className="min-w-0 flex-1 truncate text-sm text-ink-800">
                      {run.query}
                    </span>
                    <span className="text-[11px] text-ink-400">
                      {new Date(run.created_at).toLocaleString()}
                    </span>
                  </button>
                  {openRun === run.id && (
                    <div className="border-t border-ink-100 bg-ink-50/60 px-4 py-3 text-sm">
                      {runDetail.isLoading ? (
                        <Spinner />
                      ) : (
                        <div className="space-y-3">
                          <div>
                            <div className="text-[11px] font-semibold uppercase tracking-wide text-ink-400">
                              最终回答
                            </div>
                            <div className="mt-1 whitespace-pre-wrap text-ink-700">
                              {runDetail.data?.final_answer || run.final_answer || "（空）"}
                            </div>
                          </div>
                          {(runDetail.data?.steps ?? []).map((step) => (
                            <div
                              key={step.id}
                              className="rounded-lg border border-ink-200 bg-white p-3"
                            >
                              <div className="text-xs font-medium text-ink-700">
                                #{step.step_index + 1}{" "}
                                {step.step_type === "delegation"
                                  ? "委派"
                                  : step.step_type === "synthesis"
                                    ? "综合"
                                    : "工具"}{" "}
                                · {step.name}
                              </div>
                              <pre className="mt-1 max-h-40 overflow-auto whitespace-pre-wrap break-words text-[11px] text-ink-500">
                                {JSON.stringify(step.output, null, 2)}
                              </pre>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              ))}
            </div>
          ) : (
            <div className="mt-4">
              <EmptyState
                title="还没有 Agent 运行记录"
                description="在对话中切换到 Agent 模式并提问即可产生记录。"
              />
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
