"""Packing and clothing advice based on the saved itinerary."""
import re

from request_scope import normalized, preparation_kind


DAY_NUMBER = re.compile(r"\bday\s*(\d{1,3})\b|(\d{1,3})\s*일\s*차")
ORDINALS = {"first": 1, "second": 2, "third": 3, "첫째": 1, "둘째": 2, "셋째": 3}
ORDINAL_DAY = re.compile(r"\b(first|second|third)\s+day\b|(첫째|둘째|셋째)\s*날")
DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
COAST = re.compile(r"\b(?:beach|coast(?:al)?|seaside|shore)\b|해수욕장|해변|해안")
TRAIL = re.compile(r"\b(?:hiking|trails?|trekking)\b|등산|트레킹|둘레길")


def requested_day(text):
    value = normalized(text)
    if match := DAY_NUMBER.search(value):
        return int(match[1] or match[2])
    if match := ORDINAL_DAY.search(value):
        return ORDINALS[match[1] or match[2]]
    if match := DATE.search(value):
        return match.group()
    return None


def advice(req, data, korean):
    text = req["message"]["text"]
    kind = preparation_kind(text)
    if kind is None:
        return None

    itinerary = sorted(data.get_plan().get("plan") or [], key=lambda day: day["date"])
    day = requested_day(text)
    selected = itinerary
    if itinerary and day is not None:
        selected = [d for i, d in enumerate(itinerary, 1) if day in (i, d["date"])]
        if not selected:
            dates = ", ".join(d["date"] for d in itinerary)
            reply = (f"해당 날짜는 저장된 일정에 없어요. {dates} 중 어느 날의 준비물이 궁금하세요?"
                     if korean else f"That day is outside the saved itinerary. Which date do you mean? {dates}")
            return result(reply, clarify=True)

    visits = [v for d in selected for v in d["items"]]
    names = list(dict.fromkeys(v["name"] for v in visits if v.get("name") and v["name"] != v.get("poi_id")))
    names_summary = ", ".join(names[:3])
    coast = any(COAST.search(f"{v.get('category') or ''} {v.get('name') or ''}".casefold()) for v in visits)
    trail = any(TRAIL.search(f"{v.get('category') or ''} {v.get('name') or ''}".casefold()) for v in visits)

    if not itinerary:
        intro = ("아직 저장된 일정이 없어서 부산 여행의 기본 준비물을 추천해 드릴게요."
                 if korean else "There’s no saved itinerary yet, so here are the basics for your Busan trip.")
    elif day is None:
        intro = ("저장된 여행 일정을 기준으로 추천해 드릴게요."
                 if korean else "Here’s what I’d recommend based on your saved itinerary.")
    else:
        index = itinerary.index(selected[0]) + 1
        date = selected[0]["date"]
        intro = f"{index}일차({date}) 일정에 맞춰 추천해 드릴게요." if korean else f"For Day {index} ({date}), here’s what I’d recommend."
    if names_summary:
        intro += (f" 일정에는 {names_summary} 등이 있어요." if korean else f" Scheduled stops include {names_summary}.")

    if kind == "clothing":
        tips = ["걷기 편한 운동화와 벗었다 입기 쉬운 겉옷을 추천해요."] if korean else [
            "Wear comfortable walking shoes and layers you can easily add or take off."]
    else:
        tips = ["물, 휴대폰 보조배터리, 그리고 해당되는 경우 예약 확인서나 입장권을 챙기세요."] if korean else [
            "Pack water, a phone power bank, and any tickets or booking confirmations you need."]
    if coast:
        tips.append("해변에서 바람이 강하면 얇은 방풍 겉옷이 유용해요." if korean
                    else "For coastal stops, bring a light windbreaker if it’s breezy.")
    if trail:
        tips.append("등산이나 트레킹에는 미끄럼 방지 신발과 여분의 물을 추천해요." if korean
                    else "For trail stops, wear shoes with good grip and carry extra water.")
    tips.append("출발 전에 예보를 확인하고, 비 소식이 있으면 작은 우산이나 방수 겉옷을 챙기세요." if korean
                else "Check the forecast before leaving. If rain is expected, bring a compact umbrella or a waterproof layer.")
    return result(intro + "\n\n" + "\n".join(f"- {tip}" for tip in tips))


def result(reply, *, clarify=False):
    return {"reply": reply, "proposal": None, "needs_clarification": clarify,
            "tool_calls": [{"name": "get_plan", "summary": "Read the plan"}]}
