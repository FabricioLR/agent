import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  AlertCircle,
  Bot,
  ChevronDown,
  ChevronRight,
  Download,
  ExternalLink,
  Globe,
  Image as ImageIcon,
  Loader2,
  Send,
  Sparkles,
  Square,
  User,
  Volume2,
  Wrench,
  X,
} from "lucide-react";
import {
  createConversation,
  getConversation,
  streamChatMessage,
  type ChatMessage,
  type Conversation,
  type HealthResponse,
  type ToolCallTrace,
} from "../lib/api";

interface ChatViewProps {
  health: HealthResponse | null;
  activeConversation: Conversation | null;
  onConversationCreated: (conv: Conversation) => void;
  onConversationTouched: (id: string, title?: string) => void;
}

const STARTER_PROMPTS = [
  "Summarize what you can help me with as my personal agent.",
  "Help me plan my priorities for this week.",
  "Draft a clean daily briefing template I can automate later.",
];

function safeParseJson(raw: string | null): Record<string, unknown> | null {
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === "object" ? (parsed as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}

function ToolCallCard({ trace }: { trace: ToolCallTrace }) {
  const parsedOutput = safeParseJson(trace.output);
  const isWebSearch = trace.name === "web_search";
  const isFetchUrl = trace.name === "fetch_url";
  const isGenerateImage = trace.name === "generate_image";
  const isTextToAudio = trace.name === "text_to_audio";
  const generatedImageUrl =
    isGenerateImage && typeof parsedOutput?.url === "string" ? parsedOutput.url : null;
  const generatedAudioUrl =
    isTextToAudio && typeof parsedOutput?.url === "string" ? parsedOutput.url : null;

  const [expanded, setExpanded] = useState(
    () => (isGenerateImage && Boolean(generatedImageUrl)) || (isTextToAudio && Boolean(generatedAudioUrl))
  );

  useEffect(() => {
    if ((isGenerateImage && generatedImageUrl) || (isTextToAudio && generatedAudioUrl)) {
      setExpanded(true);
    }
  }, [isGenerateImage, generatedImageUrl, isTextToAudio, generatedAudioUrl]);

  const searchResults =
    isWebSearch && Array.isArray(parsedOutput?.results)
      ? (parsedOutput.results as {
          title?: string;
          url?: string;
          snippet?: string;
          engine?: string;
        }[])
      : null;

  const summaryLabel = (() => {
    if (isWebSearch && typeof trace.args?.query === "string") {
      const count = searchResults ? ` · ${searchResults.length} results` : "";
      return `web_search: "${trace.args.query}"${count}`;
    }
    if (isFetchUrl && typeof trace.args?.url === "string") {
      const title =
        typeof parsedOutput?.title === "string" && parsedOutput.title
          ? parsedOutput.title
          : trace.args.url;
      return `fetch_url: ${title}`;
    }
    if (isGenerateImage && typeof trace.args?.prompt === "string") {
      return `generate_image: "${trace.args.prompt}"`;
    }
    if (isTextToAudio && typeof trace.args?.text === "string") {
      const preview =
        trace.args.text.length > 60 ? `${trace.args.text.slice(0, 60)}...` : trace.args.text;
      return `text_to_audio: "${preview}"`;
    }
    return trace.name;
  })();

  return (
    <div className="my-2 rounded-lg border border-zinc-800 bg-zinc-950/70 text-xs">
      <button
        type="button"
        onClick={() => setExpanded((prev) => !prev)}
        className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-zinc-300 hover:bg-zinc-900/70"
      >
        <span className="flex min-w-0 items-center gap-2 font-mono">
          {expanded ? (
            <ChevronDown className="h-3.5 w-3.5 shrink-0" />
          ) : (
            <ChevronRight className="h-3.5 w-3.5 shrink-0" />
          )}
          {isWebSearch ? (
            <Globe className="h-3.5 w-3.5 shrink-0 text-sky-400" />
          ) : isFetchUrl ? (
            <ExternalLink className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
          ) : isGenerateImage ? (
            <ImageIcon className="h-3.5 w-3.5 shrink-0 text-fuchsia-400" />
          ) : isTextToAudio ? (
            <Volume2 className="h-3.5 w-3.5 shrink-0 text-amber-400" />
          ) : (
            <Wrench className="h-3.5 w-3.5 shrink-0 text-indigo-400" />
          )}
          <span className="truncate">{summaryLabel}</span>
        </span>
        <span
          className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium uppercase ${
            trace.status === "running"
              ? "bg-amber-500/15 text-amber-300"
              : "bg-emerald-500/15 text-emerald-400"
          }`}
        >
          {trace.status}
        </span>
      </button>
      {expanded && (
        <div className="space-y-2 border-t border-zinc-800 px-3 py-2.5 text-[11px]">
          {generatedAudioUrl ? (
            <div className="space-y-2.5">
              <audio
                controls
                preload="metadata"
                src={generatedAudioUrl}
                className="h-10 w-full"
              />
              <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-zinc-400">
                <span className="truncate font-mono">
                  {parsedOutput?.voice ? `voice: ${String(parsedOutput.voice)}` : ""}
                  {typeof parsedOutput?.duration_seconds === "number"
                    ? ` · ${parsedOutput.duration_seconds}s`
                    : ""}
                  {parsedOutput?.model ? ` · ${String(parsedOutput.model)}` : ""}
                </span>
                {typeof parsedOutput?.download_url === "string" && (
                  <a
                    href={parsedOutput.download_url}
                    download={String(parsedOutput?.filename || "speech.wav")}
                    className="inline-flex items-center gap-1 rounded-md bg-indigo-600 px-2.5 py-1 font-medium text-white hover:bg-indigo-500"
                  >
                    <Download className="h-3 w-3" />
                    Download WAV
                  </a>
                )}
              </div>
            </div>
          ) : generatedImageUrl ? (
            <div className="space-y-2.5">
              <div className="overflow-hidden rounded-lg border border-zinc-700 bg-zinc-950">
                <img
                  src={generatedImageUrl}
                  alt={String(parsedOutput?.prompt || "Generated image")}
                  className="max-h-[420px] w-full object-contain"
                />
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-zinc-400">
                <span className="truncate font-mono">
                  {String(parsedOutput?.local_path || parsedOutput?.filename || "")}
                  {parsedOutput?.model ? ` · ${String(parsedOutput.model)}` : ""}
                </span>
                <div className="flex items-center gap-2">
                  <a
                    href={generatedImageUrl}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 rounded-md border border-zinc-700 bg-zinc-900 px-2 py-1 text-zinc-200 hover:bg-zinc-800"
                  >
                    <ExternalLink className="h-3 w-3" />
                    Open
                  </a>
                  {typeof parsedOutput?.download_url === "string" && (
                    <a
                      href={parsedOutput.download_url}
                      download={String(parsedOutput?.filename || "image.png")}
                      className="inline-flex items-center gap-1 rounded-md bg-indigo-600 px-2.5 py-1 font-medium text-white hover:bg-indigo-500"
                    >
                      <Download className="h-3 w-3" />
                      Download
                    </a>
                  )}
                </div>
              </div>
            </div>
          ) : searchResults ? (
            <div className="space-y-2">
              {searchResults.length === 0 ? (
                <div className="text-zinc-500">No search results returned.</div>
              ) : (
                searchResults.map((item, i) => (
                  <div
                    key={`${item.url ?? i}-${i}`}
                    className="rounded-lg border border-zinc-800/80 bg-zinc-900/70 p-2.5"
                  >
                    <a
                      href={item.url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 font-medium text-sky-400 hover:text-sky-300 hover:underline"
                    >
                      <span>{item.title || item.url}</span>
                      <ExternalLink className="h-3 w-3 shrink-0" />
                    </a>
                    {item.url && (
                      <div className="mt-0.5 truncate font-mono text-[10px] text-zinc-500">
                        {item.url}
                      </div>
                    )}
                    {item.snippet && (
                      <p className="mt-1 leading-relaxed text-zinc-300">{item.snippet}</p>
                    )}
                  </div>
                ))
              )}
            </div>
          ) : isFetchUrl && parsedOutput && typeof parsedOutput.content === "string" ? (
            <div className="space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <a
                  href={String(parsedOutput.final_url || trace.args?.url || "")}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 font-medium text-emerald-400 hover:underline"
                >
                  <span>
                    {String(parsedOutput.title || parsedOutput.final_url || trace.args?.url)}
                  </span>
                  <ExternalLink className="h-3 w-3 shrink-0" />
                </a>
                {Boolean(parsedOutput.truncated) && (
                  <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] text-amber-300">
                    truncated
                  </span>
                )}
              </div>
              <pre className="max-h-56 overflow-auto whitespace-pre-wrap rounded bg-zinc-900 p-2.5 font-sans text-xs leading-relaxed text-zinc-300">
                {parsedOutput.content}
              </pre>
            </div>
          ) : (
            <div className="space-y-2 font-mono">
              <div>
                <div className="mb-1 text-zinc-500">Arguments</div>
                <pre className="overflow-x-auto rounded bg-zinc-900 p-2 text-zinc-300">
                  {JSON.stringify(trace.args, null, 2)}
                </pre>
              </div>
              {trace.output !== null && (
                <div>
                  <div className="mb-1 text-zinc-500">Output</div>
                  <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded bg-zinc-900 p-2 text-zinc-300">
                    {trace.output}
                  </pre>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export default function ChatView({
  health,
  activeConversation,
  onConversationCreated,
  onConversationTouched,
}: ChatViewProps) {
  const activeId = activeConversation?.id ?? null;

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loadingMessages, setLoadingMessages] = useState(false);
  const [input, setInput] = useState("");
  const [isStreaming, setIsStreaming] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const skipNextFetchIdRef = useRef<string | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!activeId) {
      setMessages([]);
      return;
    }
    if (skipNextFetchIdRef.current === activeId) {
      skipNextFetchIdRef.current = null;
      return;
    }

    let cancelled = false;
    setLoadingMessages(true);
    setError(null);
    getConversation(activeId)
      .then((detail) => {
        if (!cancelled) {
          setMessages(detail.messages);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Failed to load messages");
        }
      })
      .finally(() => {
        if (!cancelled) setLoadingMessages(false);
      });
    return () => {
      cancelled = true;
    };
  }, [activeId]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isStreaming]);

  const sendMessage = async (rawText?: string) => {
    const text = (rawText ?? input).trim();
    if (!text || isStreaming) return;

    setError(null);
    setInput("");

    let targetId = activeId;
    if (!targetId) {
      try {
        const conv = await createConversation();
        skipNextFetchIdRef.current = conv.id;
        onConversationCreated(conv);
        targetId = conv.id;
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to create conversation");
        return;
      }
    }

    const tempUserId = `temp-user-${Date.now()}`;
    const tempAssistantId = `temp-assistant-${Date.now()}`;
    const nowIso = new Date().toISOString();

    setMessages((prev) => [
      ...prev,
      {
        id: tempUserId,
        conversation_id: targetId!,
        role: "user",
        content: text,
        tool_calls: null,
        created_at: nowIso,
      },
      {
        id: tempAssistantId,
        conversation_id: targetId!,
        role: "assistant",
        content: "",
        tool_calls: null,
        created_at: nowIso,
      },
    ]);

    const controller = new AbortController();
    abortRef.current = controller;
    setIsStreaming(true);

    try {
      await streamChatMessage(
        targetId,
        text,
        {
          onMessageStart: ({ user_message_id }) => {
            setMessages((prev) =>
              prev.map((m) => (m.id === tempUserId ? { ...m, id: user_message_id } : m))
            );
          },
          onTitleUpdated: ({ conversation_id, title }) => {
            onConversationTouched(conversation_id, title);
          },
          onToken: (chunk) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === tempAssistantId ? { ...m, content: m.content + chunk } : m
              )
            );
          },
          onToolStart: (tool) => {
            setMessages((prev) =>
              prev.map((m) => {
                if (m.id !== tempAssistantId) return m;
                const existing = m.tool_calls ?? [];
                return {
                  ...m,
                  tool_calls: [
                    ...existing,
                    {
                      id: tool.id,
                      name: tool.name,
                      args: tool.args,
                      output: null,
                      status: "running",
                    },
                  ],
                };
              })
            );
          },
          onToolEnd: (tool) => {
            setMessages((prev) =>
              prev.map((m) => {
                if (m.id !== tempAssistantId) return m;
                const existing = m.tool_calls ?? [];
                return {
                  ...m,
                  tool_calls: existing.map((t) =>
                    t.id === tool.id ? { ...t, output: tool.output, status: "completed" } : t
                  ),
                };
              })
            );
          },
          onDone: ({ message_id, content, tool_calls }) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === tempAssistantId
                  ? { ...m, id: message_id, content, tool_calls }
                  : m
              )
            );
            onConversationTouched(targetId!);
          },
          onError: (detail) => {
            setError(detail);
            setMessages((prev) =>
              prev.filter((m) => !(m.id === tempAssistantId && !m.content))
            );
          },
        },
        controller.signal
      );
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        setError(err instanceof Error ? err.message : "Streaming request failed");
        setMessages((prev) =>
          prev.filter((m) => !(m.id === tempAssistantId && !m.content))
        );
      }
    } finally {
      setIsStreaming(false);
      abortRef.current = null;
    }
  };

  const handleStop = () => {
    abortRef.current?.abort();
  };

  return (
    <div className="flex h-full min-h-0 flex-1 flex-col overflow-hidden">
      {/* Header */}
      <header className="flex items-center justify-between border-b border-zinc-800 px-6 py-3.5">
        <div className="min-w-0">
          <h1 className="truncate text-sm font-semibold text-zinc-100">
            {activeConversation?.title ?? "New Conversation"}
          </h1>
          <p className="text-xs text-zinc-500">
            LangGraph stateful thread · persisted in Postgres
          </p>
        </div>
        {health && (
          <span className="rounded-full border border-zinc-800 bg-zinc-900 px-2.5 py-1 font-mono text-[11px] text-zinc-300">
            {health.llm_provider} / {health.llm_model}
          </span>
        )}
      </header>

      {/* Error Banner */}
      {error && (
        <div className="mx-auto mt-4 flex w-[70%] items-start gap-2.5 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-xs text-red-200">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" />
          <div className="flex-1">{error}</div>
          <button
            type="button"
            onClick={() => setError(null)}
            className="text-red-300 hover:text-red-100"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {/* Message List (70% content width) */}
      <div className="flex-1 overflow-y-auto py-6">
        {loadingMessages ? (
          <div className="flex h-full items-center justify-center text-xs text-zinc-500">
            <Loader2 className="mr-2 h-4 w-4 animate-spin" />
            Loading conversation...
          </div>
        ) : messages.length === 0 ? (
          <div className="mx-auto flex h-full w-[70%] flex-col items-center justify-center text-center">
            <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-2xl bg-indigo-500/15 text-indigo-400">
              <Sparkles className="h-6 w-6" />
            </div>
            <h2 className="text-base font-semibold text-zinc-100">
              How can {health?.agent_name ?? "your agent"} help today?
            </h2>
            <p className="mt-1.5 max-w-md text-xs text-zinc-400">
              Messages stream in real time through LangGraph with Postgres checkpoints and long-term
              memory.
            </p>
            <div className="mt-6 grid w-full gap-2.5 sm:grid-cols-3">
              {STARTER_PROMPTS.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  onClick={() => void sendMessage(prompt)}
                  className="rounded-xl border border-zinc-800 bg-zinc-900/50 p-3.5 text-left text-xs text-zinc-300 transition hover:border-indigo-500/40 hover:bg-zinc-900"
                >
                  {prompt}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="mx-auto w-[70%] space-y-6">
            {messages.map((msg, idx) => {
              const isUser = msg.role === "user";
              const isStreamingMsg = isStreaming && !isUser && idx === messages.length - 1;

              return (
                <div
                  key={msg.id}
                  className={`flex gap-3 ${isUser ? "justify-end" : "justify-start"}`}
                >
                  {!isUser && (
                    <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-indigo-500/20 text-indigo-400">
                      <Bot className="h-4 w-4" />
                    </div>
                  )}

                  <div
                    className={`max-w-[85%] rounded-2xl px-4 py-3 text-sm leading-relaxed ${
                      isUser
                        ? "bg-indigo-600 text-white"
                        : "border border-zinc-800 bg-zinc-900/70 text-zinc-100"
                    }`}
                  >
                    {!isUser && msg.tool_calls && msg.tool_calls.length > 0 && (
                      <div className="mb-2">
                        {msg.tool_calls.map((trace) => (
                          <ToolCallCard key={trace.id} trace={trace} />
                        ))}
                      </div>
                    )}

                    {isUser ? (
                      <p className="whitespace-pre-wrap">{msg.content}</p>
                    ) : msg.content ? (
                      <div className="prose-chat space-y-2 text-sm text-zinc-100">
                        <ReactMarkdown
                          remarkPlugins={[remarkGfm]}
                          components={{
                            pre: ({ children }) => (
                              <pre className="overflow-x-auto rounded-lg border border-zinc-800 bg-zinc-950 p-3 font-mono text-xs text-zinc-200">
                                {children}
                              </pre>
                            ),
                            code: ({ className, children }) =>
                              className ? (
                                <code className={className}>{children}</code>
                              ) : (
                                <code className="rounded bg-zinc-800 px-1.5 py-0.5 font-mono text-xs text-indigo-300">
                                  {children}
                                </code>
                              ),
                            ul: ({ children }) => (
                              <ul className="list-disc space-y-1 pl-5">{children}</ul>
                            ),
                            ol: ({ children }) => (
                              <ol className="list-decimal space-y-1 pl-5">{children}</ol>
                            ),
                            a: ({ href, children }) => (
                              <a
                                href={href}
                                target="_blank"
                                rel="noreferrer"
                                className="text-indigo-400 underline hover:text-indigo-300"
                              >
                                {children}
                              </a>
                            ),
                            table: ({ children }) => (
                              <div className="my-3 overflow-x-auto rounded-lg border border-zinc-600">
                                <table className="w-full border-collapse text-left text-xs">
                                  {children}
                                </table>
                              </div>
                            ),
                            thead: ({ children }) => (
                              <thead className="bg-zinc-800/80 text-zinc-200">{children}</thead>
                            ),
                            tbody: ({ children }) => (
                              <tbody className="divide-y divide-zinc-700">{children}</tbody>
                            ),
                            tr: ({ children }) => (
                              <tr className="even:bg-zinc-900/50">{children}</tr>
                            ),
                            th: ({ children }) => (
                              <th className="border border-zinc-600 px-3 py-2 font-semibold text-zinc-100">
                                {children}
                              </th>
                            ),
                            td: ({ children }) => (
                              <td className="border border-zinc-700 px-3 py-2 align-top text-zinc-300">
                                {children}
                              </td>
                            ),
                            img: ({ src, alt }) => (
                              <a
                                href={src}
                                target="_blank"
                                rel="noreferrer"
                                className="my-2 block overflow-hidden rounded-xl border border-zinc-700 bg-zinc-950"
                              >
                                <img
                                  src={src}
                                  alt={alt || "Image"}
                                  className="max-h-[460px] w-full object-contain"
                                />
                              </a>
                            ),
                          }}
                        >
                          {msg.content}
                        </ReactMarkdown>
                      </div>
                    ) : isStreamingMsg ? (
                      <span className="inline-flex items-center gap-1.5 text-xs text-zinc-400">
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        Thinking...
                      </span>
                    ) : null}
                  </div>

                  {isUser && (
                    <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-zinc-800 text-zinc-300">
                      <User className="h-4 w-4" />
                    </div>
                  )}
                </div>
              );
            })}
            <div ref={bottomRef} />
          </div>
        )}
      </div>

      {/* Composer (70% content width) */}
      <div className="border-t border-zinc-800 bg-zinc-950/90 py-4">
        <div className="mx-auto flex w-[70%] items-end gap-2 rounded-xl border border-zinc-800 bg-zinc-900/70 p-2 focus-within:border-indigo-500/60">
          <textarea
            rows={1}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                void sendMessage();
              }
            }}
            placeholder="Message your personal agent... (Enter to send, Shift+Enter for newline)"
            className="max-h-40 min-h-[38px] flex-1 resize-none bg-transparent px-2.5 py-2 text-sm text-zinc-100 placeholder-zinc-500 outline-none"
          />
          {isStreaming ? (
            <button
              type="button"
              onClick={handleStop}
              className="flex h-9 shrink-0 items-center gap-1.5 rounded-lg bg-red-600/90 px-3 text-xs font-semibold text-white transition hover:bg-red-500"
              title="Stop generating"
            >
              <Square className="h-3.5 w-3.5 fill-current" />
              Stop
            </button>
          ) : (
            <button
              type="button"
              onClick={() => void sendMessage()}
              disabled={!input.trim()}
              className="flex h-9 shrink-0 items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 text-xs font-semibold text-white transition hover:bg-indigo-500 disabled:opacity-40"
            >
              <Send className="h-3.5 w-3.5" />
              Send
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
