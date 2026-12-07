import type { Lang } from "./i18n";
import type { PoiText, PoiVisitorCopy } from "./types";

export function selectedPoiText(copy: PoiText | undefined, raw: string | null | undefined, language: Lang) {
  const source = copy?.source ?? raw;
  if (!source?.trim()) return null;
  const original = copy?.source_lang ?? (/[가-힣]/.test(source) ? "ko" : /[a-z]/i.test(source) ? "en" : "und");
  if (copy?.[language]) return { text: copy[language], language, fallback: false };
  return { text: (original === "ko" ? copy?.ko : copy?.en) ?? source,
    language: original, fallback: original !== language && original !== "und" };
}

type Labels = { name?: string | null; category?: string | null; area?: string | null; visitor_copy?: PoiVisitorCopy };

export function placeLabel(place: Labels | null | undefined, field: "name" | "category" | "area", language: Lang, fallback = "") {
  return selectedPoiText(place?.visitor_copy?.fields[field], place?.[field], language)?.text ?? fallback;
}
