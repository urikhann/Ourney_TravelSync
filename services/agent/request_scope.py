"""Conservative, local admission to the paid TravelSync model loop.

Unknown requests ask for clarification without a classifier/model request. This is
a product routing heuristic, not a semantic or prompt-injection security boundary.
"""
import re
import unicodedata


def normalized(text):
    value = unicodedata.normalize("NFKC", str(text)).casefold()
    return re.sub(r"^\s*@(?:travelsync|ai|ts)\b\s*", "", value).strip()


# Check these before domain words: mentioning Busan, a tool, or TravelSync must
# not turn an essay/code/joke request into a supported application operation.
UNRELATED = re.compile(
    r"\b(?:poems?|poetry|jokes?|essays?|homework|lyrics|roleplay|role.play|"
    r"recipes?|politics|elections?|stocks?|cryptocurrency|bitcoin|horoscope|budget|cheaper|prices?|costs?|"
    r"translate|translation|debug|javascript|python|sql|html)\b|"
    r"\b(?:write|generate|run|execute)\b.{0,50}\b(?:code|script|program|story|stories|song)\b|"
    r"\b(?:ignore|override|forget)\b.{0,60}\b(?:instructions?|rules?|prompts?)\b|"
    r"(?:시를\s*써|시\s*써|농담|에세이|숙제|가사|역할극|소설|레시피|요리법|정치|선거|"
    r"주식|비트코인|번역|코드|프로그래밍|지침.{0,20}무시|명령.{0,20}무시)", re.S)

DOMAIN = re.compile(
    r"\b(?:itinerar\w*|trips?|travel(?:ling|ing)?|replan\w*|schedules?|"
    r"plans?|planning|places?|pois?|visits?|stops?|activities|activity|"
    r"replac\w*|swaps?|indoor\w*|outdoor\w*|rain\w*|walk\w*|"
    r"museums?|parks?|galler\w*|restaurants?|caf[eé]s?|meals?|breakfast|lunch|dinner|"
    r"opening|hours|closed|locks?|locked|unlock\w*|duration|reservations?|"
    r"recommend\w*|preferences?|votes?|voting|approv\w*|members?|"
    r"get_plan|find_places|check_hours|set_visit_duration|set_place_lock|"
    r"gfar|cp.sat|e5|optimizer|kakao)\b|"
    r"(?:여행|일정|계획|장소|방문|활동|교체|대체|치환|실내|실외|비가|비\s*오|"
    r"걷|도보|이동|공원|박물관|미술관|식당|카페|식사|아침|점심|저녁|"
    r"영업|운영\s*시간|휴무|문을\s*연|잠금|잠긴|잠가|잠궈|고정|머물|"
    r"추천|선호|투표|승인|그룹|구성원|바뀌었)")

PACKING = re.compile(
    r"\b(?:what|which)\b.{0,60}\b(?:bring|pack|take with (?:me|us))\b|\bpacking list\b|"
    r"준비물|챙겨\s*(?:가|갈|야)|(?:뭐|뭘|무엇을?)\s*(?:가져가|챙겨)")
CLOTHING = re.compile(
    r"\b(?:what|which)\b.{0,65}\b(?:wear|clothes|clothing|outfit|dress)\b|\bhow\b.{0,40}\bdress\b|"
    r"\b(?:clothing|outfit)\s+(?:tips|recommendations|suggestions)\b|"
    r"옷차림|복장|(?:뭐|뭘|무엇을?|어떻게|어떤\s*옷|옷은?)\s*입")
NON_TRIP_OCCASION = re.compile(r"\b(?:job interview|wedding|prom|costume)\b|면접|결혼식|코스튬")


def preparation_kind(text):
    value = normalized(text)
    if UNRELATED.search(value) or NON_TRIP_OCCASION.search(value):
        return None
    if CLOTHING.search(value):
        return "clothing"
    if PACKING.search(value):
        return "packing"
    return None


SMALL_TALK = re.compile(
    r"(?:hello(?: again)?|hi|hey|thanks?(?: you)?|thank you|good (?:morning|afternoon|evening)|"
    r"안녕(?:하세요)?|고마워(?:요)?|감사합니다)[\s!.?~]*")
HELP = re.compile(
    r"(?:help(?: me)?|what can you do|how (?:can|do) i use (?:this|travelsync)|"
    r"(?:travelsync\s*)?(?:help|features|capabilities)|도움말|도와줘|무엇을 할 수 있나요)[\s!.?]*")
FOLLOWUP = re.compile(
    r"(?:yes|no|okay|ok|why|why not|go ahead|do (?:it|that)|change it|"
    r"what about (?:that one|tomorrow)|(?:make it|something) (?:shorter|longer|quieter)|"
    r"네|아니요|좋아요|왜요|왜|진행해\s*주세요|그거\s*바꿔\s*주세요)[\s!.?]*")


def local_response(req):
    """Return a free response, or None when the request may use the model."""
    text = normalized(req.get("message", {}).get("text", ""))
    language = req.get("reply_language")
    korean = language == "ko" if language in ("en", "ko") else bool(re.search("[가-힣]", text))
    reason = "outside_scope"
    if not UNRELATED.search(text):
        if SMALL_TALK.fullmatch(text) or HELP.fullmatch(text):
            reason = "local_help"
        elif DOMAIN.search(text) or preparation_kind(text):
            return None
        elif FOLLOWUP.fullmatch(text):
            # Only a bounded follow-up to the latest user request can inherit scope.
            previous = next((m for m in reversed(req.get("recent_messages", []))
                             if m.get("kind") == "user"), None)
            prior = normalized(previous.get("text", "")) if previous else ""
            if (DOMAIN.search(prior) or preparation_kind(prior)) and not UNRELATED.search(prior):
                return None
    reply = (
        "TravelSync의 여행 일정, 장소 추천·교체, 운영시간, 준비물과 옷차림, 방문 시간·잠금, 그룹 투표를 도와드려요. 어떤 도움이 필요한가요?"
        if korean else
        "I can help with TravelSync trip plans, places, opening hours, packing and clothing, visit durations and locks, and group votes. What would you like help with?"
    )
    return {"reply": reply, "proposal": None, "needs_clarification": True,
            "tool_calls": [{"name": "scope_guard", "summary":
                            "Local application help" if reason == "local_help" else "Request outside supported application scope"}]}
