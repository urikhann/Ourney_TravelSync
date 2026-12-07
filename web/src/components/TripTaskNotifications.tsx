import { useEffect } from "react";
import { Link, useLocation, useMatch } from "react-router-dom";
import { CircleAlert, CircleCheck, X } from "lucide-react";
import { message } from "../api";
import { t } from "../i18n";
import { TaskFailure, TaskNotice } from "../tripTaskStore";
import { useTripTasks } from "../tripTasks";

export default function TripTaskNotifications() {
  const tripId = useMatch("/trips/:id/*")?.params.id ?? "";
  const activeTab = useMatch("/trips/:id/:tab")?.params.tab;
  const { notices, dismiss, startNoticeExpiry } = useTripTasks(tripId);
  useEffect(() => {
    notices.forEach(notice => {
      if (notice.tab === activeTab) dismiss(notice.id);
      else startNoticeExpiry(notice.id);
    });
  }, [activeTab, dismiss, notices, startNoticeExpiry]);
  const visible = notices.filter(notice => notice.tab !== activeTab);
  if (!visible.length) return null;
  return <aside className="task-notices" aria-label={t("Trip task notification")}>
    {visible.reverse().map(notice => <Notification key={notice.id} tripId={tripId} notice={notice}
      dismiss={() => dismiss(notice.id)} />)}
  </aside>;
}

function Notification({ tripId, notice, dismiss }: { tripId: string; notice: TaskNotice; dismiss: () => void }) {
  const location = useLocation();
  const tripPath = `/trips/${tripId}`;
  const to = `${tripPath}/${notice.tab}`;
  const failed = !notice.result;
  const success = {
    recommendations: t("Group recommendations are ready."),
    initialPlan: t("Your itinerary is ready."),
    alternativePlan: t("An alternative itinerary is ready."),
    agent: t("TravelSync has replied."),
    approval: t("The updated itinerary is ready."),
  };
  const failure = {
    recommendations: t("Could not generate group recommendations."),
    initialPlan: t("Could not generate your itinerary."),
    alternativePlan: t("Could not generate an alternative itinerary."),
    agent: t("TravelSync could not complete your request."),
    approval: t("Could not apply the itinerary change."),
  };
  const title = (failed ? failure : success)[notice.kind];
  const detail = notice.error instanceof TaskFailure ? notice.error.detail?.() : failed ? message(notice.error) : undefined;
  const Icon = failed ? CircleAlert : CircleCheck;
  const openLabel = { places: t("Open Places"), plan: t("Open itinerary"), chat: t("View in chat") }[notice.tab];
  const draft = notice.draft ? { taskDraft: notice.draft } : null;
  const state = notice.result?.tab === "plan" ? { taskPlan: notice.result.id }
    : notice.result?.tab === "chat" ? { taskMessage: notice.result.id } : location.pathname === to ? location.state : null;
  return <div className="toast task-notice">
    <Icon size={20} className={failed ? "task-failed" : "task-complete"} aria-hidden="true" />
    <div className="grow">
      <div role={failed ? "alert" : "status"}>
        {title}
        {detail && <div className="task-notice-detail">{detail}</div>}
      </div>
      <div className="task-notice-actions">
        <Link to={to} state={state} onClick={dismiss}>{openLabel}</Link>
        {notice.retry && <button type="button" onClick={notice.retry}>{t("Retry task")}</button>}
        {draft && <Link to={`${tripPath}/chat`} state={draft} onClick={dismiss}>{t("Retry in chat")}</Link>}
      </div>
    </div>
    <button type="button" className="task-notice-dismiss" aria-label={t("Dismiss notification")} onClick={dismiss}><X size={18} /></button>
  </div>;
}
