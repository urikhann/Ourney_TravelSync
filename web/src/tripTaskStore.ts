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
type Task = { tab: TaskTab; pending: boolean; error?: unknown; noticeId?: number };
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
};

export class TaskFailure extends Error {
  constructor(public detail?: () => string, public draft?: string) {
    super();
  }
}

const empty: Snapshot = { tasks: new Map(), notices: [], unread: [] };
const resultKey = (result: TaskResult) => `${result.tab}:${result.id}`;

export function createTripTaskStore() {
  const scopes = new Map<string, Snapshot>();
  const completed = new Map<string, Set<string>>();
  const listeners = new Set<() => void>();
  let sequence = 0;
  const read = (scope: string) => scopes.get(scope) ?? empty;
  const update = (scope: string, snapshot: Snapshot) => {
    scopes.set(scope, snapshot);
    listeners.forEach((listener) => listener());
  };

  const start = async (scope: string, request: TaskRequest) => {
    const { key, kind, tab, run, isCurrent } = request;
    const before = read(scope);
    const previous = before.tasks.get(key);
    if (!scope || !isCurrent() || previous?.pending) return;
    const id = ++sequence;
    const tasks = new Map(before.tasks).set(key, { tab, pending: true });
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
        notices: [...current.notices, { id, kind, tab: result.tab, result }] });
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
      settled.set(key, { tab, pending: false, error, noticeId: id });
      update(scope, { ...current, tasks: settled,
        notices: [...current.notices, { id, kind, tab, error, retry, draft }] });
    }
  };

  return {
    read,
    start,
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => { listeners.delete(listener); };
    },
    dismiss(scope: string, id: number) {
      const current = read(scope);
      update(scope, { ...current, notices: current.notices.filter(notice => notice.id !== id) });
    },
    markViewed(scope: string, results: readonly TaskResult[]) {
      const current = read(scope);
      const viewed = new Set(results.map(resultKey));
      const unread = current.unread.filter(result => !viewed.has(resultKey(result)));
      if (unread.length !== current.unread.length) update(scope, { ...current, unread });
    },
  };
}
