import { useCallback, useEffect, useSyncExternalStore } from "react";
import { useMe } from "./auth";
import { api, getToken } from "./api";
import { useQueryClient } from "@tanstack/react-query";
import type { Recommendations } from "./types";
import { createTripTaskStore, TaskKind, TaskResult, TaskTab } from "./tripTaskStore";

// Module lifetime keeps tasks alive across tab routes and language changes.
const store = createTripTaskStore();

export function useTripTasks(tripId: string) {
  const userId = useMe().data?.id;
  const token = getToken();
  const scope = userId && token && tripId ? JSON.stringify([userId, token, tripId]) : "";
  const snapshot = useSyncExternalStore(store.subscribe, () => store.read(scope));
  const markViewed = useCallback((results: readonly TaskResult[]) => store.markViewed(scope, results), [scope]);
  const startNoticeExpiry = useCallback((id: number) => store.startNoticeExpiry(scope, id), [scope]);
  return {
    ...snapshot,
    start(key: string, kind: TaskKind, tab: TaskTab, run: (isCurrent: () => boolean) => Promise<TaskResult | void>) {
      const isCurrent = () => !!token && getToken() === token;
      void store.start(scope, { key, kind, tab, isCurrent, run: () => run(isCurrent) });
    },
    dismiss: (noticeId: number) => store.dismiss(scope, noticeId),
    markViewed,
    startNoticeExpiry,
  };
}

export function useGenerateRecommendations(tripId: string) {
  const qc = useQueryClient();
  const tasks = useTripTasks(tripId);
  const task = tasks.tasks.get("recommendations");
  return {
    isPending: !!task?.pending,
    error: task?.error,
    run: () => tasks.start("recommendations", "recommendations", "places", async (isCurrent) => {
      const recs = await api.post<Recommendations>(`/trips/${tripId}/recommendations`, { method: "gfar" });
      if (!isCurrent()) return;
      await qc.cancelQueries({ queryKey: ["recs", tripId] });
      if (!isCurrent()) return;
      qc.setQueryData(["recs", tripId], recs);
      void qc.invalidateQueries({ queryKey: ["plans", tripId] });
      return { tab: "places", id: recs.run_id };
    }),
  };
}

export function useViewedTaskResults(tripId: string, tab: TaskTab, resultIds: ReadonlySet<number>) {
  const { unread, markViewed } = useTripTasks(tripId);
  useEffect(() => {
    const view = () => {
      if (document.visibilityState === "visible") {
        markViewed(unread.filter(result => result.tab === tab && resultIds.has(result.id)));
      }
    };
    view();
    document.addEventListener("visibilitychange", view);
    return () => document.removeEventListener("visibilitychange", view);
  }, [markViewed, unread, tab, resultIds]);
}
