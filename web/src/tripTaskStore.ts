export type TaskTab = "places" | "plan" | "chat";
export type TaskKind = "recommendations" | "initialPlan" | "alternativePlan" | "agent" | "approval";
export type TaskResult = {
  tab: TaskTab;
  id: number;
  selectionRunId?: number;
};
export type TaskNotice = {
  id: number;
  kind: TaskKind;
  tab: TaskTab;
  result?: TaskResult;
  error?: unknown;
  retry?: () => void;
  draft?: string;
};
type Task = { tab: TaskTab; pending: boolean; error?: unknown; retry?: () => void; noticeId?: number };
type Snapshot = {
  tasks: ReadonlyMap<string, Task>;
  notices: readonly TaskNotice[];
  unread: readonly TaskResult[];
};
type TaskRequest = {
  key: string;
  kind: TaskKind;
  tab: TaskTab;
  run: () => Promise<TaskResult | void>;
  isCurrent: () => boolean;
  isTabActive?: (tab: TaskTab) => boolean;
};

export class TaskFailure extends Error {
  constructor(public detail?: () => string, public draft?: string) {
    super();
  }
}

const empty: Snapshot = { tasks: new Map(), notices: [], unread: [] };
const resultKey = (result: TaskResult) => `${result.tab}:${result.id}`;
const NOTICE_DURATION_MS = 10_000;

export function createTripTaskStore() {
  const scopes = new Map<string, Snapshot>();
  const completed = new Map<string, Set<string>>();
  const listeners = new Set<() => void>();
  const noticeTimers = new Map<number, ReturnType<typeof setTimeout>>();
  let sequence = 0;
  const read = (scope: string) => scopes.get(scope) ?? empty;
  const update = (scope: string, snapshot: Snapshot) => {
    scopes.set(scope, snapshot);
    listeners.forEach((listener) => listener());
  };
  const cancelExpiry = (id: number) => {
    clearTimeout(noticeTimers.get(id));
    noticeTimers.delete(id);
  };
  const dismiss = (scope: string, id: number) => {
    const current = read(scope);
    const notices = current.notices.filter(notice => notice.id !== id);
    if (notices.length === current.notices.length) return;
    cancelExpiry(id);
    update(scope, { ...current, notices });
  };

  const start = async (scope: string, request: TaskRequest) => {
    const { key, kind, tab, run, isCurrent, isTabActive } = request;
    const before = read(scope);
    const previous = before.tasks.get(key);
    if (!scope || !isCurrent() || previous?.pending) return;
    const id = ++sequence;
    const tasks = new Map(before.tasks).set(key, { tab, pending: true });
    if (previous?.noticeId != null) cancelExpiry(previous.noticeId);
    update(scope, { ...before, tasks, notices: before.notices.filter(n => n.id !== previous?.noticeId) });
    try {
      const result = await run();
      const current = read(scope);
      const settled = new Map(current.tasks);
      settled.delete(key);
      const seen = completed.get(scope) ?? new Set<string>();
      if (!isCurrent() || !result || seen.has(resultKey(result))) {
        update(scope, { ...current, tasks: settled });
        return;
      }
      seen.add(resultKey(result));
      completed.set(scope, seen);
      update(scope, { tasks: settled, unread: [...current.unread, result],
        notices: isTabActive?.(result.tab) ? current.notices : [...current.notices, { id, kind, tab: result.tab, result }] });
    } catch (error) {
      const current = read(scope);
      const settled = new Map(current.tasks);
      settled.delete(key);
      if (!isCurrent()) {
        update(scope, { ...current, tasks: settled });
        return;
      }
      const draft = error instanceof TaskFailure ? error.draft : undefined;
      const retry = draft ? undefined : () => { void start(scope, request); };
      const showNotice = !isTabActive?.(tab);
      settled.set(key, { tab, pending: false, error, retry, noticeId: showNotice ? id : undefined });
      update(scope, { ...current, tasks: settled,
        notices: showNotice ? [...current.notices, { id, kind, tab, error, retry, draft }] : current.notices });
    }
  };

  return {
    read,
    start,
    dismiss,
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => { listeners.delete(listener); };
    },
    startNoticeExpiry(scope: string, id: number) {
      if (noticeTimers.has(id) || !read(scope).notices.some(notice => notice.id === id)) return;
      noticeTimers.set(id, setTimeout(() => dismiss(scope, id), NOTICE_DURATION_MS));
    },
    markViewed(scope: string, tab: TaskTab, resultIds: ReadonlySet<number>) {
      const current = read(scope);
      // Places only shows the latest run, so viewing it also clears superseded runs.
      const latestRunId = tab === "places" ? Math.max(...resultIds) : -Infinity;
      const unread = current.unread.filter(result => result.tab !== tab ||
        (!resultIds.has(result.id) && result.id > latestRunId));
      if (unread.length !== current.unread.length) update(scope, { ...current, unread });
    },
  };
}
