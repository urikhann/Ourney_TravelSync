// Trip chat: the group talks here, and TravelSync (the AI agent) answers when someone asks it.
// Only messages that start with "@TravelSync" (short: "@ai" or "@ts") or come from a quick-action chip go to the AI.
// Tapping the @ button (or typing "@ai ") turns on "ask TravelSync" mode: a pill shows in the box and the
// message is sent as "@TravelSync …". Backspace on an empty box turns it off again.
// The screen polls every few seconds; the backend keeps the history (GET/POST /trips/{id}/chat).
import { FormEvent, KeyboardEvent, useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import ReactMarkdown from "react-markdown";
import { QueryClient, useIsMutating, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AtSign, Check, CloudRain, Footprints, Lightbulb, SendHorizontal, Sparkles, AlertTriangle, X } from "lucide-react";
import { api, ApiError, message } from "../api";
import { useMe } from "../auth";
import type { AgentProposal, ChatMessage, ChatPage, Place, ProposalStatus, Trip } from "../types";
import { ErrorBox, Loading } from "../ui";
import TopBar from "../components/TopBar";
import TabBar from "../components/TabBar";
import PlaceSheet from "../components/PlaceSheet";
import ProposalDetails from "../components/ProposalDetails";
import { Avatar } from "../components/Avatar";
import { lang, locale, systemText, t as tr } from "../i18n";
import { placeLabel } from "../poiText";
import { TaskFailure } from "../tripTaskStore";
import { useTripTasks, useViewedTaskResults } from "../tripTasks";
import "./chat.css";

const AGENT = "TravelSync";
const MENTION = /^\s*@(travelsync|ai|ts)(\s|$)/i;
const QUICK = [
  { Icon: CloudRain, label: "It's raining", text: "It's raining — please replan today's whole day to minimize outdoor activities." },
  { Icon: Footprints, label: "Less walking", text: "We're tired — please replan today's whole day to minimize walking." },
  { Icon: Lightbulb, label: "Why this plan?", text: "Why were these places picked for our group?" },
];
const time = (iso: string) => new Date(iso).toLocaleTimeString(locale(), { hour: "2-digit", minute: "2-digit" });
type AgentInput = { text: string; trigger: "MENTION" | "QUICK_ACTION"; reply_to?: number };
type ChatResponse = { messages: ChatMessage[] };
const chatKey = (tripId: string) => ["chat", tripId];
const chatPath = (tripId: string) => `/trips/${tripId}/chat`;
const normalizeMention = (text: string) => text.trim().replace(MENTION, `@${AGENT}$2`);

function originalRequest(messages: readonly ChatMessage[], replyTo: number | null | undefined) {
  // Follow the conversation back past date selections and one-use confirmations.
  let source = messages.find(m => m.id === replyTo);
  let request: string | undefined;
  while (source) {
    if (source.kind === "user") request = source.text;
    const parentId = source.reply_to;
    if (parentId == null || parentId >= source.id) break;
    source = messages.find(m => m.id === parentId);
  }
  return request;
}

async function updateChat(qc: QueryClient, tripId: string, messages: ChatMessage[], isCurrent: () => boolean) {
  if (!isCurrent()) return;
  await qc.cancelQueries({ queryKey: chatKey(tripId) });
  if (!isCurrent()) return;
  if (messages.length) {
    qc.setQueryData<ChatPage>(chatKey(tripId), old => {
      const merged = new Map((old?.messages ?? []).map(m => [m.id, m]));
      messages.forEach(m => merged.set(m.id, m));
      return { agent_name: old?.agent_name ?? AGENT, messages: [...merged.values()].sort((a, b) => a.id - b.id).slice(-200) };
    });
  }
  void qc.invalidateQueries({ queryKey: chatKey(tripId) });
}

function useAgentTask(tripId: string) {
  const qc = useQueryClient();
  const tasks = useTripTasks(tripId);
  const me = useMe().data?.id;
  const task = tasks.tasks.get("agent");
  return {
    pending: !!task?.pending,
    error: task?.error,
    retry: task?.retry,
    run(input: AgentInput, notify = true) {
      if (qc.isMutating({ mutationKey: ["chat-send", tripId] })) return;
      const messages = qc.getQueryData<ChatPage>(chatKey(tripId))?.messages ?? [];
      const draft = originalRequest(messages, input.reply_to);
      let after = messages[messages.length - 1]?.id ?? 0;
      let checkSaved = false;
      tasks.start("agent", "agent", "chat", async (isCurrent) => {
        let replies: ChatMessage[] = [];
        try {
          if (checkSaved) {
            const latest = await api.get<ChatPage>(`${chatPath(tripId)}?after=${after}`);
            if (!isCurrent()) return;
            const saved = latest.messages.find(m => m.kind === "user" && m.author?.id === me &&
              m.text === normalizeMention(input.text) && m.reply_to === (input.reply_to ?? null));
            if (saved) {
              replies = latest.messages.filter(m => m.id === saved.id || m.reply_to === saved.id);
              if (!replies.some(m => m.kind === "agent")) {
                throw new TaskFailure(() => tr("Your request was saved. Retry to check for its reply."));
              }
            }
          }
          if (!replies.length) {
            const response = await api.post<ChatResponse>(chatPath(tripId), { ...input, language: lang() });
            replies = response.messages;
          }
        } catch (error) {
          if (!(error instanceof ApiError) || !error.status || error.status >= 500) checkSaved = true;
          await updateChat(qc, tripId, replies, isCurrent);
          throw error;
        }
        await updateChat(qc, tripId, replies, isCurrent);
        if (!isCurrent()) return;
        const reply = replies.find(m => m.kind === "agent");
        if (reply?.agent?.state === "FAILED" || reply?.agent?.state === "CANCELLED") {
          after = Math.max(after, ...replies.map(m => m.id));
          checkSaved = false;
          throw new TaskFailure(() => agentText(reply), draft);
        }
        if (reply && notify) return { tab: "chat", id: reply.id };
      });
    },
  };
}

export default function Chat() {
  const { id = "" } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const agent = useAgentTask(id);
  const agentDraft = agent.error instanceof TaskFailure ? agent.error.draft : undefined;
  const activeSends = useIsMutating({ mutationKey: ["chat-send", id] });
  const trip = useQuery({ queryKey: ["trip", id], queryFn: () => api.get<Trip>(`/trips/${id}`) });
  const chat = useQuery({
    queryKey: ["chat", id], queryFn: () => api.get<ChatPage>(`/trips/${id}/chat`),
    refetchInterval: 3000, // simple polling; WebSockets can replace this later without changing the screen
  });
  const [text, setText] = useState("");
  const [askAI, setAskAI] = useState(false);  // "ask TravelSync" mode (pill in the box)
  const inputRef = useRef<HTMLInputElement>(null);
  const submitting = useRef(false); // closes the gap before React renders pending state
  const [pending, setPending] = useState<{ text: string; afterId: number } | null>(null);
  const bottom = useRef<HTMLDivElement>(null);

  const send = useMutation({
    mutationKey: ["chat-send", id],
    mutationFn: (body: string) => api.post<ChatResponse>(chatPath(id), { text: body, language: lang() }),
    onSettled: async () => {
      try {
        await qc.invalidateQueries({ queryKey: ["chat", id] });
      } finally {
        submitting.current = false;
      }
    },
  });
  const busy = send.isPending || activeSends > 0 || agent.pending;

  const msgs = chat.data?.messages ?? [];
  useViewedTaskResults(id, "chat", new Set(chat.isError ? [] : msgs.map(m => m.id)));
  useEffect(() => { bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [msgs.length, pending]);
  useEffect(() => { if (!agent.pending) setPending(null); }, [agent.pending]);
  const taskState = location.state as { taskDraft?: string; taskMessage?: number } | null;
  useEffect(() => {
    if (taskState?.taskDraft) {
      setText(taskState.taskDraft.replace(MENTION, ""));
      setAskAI(true);
      navigate(location.pathname, { replace: true, state: null });
      inputRef.current?.focus();
    } else if (taskState?.taskMessage && chat.data) {
      document.getElementById(`chat-message-${taskState.taskMessage}`)?.scrollIntoView({ block: "center" });
      navigate(location.pathname, { replace: true, state: null });
    }
  }, [taskState, chat.data, navigate, location.pathname]);

  const me = useMe().data?.id ?? trip.data?.members.find((m) => m.is_me)?.user_id;
  // Polling can receive the saved question while the agent is still replying.
  const pendingSaved = pending && me && msgs.some((m) =>
    m.id > pending.afterId && m.kind === "user" && m.author?.id === me && m.text === pending.text);
  const colorIndex = useMemo(() => Object.fromEntries((trip.data?.members ?? []).map((m, i) => [m.user_id, i])), [trip.data]);

  const sendAgent = (input: AgentInput) => {
    if (busy || submitting.current) return;
    setPending({ text: normalizeMention(input.text), afterId: msgs[msgs.length - 1]?.id ?? 0 });
    agent.run(input);
  };
  const submit = (e?: FormEvent) => {
    e?.preventDefault();
    const t = text.trim();
    if (!t || busy || submitting.current) return;
    const toAI = askAI || MENTION.test(t);
    const body = askAI ? `@${AGENT} ${t}` : t;
    const draft = { text, askAI };
    const afterId = msgs[msgs.length - 1]?.id ?? 0;
    setText("");
    setAskAI(false);
    if (toAI) {
      sendAgent({ text: body, trigger: "MENTION" });
      return;
    }
    submitting.current = true;
    send.mutate(body, { onError: () => {
      // A lost response can follow a successful save. Restore only an unsaved
      // draft, after onSettled has refreshed chat, rather than inviting a resend.
      const saved = qc.getQueryData<ChatPage>(["chat", id])?.messages.some(m =>
        m.id > afterId && m.kind === "user" && m.author?.id === me && m.text === body);
      if (!saved) { setText(draft.text); setAskAI(draft.askAI); }
    } });
  };
  const ask = (q: string) => sendAgent({ text: `@${AGENT} ${tr(q)}`, trigger: "QUICK_ACTION" });
  const chooseDate = (questionId: number, date: string) =>
    sendAgent({ text: `@${AGENT} ${date}`, trigger: "QUICK_ACTION", reply_to: questionId });
  const mention = () => { setAskAI((on) => !on); inputRef.current?.focus(); };
  const type = (v: string) => {
    const m = v.match(MENTION);
    if (m && !askAI) { setAskAI(true); setText(v.slice(m[0].length)); return; }  // "@ai " becomes the pill
    setText(v);
  };
  const keys = (e: KeyboardEvent<HTMLInputElement>) => { if (e.key === "Backspace" && askAI && !text) setAskAI(false); };
  const asking = askAI || MENTION.test(text);
  const suggest = !askAI && /^@\w{0,9}$/i.test(text) && !MENTION.test(text);  // typed "@": offer TravelSync

  return (
    <>
      <TopBar title={trip.data ? trip.data.name : tr("Trip chat")} back={`/trips/${id}`} />
      <main className="content chat">
        {chat.isLoading ? <Loading /> : chat.isError ? <ErrorBox error={message(chat.error)} /> : (
          <div className="chat-list">
            <AgentIntro />
            {msgs.map((m, i) => {
              const prev = msgs[i - 1];
              const grouped = prev && prev.kind === m.kind && prev.author?.id === m.author?.id;
              return m.kind === "agent"
                ? <AgentBubble key={m.id} m={m} tripId={id} busy={busy}
                    chooseDate={m.agent?.date_selection?.authorized_user_id === me ? chooseDate : undefined} />
                : <UserBubble key={m.id} m={m} mine={m.author?.id === me} grouped={!!grouped} color={colorIndex[m.author?.id ?? ""] ?? 0} />;
            })}
            {pending && (
              <>
                {!pendingSaved && <UserBubble mine grouped={false} color={0}
                  m={{ id: -1, kind: "user", text: pending.text, reply_to: null, created_at: new Date().toISOString(), author: { id: me ?? null, name: "" }, agent: null }} />}
                <Thinking question={pending.text} />
              </>
            )}
            <div ref={bottom} className="chat-end" />
          </div>
        )}
      </main>

      <div className="chat-dock">
        <div className="chat-quick" role="group" aria-label={tr("Ask {name}", { name: AGENT })}>
          {QUICK.map(({ Icon, label, text: q }) => (
            <button key={label} type="button" className="chat-chip" disabled={busy} onClick={() => ask(q)}>
              <Icon size={14} /> {tr(label)}
            </button>
          ))}
        </div>
        {suggest && !busy && (
          <button type="button" className="chat-suggest" onClick={() => { setText(""); setAskAI(true); inputRef.current?.focus(); }}>
            <span className="agent-av"><Sparkles size={13} /></span><b>@ai</b> <span className="muted">{tr("Ask {name}", { name: AGENT })}</span>
          </button>
        )}
        <ErrorBox error={send.error ? message(send.error) : null} />
        {!!agent.error && <div>
          <ErrorBox error={agent.error instanceof TaskFailure
            ? agent.error.detail?.() || tr("TravelSync could not complete your request.")
            : message(agent.error)} />
          {agent.retry && <button type="button" className="chip white" onClick={agent.retry}>{tr("Retry task")}</button>}
          {agentDraft && (
            <button type="button" className="chip white" onClick={() => {
              setText(agentDraft.replace(MENTION, ""));
              setAskAI(true);
              inputRef.current?.focus();
            }}>{tr("Retry in chat")}</button>
          )}
        </div>}
        <form className={"chat-input" + (asking ? " asking" : "")} onSubmit={submit} aria-busy={busy}>
          <button type="button" className={"chat-at" + (askAI ? " on" : "")} aria-pressed={askAI}
            disabled={busy}
            aria-label={tr("Ask {name}", { name: AGENT })} title={tr("Ask {name}", { name: AGENT })} onClick={mention}>
            <AtSign size={17} />
          </button>
          {askAI && <button type="button" className="mention-pill" disabled={busy} onClick={() => setAskAI(false)} aria-label={tr("Stop asking {name}", { name: AGENT })}>
            <Sparkles size={12} /> {AGENT} <X size={12} /></button>}
          <input ref={inputRef} value={text} maxLength={4000} onChange={(e) => type(e.target.value)} onKeyDown={keys}
            disabled={busy}
            placeholder={busy ? tr("Waiting for the reply…") : askAI ? tr("Ask anything about the trip…") : tr("Message the group")} aria-label={tr("Message")} />
          <button className="chat-send" type="submit" aria-label={tr("Send")} disabled={!text.trim() || busy}>
            <SendHorizontal size={17} />
          </button>
        </form>
        <div className="chat-hint">{busy ? tr("Please wait for the reply.") : asking
          ? <><Sparkles size={12} /> {tr("{name} will read this message and the last few before it.", { name: AGENT })}</>
          : <><AtSign size={12} /> {tr("Tap @ or start with @ai to ask {name}. Other messages stay between you.", { name: AGENT })}</>}</div>
      </div>
      <TabBar tripId={id} />
    </>
  );
}

function AgentIntro() {
  return (
    <div className="chat-intro">
      <span className="agent-av lg"><Sparkles size={20} /></span>
      <div className="b">{tr("Plan together here")}</div>
      <p className="muted small">{tr("Chat with your group. Tap @ (or type @ai) or a chip below to ask the AI. Normal messages stay between you.")}</p>
    </div>
  );
}

function UserBubble({ m, mine, grouped, color }: { m: ChatMessage; mine: boolean; grouped: boolean; color: number }) {
  const parts = m.text.match(MENTION);
  const body = parts ? m.text.slice(parts[0].length) : m.text;
  return (
    <div className={"msg" + (mine ? " mine" : "") + (grouped ? " grouped" : "")}>
      {!mine && <span className="msg-av">{!grouped && <Avatar name={m.author?.name ?? "?"} i={color} size={28} />}</span>}
      <div className="msg-col">
        {!mine && !grouped && <div className="msg-name">{m.author?.name}</div>}
        <div className="bubble">{parts && <span className="mention">@{AGENT}</span>}{parts ? " " : ""}{body}</div>
        <div className="msg-time">{time(m.created_at)}</div>
      </div>
    </div>
  );
}

function AgentBubble({ m, tripId, busy, chooseDate }: {
  m: ChatMessage; tripId: string; busy: boolean; chooseDate?: (questionId: number, date: string) => void;
}) {
  const a = m.agent;
  const failed = a?.state === "FAILED";
  const proposal = a?.proposal;
  const stopChange = proposal && typeof proposal === "object" && "date" in proposal &&
    typeof proposal.date === "string" && Array.isArray(proposal.remove_item_ids) && Array.isArray(proposal.add)
    ? proposal : null;
  return (
    <div id={`chat-message-${m.id}`} className="msg agent">
      <span className="msg-av"><span className="agent-av"><Sparkles size={15} /></span></span>
      <div className="msg-col">
        <div className="msg-name">{AGENT} <span className="ai-tag">AI</span></div>
        <div className={"bubble" + (failed ? " failed" : "")}>
          <div className="agent-markdown"><ReactMarkdown skipHtml>{agentText(m) || tr("{name} can't answer right now. Please try again in a moment.", { name: AGENT })}</ReactMarkdown></div>
          {a?.date_selection?.status === "PENDING" && chooseDate && (
            <div className="chat-date-choices" role="group" aria-label={tr("Choose a date")}>
              {a.date_selection.dates.map((date, i) => <button key={date} type="button" className="chat-chip"
                disabled={busy} onClick={() => chooseDate(m.id, date)}>{tr("Day {n}", { n: i + 1 })} · {date}</button>)}
            </div>
          )}
          {a?.state === "NEEDS_CLARIFICATION" && !a.date_selection && <div className="agent-note">{tr("Reply with @ai to answer.")}</div>}
          {failed && a?.error && <div className="agent-note">{tr("Error: {code}", { code: a.error })}</div>}
        </div>
        {!!a?.tool_calls.length && (
          <div className="tools">
            {a.tool_calls.map((t, i) => <span key={i} className="tool">{["gemini_error", "provider_error"].includes(t.name) ? <AlertTriangle size={12} /> : <Check size={12} />} {toolText(t)}</span>)}
          </div>
        )}
        {stopChange && <ProposalCard m={m} proposal={stopChange} tripId={tripId} />}
        {a?.pending_action?.status === "PENDING" && <ConfirmationCard m={m} tripId={tripId} />}
        <div className="msg-time">{time(m.created_at)}</div>
      </div>
    </div>
  );
}

/** Group-vote result notes are written by the server in English; show them in the reader's language. */
function agentText(m: ChatMessage): string {
  const r = m.agent?.result;
  if (m.agent?.event !== "proposal_result" || !r || r.approve == null)
    return m.agent?.reply_localized?.[lang()] ?? systemText(m.text);
  if (r.status === "APPLIED") {
    if (m.agent?.action_type && m.agent.action_type !== "replace_poi")
      return tr("The group approved, so I updated the plan with the validated changes for the requested scope. Check the Plan tab.");
    const when = r.start ? tr(" at {time}", { time: r.start }) : "";
    return tr("✅ {a} of {n} approved, so I updated the plan: {names} is now on {date}{when}.", {
      a: r.approve, n: r.members ?? 0, names: (r.added ?? []).join(", "), date: r.date ?? "", when }) + " "
      + (r.mode === "keep" ? tr("The other stops stay, though their times may shift a little to fit the new travel times.")
        : tr("To fit it in, I rebuilt the day, so some other stops changed too.")) + " " + tr("Check the Plan tab.");
  }
  if (r.status === "REJECTED") return tr("The group rejected this suggestion, so the plan stays the same.");
  if (r.status === "STALE") return tr("This suggestion is out of date because the plan changed. Ask me again for a new one.");
  if (m.text) return systemText(m.text);
  return tr("The group approved, but I couldn't fit this change into a valid plan ({reason}). The plan is unchanged.", { reason: r.reason ?? "" });
}

function ConfirmationCard({ m, tripId }: { m: ChatMessage; tripId: string }) {
  const activeSends = useIsMutating({ mutationKey: ["chat-send", tripId] });
  const me = useMe();
  const agent = useAgentTask(tripId);
  if (me.data?.id !== m.agent?.pending_action?.authorized_user_id) return null;
  const respond = (yes: boolean) => agent.run({
    text: `@TravelSync ${tr(yes ? "Yes" : "No")}`, trigger: "MENTION", reply_to: m.id,
  }, yes);
  return <div className="proposal-actions">
    <button className="btn sm" disabled={agent.pending || activeSends > 0} onClick={() => respond(true)}>{tr(
      m.agent?.action_type === "set_place_lock" ? "Confirm lock change" :
      m.agent?.action_type === "set_visit_duration" ? "Confirm duration change" : "Confirm search or replanning")}</button>
    <button className="btn ghost sm" disabled={agent.pending || activeSends > 0} onClick={() => respond(false)}>{tr("Cancel")}</button>
  </div>;
}

function toolText(tc: { name: string; summary: string }): string {
  const vote = tc.summary.match(/^Group vote: (\d+) approve, (\d+) reject$/);
  if (vote) return tr("Group vote: {a} approve, {r} reject", { a: vote[1], r: vote[2] });
  const backup = tc.summary.match(/^Used (.+) \((.+) was busy\)$/);
  if (backup) return tr("Used {model} ({primary} was busy)", { model: backup[1], primary: backup[2] });
  if (["gemini_error", "provider_error"].includes(tc.name)) return tr("AI service notice: {detail}", { detail: tc.summary });
  return tr(tc.summary || tc.name);
}

const CLOSED: Record<Exclude<ProposalStatus, "PENDING">, string> = {
  APPLYING: "Approved — updating the plan…",
  APPLIED: "Approved — the plan was updated.",
  REJECTED: "Rejected by the group — the plan stays the same.",
  FAILED: "Approved, but it didn't fit into a valid plan. The plan is unchanged.",
  STALE: "Out of date — the plan changed after this suggestion.",
};

/** A suggested change to the plan. It only changes the plan after a majority of the group approves (issue #19). */
function ProposalCard({ m, proposal: p, tripId }: { m: ChatMessage; proposal: AgentProposal; tripId: string }) {
  const a = m.agent!;
  const v = a.votes;
  const status: ProposalStatus = a.proposal_status ?? "STALE";
  const qc = useQueryClient();
  const tasks = useTripTasks(tripId);
  const key = `proposal-${m.id}`;
  const vote = tasks.tasks.get(key);
  const cast = (approve: boolean) => tasks.start(key, "approval", "chat", async (isCurrent) => {
    let response: ChatResponse | undefined;
    const draft = originalRequest(qc.getQueryData<ChatPage>(chatKey(tripId))?.messages ?? [], m.reply_to);
    try {
      response = await api.post<ChatResponse>(`${chatPath(tripId)}/${m.id}/vote`, { approve });
    } catch (error) {
      if (error instanceof ApiError && error.code === "proposal_closed" && draft) {
        throw new TaskFailure(() => message(error), draft);
      }
      throw error;
    } finally {
      await updateChat(qc, tripId, response?.messages ?? [], isCurrent);
      if (isCurrent()) void qc.invalidateQueries({ queryKey: ["plans", tripId] });
    }
    const proposal = response.messages.find(msg => msg.id === m.id)?.agent;
    const note = response.messages.find(msg => msg.agent?.event === "proposal_result");
    if (proposal?.proposal_status === "FAILED" || proposal?.proposal_status === "STALE") {
      throw new TaskFailure(note ? () => agentText(note) : undefined, draft);
    }
    const runId = proposal?.result?.plan_run_id;
    if (proposal?.proposal_status === "APPLIED" && runId != null) return { tab: "plan", id: runId };
  });
  const removed = a.removed ?? [];
  const scopeLabels: Record<string, string> = { replace_poi: "Replace an activity", remove_poi: "Remove an activity", add_poi: "Add an activity",
    edit_batch: "Multiple itinerary changes",
    set_visit_duration: "Change visit duration", set_place_lock: "Change place lock",
    replan_day: "Replan one date", replan_unlocked: "Replan unlocked activities", replan_all: "Replan the whole trip" };
  const multipleDates = (a.affected_dates?.length ?? 0) > 1;
  return (
    <div className={"proposal " + status.toLowerCase()}>
      <div className="eyebrow" style={{ color: "var(--purple)" }}>{tr("Suggested change · {date}", { date: p.date })}</div>
      {a.action_type && <div className="small muted">{tr(scopeLabels[a.action_type] ?? "Suggested change")} · {(a.affected_dates ?? [p.date]).join(", ")}</div>}
      {a.proposal_details ? <ProposalDetails details={a.proposal_details} /> : <>
      <div className="muted tiny">{tr("Detailed snapshot unavailable for this older proposal.")}</div>
      {removed.map((r, index) => <AddedStop key={r.poi_id} poiId={r.poi_id} start={r.start}
        date={p.remove_item_ids[index]?.split("@")[0] ?? p.date} version={a.dataset_version ?? undefined} removed showDate={multipleDates} fallbackName={r.name} />)}
      {!removed.length && p.remove_item_ids.length > 0 &&
        <div className="small muted">{p.remove_item_ids.length > 1 ? tr("Remove {n} stops", { n: p.remove_item_ids.length }) : tr("Remove 1 stop")}</div>}
      {p.add.map((x) => <div key={x.poi_id + x.start}>{multipleDates && <span className="tiny muted">{x.date ?? p.date}</span>}<AddedStop poiId={x.poi_id} start={x.start} date={x.date ?? p.date} version={a.dataset_version ?? undefined} /></div>)}
      </>}
      {a.validation_status === "PASSED" && <div className="tiny muted">{tr("Schedule validated before voting")}</div>}
      {!a.proposal_details && a.affected_activities?.map((x) => <div key={x.date + x.poi_id} className="small muted">
        {tr("Time adjustment")}: {x.date} <AddedStop poiId={x.poi_id} date={x.date} version={a.dataset_version ?? undefined}
          start={`${Math.floor(x.start_min / 60).toString().padStart(2, "0")}:${(x.start_min % 60).toString().padStart(2, "0")}`} />
      </div>)}
      {status === "PENDING" ? (
        <>
          <div className="proposal-actions">
            <button className={"btn sm" + (v?.mine === true ? " green" : "")} disabled={vote?.pending}
              aria-pressed={v?.mine === true} onClick={() => cast(true)}><Check size={15} /> {tr("Approve")}</button>
            <button className={"btn ghost sm" + (v?.mine === false ? " picked" : "")} disabled={vote?.pending}
              aria-pressed={v?.mine === false} onClick={() => cast(false)}><X size={15} /> {tr("Reject")}</button>
          </div>
          <div className="tiny muted">
            {vote?.pending ? tr("Saving your vote and checking the approved schedule…")
              : v ? tr("{a} approve · {r} reject · {need} of {n} approvals needed", { a: v.approve, r: v.reject, need: v.needed, n: v.members })
              + (v.mine === null ? "" : " · " + (v.mine ? tr("you approved") : tr("you rejected"))) : ""}
          </div>
        </>
      ) : (
        <div className={"proposal-status " + status.toLowerCase()}>
          {tr(CLOSED[status])}
          {status === "APPLIED" && <> <Link to={`/trips/${tripId}/plan`}>{tr("Open the plan")}</Link></>}
          {v && status !== "STALE" && <span className="muted"> ({tr("{a} approve · {r} reject", { a: v.approve, r: v.reject })})</span>}
        </div>
      )}
      {!!vote?.error && <div className="tiny proposal-error">
        {vote.error instanceof TaskFailure ? vote.error.detail?.() : message(vote.error)}
      </div>}
    </div>
  );
}

function AddedStop({ poiId, start, date, version, removed, showDate, fallbackName }: {
  poiId: string; start: string; date: string; version?: string; removed?: boolean; showDate?: boolean; fallbackName?: string;
}) {
  const [open, setOpen] = useState(false);
  const place = useQuery({ queryKey: ["poi", poiId, version], queryFn: () => api.get<Place>(
    `/pois/${encodeURIComponent(poiId)}${version ? `?version=${encodeURIComponent(version)}` : ""}`), staleTime: 60_000 });
  const name = placeLabel(place.data, "name", lang(), fallbackName ?? poiId);
  const area = placeLabel(place.data, "area", lang());
  return <div className={removed ? "removed" : "added"}>
    {showDate && <div className="tiny muted">{date}</div>}
    <span className="num">{start}</span>{" "}
    <button type="button" className="proposal-place" onClick={() => setOpen(true)} aria-label={tr("View details for {place}", { place: name })}>
      {removed ? <s>{name}</s> : <b>{name}</b>} · {tr("View place details")}
    </button>
    <div className="muted tiny">{placeLabel(place.data, "category", lang(), tr("Category not available"))}{area ? ` · ${area}` : ""}</div>
    <PlaceSheet poiId={open ? poiId : null} onClose={() => setOpen(false)} dates={[date]} start={start} version={version} />
  </div>;
}

function Thinking({ question }: { question: string }) {
  return (
    <div className="msg agent">
      <span className="msg-av"><span className="agent-av"><Sparkles size={15} /></span></span>
      <div className="msg-col">
        <div className="msg-name">{AGENT} <span className="ai-tag">AI</span></div>
        <div className="bubble thinking" aria-live="polite" title={question}>
          <span className="dots"><i /><i /><i /></span> {tr("Thinking…")}
        </div>
      </div>
    </div>
  );
}
