import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { api, streamChat } from "../lib/api";
import type {
  ChatImage,
  Citation,
  Document,
  Message,
  Thread,
  Workspace,
} from "../lib/types";
import { CitationList } from "../components/CitationList";
import { Spinner } from "../components/Spinner";
import { EmptyState } from "../components/EmptyState";
import { Markdown } from "../components/Markdown";

const MODES = [
  { value: "query", label: "知识库问答", hint: "仅依据已嵌入文档回答" },
  { value: "chat", label: "自由对话", hint: "允许通用对话" },
  { value: "agent", label: "Agent 模式", hint: "可调用工具与 MCP" },
  { value: "multi", label: "多 Agent", hint: "调度资料/网页子 Agent 协作" },
];

const SLASH_COMMANDS = [
  { cmd: "/query", desc: "强制进入严格引用模式" },
  { cmd: "/chat", desc: "普通对话，有资料时优先参考" },
  { cmd: "/agent", desc: "单 Agent 自主调用工具" },
  { cmd: "/multi", desc: "多 Agent 协作" },
  { cmd: "/memory on|off", desc: "开启或关闭长期记忆" },
  { cmd: "/help", desc: "查看命令说明" },
];

interface ParsedSlash {
  text: string;
  mode?: string;
  toggleMemory?: boolean;
  help?: boolean;
  unknown?: string;
}

function parseSlash(raw: string): ParsedSlash {
  const trimmed = raw.trim();
  if (!trimmed.startsWith("/")) return { text: trimmed };
  const [head, ...rest] = trimmed.split(/\s+/);
  const command = head.toLowerCase();
  const body = rest.join(" ").trim();
  if (["/query", "/chat", "/agent", "/multi"].includes(command)) {
    return { text: body, mode: command.slice(1) };
  }
  if (command === "/memory") {
    return { text: "", toggleMemory: body.toLowerCase() !== "off" };
  }
  if (command === "/help") return { text: "", help: true };
  return { text: "", unknown: command };
}

const AGENT_LABELS: Record<string, string> = {
  supervisor: "调度 Agent",
  researcher: "资料研究员",
  web: "网页调查员",
  reviewer: "审稿 Agent",
};

function Bubble({
  role,
  content,
  citations,
  model,
  images = [],
  streaming,
}: {
  role: string;
  content: string;
  citations?: Citation[];
  model?: string | null;
  images?: ChatImage[];
  streaming?: boolean;
}) {
  const isUser = role === "user";
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(content);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };
  return (
    <div className={clsx("flex gap-3", isUser && "flex-row-reverse")}>
      <div
        className={clsx(
          "flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-[11px] font-semibold",
          isUser ? "bg-brand-600 text-white" : "bg-ink-200 text-ink-700",
        )}
      >
        {isUser ? "我" : "K"}
      </div>
      <div className={clsx("min-w-0 max-w-[min(720px,85%)]", isUser && "text-right")}>
        <div
          className={clsx(
            "inline-block break-words rounded-2xl px-4 py-2.5 text-left text-sm leading-relaxed",
            isUser
              ? "whitespace-pre-wrap bg-brand-600 text-white"
              : "border border-ink-200 bg-white text-ink-800",
          )}
        >
          {images.length > 0 && (
            <div className="mb-2 flex flex-wrap gap-2">
              {images.map((image) => (
                <a
                  key={image.id}
                  href={image.url}
                  target="_blank"
                  rel="noreferrer"
                  className="block"
                >
                  <img
                    src={image.url}
                    alt={image.filename}
                    className="h-24 w-24 rounded-lg object-cover"
                  />
                </a>
              ))}
            </div>
          )}
          {isUser ? (
            content
          ) : content ? (
            <Markdown content={content} />
          ) : streaming ? (
            <span className="text-ink-400">思考中…</span>
          ) : null}
          {streaming && content && (
            <span className="ml-0.5 inline-block h-4 w-1 animate-pulse bg-brand-500 align-middle" />
          )}
        </div>
        {!isUser && citations && <CitationList citations={citations} />}
        {!isUser && (content || model) && (
          <div className="mt-1 flex items-center gap-2 text-[10px] text-ink-400">
            {model && <span>model: {model}</span>}
            {content && (
              <button
                type="button"
                className="rounded px-1.5 py-0.5 hover:bg-ink-100 hover:text-ink-600"
                onClick={() => void copy()}
              >
                {copied ? "已复制" : "复制"}
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

export function ChatPanel({
  workspace,
  thread,
}: {
  workspace: Workspace;
  thread: Thread | null;
}) {
  const queryClient = useQueryClient();
  const [input, setInput] = useState("");
  const [mode, setMode] = useState(workspace.chat_mode || "query");
  const [attachments, setAttachments] = useState<string[]>([]);
  const [images, setImages] = useState<ChatImage[]>([]);
  const [pendingImages, setPendingImages] = useState<ChatImage[]>([]);
  const [uploading, setUploading] = useState(false);
  const [streaming, setStreaming] = useState(false);
  const [pendingUser, setPendingUser] = useState("");
  const [liveAnswer, setLiveAnswer] = useState("");
  const [liveCitations, setLiveCitations] = useState<Citation[]>([]);
  const [liveModel, setLiveModel] = useState("");
  const [useMemory, setUseMemory] = useState(true);
  const [liveMemoryCount, setLiveMemoryCount] = useState(0);
  const [slashHint, setSlashHint] = useState("");
  const [toolEvents, setToolEvents] = useState<
    Array<{ name: string; observation: string; step: number; agent?: string }>
  >([]);
  const [agentEvents, setAgentEvents] = useState<
    Array<{ agent: string; status: string; detail: string }>
  >([]);
  const [error, setError] = useState("");
  const abortRef = useRef<AbortController | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);

  const addImages = async (files: File[]) => {
    if (mode === "agent" || mode === "multi") {
      setError("Agent / 多 Agent 模式暂不支持图片，请切换到知识库问答或自由对话");
      return;
    }
    const room = 4 - images.length;
    if (room <= 0) {
      setError("每条消息最多 4 张图片");
      return;
    }
    const picked = files.filter((file) => file.type.startsWith("image/")).slice(0, room);
    if (picked.length === 0) return;
    setUploading(true);
    setError("");
    try {
      const uploaded: ChatImage[] = [];
      for (const file of picked) {
        uploaded.push(await api.uploadChatImage(file));
      }
      setImages((prev) => [...prev, ...uploaded]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "图片上传失败");
    } finally {
      setUploading(false);
    }
  };

  useEffect(() => {
    setMode(workspace.chat_mode || "query");
  }, [workspace.id, workspace.chat_mode]);

  const { data: messages, isLoading } = useQuery({
    queryKey: ["messages", workspace.id, thread?.id],
    queryFn: () => api.listMessages(workspace.id, thread!.id),
    enabled: !!thread,
  });

  const { data: documents } = useQuery({
    queryKey: ["documents"],
    queryFn: api.listDocuments,
  });

  const attachable = useMemo(
    () => (documents ?? []).slice(0, 30) as Document[],
    [documents],
  );

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, liveAnswer, streaming]);

  const send = async () => {
    if (!thread || !input.trim() || streaming) return;
    const parsed = parseSlash(input);
    if (parsed.help) {
      setInput("");
      setSlashHint(
        SLASH_COMMANDS.map((item) => `${item.cmd} — ${item.desc}`).join("\n"),
      );
      return;
    }
    if (parsed.unknown) {
      setSlashHint(`未知命令 ${parsed.unknown}，输入 /help 查看可用命令`);
      return;
    }
    if (parsed.toggleMemory !== undefined) {
      setUseMemory(parsed.toggleMemory);
      setInput("");
      setSlashHint(`长期记忆已${parsed.toggleMemory ? "开启" : "关闭"}`);
      return;
    }
    if (!parsed.text) return;
    const question = parsed.text;
    if (images.length > 0 && (mode === "agent" || mode === "multi")) {
      setError("Agent / 多 Agent 模式暂不支持图片，请切换模式");
      return;
    }
    const effectiveMode = parsed.mode ?? mode;
    setSlashHint("");
    setInput("");
    setError("");
    setPendingUser(question);
    setPendingImages(images);
    setLiveAnswer("");
    setLiveCitations([]);
    setLiveModel("");
    setLiveMemoryCount(0);
    setToolEvents([]);
    setAgentEvents([]);
    setStreaming(true);
    const controller = new AbortController();
    abortRef.current = controller;
    try {
      await streamChat(
        workspace.id,
        thread.id,
        {
          message: question,
          mode: effectiveMode,
          attachments,
          images: images.map((image) => image.id),
          top_n: workspace.top_n,
          use_memory: useMemory,
        },
        (event, data) => {
          if (event === "token") {
            setLiveAnswer((prev) => prev + (data.delta ?? ""));
          } else if (event === "meta") {
            setLiveModel(data.model ?? "");
            setLiveMemoryCount(Number(data.memory_count ?? 0));
            if (Array.isArray(data.citations)) setLiveCitations(data.citations);
          } else if (event === "citations") {
            setLiveCitations(Array.isArray(data) ? data : []);
          } else if (event === "agent") {
            setAgentEvents((prev) => [
              ...prev.filter((item) => item.agent !== data.agent),
              {
                agent: data.agent ?? "agent",
                status: data.status ?? "",
                detail: String(data.detail ?? ""),
              },
            ]);
          } else if (event === "tool") {
            setToolEvents((prev) => [
              ...prev,
              {
                step: data.step ?? prev.length + 1,
                name: data.name ?? "tool",
                agent: data.agent,
                observation: String(data.observation ?? ""),
              },
            ]);
          } else if (event === "error") {
            setError(data.detail ?? "生成失败");
          }
        },
        controller.signal,
      );
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        setError(err instanceof Error ? err.message : "请求失败");
      }
    } finally {
      setStreaming(false);
      setPendingUser("");
      setPendingImages([]);
      setImages([]);
      setLiveAnswer("");
      setLiveCitations([]);
      setToolEvents([]);
      setAgentEvents([]);
      abortRef.current = null;
      queryClient.invalidateQueries({
        queryKey: ["messages", workspace.id, thread.id],
      });
      queryClient.invalidateQueries({
        queryKey: ["threads", workspace.id],
      });
    }
  };

  if (!thread) {
    return (
      <div className="flex h-full items-center justify-center p-8">
        <EmptyState
          title="选择一个会话或新建对话"
          description="在左侧选择已有会话，或点击“新建对话”开始提问。"
        />
      </div>
    );
  }

  const visibleMessages = (messages ?? []).filter((m) => m.role !== "system");
  const hasContent = visibleMessages.length > 0 || pendingUser || streaming;

  return (
    <div className="flex h-full flex-col">
      <div className="flex-1 overflow-y-auto px-6 py-6">
        <div className="mx-auto max-w-3xl space-y-5">
          {isLoading && (
            <div className="flex justify-center py-10">
              <Spinner />
            </div>
          )}
          {!isLoading && !hasContent && (
            <div className="py-16">
              <EmptyState
                title="开始你的第一个问题"
                description={
                  workspace.description ||
                  "先在“文档”标签页上传并嵌入资料，然后在这里提问。"
                }
              />
            </div>
          )}
          {visibleMessages.map((m: Message) => (
            <Bubble
              key={m.id}
              role={m.role}
              content={m.content}
              citations={m.citations}
              model={m.model}
              images={m.images ?? []}
            />
          ))}
          {pendingUser && (
            <Bubble role="user" content={pendingUser} images={pendingImages} />
          )}
          {streaming && (
            <div className="space-y-2">
              <Bubble
                role="assistant"
                content={liveAnswer}
                citations={liveCitations}
                model={liveModel}
                streaming
              />
              {liveMemoryCount > 0 && (
                <div className="ml-10 text-[11px] text-ink-400">
                  本次注入 {liveMemoryCount} 条长期记忆
                </div>
              )}
              {agentEvents.length > 0 && (
                <div className="ml-10 flex flex-wrap gap-2">
                  {agentEvents.map((item) => (
                    <span
                      key={item.agent}
                      title={item.detail}
                      className={clsx(
                        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px]",
                        item.status === "completed"
                          ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                          : "border-amber-200 bg-amber-50 text-amber-700",
                      )}
                    >
                      <span
                        className={clsx(
                          "h-1.5 w-1.5 rounded-full",
                          item.status === "completed" ? "bg-emerald-500" : "animate-pulse bg-amber-500",
                        )}
                      />
                      {AGENT_LABELS[item.agent] ?? item.agent}
                      <span className="opacity-70">
                        {item.status === "completed"
                          ? "完成"
                          : item.status === "progress"
                            ? "进行中"
                            : "处理中"}
                      </span>
                    </span>
                  ))}
                </div>
              )}
              {toolEvents.map((t) => (
                <div
                  key={`${t.step}-${t.name}`}
                  className="ml-10 rounded-lg border border-ink-200 bg-ink-50 px-3 py-2 text-xs text-ink-600"
                >
                  <div className="font-medium text-ink-700">
                    🔧 {t.agent ? `${AGENT_LABELS[t.agent] ?? t.agent} · ` : ""}
                    {t.name}
                  </div>
                  <div className="mt-1 line-clamp-3 whitespace-pre-wrap text-ink-500">
                    {t.observation}
                  </div>
                </div>
              ))}
            </div>
          )}
          {error && (
            <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-600">
              {error}
            </div>
          )}
          <div ref={bottomRef} />
        </div>
      </div>

      <div className="border-t border-ink-200 bg-white px-6 py-4">
        <div className="mx-auto max-w-3xl">
          {(slashHint || input.trim().startsWith("/")) && (
            <div className="mb-2 rounded-xl border border-ink-200 bg-ink-50 px-3 py-2 text-xs text-ink-600">
              {slashHint ? (
                <div className="whitespace-pre-wrap">{slashHint}</div>
              ) : (
                <div className="flex flex-wrap gap-2">
                  {SLASH_COMMANDS.filter((item) =>
                    item.cmd.startsWith(input.trim().split(/\s+/)[0] ?? "/"),
                  ).map((item) => (
                    <button
                      key={item.cmd}
                      className="rounded-lg border border-ink-200 bg-white px-2 py-1 hover:bg-ink-100"
                      onClick={() => setInput(`${item.cmd} `)}
                    >
                      <span className="font-mono">{item.cmd}</span>
                      <span className="ml-1 text-ink-400">{item.desc}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}
          <div className="mb-2 flex flex-wrap items-center gap-2">
            <select
              className="input w-auto py-1.5 text-xs"
              value={mode}
              onChange={(e) => {
                const next = e.target.value;
                setMode(next);
                if (next === "agent" || next === "multi") setImages([]);
              }}
            >
              {MODES.map((m) => (
                <option key={m.value} value={m.value}>
                  {m.label}
                </option>
              ))}
            </select>
            <span className="text-[11px] text-ink-400">
              {MODES.find((m) => m.value === mode)?.hint}
            </span>
            <span className="text-[11px] text-ink-400">/help 查看命令</span>
            <label className="flex items-center gap-1.5 text-[11px] text-ink-500">
              <input
                type="checkbox"
                checked={useMemory}
                onChange={(e) => setUseMemory(e.target.checked)}
              />
              长期记忆
            </label>

            <details className="relative ml-auto">
              <summary className="cursor-pointer list-none rounded-lg border border-ink-200 px-2.5 py-1.5 text-xs text-ink-600 hover:bg-ink-100">
                附件 {attachments.length ? `(${attachments.length})` : ""}
              </summary>
              <div className="absolute bottom-9 right-0 z-20 max-h-64 w-72 overflow-y-auto rounded-xl border border-ink-200 bg-white p-2 shadow-lg">
                {attachable.length === 0 && (
                  <div className="px-2 py-2 text-xs text-ink-400">
                    暂无可用文档，请先上传
                  </div>
                )}
                {attachable.map((doc) => (
                  <label
                    key={doc.id}
                    className="flex cursor-pointer items-center gap-2 rounded-lg px-2 py-1.5 text-xs hover:bg-ink-50"
                  >
                    <input
                      type="checkbox"
                      checked={attachments.includes(doc.id)}
                      onChange={(e) => {
                        setAttachments((prev) =>
                          e.target.checked
                            ? [...prev, doc.id]
                            : prev.filter((id) => id !== doc.id),
                        );
                      }}
                    />
                    <span className="truncate">{doc.title}</span>
                  </label>
                ))}
              </div>
            </details>
          </div>

          {(images.length > 0 || uploading) && (
            <div className="mb-2 flex flex-wrap gap-2">
              {images.map((image) => (
                <div key={image.id} className="relative">
                  <img
                    src={image.url}
                    alt={image.filename}
                    className="h-16 w-16 rounded-lg border border-ink-200 object-cover"
                  />
                  <button
                    type="button"
                    className="absolute -right-1.5 -top-1.5 flex h-5 w-5 items-center justify-center rounded-full bg-ink-800 text-[11px] text-white"
                    onClick={() =>
                      setImages((prev) => prev.filter((item) => item.id !== image.id))
                    }
                    aria-label={`移除 ${image.filename}`}
                  >
                    ×
                  </button>
                </div>
              ))}
              {uploading && (
                <div className="flex h-16 w-16 items-center justify-center rounded-lg border border-dashed border-ink-300 text-[11px] text-ink-400">
                  上传中
                </div>
              )}
            </div>
          )}
          <div className="flex items-end gap-2">
            <input
              ref={fileRef}
              type="file"
              accept="image/png,image/jpeg,image/webp,image/gif"
              multiple
              className="hidden"
              onChange={(e) => {
                void addImages(Array.from(e.target.files ?? []));
                e.target.value = "";
              }}
            />
            <button
              type="button"
              className="btn-secondary h-[46px] px-3"
              title="添加图片（也可直接粘贴）"
              disabled={streaming || uploading || mode === "agent" || mode === "multi"}
              onClick={() => fileRef.current?.click()}
            >
              图片
            </button>
            <textarea
              className="input max-h-40 min-h-[46px] resize-y py-2.5"
              rows={1}
              placeholder="输入问题，Enter 发送，Shift+Enter 换行"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void send();
                }
              }}
              disabled={streaming}
              onPaste={(e) => {
                const files = Array.from(e.clipboardData.files).filter((file) =>
                  file.type.startsWith("image/"),
                );
                if (files.length > 0) {
                  e.preventDefault();
                  void addImages(files);
                }
              }}
            />
            {streaming ? (
              <button
                className="btn-secondary h-[46px]"
                onClick={() => abortRef.current?.abort()}
              >
                停止
              </button>
            ) : (
              <button
                className="btn-primary h-[46px]"
                onClick={() => void send()}
                disabled={!input.trim() || uploading}
              >
                发送
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
