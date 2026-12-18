export interface ServiceStatus {
  ok: boolean;
  detail: string;
}

export interface HealthResponse {
  status: string;
  agent_name: string;
  llm_provider: string;
  llm_model: string;
  embedding_provider: string;
  embedding_model: string;
  timezone: string;
  services: Record<string, ServiceStatus>;
}

export interface ToolCallTrace {
  id: string;
  name: string;
  args: Record<string, unknown>;
  output: string | null;
  status: "running" | "completed" | "error";
}

export interface ChatMessage {
  id: string;
  conversation_id: string;
  role: "user" | "assistant" | "tool" | "system";
  content: string;
  tool_calls: ToolCallTrace[] | null;
  created_at: string;
}

export interface Conversation {
  id: string;
  title: string;
  source: string;
  created_at: string;
  updated_at: string;
}

export interface ConversationDetail extends Conversation {
  messages: ChatMessage[];
}

export interface Note {
  id: string;
  title: string;
  content: string;
  tags: string[];
  pinned: boolean;
  created_at: string;
  updated_at: string;
}

export type TaskStatus = "todo" | "in_progress" | "done";
export type TaskPriority = "low" | "medium" | "high";

export interface Task {
  id: string;
  title: string;
  description: string;
  status: TaskStatus;
  priority: TaskPriority;
  due_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
}

export type ReminderStatus = "pending" | "fired" | "dismissed" | "cancelled";

export interface Reminder {
  id: string;
  title: string;
  message: string;
  remind_at: string;
  status: ReminderStatus;
  task_id: string | null;
  fired_at: string | null;
  created_at: string;
}

export type MemoryCategory = "profile" | "preference" | "fact" | "project" | "person";
export type MemorySource = "auto" | "agent_tool" | "manual";

export interface Memory {
  id: string;
  category: MemoryCategory;
  key: string | null;
  content: string;
  importance: number;
  source: MemorySource;
  source_conversation_id: string | null;
  has_embedding: boolean;
  created_at: string;
  updated_at: string;
}

export interface ScheduledJob {
  id: string;
  name: string;
  prompt: string;
  cron_expr: string;
  timezone: string;
  enabled: boolean;
  next_run_at: string | null;
  last_run_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ScheduledJobRun {
  id: string;
  job_id: string;
  conversation_id: string | null;
  status: "running" | "succeeded" | "failed";
  summary: string | null;
  error: string | null;
  started_at: string;
  finished_at: string | null;
}

export interface NotificationItem {
  id: string;
  kind: "reminder" | "schedule" | "system";
  title: string;
  body: string;
  conversation_id: string | null;
  read_at: string | null;
  created_at: string;
}

export interface StreamHandlers {
  onMessageStart?: (data: { conversation_id: string; user_message_id: string }) => void;
  onTitleUpdated?: (data: { conversation_id: string; title: string }) => void;
  onToken?: (content: string) => void;
  onToolStart?: (tool: { id: string; name: string; args: Record<string, unknown> }) => void;
  onToolEnd?: (tool: { id: string; name: string; output: string }) => void;
  onDone?: (data: {
    message_id: string;
    content: string;
    tool_calls: ToolCallTrace[] | null;
  }) => void;
  onError?: (detail: string) => void;
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = (await res.json()) as { detail?: string };
      if (body.detail) detail = body.detail;
    } catch {
      // ignore non-json error body
    }
    throw new Error(detail);
  }
  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}

export function fetchHealth(): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/api/health");
}

export function listConversations(params?: {
  limit?: number;
  offset?: number;
}): Promise<Conversation[]> {
  const qs = new URLSearchParams();
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  if (params?.offset !== undefined) qs.set("offset", String(params.offset));
  const query = qs.toString();
  return requestJson<Conversation[]>(`/api/conversations${query ? `?${query}` : ""}`);
}

export function createConversation(title?: string): Promise<Conversation> {
  return requestJson<Conversation>("/api/conversations", {
    method: "POST",
    body: JSON.stringify(title ? { title } : {}),
  });
}

export function getConversation(conversationId: string): Promise<ConversationDetail> {
  return requestJson<ConversationDetail>(`/api/conversations/${conversationId}`);
}

export function renameConversation(conversationId: string, title: string): Promise<Conversation> {
  return requestJson<Conversation>(`/api/conversations/${conversationId}`, {
    method: "PATCH",
    body: JSON.stringify({ title }),
  });
}

export function deleteConversation(conversationId: string): Promise<void> {
  return requestJson<void>(`/api/conversations/${conversationId}`, {
    method: "DELETE",
  });
}

// --- Notes ---
export function listNotes(params?: { q?: string; tag?: string }): Promise<Note[]> {
  const qs = new URLSearchParams();
  if (params?.q) qs.set("q", params.q);
  if (params?.tag) qs.set("tag", params.tag);
  const query = qs.toString();
  return requestJson<Note[]>(`/api/notes${query ? `?${query}` : ""}`);
}

export function createNote(payload: {
  title: string;
  content?: string;
  tags?: string[];
  pinned?: boolean;
}): Promise<Note> {
  return requestJson<Note>("/api/notes", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateNote(
  noteId: string,
  payload: Partial<{ title: string; content: string; tags: string[]; pinned: boolean }>
): Promise<Note> {
  return requestJson<Note>(`/api/notes/${noteId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteNote(noteId: string): Promise<void> {
  return requestJson<void>(`/api/notes/${noteId}`, { method: "DELETE" });
}

// --- Tasks ---
export function listTasks(params?: {
  status?: TaskStatus;
  priority?: TaskPriority;
}): Promise<Task[]> {
  const qs = new URLSearchParams();
  if (params?.status) qs.set("status", params.status);
  if (params?.priority) qs.set("priority", params.priority);
  const query = qs.toString();
  return requestJson<Task[]>(`/api/tasks${query ? `?${query}` : ""}`);
}

export function createTask(payload: {
  title: string;
  description?: string;
  status?: TaskStatus;
  priority?: TaskPriority;
  due_at?: string | null;
}): Promise<Task> {
  return requestJson<Task>("/api/tasks", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateTask(
  taskId: string,
  payload: Partial<{
    title: string;
    description: string;
    status: TaskStatus;
    priority: TaskPriority;
    due_at: string | null;
  }>
): Promise<Task> {
  return requestJson<Task>(`/api/tasks/${taskId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteTask(taskId: string): Promise<void> {
  return requestJson<void>(`/api/tasks/${taskId}`, { method: "DELETE" });
}

// --- Reminders ---
export function listReminders(params?: { status?: ReminderStatus }): Promise<Reminder[]> {
  const qs = new URLSearchParams();
  if (params?.status) qs.set("status", params.status);
  const query = qs.toString();
  return requestJson<Reminder[]>(`/api/reminders${query ? `?${query}` : ""}`);
}

export function createReminder(payload: {
  title: string;
  message?: string;
  remind_at: string;
  task_id?: string | null;
}): Promise<Reminder> {
  return requestJson<Reminder>("/api/reminders", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateReminder(
  reminderId: string,
  payload: Partial<{
    title: string;
    message: string;
    remind_at: string;
    status: ReminderStatus;
    task_id: string | null;
  }>
): Promise<Reminder> {
  return requestJson<Reminder>(`/api/reminders/${reminderId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteReminder(reminderId: string): Promise<void> {
  return requestJson<void>(`/api/reminders/${reminderId}`, { method: "DELETE" });
}

// --- Memories ---
export function listMemories(params?: {
  q?: string;
  category?: MemoryCategory;
  source?: MemorySource;
  limit?: number;
}): Promise<Memory[]> {
  const qs = new URLSearchParams();
  if (params?.q) qs.set("q", params.q);
  if (params?.category) qs.set("category", params.category);
  if (params?.source) qs.set("source", params.source);
  if (params?.limit) qs.set("limit", String(params.limit));
  const query = qs.toString();
  return requestJson<Memory[]>(`/api/memories${query ? `?${query}` : ""}`);
}

export function createMemory(payload: {
  category?: MemoryCategory;
  key?: string | null;
  content: string;
  importance?: number;
}): Promise<Memory> {
  return requestJson<Memory>("/api/memories", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateMemory(
  memoryId: string,
  payload: Partial<{
    category: MemoryCategory;
    key: string | null;
    content: string;
    importance: number;
  }>
): Promise<Memory> {
  return requestJson<Memory>(`/api/memories/${memoryId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteMemory(memoryId: string): Promise<void> {
  return requestJson<void>(`/api/memories/${memoryId}`, { method: "DELETE" });
}

// --- Schedules ---
export function listSchedules(): Promise<ScheduledJob[]> {
  return requestJson<ScheduledJob[]>("/api/schedules");
}

export function createSchedule(payload: {
  name: string;
  prompt: string;
  cron_expr: string;
  timezone?: string;
  enabled?: boolean;
}): Promise<ScheduledJob> {
  return requestJson<ScheduledJob>("/api/schedules", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateSchedule(
  scheduleId: string,
  payload: Partial<{
    name: string;
    prompt: string;
    cron_expr: string;
    timezone: string;
    enabled: boolean;
  }>
): Promise<ScheduledJob> {
  return requestJson<ScheduledJob>(`/api/schedules/${scheduleId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteSchedule(scheduleId: string): Promise<void> {
  return requestJson<void>(`/api/schedules/${scheduleId}`, { method: "DELETE" });
}

export function listScheduleRuns(scheduleId: string): Promise<ScheduledJobRun[]> {
  return requestJson<ScheduledJobRun[]>(`/api/schedules/${scheduleId}/runs`);
}

export function triggerScheduleNow(scheduleId: string): Promise<ScheduledJobRun> {
  return requestJson<ScheduledJobRun>(`/api/schedules/${scheduleId}/run`, {
    method: "POST",
  });
}

// --- Notifications ---
export function listNotifications(params?: {
  unread_only?: boolean;
  limit?: number;
}): Promise<NotificationItem[]> {
  const qs = new URLSearchParams();
  if (params?.unread_only) qs.set("unread_only", "true");
  if (params?.limit) qs.set("limit", String(params.limit));
  const query = qs.toString();
  return requestJson<NotificationItem[]>(`/api/notifications${query ? `?${query}` : ""}`);
}

export function fetchUnreadCount(): Promise<{ unread_count: number }> {
  return requestJson<{ unread_count: number }>("/api/notifications/unread-count");
}

export function markNotificationRead(notificationId: string): Promise<NotificationItem> {
  return requestJson<NotificationItem>(`/api/notifications/${notificationId}/read`, {
    method: "PATCH",
  });
}

export function markAllNotificationsRead(): Promise<{ unread_count: number }> {
  return requestJson<{ unread_count: number }>("/api/notifications/read-all", {
    method: "POST",
  });
}

export function deleteNotification(notificationId: string): Promise<void> {
  return requestJson<void>(`/api/notifications/${notificationId}`, { method: "DELETE" });
}

export async function streamChatMessage(
  conversationId: string,
  content: string,
  handlers: StreamHandlers,
  signal?: AbortSignal
): Promise<void> {
  const res = await fetch(`/api/conversations/${conversationId}/messages`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ content }),
    signal,
  });

  if (!res.ok || !res.body) {
    let detail = `Request failed with HTTP ${res.status}`;
    try {
      const body = (await res.json()) as { detail?: string };
      if (body.detail) detail = body.detail;
    } catch {
      // ignore
    }
    throw new Error(detail);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const dispatchBlock = (block: string) => {
    const trimmed = block.trim();
    if (!trimmed) return;

    let eventName = "message";
    const dataLines: string[] = [];
    for (const line of trimmed.split(/\r?\n/)) {
      if (line.startsWith(":")) continue;
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).trim());
      }
    }
    if (dataLines.length === 0) return;

    const payload = JSON.parse(dataLines.join("\n"));
    switch (eventName) {
      case "message_start":
        handlers.onMessageStart?.(payload);
        break;
      case "title_updated":
        handlers.onTitleUpdated?.(payload);
        break;
      case "token":
        handlers.onToken?.(payload.content ?? "");
        break;
      case "tool_start":
        handlers.onToolStart?.(payload);
        break;
      case "tool_end":
        handlers.onToolEnd?.(payload);
        break;
      case "done":
        handlers.onDone?.(payload);
        break;
      case "error":
        handlers.onError?.(payload.detail ?? "Unknown streaming error");
        break;
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    let sepIndex = buffer.indexOf("\n\n");
    while (sepIndex !== -1) {
      const block = buffer.slice(0, sepIndex);
      buffer = buffer.slice(sepIndex + 2);
      dispatchBlock(block);
      sepIndex = buffer.indexOf("\n\n");
    }
  }

  if (buffer.trim()) {
    dispatchBlock(buffer);
  }
}
