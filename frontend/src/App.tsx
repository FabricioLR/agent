import { useCallback, useEffect, useRef, useState } from "react";
import { CheckCircle2, RefreshCw, Settings, X, XCircle } from "lucide-react";
import ChatView from "./components/ChatView";
import MemoriesView from "./components/MemoriesView";
import NotesTasksView from "./components/NotesTasksView";
import NotificationsView from "./components/NotificationsView";
import SchedulesView from "./components/SchedulesView";
import Sidebar, { type ViewId } from "./components/Sidebar";
import {
  createConversation,
  deleteConversation,
  fetchHealth,
  fetchUnreadCount,
  listConversations,
  renameConversation,
  type Conversation,
  type HealthResponse,
} from "./lib/api";

const CONVERSATIONS_PAGE_SIZE = 25;

export default function App() {
  const [activeView, setActiveView] = useState<ViewId>("chat");
  const [sidebarOpen, setSidebarOpen] = useState<boolean>(true);

  // Shared conversations state (powers infinite scroll in left sidebar + ChatView)
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const [hasMoreConversations, setHasMoreConversations] = useState<boolean>(true);
  const [loadingConversations, setLoadingConversations] = useState<boolean>(true);
  const [loadingMoreConversations, setLoadingMoreConversations] = useState<boolean>(false);

  // Config / Stack health modal
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [loadingHealth, setLoadingHealth] = useState<boolean>(true);
  const [sseConnected, setSseConnected] = useState<boolean>(false);
  const [showConfigModal, setShowConfigModal] = useState<boolean>(false);

  // Live notifications
  const [unreadCount, setUnreadCount] = useState<number>(0);
  const [notifRevision, setNotifRevision] = useState<number>(0);
  const [browserNotifsEnabled, setBrowserNotifsEnabled] = useState<boolean>(() => {
    return typeof window !== "undefined" && localStorage.getItem("browser_notifs") === "1";
  });
  const browserNotifsRef = useRef(browserNotifsEnabled);
  browserNotifsRef.current = browserNotifsEnabled;

  const loadHealth = useCallback(async () => {
    setLoadingHealth(true);
    setHealthError(null);
    try {
      const data = await fetchHealth();
      setHealth(data);
    } catch (err) {
      setHealthError(err instanceof Error ? err.message : "Failed to connect to backend");
    } finally {
      setLoadingHealth(false);
    }
  }, []);

  const refreshUnread = useCallback(async () => {
    try {
      const res = await fetchUnreadCount();
      setUnreadCount(res.unread_count);
    } catch {
      // ignore transient errors
    }
  }, []);

  const loadInitialConversations = useCallback(async () => {
    setLoadingConversations(true);
    try {
      const items = await listConversations({ limit: CONVERSATIONS_PAGE_SIZE, offset: 0 });
      setConversations(items);
      setHasMoreConversations(items.length === CONVERSATIONS_PAGE_SIZE);
      setActiveConversationId((prev) => prev ?? items[0]?.id ?? null);
    } catch {
      // errors surfaced in ChatView when needed
    } finally {
      setLoadingConversations(false);
    }
  }, []);

  const loadMoreConversations = useCallback(async () => {
    if (loadingMoreConversations || !hasMoreConversations) return;
    setLoadingMoreConversations(true);
    try {
      const nextPage = await listConversations({
        limit: CONVERSATIONS_PAGE_SIZE,
        offset: conversations.length,
      });
      setConversations((prev) => {
        const existingIds = new Set(prev.map((c) => c.id));
        const uniqueNew = nextPage.filter((c) => !existingIds.has(c.id));
        return [...prev, ...uniqueNew];
      });
      setHasMoreConversations(nextPage.length === CONVERSATIONS_PAGE_SIZE);
    } catch {
      // ignore transient pagination errors
    } finally {
      setLoadingMoreConversations(false);
    }
  }, [conversations.length, hasMoreConversations, loadingMoreConversations]);

  useEffect(() => {
    void loadHealth();
    void refreshUnread();
    void loadInitialConversations();
    const interval = setInterval(() => {
      void loadHealth();
    }, 15000);
    return () => clearInterval(interval);
  }, [loadHealth, refreshUnread, loadInitialConversations]);

  useEffect(() => {
    const source = new EventSource("/api/events");
    source.addEventListener("system", () => setSseConnected(true));
    source.addEventListener("notification", (event) => {
      setNotifRevision((r) => r + 1);
      setUnreadCount((c) => c + 1);
      try {
        const data = JSON.parse((event as MessageEvent).data) as {
          title?: string;
          body?: string;
          conversation_id?: string | null;
        };
        if (data.conversation_id) {
          void loadInitialConversations();
        }
        if (
          browserNotifsRef.current &&
          typeof window !== "undefined" &&
          "Notification" in window &&
          Notification.permission === "granted"
        ) {
          new Notification(data.title || "Personal Agent", {
            body: data.body || "",
          });
        }
      } catch {
        // ignore malformed notification payload
      }
    });
    source.onerror = () => setSseConnected(false);
    return () => source.close();
  }, [loadInitialConversations]);

  const handleToggleBrowserNotifs = async () => {
    if (typeof window === "undefined" || !("Notification" in window)) return;
    if (browserNotifsEnabled) {
      setBrowserNotifsEnabled(false);
      localStorage.setItem("browser_notifs", "0");
      return;
    }
    const permission =
      Notification.permission === "granted"
        ? "granted"
        : await Notification.requestPermission();
    if (permission === "granted") {
      setBrowserNotifsEnabled(true);
      localStorage.setItem("browser_notifs", "1");
    }
  };

  const handleNewChat = useCallback(async () => {
    setActiveView("chat");
    try {
      const conv = await createConversation();
      setConversations((prev) => [conv, ...prev]);
      setActiveConversationId(conv.id);
    } catch {
      setActiveConversationId(null);
    }
  }, []);

  const handleSelectConversation = useCallback((conversationId: string) => {
    setActiveConversationId(conversationId);
    setActiveView("chat");
  }, []);

  const handleOpenConversation = useCallback(
    (conversationId: string) => {
      setActiveConversationId(conversationId);
      setActiveView("chat");
      void loadInitialConversations();
    },
    [loadInitialConversations]
  );

  const handleRenameConversation = useCallback(async (id: string, title: string) => {
    const updated = await renameConversation(id, title);
    setConversations((prev) => prev.map((c) => (c.id === id ? updated : c)));
  }, []);

  const handleDeleteConversation = useCallback(
    async (id: string) => {
      await deleteConversation(id);
      setConversations((prev) => {
        const remaining = prev.filter((c) => c.id !== id);
        if (activeConversationId === id) {
          setActiveConversationId(remaining[0]?.id ?? null);
        }
        return remaining;
      });
    },
    [activeConversationId]
  );

  const handleConversationCreated = useCallback((conv: Conversation) => {
    setConversations((prev) => [conv, ...prev.filter((c) => c.id !== conv.id)]);
    setActiveConversationId(conv.id);
  }, []);

  const handleConversationTouched = useCallback((id: string, title?: string) => {
    setConversations((prev) => {
      const found = prev.find((c) => c.id === id);
      if (!found) return prev;
      const updated: Conversation = {
        ...found,
        title: title ?? found.title,
        updated_at: new Date().toISOString(),
      };
      return [updated, ...prev.filter((c) => c.id !== id)];
    });
  }, []);

  const activeConversation = conversations.find((c) => c.id === activeConversationId) ?? null;

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-zinc-950 text-zinc-100">
      <Sidebar
        activeView={activeView}
        onSelectView={setActiveView}
        conversations={conversations}
        activeConversationId={activeConversationId}
        onSelectConversation={handleSelectConversation}
        onNewChat={() => void handleNewChat()}
        onRenameConversation={handleRenameConversation}
        onDeleteConversation={handleDeleteConversation}
        hasMoreConversations={hasMoreConversations}
        loadingConversations={loadingConversations}
        loadingMoreConversations={loadingMoreConversations}
        onLoadMoreConversations={() => void loadMoreConversations()}
        unreadCount={unreadCount}
        health={health}
        sseConnected={sseConnected}
        onOpenConfig={() => setShowConfigModal(true)}
        isOpen={sidebarOpen}
        onToggleOpen={() => setSidebarOpen((open) => !open)}
      />

      {/* Main Content */}
      <main className="flex min-w-0 flex-1 flex-col overflow-hidden">
        {activeView === "chat" ? (
          <ChatView
            health={health}
            activeConversation={activeConversation}
            onConversationCreated={handleConversationCreated}
            onConversationTouched={handleConversationTouched}
          />
        ) : activeView === "notes" ? (
          <NotesTasksView />
        ) : activeView === "memories" ? (
          <MemoriesView />
        ) : activeView === "schedules" ? (
          <SchedulesView
            defaultTimezone={health?.timezone ?? "UTC"}
            onOpenConversation={handleOpenConversation}
          />
        ) : (
          <NotificationsView
            liveRevision={notifRevision}
            browserNotifsEnabled={browserNotifsEnabled}
            onToggleBrowserNotifs={() => void handleToggleBrowserNotifs()}
            onUnreadCountChange={setUnreadCount}
            onOpenConversation={handleOpenConversation}
          />
        )}
      </main>

      {/* Config & Stack Diagnostics Modal */}
      {showConfigModal && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4"
          onClick={() => setShowConfigModal(false)}
        >
          <div
            className="w-full max-w-lg rounded-2xl border border-zinc-800 bg-zinc-900 p-5 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-4 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Settings className="h-4 w-4 text-indigo-400" />
                <div>
                  <h2 className="text-sm font-semibold text-zinc-100">Config & System Status</h2>
                  <p className="text-xs text-zinc-400">
                    Active .env runtime settings and service diagnostics
                  </p>
                </div>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => void loadHealth()}
                  disabled={loadingHealth}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1 text-xs text-zinc-200 hover:bg-zinc-800 disabled:opacity-50"
                >
                  <RefreshCw className={`h-3 w-3 ${loadingHealth ? "animate-spin" : ""}`} />
                  Refresh
                </button>
                <button
                  type="button"
                  onClick={() => setShowConfigModal(false)}
                  className="rounded-lg p-1 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            </div>

            {healthError && (
              <div className="mb-3 rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-xs text-red-300">
                {healthError}
              </div>
            )}

            {health && (
              <div className="space-y-4">
                <div className="grid gap-3 rounded-lg border border-zinc-800 bg-zinc-950/60 p-3 text-xs sm:grid-cols-3">
                  <div>
                    <span className="block text-zinc-500">LLM Provider</span>
                    <span className="font-mono text-zinc-200">
                      {health.llm_provider} / {health.llm_model}
                    </span>
                  </div>
                  <div>
                    <span className="block text-zinc-500">Embeddings</span>
                    <span className="font-mono text-zinc-200">
                      {health.embedding_provider} / {health.embedding_model}
                    </span>
                  </div>
                  <div>
                    <span className="block text-zinc-500">Timezone</span>
                    <span className="font-mono text-zinc-200">{health.timezone}</span>
                  </div>
                </div>

                <div className="grid gap-2.5 sm:grid-cols-2">
                  {Object.entries(health.services).map(([name, svc]) => (
                    <div
                      key={name}
                      className="rounded-lg border border-zinc-800 bg-zinc-950/70 p-3"
                    >
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-medium capitalize text-zinc-100">{name}</span>
                        {svc.ok ? (
                          <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                        ) : (
                          <XCircle className="h-4 w-4 text-red-400" />
                        )}
                      </div>
                      <p className="mt-1 text-[11px] text-zinc-400">{svc.detail}</p>
                    </div>
                  ))}
                </div>

                <div className="flex items-center justify-between rounded-lg border border-zinc-800 bg-zinc-950/40 px-3 py-2 text-xs text-zinc-400">
                  <span>Live SSE Event Stream (/api/events)</span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${
                      sseConnected
                        ? "bg-emerald-500/15 text-emerald-400"
                        : "bg-amber-500/15 text-amber-400"
                    }`}
                  >
                    {sseConnected ? "connected" : "reconnecting"}
                  </span>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
