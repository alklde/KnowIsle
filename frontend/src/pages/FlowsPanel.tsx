import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../lib/api";
import type { AgentFlow, FlowNode } from "../lib/types";
import { useAuth } from "../stores/auth";
import { Spinner } from "../components/Spinner";

type Draft = {
  name: string;
  description: string;
  enabled: boolean;
  nodes: FlowNode[];
};

const NODE_LABELS: Record<FlowNode["type"], string> = {
  start: "开始",
  retrieve: "检索工作区",
  memory: "读取长期记忆",
  llm: "调用模型",
  tool: "调用工具",
  condition: "条件分支",
  end: "结束",
};

const TOOL_OPTIONS = [
  "search_workspace_documents",
  "read_document",
  "list_workspace_documents",
  "fetch_url",
];

let seq = 100;
const newId = (prefix: string) => `${prefix}-${Date.now().toString(36)}-${seq++}`;

function defaultNodes(): FlowNode[] {
  return [
    { id: newId("start"), type: "start", title: "开始", config: {} },
    {
      id: newId("retrieve"),
      type: "retrieve",
      title: "检索资料",
      config: { top_n: 5, query: "{{question}}" },
    },
    {
      id: newId("llm"),
      type: "llm",
      title: "生成回答",
      config: {
        prompt:
          "请只依据资料回答。\n\n问题：{{question}}\n\n资料：\n{{context}}\n\n记忆：\n{{memory}}",
        temperature: 0.2,
      },
    },
    { id: newId("end"), type: "end", title: "结束", config: {} },
  ];
}

/** 画布采用线性流水线：每个节点连向下一个，条件节点额外支持 false 分支。 */
function buildEdges(nodes: FlowNode[]) {
  const edges: { source: string; target: string; source_handle?: string }[] = [];
  for (let i = 0; i < nodes.length - 1; i += 1) {
    const node = nodes[i];
    const next = nodes[i + 1];
    if (node.type === "condition") {
      edges.push({ source: node.id, target: next.id, source_handle: "true" });
      const end = nodes.find((n) => n.type === "end");
      if (end) edges.push({ source: node.id, target: end.id, source_handle: "false" });
    } else {
      edges.push({ source: node.id, target: next.id });
    }
  }
  return edges;
}

function FlowEditor({
  draft,
  setDraft,
  onSave,
  onCancel,
  saving,
}: {
  draft: Draft;
  setDraft: (draft: Draft) => void;
  onSave: () => void;
  onCancel: () => void;
  saving: boolean;
}) {
  const setNode = (index: number, patch: Partial<FlowNode>) => {
    const nodes = draft.nodes.map((node, i) => (i === index ? { ...node, ...patch } : node));
    setDraft({ ...draft, nodes });
  };
  const setConfig = (index: number, patch: Record<string, any>) => {
    setNode(index, { config: { ...draft.nodes[index].config, ...patch } });
  };
  const addNode = (type: FlowNode["type"], after: number) => {
    const node: FlowNode = {
      id: newId(type),
      type,
      title: NODE_LABELS[type],
      config: {},
    };
    const nodes = [...draft.nodes];
    nodes.splice(after + 1, 0, node);
    setDraft({ ...draft, nodes });
  };

  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <label className="label">流程名称</label>
          <input
            className="input"
            value={draft.name}
            onChange={(e) => setDraft({ ...draft, name: e.target.value })}
            placeholder="例如：退款政策问答"
          />
        </div>
        <div>
          <label className="label">说明</label>
          <input
            className="input"
            value={draft.description}
            onChange={(e) => setDraft({ ...draft, description: e.target.value })}
            placeholder="这条流程解决什么问题"
          />
        </div>
      </div>

      <div className="space-y-0">
        {draft.nodes.map((node, index) => (
          <div key={node.id}>
            <div className="rounded-xl border border-ink-200 bg-white p-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="flex h-6 w-6 items-center justify-center rounded-full bg-brand-50 text-[11px] font-semibold text-brand-700">
                  {index + 1}
                </span>
                <select
                  className="input w-40"
                  value={node.type}
                  onChange={(e) => {
                    const type = e.target.value as FlowNode["type"];
                    setNode(index, {
                      type,
                      title: node.title || NODE_LABELS[type],
                      config: {},
                    });
                  }}
                >
                  {(Object.keys(NODE_LABELS) as FlowNode["type"][]).map((type) => (
                    <option key={type} value={type}>
                      {NODE_LABELS[type]}
                    </option>
                  ))}
                </select>
                <input
                  className="input flex-1"
                  value={node.title}
                  onChange={(e) => setNode(index, { title: e.target.value })}
                  placeholder="节点标题"
                />
                <button
                  className="text-xs text-ink-400 hover:text-red-500"
                  onClick={() =>
                    setDraft({
                      ...draft,
                      nodes: draft.nodes.filter((_, i) => i !== index),
                    })
                  }
                  disabled={draft.nodes.length <= 2}
                >
                  删除
                </button>
              </div>

              {node.type === "retrieve" && (
                <div className="mt-3 grid gap-2 sm:grid-cols-2">
                  <div>
                    <label className="label">检索 query 模板</label>
                    <input
                      className="input"
                      value={node.config.query ?? ""}
                      onChange={(e) => setConfig(index, { query: e.target.value })}
                      placeholder="{{question}}"
                    />
                  </div>
                  <div>
                    <label className="label">Top N</label>
                    <input
                      type="number"
                      min={1}
                      max={20}
                      className="input"
                      value={node.config.top_n ?? 5}
                      onChange={(e) => setConfig(index, { top_n: Number(e.target.value) })}
                    />
                  </div>
                </div>
              )}

              {node.type === "llm" && (
                <div className="mt-3 space-y-2">
                  <div>
                    <label className="label">提示词（支持 {"{{question}} {{context}} {{memory}}" }）</label>
                    <textarea
                      className="input min-h-24 font-mono text-xs"
                      value={node.config.prompt ?? ""}
                      onChange={(e) => setConfig(index, { prompt: e.target.value })}
                    />
                  </div>
                  <div className="w-32">
                    <label className="label">temperature</label>
                    <input
                      type="number"
                      step={0.1}
                      min={0}
                      max={2}
                      className="input"
                      value={node.config.temperature ?? 0.2}
                      onChange={(e) =>
                        setConfig(index, { temperature: Number(e.target.value) })
                      }
                    />
                  </div>
                </div>
              )}

              {node.type === "tool" && (
                <div className="mt-3 grid gap-2 sm:grid-cols-2">
                  <div>
                    <label className="label">工具</label>
                    <select
                      className="input"
                      value={node.config.tool ?? "search_workspace_documents"}
                      onChange={(e) =>
                        setConfig(index, { tool: e.target.value, arguments: {} })
                      }
                    >
                      {TOOL_OPTIONS.map((tool) => (
                        <option key={tool} value={tool}>
                          {tool}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="label">参数</label>
                    {node.config.tool === "fetch_url" ? (
                      <input
                        className="input"
                        value={node.config.arguments?.url ?? ""}
                        onChange={(e) =>
                          setConfig(index, { arguments: { url: e.target.value } })
                        }
                        placeholder="https://..."
                      />
                    ) : node.config.tool === "read_document" ? (
                      <input
                        className="input"
                        value={node.config.arguments?.document_id ?? ""}
                        onChange={(e) =>
                          setConfig(index, {
                            arguments: { document_id: e.target.value },
                          })
                        }
                        placeholder="文档 ID"
                      />
                    ) : (
                      <input
                        className="input"
                        value={node.config.arguments?.query ?? "{{question}}"}
                        onChange={(e) =>
                          setConfig(index, {
                            arguments: {
                              query: e.target.value,
                              top_n: node.config.arguments?.top_n ?? 5,
                            },
                          })
                        }
                        placeholder="{{question}}"
                      />
                    )}
                  </div>
                </div>
              )}

              {node.type === "condition" && (
                <div className="mt-3">
                  <label className="label">判断上一个节点的输出是否包含</label>
                  <input
                    className="input"
                    value={node.config.contains ?? ""}
                    onChange={(e) => setConfig(index, { contains: e.target.value })}
                    placeholder="例如：无法确定"
                  />
                  <p className="mt-1 text-[11px] text-ink-400">
                    包含时走 true 分支到下一个节点，否则直接跳到结束节点。
                  </p>
                </div>
              )}

              {node.type === "memory" && (
                <p className="mt-3 text-xs text-ink-500">
                  按问题检索长期记忆并写入 {"{{memory}}"}。
                </p>
              )}

              <div className="mt-3 flex gap-2">
                {(["llm", "tool", "condition"] as const).map((type) => (
                  <button
                    key={type}
                    className="rounded border border-ink-200 px-2 py-1 text-[11px] text-ink-500 hover:bg-ink-50"
                    onClick={() => addNode(type, index)}
                  >
                    + {NODE_LABELS[type]}
                  </button>
                ))}
              </div>
            </div>
            {index < draft.nodes.length - 1 && (
              <div className="flex justify-center py-1 text-ink-300">
                <span className="text-lg leading-none">↓</span>
              </div>
            )}
          </div>
        ))}
      </div>

      <div className="flex items-center gap-3">
        <label className="flex items-center gap-2 text-sm text-ink-600">
          <input
            type="checkbox"
            checked={draft.enabled}
            onChange={(e) => setDraft({ ...draft, enabled: e.target.checked })}
          />
          启用
        </label>
        <button className="btn-primary" onClick={onSave} disabled={saving || !draft.name.trim()}>
          {saving && <Spinner className="border-white/40 border-t-white" />}
          保存流程
        </button>
        <button className="btn-secondary" onClick={onCancel}>
          取消
        </button>
      </div>
    </div>
  );
}

export function FlowsPanel({ workspace }: { workspace: { id: string; owner_id: string } }) {
  const user = useAuth((s) => s.user);
  const canManage = user?.role === "admin" || workspace.owner_id === user?.id;
  const queryClient = useQueryClient();
  const flowsQuery = useQuery({
    queryKey: ["flows", workspace.id],
    queryFn: () => api.listFlows(workspace.id),
  });

  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [question, setQuestion] = useState("");
  const [runFlowId, setRunFlowId] = useState<string | null>(null);
  const [result, setResult] = useState<Awaited<ReturnType<typeof api.runFlow>> | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const flows = flowsQuery.data ?? [];
    if (!runFlowId && flows.length) setRunFlowId(flows[0].id);
  }, [flowsQuery.data, runFlowId]);

  const save = useMutation({
    mutationFn: async () => {
      if (!draft) return null;
      const body = {
        name: draft.name.trim(),
        description: draft.description,
        enabled: draft.enabled,
        nodes: draft.nodes,
        edges: buildEdges(draft.nodes),
      };
      if (editing && editing !== "new") {
        return api.updateFlow(workspace.id, editing, body);
      }
      return api.createFlow(workspace.id, body);
    },
    onSuccess: (flow) => {
      queryClient.invalidateQueries({ queryKey: ["flows", workspace.id] });
      setEditing(null);
      setDraft(null);
      if (flow) setRunFlowId(flow.id);
    },
    onError: (err: any) => setError(err?.message ?? "保存失败"),
  });

  const remove = useMutation({
    mutationFn: (flowId: string) => api.deleteFlow(workspace.id, flowId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["flows", workspace.id] });
      setResult(null);
    },
  });

  const run = useMutation({
    mutationFn: () => {
      if (!runFlowId) throw new Error("先选择一个流程");
      return api.runFlow(workspace.id, runFlowId, { question });
    },
    onSuccess: (data) => {
      setResult(data);
      setError("");
    },
    onError: (err: any) => setError(err?.message ?? "运行失败"),
  });

  const flows = flowsQuery.data ?? [];
  const activeFlow = useMemo(
    () => flows.find((flow) => flow.id === (editing === "new" ? "" : editing)) ?? null,
    [flows, editing],
  );

  const startEdit = (flow: AgentFlow | null) => {
    setEditing(flow?.id ?? "new");
    setDraft({
      name: flow?.name ?? "",
      description: flow?.description ?? "",
      enabled: flow?.enabled ?? true,
      nodes: flow ? JSON.parse(JSON.stringify(flow.nodes)) : defaultNodes(),
    });
    setError("");
  };

  return (
    <div className="h-full overflow-y-auto p-6">
      <div className="mx-auto max-w-5xl space-y-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold text-ink-900">Agent 流程</h2>
            <p className="mt-1 text-sm text-ink-500">
              把检索、记忆、模型与工具串成可复用流水线；每条流程都能单独运行并留下轨迹。
            </p>
          </div>
          {canManage && (
            <button className="btn-primary" onClick={() => startEdit(null)}>
              新建流程
            </button>
          )}
        </div>

        <div className="grid gap-5 lg:grid-cols-[260px_1fr]">
          <aside className="space-y-2">
            {flowsQuery.isLoading && <Spinner />}
            {flows.map((flow) => (
              <button
                key={flow.id}
                onClick={() => {
                  setEditing(flow.id);
                  setDraft({
                    name: flow.name,
                    description: flow.description,
                    enabled: flow.enabled,
                    nodes: JSON.parse(JSON.stringify(flow.nodes)),
                  });
                  setRunFlowId(flow.id);
                  setError("");
                }}
                className={`w-full rounded-xl border p-3 text-left transition ${
                  editing === flow.id
                    ? "border-brand-300 bg-brand-50/60"
                    : "border-ink-200 bg-white hover:border-ink-300"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-sm font-medium text-ink-800">
                    {flow.name}
                  </span>
                  <span
                    className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] ${
                      flow.enabled
                        ? "bg-emerald-50 text-emerald-700"
                        : "bg-ink-100 text-ink-500"
                    }`}
                  >
                    {flow.enabled ? "启用" : "停用"}
                  </span>
                </div>
                <div className="mt-1 text-[11px] text-ink-400">
                  {flow.nodes.length} 个节点
                </div>
              </button>
            ))}
            {!flowsQuery.isLoading && !flows.length && (
              <p className="rounded-xl border border-dashed border-ink-200 p-4 text-xs text-ink-400">
                还没有流程。{canManage ? "点击“新建流程”开始。" : "等待管理员创建。"}
              </p>
            )}
          </aside>

          <section className="space-y-4">
            {error && (
              <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-600">
                {error}
              </div>
            )}

            {draft ? (
              <div className="rounded-xl border border-ink-200 bg-ink-50/40 p-4">
                <FlowEditor
                  draft={draft}
                  setDraft={setDraft}
                  onSave={() => save.mutate()}
                  onCancel={() => {
                    setDraft(null);
                    setEditing(null);
                  }}
                  saving={save.isPending}
                />
              </div>
            ) : activeFlow ? (
              <div className="rounded-xl border border-ink-200 bg-white p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="text-sm font-semibold text-ink-800">{activeFlow.name}</h3>
                    <p className="text-xs text-ink-400">{activeFlow.description || "无说明"}</p>
                  </div>
                  <div className="flex gap-2">
                    {canManage && (
                      <>
                        <button
                          className="btn-secondary"
                          onClick={() => startEdit(activeFlow)}
                        >
                          编辑
                        </button>
                        <button
                          className="text-xs text-red-500"
                          onClick={() => {
                            if (confirm(`删除流程「${activeFlow.name}」？`)) {
                              remove.mutate(activeFlow.id);
                              setEditing(null);
                              setDraft(null);
                            }
                          }}
                        >
                          删除
                        </button>
                      </>
                    )}
                  </div>
                </div>
                <div className="mt-3 flex flex-wrap gap-2">
                  {activeFlow.nodes.map((node, index) => (
                    <span
                      key={node.id}
                      className="rounded-full bg-ink-100 px-2.5 py-1 text-[11px] text-ink-600"
                    >
                      {index + 1}. {node.title || NODE_LABELS[node.type]}
                    </span>
                  ))}
                </div>
              </div>
            ) : (
              <div className="rounded-xl border border-dashed border-ink-200 p-8 text-center text-sm text-ink-400">
                选择左侧流程查看编排，或新建一条流程。
              </div>
            )}

            {flows.length > 0 && (
              <div className="rounded-xl border border-ink-200 bg-white p-4">
                <h3 className="text-sm font-semibold text-ink-800">运行流程</h3>
                <div className="mt-2 flex flex-wrap gap-2">
                  <select
                    className="input w-48"
                    value={runFlowId ?? ""}
                    onChange={(e) => setRunFlowId(e.target.value)}
                  >
                    {flows.map((flow) => (
                      <option key={flow.id} value={flow.id}>
                        {flow.name}
                      </option>
                    ))}
                  </select>
                  <input
                    className="input min-w-56 flex-1"
                    value={question}
                    onChange={(e) => setQuestion(e.target.value)}
                    placeholder="输入问题，例如：退款期限是多久？"
                  />
                  <button
                    className="btn-primary"
                    disabled={!question.trim() || run.isPending || !runFlowId}
                    onClick={() => run.mutate()}
                  >
                    {run.isPending ? "运行中…" : "运行"}
                  </button>
                </div>

                {result && (
                  <div className="mt-4 space-y-3">
                    <div className="rounded-lg bg-ink-50 p-3 text-sm text-ink-800 whitespace-pre-wrap">
                      {result.answer}
                    </div>
                    {result.citations.length > 0 && (
                      <div className="text-[11px] text-ink-400">
                        引用 {result.citations.length} 条 · {result.latency_ms}ms
                      </div>
                    )}
                    <div className="space-y-1.5">
                      {result.steps.map((step) => (
                        <details key={step.index} className="rounded-lg border border-ink-200">
                          <summary className="cursor-pointer px-3 py-2 text-xs text-ink-600">
                            {step.index}. {step.title}
                            <span className="ml-2 text-ink-400">{step.type}</span>
                          </summary>
                          <pre className="max-h-48 overflow-auto border-t border-ink-100 px-3 py-2 text-[11px] whitespace-pre-wrap text-ink-500">
                            {step.output}
                          </pre>
                        </details>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
