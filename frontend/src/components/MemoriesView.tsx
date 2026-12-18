import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  Brain,
  Check,
  Database,
  KeyRound,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import {
  createMemory,
  deleteMemory,
  listMemories,
  updateMemory,
  type Memory,
  type MemoryCategory,
  type MemorySource,
} from "../lib/api";

const CATEGORIES: MemoryCategory[] = ["profile", "preference", "fact", "project", "person"];

const CATEGORY_STYLES: Record<MemoryCategory, string> = {
  profile: "bg-indigo-500/15 text-indigo-300 border-indigo-500/30",
  preference: "bg-fuchsia-500/15 text-fuchsia-300 border-fuchsia-500/30",
  fact: "bg-sky-500/15 text-sky-300 border-sky-500/30",
  project: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
  person: "bg-amber-500/15 text-amber-300 border-amber-500/30",
};

const SOURCE_LABELS: Record<MemorySource, string> = {
  auto: "auto-extracted",
  agent_tool: "agent tool",
  manual: "manual",
};

export default function MemoriesView() {
  const [memories, setMemories] = useState<Memory[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Filters
  const [query, setQuery] = useState("");
  const [activeSearch, setActiveSearch] = useState("");
  const [categoryFilter, setCategoryFilter] = useState<MemoryCategory | "all">("all");
  const [sourceFilter, setSourceFilter] = useState<MemorySource | "all">("all");

  // Create form
  const [newCategory, setNewCategory] = useState<MemoryCategory>("fact");
  const [newKey, setNewKey] = useState("");
  const [newImportance, setNewImportance] = useState<number>(3);
  const [newContent, setNewContent] = useState("");
  const [creating, setCreating] = useState(false);

  // Inline edit state
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editCategory, setEditCategory] = useState<MemoryCategory>("fact");
  const [editKey, setEditKey] = useState("");
  const [editImportance, setEditImportance] = useState<number>(3);
  const [editContent, setEditContent] = useState("");

  const loadMemories = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const items = await listMemories({
        q: activeSearch || undefined,
        category: categoryFilter === "all" ? undefined : categoryFilter,
        source: sourceFilter === "all" ? undefined : sourceFilter,
      });
      setMemories(items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load memories");
    } finally {
      setLoading(false);
    }
  }, [activeSearch, categoryFilter, sourceFilter]);

  useEffect(() => {
    void loadMemories();
  }, [loadMemories]);

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setActiveSearch(query.trim());
  };

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newContent.trim()) return;
    setCreating(true);
    setError(null);
    try {
      await createMemory({
        category: newCategory,
        key: newKey.trim() || null,
        content: newContent.trim(),
        importance: newImportance,
      });
      setNewContent("");
      setNewKey("");
      setNewImportance(3);
      await loadMemories();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save memory");
    } finally {
      setCreating(false);
    }
  };

  const startEdit = (mem: Memory) => {
    setEditingId(mem.id);
    setEditCategory(mem.category);
    setEditKey(mem.key ?? "");
    setEditImportance(mem.importance);
    setEditContent(mem.content);
  };

  const handleSaveEdit = async (id: string) => {
    if (!editContent.trim()) return;
    setError(null);
    try {
      const updated = await updateMemory(id, {
        category: editCategory,
        key: editKey.trim() || null,
        content: editContent.trim(),
        importance: editImportance,
      });
      setMemories((prev) => prev.map((m) => (m.id === updated.id ? updated : m)));
      setEditingId(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update memory");
    }
  };

  const handleDelete = async (id: string) => {
    setError(null);
    try {
      await deleteMemory(id);
      setMemories((prev) => prev.filter((m) => m.id !== id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete memory");
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-1 flex-col overflow-hidden">
      {/* Header */}
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-800 px-6 py-3.5">
        <div>
          <h1 className="flex items-center gap-2 text-base font-semibold text-zinc-100">
            <Brain className="h-4 w-4 text-indigo-400" />
            Long-Term Memories
          </h1>
          <p className="text-xs text-zinc-400">
            Hybrid pgvector semantic memory + structured personal facts (auto-extracted & editable)
          </p>
        </div>

        <button
          type="button"
          onClick={() => void loadMemories()}
          disabled={loading}
          className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800 disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </header>

      <div className="flex-1 overflow-y-auto py-6">
        <div className="mx-auto w-[70%] space-y-5">
          {error && (
            <div className="flex items-center gap-2 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-2.5 text-xs text-red-200">
              <AlertCircle className="h-4 w-4 shrink-0 text-red-400" />
              <span className="flex-1">{error}</span>
              <button type="button" onClick={() => setError(null)}>
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}

          {/* Add Manual Memory Form */}
          <form
            onSubmit={(e) => void handleCreate(e)}
            className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-900/50 p-4"
          >
            <div className="flex flex-wrap items-center gap-2">
              <select
                value={newCategory}
                onChange={(e) => setNewCategory(e.target.value as MemoryCategory)}
                className="rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-2 text-xs text-zinc-200 outline-none"
              >
                {CATEGORIES.map((c) => (
                  <option key={c} value={c}>
                    Category: {c}
                  </option>
                ))}
              </select>

              <input
                value={newKey}
                onChange={(e) => setNewKey(e.target.value)}
                placeholder="Optional key (e.g. coding_style)"
                className="w-52 rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-200 placeholder-zinc-600 outline-none focus:border-indigo-500/60"
              />

              <select
                value={newImportance}
                onChange={(e) => setNewImportance(Number(e.target.value))}
                className="rounded-lg border border-zinc-800 bg-zinc-950 px-2.5 py-2 text-xs text-zinc-200 outline-none"
              >
                {[5, 4, 3, 2, 1].map((n) => (
                  <option key={n} value={n}>
                    Importance: {n}/5
                  </option>
                ))}
              </select>
            </div>

            <div className="flex gap-2">
              <input
                value={newContent}
                onChange={(e) => setNewContent(e.target.value)}
                placeholder="Add a personal fact, preference, project detail, or profile info..."
                className="flex-1 rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 placeholder-zinc-500 outline-none focus:border-indigo-500/60"
              />
              <button
                type="submit"
                disabled={creating || !newContent.trim()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-40"
              >
                <Plus className="h-3.5 w-3.5" />
                Save Memory
              </button>
            </div>
          </form>

          {/* Search & Filters */}
          <div className="space-y-2.5">
            <form onSubmit={handleSearchSubmit} className="flex gap-2">
              <div className="relative flex-1">
                <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-zinc-500" />
                <input
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Semantic search across your memories (Enter to search)..."
                  className="w-full rounded-lg border border-zinc-800 bg-zinc-900 py-2 pl-9 pr-3 text-xs text-zinc-100 placeholder-zinc-500 outline-none focus:border-indigo-500/60"
                />
              </div>
              <button
                type="submit"
                className="rounded-lg border border-zinc-700 bg-zinc-900 px-3.5 py-2 text-xs font-medium text-zinc-200 hover:bg-zinc-800"
              >
                Search
              </button>
              {activeSearch && (
                <button
                  type="button"
                  onClick={() => {
                    setQuery("");
                    setActiveSearch("");
                  }}
                  className="rounded-lg border border-zinc-800 px-3 py-2 text-xs text-zinc-400 hover:text-zinc-200"
                >
                  Clear
                </button>
              )}
            </form>

            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-1.5">
                {(["all", ...CATEGORIES] as const).map((cat) => (
                  <button
                    key={cat}
                    type="button"
                    onClick={() => setCategoryFilter(cat)}
                    className={`rounded-full px-3 py-1 text-xs font-medium capitalize transition ${
                      categoryFilter === cat
                        ? "bg-indigo-500/20 text-indigo-300"
                        : "bg-zinc-900 text-zinc-400 hover:text-zinc-200"
                    }`}
                  >
                    {cat}
                  </button>
                ))}
              </div>

              <select
                value={sourceFilter}
                onChange={(e) => setSourceFilter(e.target.value as MemorySource | "all")}
                className="rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1 text-xs text-zinc-300 outline-none"
              >
                <option value="all">All sources</option>
                <option value="auto">Auto-extracted</option>
                <option value="agent_tool">Agent tool</option>
                <option value="manual">Manual</option>
              </select>
            </div>
          </div>

          {/* Memory Cards */}
          {memories.length === 0 ? (
            <div className="rounded-xl border border-dashed border-zinc-800 p-10 text-center text-xs text-zinc-500">
              {activeSearch
                ? `No memories matched "${activeSearch}".`
                : "No memories stored yet. Add one above or chat with your agent."}
            </div>
          ) : (
            <div className="space-y-2.5">
              {memories.map((mem) => {
                const isEditing = editingId === mem.id;
                return (
                  <div
                    key={mem.id}
                    className="rounded-xl border border-zinc-800 bg-zinc-900/50 p-4"
                  >
                    {isEditing ? (
                      <div className="space-y-2.5">
                        <div className="flex flex-wrap gap-2">
                          <select
                            value={editCategory}
                            onChange={(e) => setEditCategory(e.target.value as MemoryCategory)}
                            className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200"
                          >
                            {CATEGORIES.map((c) => (
                              <option key={c} value={c}>
                                {c}
                              </option>
                            ))}
                          </select>
                          <input
                            value={editKey}
                            onChange={(e) => setEditKey(e.target.value)}
                            placeholder="Optional key"
                            className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 font-mono text-xs text-zinc-200"
                          />
                          <select
                            value={editImportance}
                            onChange={(e) => setEditImportance(Number(e.target.value))}
                            className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-200"
                          >
                            {[5, 4, 3, 2, 1].map((n) => (
                              <option key={n} value={n}>
                                Importance {n}/5
                              </option>
                            ))}
                          </select>
                        </div>
                        <textarea
                          rows={2}
                          value={editContent}
                          onChange={(e) => setEditContent(e.target.value)}
                          className="w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 outline-none"
                        />
                        <div className="flex justify-end gap-2">
                          <button
                            type="button"
                            onClick={() => setEditingId(null)}
                            className="rounded-lg border border-zinc-700 px-3 py-1 text-xs text-zinc-300"
                          >
                            Cancel
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleSaveEdit(mem.id)}
                            className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-3 py-1 text-xs font-semibold text-white"
                          >
                            <Check className="h-3.5 w-3.5" />
                            Save
                          </button>
                        </div>
                      </div>
                    ) : (
                      <div className="flex items-start justify-between gap-4">
                        <div className="min-w-0 flex-1 space-y-2">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span
                              className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase ${
                                CATEGORY_STYLES[mem.category]
                              }`}
                            >
                              {mem.category}
                            </span>
                            {mem.key && (
                              <span className="inline-flex items-center gap-1 rounded-full bg-zinc-800 px-2 py-0.5 font-mono text-[10px] text-zinc-300">
                                <KeyRound className="h-2.5 w-2.5 text-zinc-400" />
                                {mem.key}
                              </span>
                            )}
                            <span className="rounded-full bg-zinc-800/70 px-2 py-0.5 text-[10px] text-zinc-400">
                              {SOURCE_LABELS[mem.source]}
                            </span>
                            <span className="inline-flex items-center gap-1 rounded-full bg-zinc-800/70 px-2 py-0.5 text-[10px] text-amber-300">
                              <Sparkles className="h-2.5 w-2.5" />
                              {mem.importance}/5
                            </span>
                            <span
                              className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] ${
                                mem.has_embedding
                                  ? "bg-emerald-500/10 text-emerald-400"
                                  : "bg-zinc-800 text-zinc-500"
                              }`}
                              title={
                                mem.has_embedding
                                  ? "Indexed with pgvector embedding"
                                  : "Keyword-only (configure EMBEDDING_PROVIDER API key for vector search)"
                              }
                            >
                              <Database className="h-2.5 w-2.5" />
                              {mem.has_embedding ? "vector" : "keyword"}
                            </span>
                          </div>
                          <p className="text-sm leading-relaxed text-zinc-100">{mem.content}</p>
                        </div>

                        <div className="flex shrink-0 items-center gap-1">
                          <button
                            type="button"
                            onClick={() => startEdit(mem)}
                            className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-100"
                            title="Edit memory"
                          >
                            <Pencil className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleDelete(mem.id)}
                            className="rounded-lg p-1.5 text-zinc-400 hover:bg-red-500/15 hover:text-red-300"
                            title="Delete memory"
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
    </div>
  );
}
