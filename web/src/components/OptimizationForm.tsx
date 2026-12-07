// Planning conditions, in 2 quick steps:
//   1. When: tap a start and a return time (or pick another time)
//   2. Where: search a start place (station, hotel, address, or "my location"); the end is the same place unless changed
// The same choices apply to every day unless "Same every day" is switched off.
// Must-visit places and visit durations are optional, under "More options".
// The request sent to /itineraries/generate is the same as before (OptimizationInput).
import { useMemo, useState } from "react";
import { useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Car, ChevronRight, Clock, Flag, Loader, MapPin, Plus, Sparkles, X } from "lucide-react";
import { api, message } from "../api";
import { lang, t } from "../i18n";
import { placeLabel } from "../poiText";
import type { OptimizationInput, Place, PlanningPoint, PlansView, RecommendationSelection } from "../types";
import { ErrorBox, fmtDate, weekday } from "../ui";
import LocationPicker from "./LocationPicker";
import { useTripTasks } from "../tripTasks";

const clock = (minute: number) => `${String(Math.floor(minute / 60) % 24).padStart(2, "0")}:${String(minute % 60).padStart(2, "0")}`;
const minute = (time: string) => Number(time.slice(0, 2)) * 60 + Number(time.slice(3));
const LEAVE = ["08:00", "09:00", "10:00", "11:00"];
const BACK = ["18:00", "20:00", "21:00", "22:00"];
const samePoint = (a?: PlanningPoint | null, b?: PlanningPoint | null) => !!a && !!b && a.latitude === b.latitude && a.longitude === b.longitude;

type Day = { date: string; start: string; end: string; from: PlanningPoint | null; to: PlanningPoint | null };
type PlanningPlace = Pick<Place, "id" | "name" | "visitor_copy"> & { duration_min?: number | null };

function TimeChips({ label, value, presets, onChange, midnight }: { label: string; value: string; presets: string[]; onChange: (v: string) => void; midnight?: boolean }) {
  const [custom, setCustom] = useState(!!value && !presets.includes(value) && !(midnight && value === "00:00"));
  return (
    <div className="pf-time">
      <div className="pf-label">{label}</div>
      <div className="chips">
        {presets.map((p) => <button key={p} type="button" className={"chip " + (value === p && !custom ? "dark" : "white")} onClick={() => { setCustom(false); onChange(p); }}>{p}</button>)}
        {midnight && <button type="button" className={"chip " + (value === "00:00" && !custom ? "dark" : "white")} onClick={() => { setCustom(false); onChange("00:00"); }}>{t("Midnight")}</button>}
        {custom ? <input type="time" className="chip time-input" aria-label={label} value={value} autoFocus onChange={(e) => onChange(e.target.value)} />
          : <button type="button" className="chip dashed" onClick={() => setCustom(true)}><Clock size={12} /> {t("Other")}</button>}
      </div>
    </div>
  );
}

function PlaceButton({ icon, label, value, onClick }: { icon: React.ReactNode; label: string; value: PlanningPoint | null; onClick: () => void }) {
  return (
    <button type="button" className={"pf-place" + (value ? " set" : "")} onClick={onClick}>
      <span className="pf-place-ico">{icon}</span>
      <span className="grow"><span className="pf-label">{label}</span><span className="b">{value?.label ?? t("Search a station, hotel or address")}</span></span>
      <ChevronRight size={17} color="var(--soft)" />
    </button>
  );
}

export default function OptimizationForm({ tripId, view, selection }: {
  tripId: string; view: PlansView; selection?: RecommendationSelection;
}) {
  const qc = useQueryClient();
  const selectionBase = view.setup.recommendation_plan;
  const prior = selection ? selectionBase?.configuration : view.setup.configuration ?? view.latest_optimization?.configuration;
  const points = view.setup.points;
  const composition = prior?.daily_composition ?? view.setup.default_composition;
  const dates = view.setup.dates;

  const [daily, setDaily] = useState<Day[]>(() => dates.map((date) => {
    const old = prior?.days.find((d) => d.date === date);
    return { date, start: old ? clock(old.start_min) : "10:00", end: old ? clock(old.end_min) : "20:00",
      from: old?.start_point ?? null, to: old?.end_point ?? null };
  }));
  const [sameAll, setSameAll] = useState(() => !prior || daily.every((d) => d.start === daily[0].start && d.end === daily[0].end
    && samePoint(d.from, daily[0].from) && samePoint(d.to, daily[0].to)));
  const [sameEnd, setSameEnd] = useState(() => !prior || daily.every((d) => samePoint(d.from, d.to)));
  const [editing, setEditing] = useState(0);              // which day is shown when days differ
  const [picker, setPicker] = useState<"from" | "to" | null>(null);

  // ---- optional: must-visit places, visit durations ----
  const [breakfast, setBreakfast] = useState(composition.breakfast_enabled || composition.meal_windows.some(w => w.name === "breakfast"));
  const [locks, setLocks] = useState(selection && !selectionBase?.base_plan_id ? [] : prior?.locked_items ?? []);
  const [basePlanId] = useState(selectionBase?.base_plan_id ?? null);
  const basePlan = view.plans.find((p) => p.id === basePlanId);
  const [selectedDates, setSelectedDates] = useState(() => Object.fromEntries((selection?.places ?? []).map((p) => [
    p.id, locks.find((l) => l.poi_id === p.id)?.date
      ?? basePlan?.days.find((d) => d.items.some((item) => item.poi_id === p.id))?.date
      ?? (dates.length === 1 ? dates[0] : ""),
  ])));
  const selectedLocks = (selection?.places ?? []).filter((p) => !locks.some((l) => l.poi_id === p.id))
    .map((p) => ({ poi_id: p.id, date: selectedDates[p.id] }));
  const [durations, setDurations] = useState<Record<string, number>>(prior?.duration_overrides ?? {});
  const [placesById, setPlacesById] = useState<Record<string, PlanningPlace>>({});
  const [search, setSearch] = useState("");
  const [chosen, setChosen] = useState<PlanningPlace | null>(null);
  const [chosenDay, setChosenDay] = useState(dates[0] ?? "");
  const [duration, setDuration] = useState("");
  const [evening, setEvening] = useState(composition.evening_enabled ?? false);
  const searchQuery = useQuery({ queryKey: ["planning-places", tripId, search],
    queryFn: () => api.get<PlanningPlace[]>(`/trips/${tripId}/planning-places?q=${encodeURIComponent(search)}`),
    enabled: view.setup.is_owner && view.setup.recommendations_ready && search.trim().length >= 2 });
  const results = search.trim().length >= 2 ? (searchQuery.data ?? []).slice(0, 6)
    : points.filter((p) => p.field_status.tourism !== "EXCLUDED_LODGING").slice(0, 6);
  const nameOf = (id: string) => placeLabel(placesById[id] ?? points.find(p => p.id === id)
    ?? selection?.places.find(p => p.id === id), "name", lang(), id);
  const closureIds = [...new Set([...(selection?.places.map(p => p.id) ?? []), ...locks.map(l => l.poi_id)])].sort();
  const batches = Array.from({ length: Math.ceil(closureIds.length / 60) },
    (_, i) => closureIds.slice(i * 60, (i + 1) * 60));
  if (chosen && !closureIds.includes(chosen.id)) batches.push([chosen.id]);
  const closureQueries = useQueries({
    queries: batches.map(poiIds => ({
      queryKey: ["planning-closures", tripId, view.setup.recommendation_run_id, poiIds],
      queryFn: () => api.post<Record<string, string[]>>(`/trips/${tripId}/planning-closures`, { poi_ids: poiIds }),
      enabled: view.setup.is_owner && view.setup.recommendations_ready && view.setup.planning_data_configured,
      staleTime: 30_000,
      retry: false,
    })),
  });
  const checkingClosures = closureQueries.some(query => query.isLoading);
  const closures = new Map(closureQueries.flatMap(query => Object.entries(query.data ?? {})));
  const isClosed = (poiId: string, date: string) => closures.get(poiId)?.includes(date) === true;
  const dateLabel = (poiId: string, date: string) => isClosed(poiId, date)
    ? t("{date} - Closed", { date: fmtDate(date) })
    : fmtDate(date);

  const taskState = useTripTasks(tripId);
  const generate = taskState.tasks.get("generate-plan");
  const run = (body: OptimizationInput) => taskState.start(
    "generate-plan", view.plans.length ? "alternativePlan" : "initialPlan", "plan", async (isCurrent) => {
      try {
        const result = selection
          ? await api.post<PlansView>(`/trips/${tripId}/itineraries/from-recommendations`, {
            configuration: body, recommendation_run_id: selection.runId, base_plan_id: basePlanId,
            selected_poi_ids: selection.places.map((p) => p.id),
          })
          : await api.post<PlansView>(`/trips/${tripId}/itineraries/generate`, body);
        if (!isCurrent()) return;
        await qc.cancelQueries({ queryKey: ["plans", tripId] });
        if (!isCurrent()) return;
        qc.setQueryData(["plans", tripId], result);
        return { tab: "plan", id: result.plans[0].stats.optimization_run_id, selectionRunId: selection?.runId };
      } catch (error) {
        if (isCurrent()) void qc.invalidateQueries({ queryKey: ["plans", tripId] });
        throw error;
      }
    });

  const rows = useMemo(() => daily.map((d, i) => (sameAll && i ? { ...daily[0], date: d.date } : d)), [daily, sameAll]);
  const problems = rows.flatMap((r) => [
    !r.from && t("{day}: choose where you start", { day: weekday(r.date) }),
    !sameEnd && !r.to && t("{day}: choose where you finish", { day: weekday(r.date) }),
    r.end !== "00:00" && minute(r.end) <= minute(r.start) && t("{day}: return time must be after the start", { day: weekday(r.date) }),
  ].filter(Boolean) as string[]);
  if (selectedLocks.some((l) => !dates.includes(l.date))) problems.push(t("Choose a day for every selected place."));
  if (locks.length + selectedLocks.length > 60) problems.push(t("An itinerary can have up to 60 must-visit places."));
  for (const lock of [...locks, ...selectedLocks]) {
    if (isClosed(lock.poi_id, lock.date)) {
      const name = nameOf(lock.poi_id);
      problems.push(t("{place} is closed on {date}.", { place: name, date: fmtDate(lock.date) }));
    }
  }

  if (!view.setup.is_owner) return <p className="muted small">{t("The trip owner sets the conditions and builds the itinerary.")}</p>;
  if (!view.setup.recommendations_ready) return <p className="muted small">{t("First")} <Link to={`/trips/${tripId}/places`}>{t("generate GFAR recommendations")}</Link>.</p>;

  const cur = sameAll ? 0 : editing;
  const row = daily[cur];
  const dayScope = dates.length > 1 && sameAll ? t("All days") : fmtDate(row.date);
  const set = (patch: Partial<Day>) => setDaily(daily.map((d, j) => (j === cur ? { ...d, ...patch } : d)));

  const submit = () => {
    if (checkingClosures || problems.length) return;
    run({
      transport_mode: selection ? prior?.transport_mode ?? "drive" : "drive",
      gap_policy: prior?.gap_policy,
      max_leg_minutes: prior?.max_leg_minutes, max_total_walk_minutes: prior?.max_total_walk_minutes,
      daily_composition: { ...composition, breakfast_enabled: breakfast, evening_enabled: evening,
        meal_windows: breakfast ? composition.meal_windows : composition.meal_windows.filter(w => w.name !== "breakfast"),
        meal_overrides: breakfast ? composition.meal_overrides : composition.meal_overrides?.filter(w => w.name !== "breakfast") }, duration_overrides: durations,
      required_access: prior?.required_access ?? [], locked_items: [...locks, ...selectedLocks],
      excluded_poi_ids: selection ? prior?.excluded_poi_ids : undefined,
      days: rows.map((r) => ({ date: r.date, start_min: minute(r.start), end_min: r.end === "00:00" ? 1440 : minute(r.end),
        start_point: r.from!, end_point: sameEnd ? r.from! : r.to!,
        breaks: prior?.days.find(d => d.date === r.date)?.breaks })),
    });
  };

  return (
    <form className="plan-form" onSubmit={(e) => { e.preventDefault(); submit(); }}>
      <div className="pf-head">
        <div className="pf-title">{t("Plan your days")}</div>
        <div className="muted small">{t(selection ? "TravelSync builds the route around your must-visit places." : "Two quick choices. TravelSync picks the places and the order.")}</div>
      </div>

      {selection && (
        <section className="pf-step">
          <div className="pf-step-head">{t("Must-visit places")}</div>
          <div className="stack">
            {selection.places.map((p) => {
              const lock = locks.find((l) => l.poi_id === p.id);
              return <label className="row" key={p.id} style={{ justifyContent: "space-between", gap: 8 }}>
                <span>{nameOf(p.id)}</span>
                <select value={lock?.date ?? (isClosed(p.id, selectedDates[p.id]) ? "" : selectedDates[p.id])}
                  disabled={!!lock || generate?.pending || checkingClosures}
                  onChange={(e) => setSelectedDates({ ...selectedDates, [p.id]: e.target.value })}>
                  <option value="">{t("Choose a day")}</option>
                  {dates.map(date => <option key={date} value={date} disabled={isClosed(p.id, date)}>{dateLabel(p.id, date)}</option>)}
                </select>
              </label>;
            })}
          </div>
        </section>
      )}
      <div className="pf-day-settings" role="group" aria-label={t("Times and places · {day}", { day: dayScope })}>
      {dates.length > 1 && (
        <div className="pf-days">
          <label className="pf-switch">
            <input type="checkbox" checked={sameAll} onChange={(e) => {
              setSameAll(e.target.checked); setEditing(0);
              if (!e.target.checked) setDaily(daily.map((d, i) => (i ? { ...daily[0], date: d.date } : d)));  // start each day from day 1
            }} />
            <span className="track" aria-hidden="true" /> {t("Same times and places every day")}
          </label>
          {!sameAll && (
            <div className="seg pf-date-selector" role="group" aria-label={t("Choose a day for times and places")}>
              {dates.map((d, i) => <button key={d} type="button" aria-pressed={i === editing} className={i === editing ? "on" : ""} onClick={() => setEditing(i)}><span>{t("Day {n}", { n: i + 1 })}</span><span>{fmtDate(d)}</span></button>)}
            </div>
          )}
          <p className="muted small pf-day-hint">{sameAll
            ? t("The times and start/finish places below apply to every day.")
            : t("Choose a day above to set both its times and its start/finish places.")}</p>
        </div>
      )}

      <section className="pf-step">
        <div className="pf-step-head"><span className="pf-num">1</span>{t("When are you out?")}</div>
        <div className="pf-day-scope"><Clock size={13} aria-hidden="true" />{dayScope}</div>
        <TimeChips key={`s${cur}`} label={t("Leave at")} value={row.start} presets={LEAVE} onChange={(v) => set({ start: v })} />
        <TimeChips key={`e${cur}`} label={t("Back by")} value={row.end} presets={BACK} midnight onChange={(v) => set({ end: v })} />
      </section>

      <section className="pf-step">
        <div className="pf-step-head"><span className="pf-num">2</span>{t("Where do you start and finish?")}</div>
        <div className="pf-day-scope"><MapPin size={13} aria-hidden="true" />{dayScope}</div>
        <PlaceButton icon={<MapPin size={17} />} label={t("Start")} value={row.from} onClick={() => setPicker("from")} />
        <label className="pf-switch" style={{ margin: "12px 2px" }}>
          <input type="checkbox" checked={sameEnd} onChange={(e) => setSameEnd(e.target.checked)} />
          <span className="track" aria-hidden="true" /> {t("Finish at the same place")}
        </label>
        {!sameEnd && <PlaceButton icon={<Flag size={17} />} label={t("Finish")} value={row.to} onClick={() => setPicker("to")} />}
        {(!selection || !prior || prior.transport_mode === "drive") && <div className="row muted tiny" style={{ marginTop: 8, gap: 6 }}><Car size={13} style={{ flex: "none" }} /> {t("Travel between places is by car (Kakao driving routes).")}</div>}
      </section>

      </div>
      <details className="pf-more">
        <summary>{t("More options")} <span className="muted tiny">{t("must-visit places, visit time")}</span></summary>
        <label className="pf-switch" style={{ marginTop: 12 }}>
          <input type="checkbox" checked={breakfast} onChange={(e) => setBreakfast(e.target.checked)} />
          <span className="track" aria-hidden="true" /> {t("Try to include breakfast")}
        </label>
        {breakfast && <p className="muted small">{t("Breakfast is optional. The planner uses menu or category clues and opening hours. Serving times may need confirmation.")}</p>}
        <label className="pf-switch" style={{ marginTop: 12 }}>
          <input type="checkbox" checked={evening} onChange={(e) => setEvening(e.target.checked)} />
          <span className="track" aria-hidden="true" /> {t("Try to include an evening bar or pub")}
        </label>
        {evening && <p className="muted small">{t("Optional: the planner picks up to one bar or pub per day after 18:00 when it fits. Group exclusions still apply; this does not replace dinner.")}</p>}
        <div className="pf-label" style={{ marginTop: 12 }}>{t("Must-visit places")}</div>
        <div className="loc-search small-search">
          <input value={search} onChange={(e) => setSearch(e.target.value)} maxLength={120} placeholder={t("Search all places (2+ letters)")} aria-label={t("Search places")} />
        </div>
        <ErrorBox error={searchQuery.error ? message(searchQuery.error) : null} />
        <div className="chips" style={{ marginTop: 8 }}>
          {results.map((p) => (
            <button key={p.id} type="button" className={"chip " + (chosen?.id === p.id ? "dark" : "white")}
              onClick={() => { setChosen(p); setPlacesById((o) => ({ ...o, [p.id]: p }));
                setDuration(p.id in durations ? String(durations[p.id]) : p.duration_min == null ? "" : String(p.duration_min)); }}>{placeLabel(p, "name", lang(), p.id)}</button>
          ))}
        </div>
        {chosen && (
          <div className="pf-chosen">
            <div className="b">{placeLabel(chosen, "name", lang(), chosen.id)}</div>
            <div className="chips" style={{ margin: "8px 0" }}>
              {dates.map(d => <button key={d} type="button"
                className={"chip pf-lock-date " + (chosenDay === d && !isClosed(chosen.id, d) ? "blue" : "white")}
                disabled={checkingClosures || isClosed(chosen.id, d)} onClick={() => setChosenDay(d)}>{dateLabel(chosen.id, d)}</button>)}
            </div>
            <div className="row" style={{ gap: 8 }}>
              <button type="button" className="btn sm grow" disabled={checkingClosures || isClosed(chosen.id, chosenDay)
                || [...locks, ...selectedLocks].some((l) => l.poi_id === chosen.id) || locks.length + selectedLocks.length >= 60}
                onClick={() => setLocks([...locks, { poi_id: chosen.id, date: chosenDay }])}><Plus size={15} /> {t("Must visit")}</button>
              <input className="pf-min" type="number" min="1" max="1440" step="1" value={duration} onChange={(e) => setDuration(e.target.value)} placeholder={t("min")} aria-label={t("Visit duration (minutes)")} />
              <button type="button" className="btn ghost sm" style={{ width: "auto", padding: "0 12px" }}
                disabled={!Number.isInteger(Number(duration)) || Number(duration) < 1 || Number(duration) > 1440 || (!(chosen.id in durations) && Object.keys(durations).length >= 60)}
                onClick={() => setDurations({ ...durations, [chosen.id]: Number(duration) })}>{t("Set time")}</button>
            </div>
          </div>
        )}
        {(locks.length > 0 || Object.keys(durations).length > 0) && (
          <div className="chips" style={{ marginTop: 10 }}>
            {locks.map((l) => <span key={l.poi_id} className="chip blue">{nameOf(l.poi_id)} · {weekday(l.date)}{l.start_min != null && ` · ${clock(l.start_min)}`}
              {(!selection || !prior?.locked_items?.some((saved) => saved.poi_id === l.poi_id)) &&
                <button type="button" className="chip-x" aria-label={t("Remove")} onClick={() => setLocks(locks.filter((x) => x.poi_id !== l.poi_id))}><X size={12} /></button>}</span>)}
            {Object.entries(durations).map(([id, m]) => <span key={id} className="chip white">{nameOf(id)} · {t("{n} min", { n: m })}
              <button type="button" className="chip-x" aria-label={t("Use default")} onClick={() => setDurations(Object.fromEntries(Object.entries(durations).filter(([k]) => k !== id)))}><X size={12} /></button></span>)}
          </div>
        )}
      </details>

      {!view.setup.planning_data_configured && <div className="banner amber" role="status">{t("Verified operating and route data are not configured. Recommendations stay available; an itinerary cannot be verified yet.")}</div>}
        {problems.length > 0 && <div className="pf-todo small">{problems.map((p) => <div key={p}>• {p}</div>)}</div>}
      <button className="btn blue pf-build" disabled={generate?.pending || checkingClosures || !view.setup.planning_data_configured || problems.length > 0}>
        {generate?.pending ? <><Loader size={17} className="spin" /> {t("Checking and optimizing…")}</>
          : <><Sparkles size={17} /> {selection ? t("Build around selected places") : view.plans.length ? t("Rebuild itinerary") : t("Build itinerary")}</>}
      </button>
      <ErrorBox error={generate?.error ? message(generate.error) : null} />

      <LocationPicker tripId={tripId} open={picker !== null} title={`${picker === "to" ? t("Where do you finish?") : t("Where do you start?")} · ${dayScope}`}
        onClose={() => setPicker(null)} onPick={(p) => set(picker === "to" ? { to: p } : { from: p })} />
    </form>
  );
}
