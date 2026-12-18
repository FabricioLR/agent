import { useCallback, useEffect, useMemo, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  AlertCircle,
  BellRing,
  Calendar,
  Check,
  CheckCircle2,
  CheckSquare,
  Circle,
  Eye,
  FileText,
  Loader2,
  Pencil,
  Pin,
  Plus,
  RefreshCw,
  Save,
  Search,
  Tag,
  Trash2,
  X,
} from "lucide-react";
import {
  createNote,
  createReminder,
  createTask,
  deleteNote,
  deleteReminder,
  deleteTask,
  listNotes,
  listReminders,
  listTasks,
  updateNote,
  updateReminder,
  updateTask,
  type Note,
  type Reminder,
  type ReminderStatus,
  type Task,
  type TaskPriority,
  type TaskStatus,
} from "../lib/api";

type TabId = "notes" | "tasks" | "reminders";

const PRIORITY_STYLES: Record<TaskPriority, string> = {
  high: "bg-red-500/15 text-red-300 border-red-500/30",
  medium: "bg-amber-500/15 text-amber-300 border-amber-500/30",
  low: "bg-zinc-800 text-zinc-300 border-zinc-700",
};

const REMINDER_STATUS_STYLES: Record<ReminderStatus, string> = {
  pending: "bg-indigo-500/15 text-indigo-300",
  fired: "bg-emerald-500/15 text-emerald-300",
  dismissed: "bg-zinc-800 text-zinc-400",
  cancelled: "bg-red-500/15 text-red-300",
};

function formatDateTime(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function toLocalInputValue(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(
    d.getHours()
  )}:${pad(d.getMinutes())}`;
}

export default function NotesTasksView() {
  const [activeTab, setActiveTab] = useState<TabId>("notes");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  // Data
  const [notes, setNotes] = useState<Note[]>([]);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [reminders, setReminders] = useState<Reminder[]>([]);

  // Notes UI state
  const [noteQuery, setNoteQuery] = useState("");
  const [selectedTag, setSelectedTag] = useState<string | null>(null);
  const [selectedNoteId, setSelectedNoteId] = useState<string | null>(null);
  const [noteTitle, setNoteTitle] = useState("");
  const [noteContent, setNoteContent] = useState("");
  const [noteTagsInput, setNoteTagsInput] = useState("");
  const [notePinned, setNotePinned] = useState(false);
  const [previewMarkdown, setPreviewMarkdown] = useState(false);
  const [savingNote, setSavingNote] = useState(false);

  // Tasks UI state
  const [taskStatusFilter, setTaskStatusFilter] = useState<TaskStatus | "all">("all");
  const [newTaskTitle, setNewTaskTitle] = useState("");
  const [newTaskDescription, setNewTaskDescription] = useState("");
  const [newTaskPriority, setNewTaskPriority] = useState<TaskPriority>("medium");
  const [newTaskDue, setNewTaskDue] = useState("");
  const [editingTaskId, setEditingTaskId] = useState<string | null>(null);
  const [editTaskTitle, setEditTaskTitle] = useState("");
  const [editTaskDesc, setEditTaskDesc] = useState("");
  const [editTaskPriority, setEditTaskPriority] = useState<TaskPriority>("medium");
  const [editTaskDue, setEditTaskDue] = useState("");

  // Reminders UI state
  const [reminderFilter, setReminderFilter] = useState<ReminderStatus | "all">("all");
  const [newRemTitle, setNewRemTitle] = useState("");
  const [newRemMessage, setNewRemMessage] = useState("");
  const [newRemAt, setNewRemAt] = useState("");
  const [newRemTaskId, setNewRemTaskId] = useState("");

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [n, t, r] = await Promise.all([listNotes(), listTasks(), listReminders()]);
      setNotes(n);
      setTasks(t);
      setReminders(r);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load productivity items");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const selectNote = useCallback((note: Note | null) => {
    if (!note) {
      setSelectedNoteId(null);
      setNoteTitle("");
      setNoteContent("");
      setNoteTagsInput("");
      setNotePinned(false);
      return;
    }
    setSelectedNoteId(note.id);
    setNoteTitle(note.title);
    setNoteContent(note.content);
    setNoteTagsInput(note.tags.join(", "));
    setNotePinned(note.pinned);
  }, []);

  useEffect(() => {
    if (notes.length > 0 && !selectedNoteId) {
      selectNote(notes[0]);
    }
  }, [notes, selectedNoteId, selectNote]);

  const allTags = useMemo(() => {
    const set = new Set<string>();
    for (const n of notes) {
      for (const tag of n.tags) set.add(tag);
    }
    return Array.from(set).sort();
  }, [notes]);

  const filteredNotes = useMemo(() => {
    const q = noteQuery.trim().toLowerCase();
    return notes.filter((n) => {
      if (selectedTag && !n.tags.includes(selectedTag)) return false;
      if (q && !n.title.toLowerCase().includes(q) && !n.content.toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });
  }, [notes, noteQuery, selectedTag]);

  const filteredTasks = useMemo(() => {
    if (taskStatusFilter === "all") return tasks;
    return tasks.filter((t) => t.status === taskStatusFilter);
  }, [tasks, taskStatusFilter]);

  const filteredReminders = useMemo(() => {
    if (reminderFilter === "all") return reminders;
    return reminders.filter((r) => r.status === reminderFilter);
  }, [reminders, reminderFilter]);

  const taskMap = useMemo(() => new Map(tasks.map((t) => [t.id, t])), [tasks]);

  // --- Note actions ---
  const handleCreateNote = async () => {
    setError(null);
    try {
      const created = await createNote({ title: "Untitled Note", content: "" });
      setNotes((prev) => [created, ...prev]);
      selectNote(created);
      setPreviewMarkdown(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create note");
    }
  };

  const handleSaveNote = async () => {
    if (!selectedNoteId || !noteTitle.trim()) return;
    setSavingNote(true);
    setError(null);
    try {
      const tags = noteTagsInput
        .split(",")
        .map((t) => t.trim())
        .filter(Boolean);
      const updated = await updateNote(selectedNoteId, {
        title: noteTitle.trim(),
        content: noteContent,
        tags,
        pinned: notePinned,
      });
      setNotes((prev) => {
        const next = prev.map((n) => (n.id === updated.id ? updated : n));
        return next.sort((a, b) => {
          if (a.pinned !== b.pinned) return a.pinned ? -1 : 1;
          return new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime();
        });
      });
      selectNote(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save note");
    } finally {
      setSavingNote(false);
    }
  };

  const handleDeleteNote = async (id: string) => {
    setError(null);
    try {
      await deleteNote(id);
      setNotes((prev) => {
        const remaining = prev.filter((n) => n.id !== id);
        if (selectedNoteId === id) {
          selectNote(remaining[0] ?? null);
        }
        return remaining;
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete note");
    }
  };

  // --- Task actions ---
  const handleCreateTask = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newTaskTitle.trim()) return;
    setError(null);
    try {
      const created = await createTask({
        title: newTaskTitle.trim(),
        description: newTaskDescription.trim(),
        priority: newTaskPriority,
        due_at: newTaskDue ? new Date(newTaskDue).toISOString() : null,
      });
      setTasks((prev) => [created, ...prev]);
      setNewTaskTitle("");
      setNewTaskDescription("");
      setNewTaskPriority("medium");
      setNewTaskDue("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create task");
    }
  };

  const handleToggleTaskDone = async (task: Task) => {
    const nextStatus: TaskStatus = task.status === "done" ? "todo" : "done";
    try {
      const updated = await updateTask(task.id, { status: nextStatus });
      setTasks((prev) => prev.map((t) => (t.id === updated.id ? updated : t)));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update task");
    }
  };

  const handleTaskStatusChange = async (task: Task, status: TaskStatus) => {
    try {
      const updated = await updateTask(task.id, { status });
      setTasks((prev) => prev.map((t) => (t.id === updated.id ? updated : t)));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update task");
    }
  };

  const startEditTask = (task: Task) => {
    setEditingTaskId(task.id);
    setEditTaskTitle(task.title);
    setEditTaskDesc(task.description);
    setEditTaskPriority(task.priority);
    setEditTaskDue(toLocalInputValue(task.due_at));
  };

  const handleSaveTaskEdit = async (id: string) => {
    if (!editTaskTitle.trim()) return;
    try {
      const updated = await updateTask(id, {
        title: editTaskTitle.trim(),
        description: editTaskDesc.trim(),
        priority: editTaskPriority,
        due_at: editTaskDue ? new Date(editTaskDue).toISOString() : null,
      });
      setTasks((prev) => prev.map((t) => (t.id === updated.id ? updated : t)));
      setEditingTaskId(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update task");
    }
  };

  const handleDeleteTask = async (id: string) => {
    try {
      await deleteTask(id);
      setTasks((prev) => prev.filter((t) => t.id !== id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete task");
    }
  };

  // --- Reminder actions ---
  const handleCreateReminder = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newRemTitle.trim() || !newRemAt) return;
    setError(null);
    try {
      const created = await createReminder({
        title: newRemTitle.trim(),
        message: newRemMessage.trim(),
        remind_at: new Date(newRemAt).toISOString(),
        task_id: newRemTaskId || null,
      });
      setReminders((prev) =>
        [...prev, created].sort(
          (a, b) => new Date(a.remind_at).getTime() - new Date(b.remind_at).getTime()
        )
      );
      setNewRemTitle("");
      setNewRemMessage("");
      setNewRemAt("");
      setNewRemTaskId("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create reminder");
    }
  };

  const handleUpdateReminderStatus = async (id: string, status: ReminderStatus) => {
    try {
      const updated = await updateReminder(id, { status });
      setReminders((prev) => prev.map((r) => (r.id === updated.id ? updated : r)));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update reminder");
    }
  };

  const handleDeleteReminder = async (id: string) => {
    try {
      await deleteReminder(id);
      setReminders((prev) => prev.filter((r) => r.id !== id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete reminder");
    }
  };

  const openTaskCount = tasks.filter((t) => t.status !== "done").length;
  const pendingRemCount = reminders.filter((r) => r.status === "pending").length;

  return (
    <div className="flex h-full min-h-0 flex-1 flex-col overflow-hidden">
      {/* Top Bar with Sub-Tabs */}
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-800 px-6 py-3.5">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setActiveTab("notes")}
            className={`inline-flex items-center gap-2 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
              activeTab === "notes"
                ? "bg-indigo-500/20 text-indigo-300"
                : "text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200"
            }`}
          >
            <FileText className="h-3.5 w-3.5" />
            Notes
            <span className="rounded-full bg-zinc-800 px-1.5 py-0.5 text-[10px] text-zinc-300">
              {notes.length}
            </span>
          </button>

          <button
            type="button"
            onClick={() => setActiveTab("tasks")}
            className={`inline-flex items-center gap-2 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
              activeTab === "tasks"
                ? "bg-indigo-500/20 text-indigo-300"
                : "text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200"
            }`}
          >
            <CheckSquare className="h-3.5 w-3.5" />
            Tasks
            <span className="rounded-full bg-zinc-800 px-1.5 py-0.5 text-[10px] text-zinc-300">
              {openTaskCount}
            </span>
          </button>

          <button
            type="button"
            onClick={() => setActiveTab("reminders")}
            className={`inline-flex items-center gap-2 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
              activeTab === "reminders"
                ? "bg-indigo-500/20 text-indigo-300"
                : "text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200"
            }`}
          >
            <BellRing className="h-3.5 w-3.5" />
            Reminders
            <span className="rounded-full bg-zinc-800 px-1.5 py-0.5 text-[10px] text-zinc-300">
              {pendingRemCount}
            </span>
          </button>
        </div>

        <button
          type="button"
          onClick={() => void loadAll()}
          disabled={loading}
          className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800 disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Sync
        </button>
      </header>

      {error && (
        <div className="mx-auto mt-4 flex w-[70%] items-center gap-2 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-2.5 text-xs text-red-200">
          <AlertCircle className="h-4 w-4 shrink-0 text-red-400" />
          <span className="flex-1">{error}</span>
          <button type="button" onClick={() => setError(null)}>
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {/* NOTES TAB */}
      {activeTab === "notes" && (
        <div className="flex min-h-0 flex-1 overflow-hidden">
          <div className="flex w-72 shrink-0 flex-col border-r border-zinc-800 bg-zinc-950/50">
            <div className="space-y-2 border-b border-zinc-800 p-3">
              <button
                type="button"
                onClick={() => void handleCreateNote()}
                className="flex w-full items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
              >
                <Plus className="h-3.5 w-3.5" />
                New Note
              </button>
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-zinc-500" />
                <input
                  value={noteQuery}
                  onChange={(e) => setNoteQuery(e.target.value)}
                  placeholder="Search notes..."
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-900 py-1.5 pl-8 pr-3 text-xs text-zinc-100 placeholder-zinc-500 outline-none focus:border-indigo-500/60"
                />
              </div>
              {allTags.length > 0 && (
                <div className="flex flex-wrap gap-1 pt-1">
                  <button
                    type="button"
                    onClick={() => setSelectedTag(null)}
                    className={`rounded-full px-2 py-0.5 text-[10px] ${
                      selectedTag === null
                        ? "bg-indigo-500/20 text-indigo-300"
                        : "bg-zinc-900 text-zinc-400 hover:text-zinc-200"
                    }`}
                  >
                    all
                  </button>
                  {allTags.map((tag) => (
                    <button
                      key={tag}
                      type="button"
                      onClick={() => setSelectedTag(selectedTag === tag ? null : tag)}
                      className={`rounded-full px-2 py-0.5 text-[10px] ${
                        selectedTag === tag
                          ? "bg-indigo-500/20 text-indigo-300"
                          : "bg-zinc-900 text-zinc-400 hover:text-zinc-200"
                      }`}
                    >
                      #{tag}
                    </button>
                  ))}
                </div>
              )}
            </div>

            <div className="flex-1 overflow-y-auto p-2">
              {filteredNotes.length === 0 ? (
                <div className="px-3 py-8 text-center text-xs text-zinc-500">
                  No notes found. Create one or ask the agent in Chat.
                </div>
              ) : (
                <ul className="space-y-1">
                  {filteredNotes.map((note) => {
                    const active = note.id === selectedNoteId;
                    return (
                      <li key={note.id}>
                        <button
                          type="button"
                          onClick={() => selectNote(note)}
                          className={`w-full rounded-lg p-2.5 text-left transition ${
                            active
                              ? "bg-zinc-800/90 text-zinc-100"
                              : "text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200"
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="truncate text-xs font-semibold text-zinc-100">
                              {note.title}
                            </span>
                            {note.pinned && (
                              <Pin className="h-3 w-3 shrink-0 text-amber-400" />
                            )}
                          </div>
                          {note.content && (
                            <p className="mt-1 line-clamp-2 text-[11px] text-zinc-500">
                              {note.content}
                            </p>
                          )}
                          {note.tags.length > 0 && (
                            <div className="mt-1.5 flex flex-wrap gap-1">
                              {note.tags.map((t) => (
                                <span
                                  key={t}
                                  className="rounded bg-zinc-950/80 px-1.5 py-0.5 text-[10px] text-zinc-400"
                                >
                                  #{t}
                                </span>
                              ))}
                            </div>
                          )}
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          </div>

          {/* Note Editor / Preview */}
          <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
            {selectedNoteId ? (
              <>
                <div className="flex flex-wrap items-center gap-2 border-b border-zinc-800 px-6 py-3">
                  <input
                    value={noteTitle}
                    onChange={(e) => setNoteTitle(e.target.value)}
                    placeholder="Note title"
                    className="min-w-[200px] flex-1 bg-transparent text-base font-semibold text-zinc-100 outline-none"
                  />
                  <button
                    type="button"
                    onClick={() => setNotePinned((p) => !p)}
                    className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs ${
                      notePinned
                        ? "border-amber-500/40 bg-amber-500/15 text-amber-300"
                        : "border-zinc-800 bg-zinc-900 text-zinc-400 hover:text-zinc-200"
                    }`}
                  >
                    <Pin className="h-3.5 w-3.5" />
                    {notePinned ? "Pinned" : "Pin"}
                  </button>
                  <button
                    type="button"
                    onClick={() => setPreviewMarkdown((p) => !p)}
                    className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs ${
                      previewMarkdown
                        ? "border-indigo-500/40 bg-indigo-500/15 text-indigo-300"
                        : "border-zinc-800 bg-zinc-900 text-zinc-400 hover:text-zinc-200"
                    }`}
                  >
                    <Eye className="h-3.5 w-3.5" />
                    {previewMarkdown ? "Edit" : "Preview"}
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleSaveNote()}
                    disabled={savingNote}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
                  >
                    {savingNote ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Save className="h-3.5 w-3.5" />
                    )}
                    Save
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleDeleteNote(selectedNoteId)}
                    className="rounded-lg border border-zinc-800 p-1.5 text-zinc-400 hover:border-red-500/40 hover:bg-red-500/10 hover:text-red-300"
                    title="Delete note"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>

                <div className="flex items-center gap-2 border-b border-zinc-800/70 px-6 py-2 text-xs">
                  <Tag className="h-3.5 w-3.5 text-zinc-500" />
                  <input
                    value={noteTagsInput}
                    onChange={(e) => setNoteTagsInput(e.target.value)}
                    placeholder="Tags (comma-separated, e.g. work, ideas)"
                    className="flex-1 bg-transparent text-xs text-zinc-300 placeholder-zinc-600 outline-none"
                  />
                </div>

                <div className="flex-1 overflow-y-auto p-6">
                  {previewMarkdown ? (
                    <div className="w-full space-y-3 text-sm leading-relaxed text-zinc-200">
                      <ReactMarkdown remarkPlugins={[remarkGfm]}>
                        {noteContent || "*Empty note*"}
                      </ReactMarkdown>
                    </div>
                  ) : (
                    <textarea
                      value={noteContent}
                      onChange={(e) => setNoteContent(e.target.value)}
                      placeholder="Write your note in Markdown..."
                      className="h-full min-h-[360px] w-full resize-none bg-transparent font-mono text-sm leading-relaxed text-zinc-200 placeholder-zinc-600 outline-none"
                    />
                  )}
                </div>
              </>
            ) : (
              <div className="flex flex-1 flex-col items-center justify-center p-8 text-center text-xs text-zinc-500">
                <FileText className="mb-3 h-8 w-8 text-zinc-700" />
                Select a note or click New Note to start writing.
              </div>
            )}
          </div>
        </div>
      )}

      {/* TASKS TAB */}
      {activeTab === "tasks" && (
        <div className="flex-1 overflow-y-auto py-6">
          <div className="mx-auto w-[70%] space-y-5">
            {/* Quick Add Form */}
            <form
              onSubmit={(e) => void handleCreateTask(e)}
              className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-900/50 p-4"
            >
              <div className="flex flex-wrap gap-2">
                <input
                  value={newTaskTitle}
                  onChange={(e) => setNewTaskTitle(e.target.value)}
                  placeholder="Add a new task..."
                  className="min-w-[220px] flex-1 rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 placeholder-zinc-500 outline-none focus:border-indigo-500/60"
                />
                <select
                  value={newTaskPriority}
                  onChange={(e) => setNewTaskPriority(e.target.value as TaskPriority)}
                  className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-200 outline-none"
                >
                  <option value="low">Low priority</option>
                  <option value="medium">Medium priority</option>
                  <option value="high">High priority</option>
                </select>
                <input
                  type="datetime-local"
                  value={newTaskDue}
                  onChange={(e) => setNewTaskDue(e.target.value)}
                  className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-200 outline-none"
                />
                <button
                  type="submit"
                  disabled={!newTaskTitle.trim()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-40"
                >
                  <Plus className="h-3.5 w-3.5" />
                  Add Task
                </button>
              </div>
              <input
                value={newTaskDescription}
                onChange={(e) => setNewTaskDescription(e.target.value)}
                placeholder="Optional description or notes..."
                className="w-full rounded-lg border border-zinc-800/70 bg-zinc-950/60 px-3 py-1.5 text-xs text-zinc-300 placeholder-zinc-600 outline-none focus:border-indigo-500/50"
              />
            </form>

            {/* Filter Pills */}
            <div className="flex items-center gap-2">
              {(["all", "todo", "in_progress", "done"] as const).map((status) => (
                <button
                  key={status}
                  type="button"
                  onClick={() => setTaskStatusFilter(status)}
                  className={`rounded-full px-3 py-1 text-xs font-medium capitalize transition ${
                    taskStatusFilter === status
                      ? "bg-indigo-500/20 text-indigo-300"
                      : "bg-zinc-900 text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  {status.replace("_", " ")}
                </button>
              ))}
            </div>

            {/* Task List */}
            {filteredTasks.length === 0 ? (
              <div className="rounded-xl border border-dashed border-zinc-800 p-10 text-center text-xs text-zinc-500">
                No tasks matching this filter.
              </div>
            ) : (
              <div className="space-y-2">
                {filteredTasks.map((task) => {
                  const isDone = task.status === "done";
                  const isOverdue =
                    !isDone && task.due_at !== null && new Date(task.due_at).getTime() < Date.now();
                  const isEditing = editingTaskId === task.id;

                  return (
                    <div
                      key={task.id}
                      className="rounded-xl border border-zinc-800 bg-zinc-900/50 p-3.5"
                    >
                      {isEditing ? (
                        <div className="space-y-2.5">
                          <div className="flex flex-wrap gap-2">
                            <input
                              value={editTaskTitle}
                              onChange={(e) => setEditTaskTitle(e.target.value)}
                              className="flex-1 rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-sm text-zinc-100 outline-none"
                            />
                            <select
                              value={editTaskPriority}
                              onChange={(e) => setEditTaskPriority(e.target.value as TaskPriority)}
                              className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200"
                            >
                              <option value="low">Low</option>
                              <option value="medium">Medium</option>
                              <option value="high">High</option>
                            </select>
                            <input
                              type="datetime-local"
                              value={editTaskDue}
                              onChange={(e) => setEditTaskDue(e.target.value)}
                              className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200"
                            />
                          </div>
                          <textarea
                            rows={2}
                            value={editTaskDesc}
                            onChange={(e) => setEditTaskDesc(e.target.value)}
                            placeholder="Description..."
                            className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200 outline-none"
                          />
                          <div className="flex justify-end gap-2">
                            <button
                              type="button"
                              onClick={() => setEditingTaskId(null)}
                              className="rounded-lg border border-zinc-700 px-3 py-1 text-xs text-zinc-300"
                            >
                              Cancel
                            </button>
                            <button
                              type="button"
                              onClick={() => void handleSaveTaskEdit(task.id)}
                              className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-3 py-1 text-xs font-semibold text-white"
                            >
                              <Check className="h-3.5 w-3.5" />
                              Save
                            </button>
                          </div>
                        </div>
                      ) : (
                        <div className="flex items-start gap-3">
                          <button
                            type="button"
                            onClick={() => void handleToggleTaskDone(task)}
                            className="mt-0.5 text-zinc-400 hover:text-indigo-400"
                            title={isDone ? "Mark as to do" : "Mark as done"}
                          >
                            {isDone ? (
                              <CheckCircle2 className="h-5 w-5 text-emerald-400" />
                            ) : (
                              <Circle className="h-5 w-5" />
                            )}
                          </button>

                          <div className="min-w-0 flex-1">
                            <div className="flex flex-wrap items-center gap-2">
                              <span
                                className={`text-sm font-medium ${
                                  isDone ? "text-zinc-500 line-through" : "text-zinc-100"
                                }`}
                              >
                                {task.title}
                              </span>
                              <span
                                className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase ${
                                  PRIORITY_STYLES[task.priority]
                                }`}
                              >
                                {task.priority}
                              </span>
                              {task.due_at && (
                                <span
                                  className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] ${
                                    isOverdue
                                      ? "bg-red-500/15 text-red-300"
                                      : "bg-zinc-800 text-zinc-300"
                                  }`}
                                >
                                  <Calendar className="h-3 w-3" />
                                  {formatDateTime(task.due_at)}
                                </span>
                              )}
                            </div>
                            {task.description && (
                              <p className="mt-1 text-xs text-zinc-400">{task.description}</p>
                            )}
                          </div>

                          <div className="flex shrink-0 items-center gap-1.5">
                            <select
                              value={task.status}
                              onChange={(e) =>
                                void handleTaskStatusChange(task, e.target.value as TaskStatus)
                              }
                              className="rounded-lg border border-zinc-800 bg-zinc-950 px-2 py-1 text-[11px] text-zinc-300 outline-none"
                            >
                              <option value="todo">To Do</option>
                              <option value="in_progress">In Progress</option>
                              <option value="done">Done</option>
                            </select>
                            <button
                              type="button"
                              onClick={() => startEditTask(task)}
                              className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
                              title="Edit task"
                            >
                              <Pencil className="h-3.5 w-3.5" />
                            </button>
                            <button
                              type="button"
                              onClick={() => void handleDeleteTask(task.id)}
                              className="rounded-lg p-1.5 text-zinc-400 hover:bg-red-500/15 hover:text-red-300"
                              title="Delete task"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      )}

      {/* REMINDERS TAB */}
      {activeTab === "reminders" && (
        <div className="flex-1 overflow-y-auto py-6">
          <div className="mx-auto w-[70%] space-y-5">
            <form
              onSubmit={(e) => void handleCreateReminder(e)}
              className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-900/50 p-4"
            >
              <div className="flex flex-wrap gap-2">
                <input
                  value={newRemTitle}
                  onChange={(e) => setNewRemTitle(e.target.value)}
                  placeholder="Reminder title..."
                  className="min-w-[200px] flex-1 rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 placeholder-zinc-500 outline-none focus:border-indigo-500/60"
                />
                <input
                  type="datetime-local"
                  required
                  value={newRemAt}
                  onChange={(e) => setNewRemAt(e.target.value)}
                  className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-200 outline-none"
                />
                <select
                  value={newRemTaskId}
                  onChange={(e) => setNewRemTaskId(e.target.value)}
                  className="max-w-[200px] rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-200 outline-none"
                >
                  <option value="">No linked task</option>
                  {tasks.map((t) => (
                    <option key={t.id} value={t.id}>
                      Task: {t.title}
                    </option>
                  ))}
                </select>
                <button
                  type="submit"
                  disabled={!newRemTitle.trim() || !newRemAt}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-40"
                >
                  <Plus className="h-3.5 w-3.5" />
                  Schedule Reminder
                </button>
              </div>
              <input
                value={newRemMessage}
                onChange={(e) => setNewRemMessage(e.target.value)}
                placeholder="Optional reminder message..."
                className="w-full rounded-lg border border-zinc-800/70 bg-zinc-950/60 px-3 py-1.5 text-xs text-zinc-300 placeholder-zinc-600 outline-none"
              />
            </form>

            <div className="flex items-center gap-2">
              {(["all", "pending", "fired", "dismissed", "cancelled"] as const).map((status) => (
                <button
                  key={status}
                  type="button"
                  onClick={() => setReminderFilter(status)}
                  className={`rounded-full px-3 py-1 text-xs font-medium capitalize transition ${
                    reminderFilter === status
                      ? "bg-indigo-500/20 text-indigo-300"
                      : "bg-zinc-900 text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  {status}
                </button>
              ))}
            </div>

            {filteredReminders.length === 0 ? (
              <div className="rounded-xl border border-dashed border-zinc-800 p-10 text-center text-xs text-zinc-500">
                No reminders found. (Automatic firing + live notifications will activate in Milestone 5.)
              </div>
            ) : (
              <div className="space-y-2">
                {filteredReminders.map((rem) => {
                  const linkedTask = rem.task_id ? taskMap.get(rem.task_id) : undefined;
                  return (
                    <div
                      key={rem.id}
                      className="flex items-start justify-between gap-4 rounded-xl border border-zinc-800 bg-zinc-900/50 p-3.5"
                    >
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-sm font-medium text-zinc-100">{rem.title}</span>
                          <span
                            className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${
                              REMINDER_STATUS_STYLES[rem.status]
                            }`}
                          >
                            {rem.status}
                          </span>
                          <span className="inline-flex items-center gap-1 rounded-full bg-zinc-800 px-2 py-0.5 text-[10px] text-zinc-300">
                            <Calendar className="h-3 w-3" />
                            {formatDateTime(rem.remind_at)}
                          </span>
                          {linkedTask && (
                            <span className="rounded-full bg-indigo-500/10 px-2 py-0.5 text-[10px] text-indigo-300">
                              Task: {linkedTask.title}
                            </span>
                          )}
                        </div>
                        {rem.message && (
                          <p className="mt-1 text-xs text-zinc-400">{rem.message}</p>
                        )}
                      </div>

                      <div className="flex shrink-0 items-center gap-1.5">
                        {rem.status === "pending" && (
                          <button
                            type="button"
                            onClick={() => void handleUpdateReminderStatus(rem.id, "cancelled")}
                            className="rounded-lg border border-zinc-800 px-2.5 py-1 text-[11px] text-zinc-300 hover:bg-zinc-800"
                          >
                            Cancel
                          </button>
                        )}
                        {rem.status === "fired" && (
                          <button
                            type="button"
                            onClick={() => void handleUpdateReminderStatus(rem.id, "dismissed")}
                            className="rounded-lg border border-zinc-800 px-2.5 py-1 text-[11px] text-zinc-300 hover:bg-zinc-800"
                          >
                            Dismiss
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => void handleDeleteReminder(rem.id)}
                          className="rounded-lg p-1.5 text-zinc-400 hover:bg-red-500/15 hover:text-red-300"
                          title="Delete reminder"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
