import { useEffect, useRef, useState } from "react";
import {
  Activity,
  Bell,
  Bot,
  Brain,
  Check,
  Clock,
  FileText,
  Loader2,
  MessageSquare,
  PanelLeftClose,
  PanelLeftOpen,
  Pencil,
  Settings,
  SquarePen,
  Trash2,
  X,
} from "lucide-react";
import type { Conversation, HealthResponse } from "../lib/api";

export type ViewId = "chat" | "notes" | "memories" | "schedules" | "notifications";

interface SidebarProps {
  activeView: ViewId;
  onSelectView: (view: ViewId) => void;
  conversations: Conversation[];
  activeConversationId: string | null;
  onSelectConversation: (id: string) => void;
  onNewChat: () => void;
  onRenameConversation: (id: string, title: string) => Promise<void>;
  onDeleteConversation: (id: string) => Promise<void>;
  hasMoreConversations: boolean;
  loadingConversations: boolean;
  loadingMoreConversations: boolean;
  onLoadMoreConversations: () => void;
  unreadCount: number;
  health: HealthResponse | null;
  sseConnected: boolean;
  onOpenConfig: () => void;
  isOpen: boolean;
  onToggleOpen: () => void;
}

const PAGE_LINKS: { id: Exclude<ViewId, "chat">; label: string; icon: typeof FileText }[] = [
  { id: "notes", label: "Notes & Tasks", icon: FileText },
  { id: "memories", label: "Memories", icon: Brain },
  { id: "schedules", label: "Schedules", icon: Clock },
  { id: "notifications", label: "Notifications", icon: Bell },
];

export default function Sidebar({
  activeView,
  onSelectView,
  conversations,
  activeConversationId,
  onSelectConversation,
  onNewChat,
  onRenameConversation,
  onDeleteConversation,
  hasMoreConversations,
  loadingConversations,
  loadingMoreConversations,
  onLoadMoreConversations,
  unreadCount,
  health,
  sseConnected,
  onOpenConfig,
  isOpen,
  onToggleOpen,
}: SidebarProps) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editingTitle, setEditingTitle] = useState("");

  const scrollContainerRef = useRef<HTMLDivElement | null>(null);
  const sentinelRef = useRef<HTMLDivElement | null>(null);

  // Infinite scroll observer inside the conversations list when open
  useEffect(() => {
    if (!isOpen) return;
    const root = scrollContainerRef.current;
    const sentinel = sentinelRef.current;
    if (!root || !sentinel || !hasMoreConversations || loadingMoreConversations) return;

    const observer = new IntersectionObserver(
      (entries) => {
        if (entries[0]?.isIntersecting) {
          onLoadMoreConversations();
        }
      },
      { root, rootMargin: "120px" }
    );
    observer.observe(sentinel);
    return () => observer.disconnect();
  }, [
    isOpen,
    hasMoreConversations,
    loadingMoreConversations,
    onLoadMoreConversations,
    conversations.length,
  ]);

  const commitRename = async (id: string) => {
    const trimmed = editingTitle.trim();
    setEditingId(null);
    if (!trimmed) return;
    await onRenameConversation(id, trimmed);
  };

  const allServicesOk = health?.status === "ok";

  return (
    <aside
      className={`${
        isOpen ? "w-64" : "w-14"
      } relative flex h-screen shrink-0 flex-col border-r border-zinc-800/90 bg-zinc-900/95 transition-[width] duration-200 ease-out`}
    >
      <div className="relative flex h-full flex-col overflow-hidden">
        {/* Top Brand + Toggle + New Chat + Workspace Pages */}
        <div
          className={`shrink-0 space-y-2 border-b border-zinc-800/80 ${
            isOpen ? "p-3" : "px-2 py-3"
          }`}
        >
          <div
            className={`flex items-center ${
              isOpen ? "justify-between px-1" : "flex-col gap-2"
            }`}
          >
            {isOpen ? (
              <>
                <button
                  type="button"
                  onClick={onNewChat}
                  title={health?.agent_name ?? "Personal Agent"}
                  className="flex min-w-0 items-center gap-2 text-left"
                >
                  <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-indigo-500/20 text-indigo-400">
                    <Bot className="h-4 w-4" />
                  </div>
                  <span className="truncate text-sm font-semibold text-zinc-100">
                    {health?.agent_name ?? "Personal Agent"}
                  </span>
                </button>

                <button
                  type="button"
                  onClick={onToggleOpen}
                  title="Collapse sidebar"
                  className="rounded-lg p-1.5 text-zinc-400 transition hover:bg-zinc-800 hover:text-zinc-100"
                >
                  <PanelLeftClose className="h-4 w-4" />
                </button>
              </>
            ) : (
              <button
                type="button"
                onClick={onToggleOpen}
                title="Expand sidebar"
                className="flex h-8 w-8 items-center justify-center rounded-lg text-zinc-400 transition hover:bg-zinc-800 hover:text-zinc-100"
              >
                <PanelLeftOpen className="h-4 w-4" />
              </button>
            )}
          </div>

          <button
            type="button"
            onClick={onNewChat}
            title="New Chat"
            className={`flex w-full items-center rounded-lg bg-indigo-600/90 text-xs font-semibold text-white transition hover:bg-indigo-500 ${
              isOpen ? "gap-2.5 px-3 py-2" : "justify-center p-2"
            }`}
          >
            <SquarePen className="h-4 w-4 shrink-0" />
            {isOpen && <span className="truncate">New Chat</span>}
          </button>

          <nav className="space-y-1 pt-1">
            {PAGE_LINKS.map((item) => {
              const Icon = item.icon;
              const active = activeView === item.id;
              const showBadge = item.id === "notifications" && unreadCount > 0;
              return (
                <button
                  key={item.id}
                  type="button"
                  title={item.label}
                  onClick={() => onSelectView(item.id)}
                  className={`relative flex w-full items-center rounded-lg text-xs font-medium transition ${
                    isOpen ? "justify-between px-2.5 py-2" : "justify-center p-2"
                  } ${
                    active
                      ? "bg-zinc-800 text-zinc-100"
                      : "text-zinc-400 hover:bg-zinc-800/60 hover:text-zinc-100"
                  }`}
                >
                  <span className="flex items-center gap-2.5">
                    <Icon className="h-4 w-4 shrink-0" />
                    {isOpen && <span className="truncate">{item.label}</span>}
                  </span>
                  {showBadge && isOpen && (
                    <span className="rounded-full bg-indigo-600 px-1.5 py-0.5 text-[10px] font-semibold text-white">
                      {unreadCount > 99 ? "99+" : unreadCount}
                    </span>
                  )}
                  {showBadge && !isOpen && (
                    <span className="absolute right-1 top-1 flex h-3.5 min-w-3.5 items-center justify-center rounded-full bg-indigo-600 px-0.5 text-[8px] font-bold text-white">
                      {unreadCount > 9 ? "9+" : unreadCount}
                    </span>
                  )}
                </button>
              );
            })}
          </nav>
        </div>

        {/* Middle to Bottom: Recent Conversations with Infinite Scroll (open state only) */}
        {isOpen && (
          <div className="flex min-h-0 flex-1 flex-col">
            <div className="px-4 pb-1.5 pt-3 text-[11px] font-semibold uppercase tracking-wider text-zinc-500">
              Conversations
            </div>

            <div ref={scrollContainerRef} className="flex-1 overflow-y-auto px-2 pb-20">
              {loadingConversations && conversations.length === 0 ? (
                <div className="flex items-center justify-center py-8 text-xs text-zinc-500">
                  <Loader2 className="mr-2 h-3.5 w-3.5 animate-spin" />
                  Loading chats...
                </div>
              ) : conversations.length === 0 ? (
                <div className="px-3 py-6 text-center text-xs text-zinc-500">
                  No conversations yet.
                </div>
              ) : (
                <ul className="space-y-0.5">
                  {conversations.map((conv) => {
                    const isActive = activeView === "chat" && conv.id === activeConversationId;
                    const isEditing = editingId === conv.id;

                    return (
                      <li key={conv.id}>
                        <div
                          className={`group flex items-center gap-1.5 rounded-lg px-2.5 py-2 text-xs transition ${
                            isActive
                              ? "bg-zinc-800 text-zinc-100"
                              : "text-zinc-400 hover:bg-zinc-800/50 hover:text-zinc-100"
                          }`}
                        >
                          {isEditing ? (
                            <div className="flex flex-1 items-center gap-1">
                              <input
                                autoFocus
                                value={editingTitle}
                                onChange={(e) => setEditingTitle(e.target.value)}
                                onKeyDown={(e) => {
                                  if (e.key === "Enter") void commitRename(conv.id);
                                  if (e.key === "Escape") setEditingId(null);
                                }}
                                className="w-full rounded bg-zinc-950 px-1.5 py-0.5 text-xs text-zinc-100 outline-none ring-1 ring-indigo-500"
                              />
                              <button
                                type="button"
                                onClick={() => void commitRename(conv.id)}
                                className="text-emerald-400 hover:text-emerald-300"
                                title="Save"
                              >
                                <Check className="h-3.5 w-3.5" />
                              </button>
                              <button
                                type="button"
                                onClick={() => setEditingId(null)}
                                className="text-zinc-500 hover:text-zinc-300"
                                title="Cancel"
                              >
                                <X className="h-3.5 w-3.5" />
                              </button>
                            </div>
                          ) : (
                            <>
                              <button
                                type="button"
                                onClick={() => onSelectConversation(conv.id)}
                                className="flex min-w-0 p-1 flex-1 items-center gap-2 text-left"
                              >
                                <MessageSquare className="h-3.5 w-3.5 shrink-0 text-zinc-500" />
                                <span className="truncate font-medium">{conv.title}</span>
                              </button>

                              <div className="hidden shrink-0 items-center gap-0.5 group-hover:flex">
                                <button
                                  type="button"
                                  onClick={() => {
                                    setEditingId(conv.id);
                                    setEditingTitle(conv.title);
                                  }}
                                  className="rounded p-1 text-zinc-400 hover:bg-zinc-700 hover:text-zinc-100"
                                  title="Rename"
                                >
                                  <Pencil className="h-3 w-3" />
                                </button>
                                <button
                                  type="button"
                                  onClick={() => void onDeleteConversation(conv.id)}
                                  className="rounded p-1 text-zinc-400 hover:bg-red-500/20 hover:text-red-300"
                                  title="Delete"
                                >
                                  <Trash2 className="h-3 w-3" />
                                </button>
                              </div>
                            </>
                          )}
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}

              {/* Infinite scroll sentinel */}
              <div ref={sentinelRef} className="h-4" />
              {loadingMoreConversations && (
                <div className="flex items-center justify-center py-2 text-[11px] text-zinc-500">
                  <Loader2 className="mr-1.5 h-3 w-3 animate-spin" />
                  Loading more...
                </div>
              )}
            </div>
          </div>
        )}

        {/* Bottom Config Button anchored with position: absolute */}
        <div
          className={`absolute inset-x-0 bottom-0 border-t border-zinc-800 bg-zinc-900/95 backdrop-blur ${
            isOpen ? "px-3 py-2.5" : "px-2 py-2.5"
          }`}
        >
          <button
            type="button"
            title="Config & System Status"
            onClick={onOpenConfig}
            className={`relative flex w-full items-center rounded-lg border border-zinc-800 bg-zinc-950/80 text-xs font-medium text-zinc-200 transition hover:border-zinc-700 hover:bg-zinc-800 ${
              isOpen ? "justify-between px-3 py-2" : "justify-center p-2"
            }`}
          >
            <span className="flex items-center gap-2">
              <Settings className="h-4 w-4 shrink-0 text-zinc-400" />
              {isOpen && <span>Config</span>}
            </span>
            {isOpen ? (
              <span className="flex items-center gap-2">
                <Activity
                  className={`h-3 w-3 ${sseConnected ? "text-emerald-400" : "text-amber-400"}`}
                />
                <span
                  className={`h-2 w-2 rounded-full ${
                    allServicesOk ? "bg-emerald-400" : "bg-amber-400"
                  }`}
                />
              </span>
            ) : (
              <span
                className={`absolute right-1.5 top-1.5 h-2 w-2 rounded-full ${
                  allServicesOk ? "bg-emerald-400" : "bg-amber-400"
                }`}
              />
            )}
          </button>
        </div>
      </div>
    </aside>
  );
}
