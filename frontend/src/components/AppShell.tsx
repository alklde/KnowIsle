import { useQuery } from "@tanstack/react-query";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import clsx from "clsx";
import { api } from "../lib/api";
import { useAuth } from "../stores/auth";

function NavItem({
  to,
  label,
  icon,
  end,
}: {
  to: string;
  label: string;
  icon: string;
  end?: boolean;
}) {
  return (
    <NavLink
      to={to}
      end={end}
      className={({ isActive }) =>
        clsx(
          "flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition",
          isActive
            ? "bg-brand-50 text-brand-700"
            : "text-ink-600 hover:bg-ink-100 hover:text-ink-900",
        )
      }
    >
      <span className="w-4 text-center">{icon}</span>
      {label}
    </NavLink>
  );
}

export function AppShell() {
  const user = useAuth((s) => s.user);
  const logout = useAuth((s) => s.logout);
  const navigate = useNavigate();
  const { data: workspaces } = useQuery({
    queryKey: ["workspaces"],
    queryFn: api.listWorkspaces,
  });

  return (
    <div className="flex h-full">
      <aside className="flex w-64 shrink-0 flex-col border-r border-ink-200 bg-white">
        <div className="flex items-center gap-2.5 px-4 py-4">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-brand-600 text-sm font-bold text-white">
            K
          </div>
          <div>
            <div className="text-sm font-semibold text-ink-900">KnowAss</div>
            <div className="text-[11px] text-ink-400">私有知识助手</div>
          </div>
        </div>

        <nav className="space-y-0.5 px-2">
          <NavItem to="/" label="工作区" icon="▦" end />
          <NavItem to="/settings" label="模型与检索" icon="⚙" />
          <NavItem to="/api-keys" label="API Key" icon="⌁" />
          {user?.role === "admin" && <NavItem to="/mcp" label="MCP 工具" icon="⌘" />}
          {user?.role === "admin" && <NavItem to="/admin" label="系统管理" icon="◉" />}
        </nav>

        <div className="mt-6 flex-1 overflow-y-auto px-2">
          <div className="px-3 pb-1.5 text-[11px] font-semibold uppercase tracking-wide text-ink-400">
            最近工作区
          </div>
          <div className="space-y-0.5">
            {(workspaces ?? []).slice(0, 12).map((ws) => (
              <button
                key={ws.id}
                onClick={() => navigate(`/workspaces/${ws.id}`)}
                className="flex w-full items-center gap-2 rounded-lg px-3 py-1.5 text-left text-sm text-ink-600 transition hover:bg-ink-100 hover:text-ink-900"
              >
                <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded bg-ink-100 text-[10px] font-semibold text-ink-500">
                  {ws.name.slice(0, 1).toUpperCase()}
                </span>
                <span className="truncate">{ws.name}</span>
              </button>
            ))}
            {!workspaces?.length && (
              <div className="px-3 py-2 text-xs text-ink-400">暂无工作区</div>
            )}
          </div>
        </div>

        <div className="border-t border-ink-200 p-3">
          <div className="mb-2 flex items-center gap-2 px-1">
            <div className="flex h-7 w-7 items-center justify-center rounded-full bg-brand-100 text-xs font-semibold text-brand-700">
              {user?.username?.slice(0, 1).toUpperCase()}
            </div>
            <div className="min-w-0 flex-1">
              <div className="truncate text-sm font-medium text-ink-800">
                {user?.username}
              </div>
              <div className="text-[11px] text-ink-400">{user?.role}</div>
            </div>
          </div>
          <button
            className="btn-ghost w-full justify-start text-xs"
            onClick={() => {
              logout();
              navigate("/login");
            }}
          >
            退出登录
          </button>
        </div>
      </aside>

      <main className="min-w-0 flex-1 overflow-hidden">
        <Outlet />
      </main>
    </div>
  );
}
