// Displays enriched place details:
// sub-category, short description (with its source), food type / menu / activity,
// and the opening hours that were reported by the source (with how far they can be trusted).
// Missing values arrive as null from the backend and are simply not shown.
import { ExternalLink } from "lucide-react";
import type { EnrichedMeta, PoiText, PoiVisitorCopy } from "../types";
import { lang, locale, t } from "../i18n";
import { selectedPoiText } from "../poiText";

const SOURCE: Record<string, string> = {
  KAKAO_MAP: "Kakao Map", PUBLIC_TOURISM: "Public tourism data (TourAPI)", OFFICIAL_SITE: "Official website",
  LOCAL_GOV: "Local government", OTHER_RELIABLE: "Other checked source",
  OFFICIAL_API_SOURCE_MATCHED: "Matched public tourism data",
};

const has = (v: string | null | undefined): v is string => !!v && v.trim() !== "";

export function PoiCopyText({ copy, raw }: { copy?: PoiText; raw?: string | null }) {
  const language = lang();
  if (language === "en" && copy?.parts?.length) {
    return <span>{copy.parts.map((part, index) => (
      <span key={`${index}-${part.source}`}>{index > 0 && " / "}<PoiCopyText copy={part} /></span>
    ))}</span>;
  }
  const text = selectedPoiText(copy, raw, language);
  if (!text) return null;
  return <span style={{ whiteSpace: "pre-line" }}>
    <span lang={text.language}>{text.text}</span>
    {text.fallback && <small className="muted"> · {text.language === "ko" ? t("Korean source") : t("English source")}</small>}
  </span>;
}

/** Catalogue provenance can include several URLs and raw government API endpoints. */
function publicSourceUrls(...values: (string | null | undefined)[]): string[] {
  const links = new Set<string>();
  for (const part of values.flatMap(value => value?.split("|") ?? [])) {
    try {
      const url = new URL(part.trim());
      if (
        (url.protocol !== "https:" && url.protocol !== "http:") ||
        url.username || url.password ||
        url.hostname === "apis.data.go.kr"
      ) continue;
      links.add(url.href);
    } catch {
      // Blank values and malformed provenance are not links.
    }
  }
  return [...links];
}

function SourceLinks({ value }: { value?: string | null }) {
  const links = publicSourceUrls(value);
  return <>{links.map((url, index) => (
    <span key={url} style={{ whiteSpace: "nowrap" }}>
      {" · "}
      <a href={url} target="_blank" rel="noreferrer">
        {links.length === 1 ? t("Open source") : t("Open source {n}", { n: index + 1 })}
        {" "}<ExternalLink size={11} style={{ display: "inline", verticalAlign: "-1px" }} />
      </a>
    </span>
  ))}</>;
}

export default function PlaceAbout({ meta, copy, mapUrl }: { meta?: EnrichedMeta; copy?: PoiVisitorCopy; mapUrl?: string | null }) {
  const m = meta ?? {};
  const facts = [
    { key: "food_type", label: t("Food type"), link: m.food_type_source_url },
    { key: "representative_menu", label: t("Signature menu"), link: m.menu_source_url },
    { key: "menu_raw", label: t("Reported menu"), link: m.menu_source_url },
    { key: "representative_activity", label: t("Things to do"), link: m.activity_source_url },
    { key: "activity_raw", label: t("Activity details"), link: m.activity_source_url },
  ].filter(({ key }) => has(m[key]) &&
    (key !== "menu_raw" || m.menu_raw?.replace(/^대표 메뉴:\s*/, "").trim() !== m.representative_menu?.trim()) &&
    (key !== "activity_raw" || m.activity_raw?.trim() !== m.representative_activity?.trim()));
  if (!has(m.detailed_category) && !has(m.description_summary) && facts.length === 0) return null;

  const source = has(m.description_source_type) ? t(SOURCE[m.description_source_type] ?? m.description_source_type) : null;
  const fromMenu = m.description_basis === "STRUCTURED_MENU_FACTS" || m.description_basis === "OFFICIAL_MENU_FACTS";
  const description = copy?.fields.description_summary;
  const provider = lang() === "en" ? description?.english_source : undefined;
  const mapLinks = publicSourceUrls(mapUrl);
  const sourceLinks = publicSourceUrls(
    has(m.description_summary) ? m.description_source_url : undefined,
    has(m.description_summary) ? provider?.source_url : undefined,
    ...facts.map(fact => fact.link),
  ).filter(url => !mapLinks.includes(url));
  const attribution = provider ? t("Source: {src}", { src: provider.provider }) : [
    fromMenu ? t("Summary from menu info") : null,
    source ? t("Source: {src}", { src: source }) : null,
  ].filter(Boolean).join(" · ");
  return (
    <>
      <div className="h2" style={{ margin: "6px 2px 0" }}>
        {t("About")} {has(m.detailed_category) && <small><PoiCopyText copy={copy?.fields.detailed_category} raw={m.detailed_category} /></small>}
      </div>
      <div className="card list">
        {has(m.description_summary) && (
          <div className="list-row small" style={{ display: "block", lineHeight: 1.55 }}>
            <PoiCopyText copy={description} raw={m.description_summary} />
            {attribution && <div className="muted tiny" style={{ marginTop: 6 }}>{attribution}</div>}
            {provider && description?.catalogue_en && <details style={{ marginTop: 8 }}>
              <summary>{t("Catalogue description")}</summary>
              <p lang="en" style={{ whiteSpace: "pre-line" }}>{description.catalogue_en}</p>
            </details>}
          </div>
        )}
        {facts.map(({ key, label }) => (
          <div className="list-row" key={key} style={{ padding: "8px 0" }}>
            <div className="grow muted small">{label}</div>
            <div className="small b" style={{ fontWeight: 600, textAlign: "right" }}>
              <PoiCopyText copy={copy?.fields[key]} raw={m[key]} />
            </div>
          </div>
        ))}
        {sourceLinks.length > 0 && <details className="list-row muted tiny" style={{ display: "block" }}>
          <summary>{t("Sources")}</summary>
          <ul style={{ marginBottom: 0 }}>
            {sourceLinks.map(url => <li key={url}>
              <a href={url} target="_blank" rel="noreferrer">{new URL(url).hostname} <ExternalLink size={11} /></a>
            </li>)}
          </ul>
        </details>}
      </div>
    </>
  );
}

const fmt = (iso: string) => new Date(iso + "T00:00:00").toLocaleDateString(locale(), { month: "short", day: "numeric" });

export function OfficialPoiReports({ copy }: { copy?: PoiVisitorCopy }) {
  const reports = copy?.official_reports;
  if (!reports?.length) return null;
  const labels: Record<string, string> = {
    description: "About", address: "Address", menu: "Reported menu",
    activity: "Activity details", hours: "Reported hours", closure: "Closure notes",
  };
  return <details className="card list">
    <summary className="b small" style={{ cursor: "pointer", padding: 10 }}>{t("Tourism source details")}</summary>
    {reports.map(report => <div key={`${report.provider}-${report.source_id}-${report.field}`}
      className="list-row small" style={{ display: "block" }}>
      <div className="b">{t(labels[report.field] ?? report.field)}</div>
      <div><PoiCopyText copy={report.copy} /></div>
      <div className="muted tiny">{t("Source: {src}", { src: report.provider })} · {report.source_date}
        <SourceLinks value={report.source_url} />
      </div>
    </div>)}
  </details>;
}

/**
 * Hours reported by the source (enriched data). Source-field rules:
 * - PUBLISHED_SCHEDULE: the place's regular published hours
 * - SNAPSHOT_WEEK: only seen for one week (hours_valid_from–until); must not be treated as permanent
 * - anything else: unknown, so we say so instead of guessing
 */
export function ReportedHours({ meta, copy }: { meta?: EnrichedMeta; copy?: PoiVisitorCopy }) {
  const m = meta ?? {};
  const hours = has(m.opening_time) && has(m.closing_time) ? `${m.opening_time}–${m.closing_time}` : null;
  const closed = has(m.closed_day) ? m.closed_day : null;
  if (!hours && !closed) return <div className="list-row muted small">{t("Opening hours aren't known yet — check before you go.")}</div>;

  const snapshot = m.hours_scope === "SNAPSHOT_WEEK";
  const note = snapshot
    ? t("Seen only for {when} · may differ on your dates", { when: `${has(m.hours_valid_from) ? fmt(m.hours_valid_from) : t("one week")}${has(m.hours_valid_until) ? ` – ${fmt(m.hours_valid_until)}` : ""}` })
    : m.hours_scope === "PUBLISHED_SCHEDULE" ? t("Published hours") : t("Reported hours");
  return (
    <>
      {hours && (
        <div className="list-row" style={{ padding: "7px 0" }}>
          <div className="grow b" style={{ fontWeight: 600 }}>{t("Open")}</div>
          <div className="small num">{hours}</div>
        </div>
      )}
      {closed && (
        <div className="list-row" style={{ padding: "7px 0" }}>
          <div className="grow b" style={{ fontWeight: 600 }}>{t("Closed")}</div>
          <div className="small"><PoiCopyText copy={copy?.hours_notes?.closed_day?.[0]} raw={closed} /></div>
        </div>
      )}
      <div className="list-row muted tiny" style={{ color: snapshot ? "var(--amber-d)" : undefined }}>{note}</div>
    </>
  );
}

export function OperatingNotes({ meta, copy }: { meta?: EnrichedMeta; copy?: PoiVisitorCopy }) {
  const groups = [
    { key: "operating_hours_raw", label: t("Reported hours") },
    { key: "closed_day", label: t("Closure notes") },
    { key: "closed_day_raw", label: t("Original closure notes") },
    { key: "break_times_raw", label: t("Break times") },
    { key: "last_order_raw", label: t("Last order") },
  ].flatMap(({ key, label }) => {
    const entries = copy?.hours_notes?.[key];
    return entries?.length ? [{ key, label, entries }] : [];
  });
  const reports = copy?.schedule_reports ?? [];
  if (!groups.length && !reports.length) return null;
  const dates = [meta?.hours_valid_from, meta?.hours_valid_until].filter(has).map(fmt).join(" – ");
  return <details className="card list">
    <summary className="b small" style={{ cursor: "pointer", padding: 10 }}>{t("Operating notes from the source")}</summary>
    {groups.length > 0 && <div className="list-row muted small">
      {meta?.hours_scope === "SNAPSHOT_WEEK"
        ? t("Seen only for {when} · may differ on your dates", { when: dates || t("one week") })
        : t("Confirm these details with the venue before visiting.")}
      <SourceLinks value={meta?.operating_source_url} />
    </div>}
    {groups.map(({ key, label, entries }) => <div className="list-row" key={key}>
      <div className="grow small">{label}</div>
      <div className="small" style={{ textAlign: "right" }}>
        {entries.map(entry => <div key={entry.source}><PoiCopyText copy={entry} /></div>)}
      </div>
    </div>)}
    {reports.map((report, index) => <div className="list-row small" key={index} style={{ display: "block" }}>
      {report.hours && <div>{t("Reported hours")} · <PoiCopyText copy={report.hours} /></div>}
      {report.closure && <div>{t("Closure notes")} · <PoiCopyText copy={report.closure} /></div>}
      <div className="muted tiny">
        {report.source && t("Source: {src}", { src: report.source })}
        {report.observed_at && ` · ${fmt(report.observed_at.slice(0, 10))}`}
        <SourceLinks value={report.source_url} />
      </div>
    </div>)}
  </details>;
}
