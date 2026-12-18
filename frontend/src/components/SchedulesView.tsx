import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CalendarClock,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Loader2,
  MessageSquare,
  Play,
  Plus,
  Power,
  RefreshCw,
  Trash2,
  X,
  XCircle,
} from "lucide-react";
import {
  createSchedule,
  deleteSchedule,
  listScheduleRuns,
  listSchedules,
  triggerScheduleNow,
  updateSchedule,
  type ScheduledJob,
  type ScheduledJobRun,
} from "../lib/api";

interface SchedulesViewProps {
  defaultTimezone: string;
  onOpenConversation: (conversationId: string) => void;
}

const CRON_PRESETS = [
  { label: "Daily 08:00", expr: "0 8 * * *" },
  { label: "Weekdays 09:00", expr: "0 9 * * 1-5" },
  { label: "Hourly", expr: "0 * * * *" },
  { label: "Weekly Mon 08:00", expr: "0 8 * * 1" },
];

function formatDateTime(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export default function SchedulesView({
  defaultTimezone,
  onOpenConversation,
}: SchedulesViewProps) {
  const [schedules, setSchedules] = useState<ScheduledJob[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Create form
  const [name, setName] = useState("");
  const [cronExpr, setCronExpr] = useState("0 8 * * *");
  const [timezone, setTimezone] = useState(defaultTimezone || "UTC");
  const [prompt, setPrompt] = useState("");
  const [creating, setCreating] = useState(false);

  // Run state & logs
  const [runningIds, setRunningIds] = useState<Record<string, boolean>>({});
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [runsByJob, setRunsByJob] = useState<Record<string, ScheduledJobRun[]>>({});
  const [loadingRunsId, setLoadingRunsId] = useState<string | null>(null);

  const loadSchedules = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const items = await listSchedules();
      setSchedules(items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load schedules");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSchedules();
  }, [loadSchedules]);

  const loadRuns = useCallback(async (jobId: string) => {
    setLoadingRunsId(jobId);
    try {
      const runs = await listScheduleRuns(jobId);
      setRunsByJob((prev) => ({ ...prev, [jobId]: runs }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load run history");
    } finally {
      setLoadingRunsId(null);
    }
  }, []);

  const handleToggleExpand = (jobId: string) => {
    if (expandedId === jobId) {
      setExpandedId(null);
      return;
    }
    setExpandedId(jobId);
    void loadRuns(jobId);
  };

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !prompt.trim() || !cronExpr.trim()) return;
    setCreating(true);
    setError(null);
    try {
      const created = await createSchedule({
        name: name.trim(),
        prompt: prompt.trim(),
        cron_expr: cronExpr.trim(),
        timezone: timezone.trim() || "UTC",
        enabled: true,
      });
      setSchedules((prev) => [created, ...prev]);
      setName("");
      setPrompt("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create schedule");
    } finally {
      setCreating(false);
    }
  };

  const handleToggleEnabled = async (job: ScheduledJob) => {
    setError(null);
    try {
      const updated = await updateSchedule(job.id, { enabled: !job.enabled });
      setSchedules((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update schedule");
    }
  };

  const handleRunNow = async (job: ScheduledJob) => {
    setRunningIds((prev) => ({ ...prev, [job.id]: true }));
    setError(null);
    try {
      const run = await triggerScheduleNow(job.id);
      setRunsByJob((prev) => ({
        ...prev,
        [job.id]: [run, ...(prev[job.id] ?? []).filter((r) => r.id !== run.id)],
      }));
      setExpandedId(job.id);
      await loadSchedules();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Manual run failed");
    } finally {
      setRunningIds((prev) => ({ ...prev, [job.id]: false }));
    }
  };

  const handleDelete = async (jobId: string) => {
    setError(null);
    try {
      await deleteSchedule(jobId);
      setSchedules((prev) => prev.filter((s) => s.id !== jobId));
      if (expandedId === jobId) setExpandedId(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete schedule");
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-1 flex-col overflow-hidden">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-800 px-6 py-3.5">
        <div>
          <h1 className="flex items-center gap-2 text-base font-semibold text-zinc-100">
            <Clock className="h-4 w-4 text-indigo-400" />
            Proactive Schedules
          </h1>
          <p className="text-xs text-zinc-400">
            Recurring cron agent runs (daily briefings, digests, task reviews) executed by the
            worker
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadSchedules()}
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

          {/* Create Schedule Form */}
          <form
            onSubmit={(e) => void handleCreate(e)}
            className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-900/50 p-4"
          >
            <div className="grid gap-2.5 sm:grid-cols-3">
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Schedule name (e.g. Morning Briefing)"
                className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 placeholder-zinc-500 outline-none focus:border-indigo-500/60"
              />
              <input
                value={cronExpr}
                onChange={(e) => setCronExpr(e.target.value)}
                placeholder="Cron (5 fields, e.g. 0 8 * * *)"
                className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-100 placeholder-zinc-500 outline-none focus:border-indigo-500/60"
              />
              <input
                value={timezone}
                onChange={(e) => setTimezone(e.target.value)}
                placeholder="Timezone (e.g. UTC)"
                className="rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-100 placeholder-zinc-500 outline-none focus:border-indigo-500/60"
              />
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[11px] text-zinc-500">Presets:</span>
              {CRON_PRESETS.map((preset) => (
                <button
                  key={preset.expr}
                  type="button"
                  onClick={() => setCronExpr(preset.expr)}
                  className="rounded-full border border-zinc-800 bg-zinc-950 px-2.5 py-0.5 text-[11px] text-zinc-400 hover:border-indigo-500/40 hover:text-zinc-200"
                >
                  {preset.label} ({preset.expr})
                </button>
              ))}
            </div>

            <div className="flex gap-2">
              <textarea
                rows={2}
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                placeholder="Agent prompt to execute on schedule (e.g. Review my open tasks, upcoming reminders, and give me a concise morning briefing)..."
                className="flex-1 resize-none rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 placeholder-zinc-500 outline-none focus:border-indigo-500/60"
              />
              <button
                type="submit"
                disabled={creating || !name.trim() || !prompt.trim() || !cronExpr.trim()}
                className="inline-flex h-fit items-center gap-1.5 self-end rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-40"
              >
                <Plus className="h-3.5 w-3.5" />
                Create
              </button>
            </div>
          </form>

          {/* Schedules List */}
          {schedules.length === 0 ? (
            <div className="rounded-xl border border-dashed border-zinc-800 p-10 text-center text-xs text-zinc-500">
              No scheduled tasks yet. Create a recurring briefing above or ask the agent in Chat.
            </div>
          ) : (
            <div className="space-y-3">
              {schedules.map((job) => {
                const isExpanded = expandedId === job.id;
                const isRunning = Boolean(runningIds[job.id]);
                const runs = runsByJob[job.id] ?? [];

                return (
                  <div
                    key={job.id}
                    className="rounded-xl border border-zinc-800 bg-zinc-900/50"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-4 p-4">
                      <div className="min-w-0 flex-1 space-y-1.5">
                        <div className="flex flex-wrap items-center gap-2">
                          <button
                            type="button"
                            onClick={() => handleToggleExpand(job.id)}
                            className="inline-flex items-center gap-1.5 text-sm font-semibold text-zinc-100 hover:text-indigo-300"
                          >
                            {isExpanded ? (
                              <ChevronDown className="h-4 w-4 text-zinc-400" />
                            ) : (
                              <ChevronRight className="h-4 w-4 text-zinc-400" />
                            )}
                            {job.name}
                          </button>
                          <span className="rounded-full bg-zinc-800 px-2 py-0.5 font-mono text-[10px] text-zinc-300">
                            {job.cron_expr} · {job.timezone}
                          </span>
                          <span
                            className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${
                              job.enabled
                                ? "bg-emerald-500/15 text-emerald-400"
                                : "bg-zinc-800 text-zinc-500"
                            }`}
                          >
                            {job.enabled ? "enabled" : "paused"}
                          </span>
                        </div>

                        <p className="text-xs text-zinc-400">{job.prompt}</p>

                        <div className="flex flex-wrap gap-4 pt-1 text-[11px] text-zinc-500">
                          <span className="inline-flex items-center gap-1">
                            <CalendarClock className="h-3 w-3" />
                            Next: <strong className="text-zinc-300">{formatDateTime(job.next_run_at)}</strong>
                          </span>
                          <span>
                            Last: <strong className="text-zinc-300">{formatDateTime(job.last_run_at)}</strong>
                          </span>
                        </div>
                      </div>

                      <div className="flex shrink-0 items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => void handleRunNow(job)}
                          disabled={isRunning}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-2.5 py-1.5 text-xs font-medium text-indigo-300 hover:bg-indigo-500/25 disabled:opacity-50"
                        >
                          {isRunning ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <Play className="h-3.5 w-3.5" />
                          )}
                          Run now
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleToggleEnabled(job)}
                          className={`rounded-lg border p-1.5 ${
                            job.enabled
                              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-400 hover:bg-emerald-500/20"
                              : "border-zinc-800 bg-zinc-950 text-zinc-500 hover:text-zinc-200"
                          }`}
                          title={job.enabled ? "Pause schedule" : "Enable schedule"}
                        >
                          <Power className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleDelete(job.id)}
                          className="rounded-lg p-1.5 text-zinc-400 hover:bg-red-500/15 hover:text-red-300"
                          title="Delete schedule"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>

                    {/* Run History Drawer */}
                    {isExpanded && (
                      <div className="border-t border-zinc-800 bg-zinc-950/60 px-4 py-3">
                        <div className="mb-2 flex items-center justify-between text-[11px] font-medium text-zinc-400">
                          <span>Run History</span>
                          {loadingRunsId === job.id && (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          )}
                        </div>
                        {runs.length === 0 ? (
                          <p className="text-xs text-zinc-500">
                            No runs yet. Click "Run now" to test this schedule immediately.
                          </p>
                        ) : (
                          <div className="space-y-2">
                            {runs.map((run) => (
                              <div
                                key={run.id}
                                className="flex items-start justify-between gap-3 rounded-lg border border-zinc-800/80 bg-zinc-900/60 p-2.5 text-xs"
                              >
                                <div className="min-w-0 flex-1 space-y-1">
                                  <div className="flex items-center gap-2">
                                    {run.status === "succeeded" ? (
                                      <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
                                    ) : run.status === "failed" ? (
                                      <XCircle className="h-3.5 w-3.5 text-red-400" />
                                    ) : (
                                      <Loader2 className="h-3.5 w-3.5 animate-spin text-amber-400" />
                                    )}
                                    <span className="font-medium capitalize text-zinc-200">
                                      {run.status}
                                    </span>
                                    <span className="text-[11px] text-zinc-500">
                                      {formatDateTime(run.started_at)}
                                    </span>
                                  </div>
                                  {run.summary && (
                                    <p className="line-clamp-2 text-zinc-400">{run.summary}</p>
                                  )}
                                  {run.error && (
                                    <p className="text-red-300">{run.error}</p>
                                  )}
                                </div>
                                {run.conversation_id && (
                                  <button
                                    type="button"
                                    onClick={() => onOpenConversation(run.conversation_id!)}
                                    className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1 text-[11px] text-indigo-300 hover:border-indigo-500/50 hover:bg-zinc-900"
                                  >
                                    <MessageSquare className="h-3 w-3" />
                                    Open Thread
                                  </button>
                                )}
                              </div>
                            ))}
                          </div>
                        )}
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
