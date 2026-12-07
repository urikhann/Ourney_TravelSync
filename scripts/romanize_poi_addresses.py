"""Build the display-only address lookup with korean-romanizer 0.28.0."""

import csv
import json
import re
from pathlib import Path

from korean_romanizer.romanizer import Romanizer


DATA = Path(__file__).resolve().parents[1] / "src" / "ourney_travelsync" / "data"
HANGUL = re.compile(r"[가-힣]+")
CITY = re.compile(r"^부산(?:광역시)?\s+")
ADMIN = re.compile(r"^([가-힣]+?)(구|군|읍|면|동|가|리)(\d*가)?$")
ROAD = re.compile(r"^([가-힣0-9·]+?)(대로|로|길)(\d+(?:번길|길))?$")
SUFFIX = {"구": "gu", "군": "gun", "읍": "eup", "면": "myeon", "동": "dong",
          "가": "ga", "리": "ri", "대로": "daero", "로": "ro", "길": "gil"}


def romanize(text):
    return HANGUL.sub(lambda match: Romanizer(match[0]).romanize().capitalize(), text)


def component(stem, suffix, extra):
    extra = extra.replace("번길", "beon-gil").replace("길", "gil").replace("가", "-ga") if extra else ""
    return f"{romanize(stem)}-{SUFFIX[suffix]}{extra}"


def address_label(source):
    city = CITY.match(source)
    if not city:
        # Preserve any nonstandard address format by transliterating individual words.
        return romanize(source)
    tokens = source[city.end():].split()
    area = []
    while len(tokens) > 2 and (match := ADMIN.fullmatch(tokens[0])):
        area.append(component(*match.groups()))
        tokens.pop(0)
    if len(tokens) >= 2 and (road := ROAD.fullmatch(tokens[0])) and re.fullmatch(r"\d+(?:-\d+)?", tokens[1]):
        road_name = component(*road.groups())
        detail = " ".join([tokens[1], road_name, *(romanize(token) for token in tokens[2:])])
    else:
        detail = " ".join(romanize(token) for token in tokens)
    return ", ".join(filter(None, (detail, *reversed(area), "Busan")))


def main():
    labels = {}
    for path in sorted(DATA.glob("travelsync_poi_metadata_enriched_v[345].csv")):
        with path.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                for field in ("address", "road_address"):
                    source = row[field].strip()
                    if HANGUL.search(source):
                        labels[source] = address_label(source)
    (DATA / "poi_romanized_addresses.json").write_text(
        json.dumps(labels, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
