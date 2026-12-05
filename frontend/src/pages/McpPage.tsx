import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../lib/api";
import { Spinner } from "../components/Spinner";
import { EmptyState } from "../components/EmptyState";
import type { McpHealth } from "../lib/types";

export function McpPage() {
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [transport, setTransport] = useState("stdio");
  const [command, setCommand] = useState("");
  const [args, setArgs] = useState("");
  const [url, setUrl] = useState("");
  const [error, setError] = useState("");
  const [tools, setTools] = useState<Record<string, Array<Record<string, unknown>>>>({});
  const [health, setHealth] = useState<Record<string, McpHealth>>({});

  const servers = useQuery({ queryKey: ["mcp-servers"], queryFn: api.listMcpServers });

  const create = useMutation({
    mutationFn: () =>
      api.createMcpServer({
        name: name.trim(),
        transport,
        command: command.trim(),
        args: args.trim() ? args.trim().split(/\s+/) : [],
        url: url.trim(),
        enabled: true,
      }),
    onSuccess: () => {
      setName("");
      setCommand("");
      setArgs("");
      setUrl("");
      setError("");
      queryClient.invalidateQueries({ queryKey: ["mcp-servers"] });
    },
    onError: (err: Error) => setError(err.message),
  });

  const remove = useMutation({
    mutationFn: (id: string) => api.deleteMcpServer(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["mcp-servers"] }),
  });

  const discover = async (id: string) => {
    try {
      const result = await api.discoverMcpTools(id);
      setTools((prev) => ({ ...prev, [id]: result }));
    } catch (err) {
      setTools((prev) => ({
        ...prev,
        [id]: [{ error: err instanceof Error ? err.message : "连接失败" }],
      }));
    }
  };

  const test = async (id: string) => {
    try {
      const result = await api.testMcpServer(id);
      setHealth((prev) => ({ ...prev, [id]: result }));
    } catch (err) {
      setHealth((prev) => ({
        ...prev,
        [id]: {
          ok: false,
          server: "",
          transport: "",
          latency_ms: 0,
          tool_count: 0,
          tools: [],
          error: err instanceof Error ? err.message : "连接失败",
        },
      }));
    }
  };

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-4xl px-8 py-8">
        <h1 className="text-xl font-semibold text-ink-900">MCP 工具</h1>
        <p className="mt-1 text-sm text-ink-500">
          连接 Model Context Protocol 服务器，把外部工具注入 Agent。仅管理员可管理。
        </p>

        <form
          className="card mt-6 space-y-4 p-5"
          onSubmit={(e) => {
            e.preventDefault();
            if (!name.trim()) return;
            create.mutate();
          }}
        >
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="label">名称</label>
              <input
                className="input"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="filesystem"
              />
            </div>
            <div>
              <label className="label">传输方式</label>
              <select
                className="input"
                value={transport}
                onChange={(e) => setTransport(e.target.value)}
              >
                <option value="stdio">stdio</option>
                <option value="sse">SSE</option>
              </select>
            </div>
            {transport === "stdio" ? (
              <>
                <div>
                  <label className="label">命令</label>
                  <input
                    className="input"
                    value={command}
                    onChange={(e) => setCommand(e.target.value)}
                    placeholder="npx"
                  />
                </div>
                <div>
                  <label className="label">参数（空格分隔）</label>
                  <input
                    className="input"
                    value={args}
                    onChange={(e) => setArgs(e.target.value)}
                    placeholder="-y @modelcontextprotocol/server-filesystem /data"
                  />
                </div>
              </>
            ) : (
              <div className="sm:col-span-2">
                <label className="label">SSE URL</label>
                <input
                  className="input"
                  value={url}
                  onChange={(e) => setUrl(e.target.value)}
                  placeholder="http://localhost:8080/sse"
                />
              </div>
            )}
          </div>
          {error && <div className="text-sm text-red-600">{error}</div>}
          <button className="btn-primary" disabled={create.isPending}>
            {create.isPending && <Spinner className="border-white/40 border-t-white" />}
            添加 MCP 服务
          </button>
        </form>

        <div className="mt-6 space-y-3">
          {servers.isLoading && (
            <div className="flex justify-center py-8">
              <Spinner />
            </div>
          )}
          {servers.data?.map((server) => (
            <div key={server.id} className="card p-4">
              <div className="flex items-center gap-3">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="font-medium text-ink-900">{server.name}</span>
                    <span className="badge bg-ink-100 text-ink-600">
                      {server.transport}
                    </span>
                    <span
                      className={`badge ${
                        server.enabled
                          ? "bg-emerald-50 text-emerald-700"
                          : "bg-ink-100 text-ink-500"
                      }`}
                    >
                      {server.enabled ? "启用" : "停用"}
                    </span>
                  </div>
                  <div className="mt-1 truncate font-mono text-[11px] text-ink-400">
                    {server.transport === "stdio"
                      ? `${server.command} ${server.args.join(" ")}`
                      : server.url}
                  </div>
                </div>
                <button className="btn-secondary text-xs" onClick={() => test(server.id)}>
                  测试连接
                </button>
                <button className="btn-secondary text-xs" onClick={() => discover(server.id)}>
                  发现工具
                </button>
                <button
                  className="btn-ghost text-xs text-red-500 hover:bg-red-50"
                  onClick={() => {
                    if (confirm(`删除 MCP 服务 ${server.name}？`)) remove.mutate(server.id);
                  }}
                >
                  删除
                </button>
              </div>
              {health[server.id] && (
                <div
                  className={`mt-3 rounded-lg px-3 py-2 text-xs ${
                    health[server.id].ok
                      ? "bg-emerald-50 text-emerald-700"
                      : "bg-red-50 text-red-600"
                  }`}
                >
                  {health[server.id].ok
                    ? `连接正常 · ${health[server.id].latency_ms}ms · ${health[server.id].tool_count} 个工具`
                    : `连接失败：${health[server.id].error ?? "未知错误"}`}
                  {health[server.id].ok && health[server.id].tools.length > 0 && (
                    <span className="ml-2 text-emerald-600/80">
                      {health[server.id].tools.join("、")}
                    </span>
                  )}
                </div>
              )}
              {tools[server.id] && (
                <div className="mt-3 space-y-1 rounded-lg bg-ink-50 p-3 text-xs">
                  {tools[server.id].length === 0 && (
                    <div className="text-ink-400">未发现工具</div>
                  )}
                  {tools[server.id].map((tool, idx) => (
                    <div key={idx} className="text-ink-600">
                      <span className="font-mono text-brand-700">
                        {String(tool.qualified_name ?? tool.name ?? "error")}
                      </span>
                      {tool.description ? ` — ${String(tool.description)}` : ""}
                      {tool.error ? ` — ${String(tool.error)}` : ""}
                    </div>
                  ))}
                </div>
              )}
            </div>
          ))}
          {!servers.isLoading && !servers.data?.length && (
            <EmptyState
              title="尚未配置 MCP 服务"
              description="例如添加 filesystem 或 search 服务，让 Agent 拥有外部工具能力。"
            />
          )}
        </div>
      </div>
    </div>
  );
}
