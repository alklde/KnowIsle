import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";
import clsx from "clsx";
import { api } from "../lib/api";
import { LoadingScreen, Spinner } from "../components/Spinner";
import { ChatPanel } from "./ChatPanel";
import { DocumentsPanel } from "./DocumentsPanel";
import { WorkspaceSettingsPanel } from "./WorkspaceSettingsPanel";
import { AgentPanel } from "./AgentPanel";
import { MemoryPanel } from "./MemoryPanel";
import { FlowsPanel } from "./FlowsPanel";

const TABS = [
  { key: "chat", label: "对话" },
  { key: "documents", label: "文档" },
  { key: "agent", label: "Agent" },
  { key: "memories", label: "记忆" },
  { key: "flows", label: "流程" },
  { key: "settings", label: "设置" },
] as const;

type TabKey = (typeof TABS)[number]["key"];

export function WorkspacePage() {
  const { workspaceId } = useParams<{ workspaceId: string }>();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [tab, setTab] = useState<TabKey>("chat");
  const [activeThreadId, setActiveThreadId] = useState<string | null>(null);

  const workspaceQuery = useQuery({
    queryKey: ["workspace", workspaceId],
    queryFn: () => api.getWorkspace(workspaceId!),
    enabled: !!workspaceId,
  });
  const threadsQuery = useQuery({
    queryKey: ["threads", workspaceId],
    queryFn: () => api.listThreads(workspaceId!),
    enabled: !!workspaceId,
  });

  useEffect(() => {
    if (!activeThreadId && threadsQuery.data?.length) {
      setActiveThreadId(threadsQuery.data[0].id);
    }
    if (
      activeThreadId &&
      threadsQuery.data &&
      !threadsQuery.data.some((t) => t.id === activeThreadId)
    ) {
      setActiveThreadId(threadsQuery.data[0]?.id ?? null);
    }
  }, [threadsQuery.data, activeThreadId]);

  const createThread = useMutation({
    mutationFn: () => api.createThread(workspaceId!),
    onSuccess: (thread) => {
      setActiveThreadId(thread.id);
      setTab("chat");
      queryClient.invalidateQueries({ queryKey: ["threads", workspaceId] });
    },
  });

  const deleteThread = useMutation({
    mutationFn: (threadId: string) => api.deleteThread(workspaceId!, threadId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["threads", workspaceId] });
    },
  });

  if (workspaceQuery.isLoading) return <LoadingScreen text="加载工作区..." />;
  if (workspaceQuery.error || !workspaceQuery.data) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 text-sm text-ink-500">
        工作区不存在或无权访问
        <button className="btn-secondary" onClick={() => navigate("/")}>
          返回工作区列表
        </button>
      </div>
    );
  }

  const workspace = workspaceQuery.data;
  const activeThread =
    threadsQuery.data?.find((t) => t.id === activeThreadId) ?? null;

  return (
    <div className="flex h-full flex-col">
      <header className="flex flex-wrap items-center gap-4 border-b border-ink-200 bg-white px-6 py-3">
        <div className="min-w-0">
          <h1 className="truncate text-base font-semibold text-ink-900">
            {workspace.name}
          </h1>
          <p className="truncate text-[11px] text-ink-400">
            {workspace.description || "私有知识工作区"}
          </p>
        </div>
        <nav className="ml-4 flex gap-1 rounded-lg bg-ink-100 p-1">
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
        </nav>
      </header>

      <div className="min-h-0 flex-1">
        {tab === "chat" && (
          <div className="flex h-full">
            <aside className="flex w-60 shrink-0 flex-col border-r border-ink-200 bg-white">
              <div className="p-3">
                <button
                  className="btn-primary w-full"
                  onClick={() => createThread.mutate()}
                  disabled={createThread.isPending}
                >
                  {createThread.isPending && (
                    <Spinner className="border-white/40 border-t-white" />
                  )}
                  新建对话
                </button>
              </div>
              <div className="flex-1 overflow-y-auto px-2 pb-3">
                {threadsQuery.isLoading && (
                  <div className="flex justify-center py-4">
                    <Spinner />
                  </div>
                )}
                {(threadsQuery.data ?? []).map((thread) => (
                  <div
                    key={thread.id}
                    className={clsx(
                      "group mb-0.5 flex items-center gap-1 rounded-lg px-2.5 py-2 text-sm transition",
                      thread.id === activeThreadId
                        ? "bg-brand-50 text-brand-700"
                        : "text-ink-600 hover:bg-ink-100",
                    )}
                  >
                    <button
                      className="min-w-0 flex-1 truncate text-left"
                      onClick={() => setActiveThreadId(thread.id)}
                      title={thread.title}
                    >
                      {thread.title}
                    </button>
                    <button
                      className="hidden shrink-0 text-ink-400 hover:text-red-500 group-hover:block"
                      onClick={() => {
                        if (confirm("确定删除这个会话？")) {
                          deleteThread.mutate(thread.id);
                        }
                      }}
                    >
                      ×
                    </button>
                  </div>
                ))}
                {!threadsQuery.isLoading && !threadsQuery.data?.length && (
                  <div className="px-3 py-4 text-xs text-ink-400">
                    暂无会话，点击上方新建
                  </div>
                )}
              </div>
            </aside>
            <div className="min-w-0 flex-1">
              <ChatPanel workspace={workspace} thread={activeThread} />
            </div>
          </div>
        )}
        {tab === "documents" && <DocumentsPanel workspace={workspace} />}
        {tab === "agent" && <AgentPanel workspace={workspace} />}
        {tab === "memories" && (
          <MemoryPanel workspace={workspace} thread={activeThread} />
        )}
        {tab === "flows" && <FlowsPanel workspace={workspace} />}
        {tab === "settings" && <WorkspaceSettingsPanel workspace={workspace} />}
      </div>
    </div>
  );
}
