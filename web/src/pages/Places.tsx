import { useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Check, Info, Loader, Plus, SlidersHorizontal, Sparkles } from "lucide-react";
import { ApiError, api, message } from "../api";
import type { GroupPick, Recommendations, RecommendationSelection, Trip } from "../types";
import { ErrorBox, Loading, pct, reasonText } from "../ui";
import { lang, t as tr } from "../i18n";
import { placeLabel } from "../poiText";
import TopBar from "../components/TopBar";
import TabBar from "../components/TabBar";
import PlaceThumb, { gradient, placeLook } from "../components/PlaceThumb";
import { MemberScores, ScoreRing } from "../components/Scores";
import PlaceSheet from "../components/PlaceSheet";
import Sheet from "../components/Sheet";
import { useGenerateRecommendations, useViewedTaskResults } from "../tripTasks";

type Filter = "all" | "food" | "culture" | "nature";
const FILTERS: { key: Filter; label: string; has: string[] }[] = [
  { key: "all", label: "All", has: [] },
  { key: "food", label: "Food & cafés", has: ["food", "cafe"] },
  { key: "culture", label: "Culture", has: ["history", "art", "festival"] },
  { key: "nature", label: "Nature", has: ["nature", "relax"] },
];
const tripDates = (t?: Trip) => {
  if (!t) return [];
  const out: string[] = [];
  for (let d = new Date(t.start_date + "T00:00:00"); d <= new Date(t.end_date + "T00:00:00"); d.setDate(d.getDate() + 1)) out.push(d.toLocaleDateString("sv-SE"));
  return out;
};

export default function Places() {
  const { id = "" } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const [filter, setFilter] = useState<Filter>("all");
  const [openPoi, setOpenPoi] = useState<string | null>(null);
  const [showRemoved, setShowRemoved] = useState(false);
  const selection = location.state as RecommendationSelection | null;
  const setSelection = (draft: RecommendationSelection) => navigate(location.pathname, { replace: true, state: draft, preventScrollReset: true });

  const trip = useQuery({ queryKey: ["trip", id], queryFn: () => api.get<Trip>(`/trips/${id}`) });
  const recs = useQuery({
    queryKey: ["recs", id],
    queryFn: () => api.get<Recommendations>(`/trips/${id}/recommendations/latest`),
    retry: (n, e) => !(e instanceof ApiError && e.status === 404) && n < 1,
  });
  const generate = useGenerateRecommendations(id);

  const r = recs.data?.method === "gfar" ? recs.data : undefined;
  useViewedTaskResults(id, "places", new Set(r ? [r.run_id] : []));
  const selected = selection?.runId === r?.run_id ? selection?.places ?? [] : [];
  const canSelect = trip.data?.is_owner;
  const loadError = recs.error instanceof ApiError && recs.error.status === 404 ? null : recs.error;
  const error = generate.error ?? loadError;
  const f = FILTERS.find((x) => x.key === filter)!;
  const list: GroupPick[] = (r?.group ?? []).filter((x) => filter === "all" || x.place?.features.some((c) => f.has.includes(c)));
  const open = r?.group.find((x) => x.poi_id === openPoi);
  const right = <button className="iconbtn" aria-label={tr("Why places were removed")} onClick={() => setShowRemoved(true)} disabled={!r}><SlidersHorizontal size={17} /></button>;
  const nameOf = (s: string) => s.replace(/[0-9a-f-]{36}|u_[\w-]+/g, (m) => r?.members[m] ?? m);

  return (
    <>
      <TopBar title={tr("Picked for your group")} back={`/trips/${id}`} right={right} />
      <main className="content">
        {recs.isLoading ? <Loading /> : !r ? (
          <div className="empty">
            <div className="ic"><Sparkles size={30} /></div>
            <div className="title" style={{ fontSize: 18 }}>{tr("No recommendations yet")}</div>
            <p className="muted small">{tr("Once everyone has answered, run the recommender.")}</p>
            <button className="btn blue" onClick={generate.run} disabled={generate.isPending}>
              {generate.isPending ? <><Loader size={18} className="spin" /> {tr("Finding group recommendations…")}</> : tr("Get recommendations")}
            </button>
            <div style={{ marginTop: 10 }}><ErrorBox error={error ? message(error) : null} /></div>
          </div>
        ) : (
          <>
            {canSelect && selected.length > 0 && (
              <div className="card pad stack place-selection">
                <div className="b" role="status">{tr("{n} must-visit places selected", { n: selected.length })}</div>
                <div className="chips">{selected.map((p) => {
                  const name = placeLabel(r.group.find(x => x.poi_id === p.id)?.place ?? p, "name", lang(), p.name);
                  return <span className="chip blue" key={p.id}>{name}
                    <button type="button" className="chip-x" aria-label={tr("Remove {name}", { name })}
                      onClick={() => setSelection({ runId: r.run_id, places: selected.filter((x) => x.id !== p.id) })}>×</button>
                  </span>;
                })}</div>
                <Link className="btn blue sm" to={`/trips/${id}/plan`} state={selection}>{tr("Plan with selected places")}</Link>
              </div>
            )}

            <div className="chips" style={{ marginBottom: 12 }}>
              {FILTERS.map((x) => (
                <button key={x.key} className={"chip " + (filter === x.key ? "dark" : "white")} onClick={() => setFilter(x.key)}>
                  {tr(x.label)}{x.key === "all" ? ` ${r.group.length}` : ""}
                </button>
              ))}
            </div>

            {list.length === 0 && <p className="muted small center">{tr("No places in this filter.")}</p>}
            <div className="stack" style={{ gap: 10 }}>
              {list.map((x, i) => {
                const p = x.place;
                const name = placeLabel(p, "name", lang(), x.poi_id);
                const added = selected.some((place) => place.id === x.poi_id);
                const action = canSelect && (
                  <button type="button" className="iconbtn place-card-action" aria-pressed={added}
                    aria-label={tr(added ? "Remove {name} from selection" : "Add {name} to itinerary", { name })}
                    disabled={!added && selected.length >= 60}
                    onClick={() => setSelection({ runId: r.run_id, places: added
                      ? selected.filter((place) => place.id !== x.poi_id)
                      : [...selected, { id: x.poi_id, name: p?.name ?? x.poi_id, visitor_copy: p?.visitor_copy?.fields.name
                        ? { fields: { name: p.visitor_copy.fields.name } } : undefined }] })}>
                    {added ? <Check size={20} aria-hidden="true" /> : <Plus size={20} aria-hidden="true" />}
                  </button>
                );
                if (i === 0) {
                  const { Icon } = placeLook(p?.features);
                  return (
                    <article key={x.poi_id} className="card place-hero">
                      <button type="button" className="place-card-detail" onClick={() => setOpenPoi(x.poi_id)}>
                        <div className="cover" style={{ background: p?.image_url ? `center / cover url("${p.image_url}"), ${gradient(p?.features)}` : gradient(p?.features) }}>
                          <span className="chip"><Icon size={13} /> {placeLabel(p, "area", lang())}</span>
                          <span className="lbl">{tr("#{n} GROUP PICK", { n: x.group_rank })}</span>
                          <ScoreRing score={x.fit} />
                        </div>
                        <div className="body">
                          <div className="pname">{name}</div>
                          <div className="muted small" style={{ marginTop: 2 }}>{p && [
                            p.duration_min == null ? tr("Visit duration not applicable") : "~" + tr("{n} min", { n: p.duration_min }),
                            p.indoor ? tr("indoor") : null,
                          ].filter(Boolean).join(" · ")}</div>
                          <div style={{ margin: "12px 0" }}><MemberScores scores={x.member_fit} names={r.members} /></div>
                          <div className="eyebrow muted" style={{ marginBottom: 7 }}>{tr("Why this place")}</div>
                          <div className="chips">{x.reasons.map((re) => <span key={re.code + re.text} className="chip green">{reasonText(re.text)}</span>)}</div>
                        </div>
                      </button>
                      {action}
                    </article>
                  );
                }
                return (
                  <article key={x.poi_id} className="card place-card-row">
                    <button type="button" className="place-card-detail row" style={{ padding: "11px 12px" }} onClick={() => setOpenPoi(x.poi_id)}>
                      <PlaceThumb features={p?.features} image={p?.image_url} size={50} />
                      <div className="grow">
                        <div className="b" style={{ fontSize: 14 }}>{name}</div>
                        <div className="muted tiny" style={{ marginTop: 2 }}>{x.reasons.slice(0, 2).map((re) => reasonText(re.text)).join(" · ")}</div>
                      </div>
                      {x.fit != null && <div className="score" style={{ fontSize: 13 }}>{pct(x.fit)}</div>}
                    </button>
                    {action}
                  </article>
                );
              })}
            </div>

            <button className="row muted small" style={{ gap: 6, margin: "14px 2px 0" }} onClick={() => setShowRemoved(true)}>
              <Info size={14} /> {tr("{n} places removed — see why", { n: r.removed.length })}
            </button>
          </>
        )}
      </main>
      <TabBar tripId={id} />

      <PlaceSheet poiId={openPoi} onClose={() => setOpenPoi(null)} dates={tripDates(trip.data)} version={r?.dataset_version}
        rec={open} names={r?.members} />

      <Sheet open={showRemoved} onClose={() => setShowRemoved(false)} label={tr("Removed places")}>
        <div className="sheet-title">{tr("Why places were removed")}</div>
        <p className="muted small">{tr("Places that break a group member’s exclusion rules are removed before scoring.")}</p>
        <div className="card list">
          {r?.removed.length === 0 && <div className="list-row muted small">{tr("Nothing was removed.")}</div>}
          {r?.removed.map((x) => (
            <div className="list-row" key={x.poi_id}>
              <PlaceThumb features={x.place?.features} size={34} />
              <div className="grow">
                <div className="b" style={{ fontWeight: 600 }}>{placeLabel(x.place, "name", lang(), x.poi_id)}</div>
                <div className="tiny" style={{ color: "var(--rose)" }}>
                  {tr(x.rule === "lodging" ? "Lodging is excluded from tourist visits" : x.rule === "no_features" ? "No taste features in the data" : "Personal rule")}{x.rule === "lodging" ? "" : " · " + nameOf(x.detail)}
                </div>
              </div>
            </div>
          ))}
        </div>
      </Sheet>
    </>
  );
}
