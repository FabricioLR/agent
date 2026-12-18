import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  Bell,
  BellOff,
  BellRing,
  CheckCheck,
  Clock,
  MessageSquare,
  RefreshCw,
  Trash2,
  X,
} from "lucide-react";
import {
  deleteNotification,
  listNotifications,
  markAllNotificationsRead,
  markNotificationRead,
  type NotificationItem,
} from "../lib/api";

interface NotificationsViewProps {
  liveRevision: number;
  browserNotifsEnabled: boolean;
  onToggleBrowserNotifs: () => void;
  onUnreadCountChange: (count: number) => void;
  onOpenConversation: (conversationId: string) => void;
}

function formatDateTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export default function NotificationsView({
  liveRevision,
  browserNotifsEnabled,
  onToggleBrowserNotifs,
  onUnreadCountChange,
  onOpenConversation,
}: NotificationsViewProps) {
  const [items, setItems] = useState<NotificationItem[]>([]);
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadNotifications = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await listNotifications({ unread_only: unreadOnly });
      setItems(data);
      if (!unreadOnly) {
        onUnreadCountChange(data.filter((n) => n.read_at === null).length);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load notifications");
    } finally {
      setLoading(false);
    }
  }, [unreadOnly, onUnreadCountChange]);

  useEffect(() => {
    void loadNotifications();
  }, [loadNotifications, liveRevision]);

  const handleMarkRead = async (item: NotificationItem) => {
    if (item.read_at !== null) return;
    try {
      const updated = await markNotificationRead(item.id);
      setItems((prev) => {
        const next = unreadOnly
          ? prev.filter((n) => n.id !== updated.id)
          : prev.map((n) => (n.id === updated.id ? updated : n));
        onUnreadCountChange(next.filter((n) => n.read_at === null).length);
        return next;
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to mark read");
    }
  };

  const handleMarkAllRead = async () => {
    try {
      await markAllNotificationsRead();
      onUnreadCountChange(0);
      await loadNotifications();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to mark all read");
    }
  };

  const handleDelete = async (id: string) => {
    try {
      await deleteNotification(id);
      setItems((prev) => {
        const next = prev.filter((n) => n.id !== id);
        onUnreadCountChange(next.filter((n) => n.read_at === null).length);
        return next;
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete notification");
    }
  };

  const handleOpenThread = async (item: NotificationItem) => {
    if (item.read_at === null) {
      await handleMarkRead(item);
    }
    if (item.conversation_id) {
      onOpenConversation(item.conversation_id);
    }
  };

  const browserSupported = typeof window !== "undefined" && "Notification" in window;

  return (
    <div className="flex h-full min-h-0 flex-1 flex-col overflow-hidden">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-800 px-6 py-3.5">
        <div>
          <h1 className="flex items-center gap-2 text-base font-semibold text-zinc-100">
            <Bell className="h-4 w-4 text-indigo-400" />
            Notifications Inbox
          </h1>
          <p className="text-xs text-zinc-400">
            Live proactive alerts from scheduled briefings and due reminders via SSE
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {browserSupported && (
            <button
              type="button"
              onClick={onToggleBrowserNotifs}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs ${
                browserNotifsEnabled
                  ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                  : "border-zinc-800 bg-zinc-900 text-zinc-400 hover:text-zinc-200"
              }`}
            >
              {browserNotifsEnabled ? (
                <BellRing className="h-3.5 w-3.5" />
              ) : (
                <BellOff className="h-3.5 w-3.5" />
              )}
              Browser Alerts: {browserNotifsEnabled ? "On" : "Off"}
            </button>
          )}
          <button
            type="button"
            onClick={() => void handleMarkAllRead()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800"
          >
            <CheckCheck className="h-3.5 w-3.5" />
            Mark all read
          </button>
          <button
            type="button"
            onClick={() => void loadNotifications()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </header>

      <div className="flex-1 overflow-y-auto py-6">
        <div className="mx-auto w-[70%] space-y-4">
          {error && (
            <div className="flex items-center gap-2 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-2.5 text-xs text-red-200">
              <AlertCircle className="h-4 w-4 shrink-0 text-red-400" />
              <span className="flex-1">{error}</span>
              <button type="button" onClick={() => setError(null)}>
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setUnreadOnly(false)}
              className={`rounded-full px-3 py-1 text-xs font-medium ${
                !unreadOnly
                  ? "bg-indigo-500/20 text-indigo-300"
                  : "bg-zinc-900 text-zinc-400 hover:text-zinc-200"
              }`}
            >
              All
            </button>
            <button
              type="button"
              onClick={() => setUnreadOnly(true)}
              className={`rounded-full px-3 py-1 text-xs font-medium ${
                unreadOnly
                  ? "bg-indigo-500/20 text-indigo-300"
                  : "bg-zinc-900 text-zinc-400 hover:text-zinc-200"
              }`}
            >
              Unread
            </button>
          </div>

          {items.length === 0 ? (
            <div className="rounded-xl border border-dashed border-zinc-800 p-10 text-center text-xs text-zinc-500">
              {unreadOnly
                ? "All caught up — no unread notifications."
                : "No notifications yet. Due reminders and completed schedules will appear here live."}
            </div>
          ) : (
            <div className="space-y-2.5">
              {items.map((item) => {
                const isUnread = item.read_at === null;
                return (
                  <div
                    key={item.id}
                    className={`rounded-xl border p-4 transition ${
                      isUnread
                        ? "border-indigo-500/40 bg-indigo-500/5"
                        : "border-zinc-800 bg-zinc-900/40"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-4">
                      <div className="min-w-0 flex-1 space-y-1.5">
                        <div className="flex flex-wrap items-center gap-2">
                          {item.kind === "schedule" ? (
                            <Clock className="h-3.5 w-3.5 text-indigo-400" />
                          ) : (
                            <BellRing className="h-3.5 w-3.5 text-amber-400" />
                          )}
                          <span className="text-sm font-semibold text-zinc-100">
                            {item.title}
                          </span>
                          <span className="rounded-full bg-zinc-800 px-2 py-0.5 text-[10px] uppercase text-zinc-400">
                            {item.kind}
                          </span>
                          {isUnread && (
                            <span className="h-2 w-2 rounded-full bg-indigo-400" title="Unread" />
                          )}
                          <span className="text-[11px] text-zinc-500">
                            {formatDateTime(item.created_at)}
                          </span>
                        </div>
                        <p className="whitespace-pre-wrap text-xs leading-relaxed text-zinc-300">
                          {item.body}
                        </p>
                      </div>

                      <div className="flex shrink-0 items-center gap-1.5">
                        {item.conversation_id && (
                          <button
                            type="button"
                            onClick={() => void handleOpenThread(item)}
                            className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-2.5 py-1 text-[11px] font-medium text-indigo-300 hover:bg-indigo-500/25"
                          >
                            <MessageSquare className="h-3 w-3" />
                            Open Thread
                          </button>
                        )}
                        {isUnread && (
                          <button
                            type="button"
                            onClick={() => void handleMarkRead(item)}
                            className="rounded-lg border border-zinc-800 px-2 py-1 text-[11px] text-zinc-300 hover:bg-zinc-800"
                          >
                            Mark read
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => void handleDelete(item.id)}
                          className="rounded-lg p-1.5 text-zinc-400 hover:bg-red-500/15 hover:text-red-300"
                          title="Delete notification"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
