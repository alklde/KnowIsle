import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { api } from "../lib/api";
import { Spinner } from "../components/Spinner";

const TABS = [
  { key: "users", label: "用户" },
  { key: "audit", label: "审计日志" },
  { key: "jobs", label: "任务" },
] as const;

export function AdminPage() {
  const [tab, setTab] = useState<(typeof TABS)[number]["key"]>("users");
  const queryClient = useQueryClient();
  const users = useQuery({ queryKey: ["admin-users"], queryFn: api.listUsers });
  const audit = useQuery({
    queryKey: ["admin-audit"],
    queryFn: api.listAudit,
    enabled: tab === "audit",
  });
  const jobs = useQuery({
    queryKey: ["admin-jobs"],
    queryFn: api.listJobs,
    enabled: tab === "jobs",
  });
  const metrics = useQuery({
    queryKey: ["admin-metrics"],
    queryFn: api.metrics,
    refetchInterval: 15000,
  });

  const [error, setError] = useState("");
  const patchUser = useMutation({
    mutationFn: ({ id, patch }: { id: string; patch: Record<string, unknown> }) =>
      api.updateUser(id, patch),
    onSuccess: () => {
      setError("");
      queryClient.invalidateQueries({ queryKey: ["admin-users"] });
    },
    onError: (err: Error) => setError(err.message),
  });

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-5xl px-8 py-8">
        <h1 className="text-xl font-semibold text-ink-900">系统管理</h1>
        {error && (
          <div className="mt-3 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-600">
            {error}
          </div>
        )}
        <div className="mt-5 grid grid-cols-2 gap-3 md:grid-cols-4">
          <div className="card p-4">
            <div className="text-xs text-ink-400">运行时长</div>
            <div className="mt-1 text-lg font-semibold text-ink-900">
              {metrics.data
                ? `${Math.floor(metrics.data.uptime_seconds / 60)} 分钟`
                : "—"}
            </div>
          </div>
          <div className="card p-4">
            <div className="text-xs text-ink-400">请求总数</div>
            <div className="mt-1 text-lg font-semibold text-ink-900">
              {metrics.data?.requests_total ?? "—"}
            </div>
          </div>
          <div className="card p-4">
            <div className="text-xs text-ink-400">5xx 错误</div>
            <div className="mt-1 text-lg font-semibold text-ink-900">
              {metrics.data?.errors_total ?? "—"}
            </div>
          </div>
          <div className="card p-4">
            <div className="text-xs text-ink-400">平均延迟</div>
            <div className="mt-1 text-lg font-semibold text-ink-900">
              {metrics.data ? `${metrics.data.avg_latency_ms} ms` : "—"}
            </div>
          </div>
        </div>
        {metrics.data && (
          <details className="mt-2 text-xs text-ink-500">
            <summary className="cursor-pointer select-none">
              状态分布与高频路径
            </summary>
            <div className="mt-2 flex flex-wrap gap-2">
              {Object.entries(metrics.data.requests_by_status).map(([key, value]) => (
                <span key={key} className="rounded-full bg-ink-100 px-2 py-0.5">
                  {key}: {value}
                </span>
              ))}
            </div>
            <ul className="mt-2 space-y-1">
              {metrics.data.top_paths.map((item) => (
                <li key={item.path} className="flex justify-between gap-4">
                  <code className="truncate">{item.path}</code>
                  <span>{item.count}</span>
                </li>
              ))}
            </ul>
          </details>
        )}
        <div className="mt-5 flex gap-1 rounded-lg bg-ink-100 p-1">
          {TABS.map((t) => (
            <button
              key={t.key}
              onClick={() => setTab(t.key)}
              className={clsx(
                "rounded-md px-3 py-1.5 text-sm font-medium transition",
                tab === t.key
                  ? "bg-white text-ink-900 shadow-sm"
                  : "text-ink-500 hover:text-ink-800",
              )}
            >
              {t.label}
            </button>
          ))}
        </div>

        {tab === "users" && (
          <div className="card mt-5 overflow-hidden">
            {users.isLoading ? (
              <div className="flex justify-center py-10">
                <Spinner />
              </div>
            ) : (
              <table className="w-full text-sm">
                <thead className="bg-ink-50 text-left text-[11px] uppercase tracking-wide text-ink-400">
                  <tr>
                    <th className="px-4 py-2.5">用户</th>
                    <th className="px-4 py-2.5">角色</th>
                    <th className="px-4 py-2.5">状态</th>
                    <th className="px-4 py-2.5">创建时间</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-ink-100">
                  {users.data?.map((user) => (
                    <tr key={user.id}>
                      <td className="px-4 py-3">
                        <div className="font-medium text-ink-800">{user.username}</div>
                        <div className="text-[11px] text-ink-400">{user.email || "—"}</div>
                      </td>
                      <td className="px-4 py-3">
                        <select
                          className="input w-auto py-1 text-xs"
                          value={user.role}
                          onChange={(e) => patchUser.mutate({ id: user.id, patch: { role: e.target.value } })}
                        >
                          <option value="member">member</option>
                          <option value="admin">admin</option>
                        </select>
                      </td>
                      <td className="px-4 py-3">
                        <button
                          className={`badge ${
                            user.is_active
                              ? "bg-emerald-50 text-emerald-700"
                              : "bg-ink-100 text-ink-500"
                          }`}
                          onClick={() =>
                            patchUser.mutate({
                              id: user.id,
                              patch: { is_active: !user.is_active },
                            })
                          }
                        >
                          {user.is_active ? "启用" : "停用"}
                        </button>
                      </td>
                      <td className="px-4 py-3 text-xs text-ink-400">
                        {new Date(user.created_at).toLocaleString()}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}

        {tab === "audit" && (
          <div className="card mt-5 overflow-hidden">
            {audit.isLoading ? (
              <div className="flex justify-center py-10">
                <Spinner />
              </div>
            ) : (
              <table className="w-full text-sm">
                <thead className="bg-ink-50 text-left text-[11px] uppercase tracking-wide text-ink-400">
                  <tr>
                    <th className="px-4 py-2.5">时间</th>
                    <th className="px-4 py-2.5">动作</th>
                    <th className="px-4 py-2.5">目标</th>
                    <th className="px-4 py-2.5">IP</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-ink-100">
                  {(audit.data ?? []).map((row, idx) => (
                    <tr key={String(row.id ?? idx)}>
                      <td className="px-4 py-2.5 text-xs text-ink-400">
                        {new Date(String(row.created_at)).toLocaleString()}
                      </td>
                      <td className="px-4 py-2.5 font-mono text-xs text-ink-700">
                        {String(row.action)}
                      </td>
                      <td className="max-w-[240px] truncate px-4 py-2.5 text-xs text-ink-500">
                        {String(row.target)}
                      </td>
                      <td className="px-4 py-2.5 text-xs text-ink-400">{String(row.ip)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}

        {tab === "jobs" && (
          <div className="card mt-5 overflow-hidden">
            {jobs.isLoading ? (
              <div className="flex justify-center py-10">
                <Spinner />
              </div>
            ) : (jobs.data ?? []).length === 0 ? (
              <div className="px-4 py-8 text-center text-sm text-ink-400">暂无任务</div>
            ) : (
              <table className="w-full text-sm">
                <thead className="bg-ink-50 text-left text-[11px] uppercase tracking-wide text-ink-400">
                  <tr>
                    <th className="px-4 py-2.5">类型</th>
                    <th className="px-4 py-2.5">状态</th>
                    <th className="px-4 py-2.5">创建时间</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-ink-100">
                  {(jobs.data ?? []).map((row, idx) => (
                    <tr key={String(row.id ?? idx)}>
                      <td className="px-4 py-2.5 font-mono text-xs">{String(row.type)}</td>
                      <td className="px-4 py-2.5 text-xs">{String(row.status)}</td>
                      <td className="px-4 py-2.5 text-xs text-ink-400">
                        {new Date(String(row.created_at)).toLocaleString()}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
