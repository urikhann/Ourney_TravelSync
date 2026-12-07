"""Display copy derived from catalogue text without changing the source fields."""

import gzip
import hashlib
import json
import re
from functools import cache

from ourney_travelsync.deployment import DATA


HANGUL = re.compile(r"[\u1100-\u11ff\u3130-\u318f\uac00-\ud7a3]")
MISSING = {"", "null", "none", "n/a", "nan", "[]", "{}"}
SENTENCE_BREAK = re.compile(r"(?<=[.!?。])(?:[ \t]+|(?=[가-힣]))|\n+")
WEEKDAYS = dict(zip("월화수목금토일", ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"), strict=True))
WEEKDAYS_FULL = dict(zip("월화수목금토일", ("Monday", "Tuesday", "Wednesday", "Thursday",
                                      "Friday", "Saturday", "Sunday"), strict=True))
TIME = r"\d{1,2}:\d{2}"
TIME_SPAN = rf"{TIME}(?:\s*[-~–]\s*{TIME})?"
TIME_QUALIFIERS = {
    "마지막주문": "Last order", "라스트오더": "Last order", "입장마감": "Last admission",
    "접수마감": "Registration closes", "발권마감": "Ticket sales close", "휴게시간": "Break",
    "브레이크타임": "Break", "준비시간": "Preparation time",
}
TIME_LABEL = "|".join(r"\s*".join(term) for term in TIME_QUALIFIERS)
NOTE_FIELDS = ("operating_hours_raw", "closed_day", "closed_day_raw", "break_times_raw", "last_order_raw")
ABOUT_FIELDS = ("detailed_category", "food_type", "description_summary", "representative_menu",
                "menu_raw", "representative_activity", "activity_raw")
DISTRICTS = {
    "강서구": "Gangseo-gu", "금정구": "Geumjeong-gu", "기장군": "Gijang-gun",
    "남구": "Nam-gu", "동구": "Dong-gu", "동래구": "Dongnae-gu", "부산진구": "Busanjin-gu",
    "북구": "Buk-gu", "사상구": "Sasang-gu", "사하구": "Saha-gu", "서구": "Seo-gu",
    "수영구": "Suyeong-gu", "연제구": "Yeonje-gu", "영도구": "Yeongdo-gu",
    "중구": "Jung-gu", "해운대구": "Haeundae-gu",
}
PROVENANCE_FIELDS = {
    "description_summary": ("description_source_url", "description_source_type", "description_basis", "description_checked_at"),
    "detailed_category": ("category_source_url", "category_checked_at"),
    "food_type": ("food_type_source_url",),
    "representative_menu": ("menu_source_url", "menu_checked_at"),
    "menu_raw": ("menu_source_url", "menu_checked_at"),
    "representative_activity": ("activity_source_url", "activity_checked_at"),
    "activity_raw": ("activity_source_url", "activity_checked_at"),
}


@cache
def _catalogue():
    return tuple(json.loads((DATA / name).read_text(encoding="utf-8")) for name in
                 ("poi_glossary.json", "poi_visitor_copy.json", "poi_romanized_addresses.json"))


@cache
def _place_translations():
    with gzip.open(DATA / "poi_translations.json.gz", "rt", encoding="utf-8") as stream:
        return json.load(stream)


@cache
def english_source_copy():
    with gzip.open(DATA / "poi_english_source_copy.json.gz", "rt", encoding="utf-8") as stream:
        return json.load(stream)


def matching_english_sources(poi_id, name):
    return [record for record in english_source_copy().get(poi_id, ()) if record["name_ko"] == source_text(name)]


def _source_revision(key, raw, metadata, name_ko):
    values = [raw, *(source_text(metadata.get(field)) for field in PROVENANCE_FIELDS.get(key, ()))]
    if key == "name":
        values.append(source_text(name_ko))
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode("utf-8")).hexdigest()


def source_text(value):
    value = value.strip() if isinstance(value, str) else ""
    return value if value.casefold() not in MISSING else None


def _unique_sentences(text):
    # Match complete duplicate sentences, allowing whitespace differences only.
    seen = set()
    parts = []
    duplicate = False
    for part in SENTENCE_BREAK.split(text):
        sentence = part.strip()
        if not sentence:
            continue
        key = " ".join(sentence.split())
        # A section heading or fragment can legitimately recur in separate blocks.
        if sentence[-1] in ".!?。" and key in seen:
            duplicate = True
            continue
        seen.add(key)
        parts.append(sentence)
    return " ".join(parts) if duplicate else text


def _copy(source, *, ko=None, en=None):
    source_lang = "ko" if HANGUL.search(source) else "en" if re.search(r"[A-Za-z]", source) else "und"
    return {"source": source, "source_lang": source_lang, "ko": ko, "en": en}


def _menu(text, terms):
    if text in terms:
        return terms[text]
    prefix = "대표 메뉴: "
    if text.startswith(prefix):
        translation = _menu(text[len(prefix):], terms)
        return f"Signature menu: {translation}" if translation else None
    items = text.split(" / ")
    if len(items) > 1 and all(item in terms for item in items):
        return " / ".join(terms[item] for item in items)
    return None


def _description(text, glossary, menu):
    # Apply the same language to catalogue-generated summaries only when every item is known.
    match = re.fullmatch(r"(.+?)(?:으)?로 분류되며, 확인된 메뉴에는 (.+) 등이 있다\.", text)
    if match:
        category = glossary.get(match[1])
        dishes = _menu(match[2].replace(", ", " / "), menu)
        if category and dishes:
            return f"Category: {category}. Reported menu items include {dishes.replace(' / ', ', ')}."
    return None


def _note_en(text, terms):
    if text in terms:
        return terms[text]
    if title := re.fullmatch(r"(기본 영업시간|공휴일): (.+)", text):
        detail = _note_en(title[2], terms)
        if detail:
            return f"{'Regular hours' if title[1] == '기본 영업시간' else 'Public holidays'}: {detail}"
    # Recognize complete, simple fields. A partially translated condition could change a schedule's meaning.
    if not HANGUL.search(text):
        return text
    if match := re.fullmatch(r"(\d{1,2}/\d{1,2})\(([월화수목금토일])\)(?:\s*(휴무))?", text):
        return f"{WEEKDAYS[match[2]]} ({match[1]})" + (" closed" if match[3] else "")
    if match := re.fullmatch(r"([월화수목금토일])\s*\((\d{1,2}/\d{1,2})\)", text):
        return f"{WEEKDAYS[match[1]]} ({match[2]})"
    if match := re.fullmatch(r"(\d{1,2}/\d{1,2}\([월화수목금토일]\))\s*~\s*(\d{1,2}/\d{1,2}\([월화수목금토일]\))", text):
        return f"{_note_en(match[1], terms)} – {_note_en(match[2], terms)}"
    if match := re.fullmatch(r"(매일|평일|주말)\s+(\d{1,2}:\d{2}\s*[-~–]\s*\d{1,2}:\d{2})", text):
        return f"{terms[match[1]]}: {match[2]}"
    if match := re.fullmatch(r"(\d{1,2}:\d{2})\s*(접수\s*마감|입장\s*마감)", text):
        return f"{'Last admission' if '입장' in match[2] else 'Registration closes'} at {match[1]}"
    if match := re.fullmatch(rf"({TIME_SPAN})\s*(브레이크\s*타임|휴게\s*시간|라스트\s*오더)", text):
        return match[1]
    # Keep the times and punctuation verbatim. Release the rendering only if every phrase was recognized.
    if re.search(TIME, text):
        translated = re.sub(
            rf"({TIME_LABEL})\s*:?\s*({TIME_SPAN})",
            lambda match: f"{TIME_QUALIFIERS[''.join(match[1].split())]} {match[2]}",
            text,
        )
        translated = re.sub(
            rf"({TIME_SPAN})\s*({TIME_LABEL})",
            lambda match: f"{TIME_QUALIFIERS[''.join(match[2].split())]} {match[1]}",
            translated,
        )
        translated = re.sub(
            r"([월화수목금토일])(?:요일)?\s*[~–]\s*([월화수목금토일])(?:요일)?",
            lambda match: f"{WEEKDAYS_FULL[match[1]]}–{WEEKDAYS_FULL[match[2]]}",
            translated,
        )
        translated = re.sub(r"매일|평일|주말", lambda match: terms[match[0]], translated)
        if not HANGUL.search(translated):
            return translated
    if match := re.fullmatch(r"(매주\s*)?([월화수목금토일])요일\s*~\s*([월화수목금토일])요일", text):
        return ("Every " if match[1] else "") + f"{WEEKDAYS_FULL[match[2]]}–{WEEKDAYS_FULL[match[3]]}"
    fragments = [part.strip() for part in re.split(r",|\s+/\s+", text)]
    translated = []
    for part in fragments:
        if part in terms:
            translated.append(terms[part])
        elif match := re.fullmatch(r"(매주\s*)?([월화수목금토일])요일(?:\s*휴무)?", part):
            translated.append(("Every " if match[1] else "") + WEEKDAYS[match[2]])
        elif len(fragments) > 1 and (translation := _note_en(part, terms)):
            translated.append(translation)
        else:
            return None
    return ", ".join(translated)


def _reported_rows(raw, key):
    """Read visitor text from the retained source, excluding JSON transport fields."""
    if raw[0] not in "[{":
        return [(None, raw)]
    try:
        data = json.loads(raw)
    except ValueError:
        return [(None, raw)]
    if isinstance(data, list):
        result = []
        for item in data:
            if not isinstance(item, dict):
                continue
            day = item.get("day") or item.get("day_of_the_week_desc")
            values = item.get("breaks") or item.get("last_order") or [item.get("off_days_desc")]
            if isinstance(values, str):
                values = [values]
            result.extend((day, value) for value in values if source_text(value))
        return result
    if key != "operating_hours_raw" or not isinstance(data, dict):
        return []
    result = []
    for section, field in (("all", "periods"), ("week_from_today", "week_periods")):
        for period in (data.get(section) or {}).get(field, []):
            for day in period.get("days") or []:
                label = day.get("day_of_the_week_desc") or day.get("day_of_the_week")
                title = period.get("period_title")
                value = (day.get("on_days") or {}).get("start_end_time_desc") or day.get("off_days_desc")
                if source_text(value):
                    result.append((label, f"{title}: {value}" if title else value))
    headline = data.get("headline_addition") or {}
    result.extend((None, headline[k]) for k in ("days_off_desc", "current_off_day_desc") if source_text(headline.get(k)))
    return result


def _category(source, glossary):
    path = glossary["category_codes"].get(source, source)
    terms = [term.strip() for term in path.split(">")]
    english = glossary["category_terms"]
    korean = glossary["category_ko_overrides"]
    ko = " > ".join(korean.get(term, term) for term in terms)
    en = " > ".join(english[term] for term in terms) if all(term in english for term in terms) else None
    return (ko if ko != source else None, en)


def visitor_fields(metadata, address, *, poi_id=None, name=None, name_ko=None, category=None, area=None, build=False):
    """Return bilingual display values bound to the current copy and its source evidence."""
    glossary, reviewed, addresses = _catalogue()
    translations = {**glossary["menu_terms"], **reviewed["menu_terms"]}
    activities = {**glossary["activity_terms"], **reviewed["activity_terms"]}
    stored = _place_translations().get(poi_id, {}) if poi_id and not build else {}
    sources = {**{key: metadata.get(key) for key in ABOUT_FIELDS},
               "name": name, "category": category, "area": area, "address": address}
    fields = {}
    for key, value in sources.items():
        raw = source_text(value)
        if not raw:
            continue
        revision = _source_revision(key, raw, metadata, name_ko)
        if approved := stored.get(key, {}).get(revision):
            fields[key] = {**_copy(raw), **approved, "source_revision": revision}
            continue
        ko = en = None
        extra = {}
        if key == "name":
            official = glossary["official_place_names"].get(poi_id, {}) if build else {}
            ko = source_text(name_ko)
            if official.get("ko") == raw:
                en = official["en"]
                extra["source_url"] = official["source_url"]
            elif build:
                en = reviewed.get("name_terms", {}).get(raw)
        elif key in ("category", "detailed_category", "food_type"):
            ko, en = _category(raw, glossary)
        elif key == "area":
            en = DISTRICTS.get(raw)
        elif key == "address":
            en = addresses.get(raw)
        elif key == "description_summary":
            ko = _unique_sentences(raw)
            descriptions = reviewed["descriptions"]
            edit = descriptions.get(raw, descriptions.get(ko, {})) if build else {}
            en = edit.get("en") or _description(ko, glossary["category_terms"], translations)
            ko = edit.get("ko", ko)
        else:
            en = _menu(raw, translations) if key in ("representative_menu", "menu_raw") else activities.get(raw)
        if key == "menu_raw" and not en and " / " in raw:
            items = [_copy(item, en=_menu(item, translations)) for item in raw.split(" / ")]
            if any(item["en"] for item in items):
                extra["parts"] = items
        fields[key] = {**_copy(raw, ko=ko if ko != raw else None, en=en), **extra, "source_revision": revision}
    return fields


def poi_visitor_fields(poi, metadata):
    return visitor_fields(metadata, poi.road_address or poi.address, poi_id=poi.id, name=poi.name,
                          name_ko=poi.name_ko, category=poi.category, area=poi.area)


def official_name_matches(query):
    term = query.casefold()
    return [poi_id for poi_id, fields in _place_translations().items()
            if any(term in copy.get("en", "").casefold() for copy in fields.get("name", {}).values())]


def official_detail_copy(poi, fields):
    """Provider facts for display. The provider's schedules never feed availability."""
    reports = []
    for record in matching_english_sources(poi.id, poi.name):
        source = {key: record[key] for key in ("provider", "source_id", "source_url", "source_date")}
        for key, value in record["fields"].items():
            catalogue = fields.get("description_summary" if key == "description" else key, {})
            raw = value["text"]
            if key == "name" or raw in (catalogue.get("en"), catalogue.get("source")):
                continue
            reports.append({**source, "field": key, "source_field": value["source_field"], "copy": _copy(raw)})
    return reports


def operating_copy(metadata, normalized=None):
    hours_terms = _catalogue()[1]["hours_terms"]
    notes = {}
    usable = metadata.get("collection_status") in (None, "FOUND", "VARIABLE_HOURS")
    for key in NOTE_FIELDS if usable else ():
        if not (raw := source_text(metadata.get(key))):
            continue
        entries = {}
        for day, value in _reported_rows(raw, key):
            value = value.strip()
            translation = _note_en(value, hours_terms)
            if day:
                day_text = WEEKDAYS.get(day) or _note_en(day, hours_terms)
                translation = f"{day_text}: {translation}" if day_text and translation else None
                value = f"{day}: {value}"
            translation = hours_terms.get(value, translation)
            entries.setdefault(value, _copy(value, en=translation))
        if entries:
            notes[key] = list(entries.values())
    if notes.get("closed_day") == notes.get("closed_day_raw"):
        notes.pop("closed_day_raw", None)
    reports = []
    for evidence in (normalized or {}).get("evidence") or []:
        hours = source_text(evidence.get("hours_text"))
        closure = source_text(evidence.get("closure_text"))
        if not hours and not closure:
            continue
        reports.append({
            "source": evidence.get("source"),
            "source_url": evidence.get("source_url") or evidence.get("source_endpoint"),
            "source_id": evidence.get("source_id"),
            "match_basis": evidence.get("match_basis"),
            "observed_at": evidence.get("fetched_at_utc"),
            "hours": _copy(hours, en=_note_en(hours, hours_terms)) if hours else None,
            "closure": _copy(closure, en=_note_en(closure, hours_terms)) if closure else None,
        })
    return {"hours_notes": notes, "schedule_reports": reports}
