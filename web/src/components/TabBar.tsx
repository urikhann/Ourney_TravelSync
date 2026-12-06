import { NavLink } from "react-router-dom";
import { House, Loader, Map, MessageCircle, Sparkles, User } from "lucide-react";
import { t } from "../i18n";
import { useTripTasks } from "../tripTasks";

/** Bottom tabs inside a trip. NavLink knows which tab is active from the URL. */
export default function TabBar({ tripId }: { tripId: string }) {
  const { tasks, unread } = useTripTasks(tripId);
  const running = new Set([...tasks.values()].filter(task => task.pending).map(task => task.tab));
  const newResults = new Set(unread.map(result => result.tab));
  const tabs = [
    { path: "", label: "Trip", Icon: House },
    { path: "places", label: "Places", Icon: Sparkles },
    { path: "plan", label: "Plan", Icon: Map },
    { path: "chat", label: "Chat", Icon: MessageCircle },
    { path: "preferences", label: "Me", Icon: User },
  ] as const;
  return (
    <nav className="tabbar" aria-label={t("Trip sections")}>
      {tabs.map(({ path, label, Icon }) => {
        const tracked = path === "places" || path === "plan" || path === "chat";
        const pending = tracked && running.has(path);
        const hasNew = tracked && newResults.has(path);
        const description = [t(label), pending && t("Task in progress"), hasNew && t("New results")].filter(Boolean).join(" · ");
        return <NavLink key={path} to={`/trips/${tripId}${path ? `/${path}` : ""}`} end={!path}
          aria-label={description} title={description} className={({ isActive }) => "tab" + (isActive ? " on" : "")}>
          <span className="tab-task-icon">
            {pending ? <Loader size={22} className="spin" aria-hidden="true" /> : <Icon size={22} aria-hidden="true" />}
            {hasNew && <span className="tab-task-dot" aria-hidden="true" />}
          </span>{t(label)}
        </NavLink>;
      })}
    </nav>
  );
}
