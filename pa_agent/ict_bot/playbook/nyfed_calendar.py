"""Dated NY Fed relay pages with explicit BLS origin links and Eastern clocks."""

import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

from .economic import MONTHS, REQUIRED, event_kind, local_stamp


def nyfed_url(year, month):
    return f"https://www.newyorkfed.org/research/calendars/i-{MONTHS[month - 1][:3].lower()}{year % 100:02}.html"


class CalendarCells(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.cell = None
        self.link = None
        self.pending = None
        self.cells = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "td":
            if self.cell is not None:
                raise ValueError("nested official relay calendar cells")
            classes = attributes.get("class", "").split()
            if any(name in classes for name in ("ts-data-table-head", "somatdR")):
                self.cell = {"header": "ts-data-table-head" in classes, "parts": [], "links": []}
        elif tag == "a" and self.cell is not None:
            if self.link is not None:
                raise ValueError("nested official relay links")
            self.link = {"href": attributes.get("href", ""), "parts": []}
            self.pending = None

    def handle_endtag(self, tag):
        if tag == "a" and self.link is not None:
            self.link["tail"] = []
            self.cell["links"].append(self.link)
            self.pending = self.link
            self.link = None
        elif tag == "td" and self.cell is not None:
            if self.link is not None:
                raise ValueError("unclosed official relay link")
            self.cells.append(self.cell)
            self.cell = None
            self.pending = None

    def handle_data(self, value):
        if self.cell is not None:
            self.cell["parts"].append(value)
        if self.link is not None:
            self.link["parts"].append(value)
        elif self.pending is not None:
            self.pending["tail"].append(value)


def nyfed_events(raw, year, month):
    if "all Eastern Time" not in raw or "research-table-1col" not in raw:
        raise ValueError("official relay lacks calendar or time-zone identity")
    parser = CalendarCells()
    parser.feed(raw)
    parser.close()
    headers = [" ".join(" ".join(cell["parts"]).split()) for cell in parser.cells if cell["header"]]
    if parser.cell is not None or headers != [f"{MONTHS[month - 1]} {year}"]:
        raise ValueError("official relay month is missing or ambiguous")
    events = {}
    for cell in parser.cells:
        text = " ".join(" ".join(cell["parts"]).split())
        for link in cell["links"]:
            title = " ".join(" ".join(link["parts"]).split())
            kind = event_kind("bls", title)
            if kind is None:
                continue
            url = urlsplit(link["href"])
            if url.scheme != "https" or url.netloc != "www.bls.gov":
                raise ValueError("official relay omits its BLS origin")
            day = re.match(r"^(\d{1,2})\s", text)
            tail = " ".join(" ".join(link["tail"]).split())
            time = re.fullmatch(r"\((\d{2}):(\d{2})\)", tail)
            if day is None or time is None:
                raise ValueError("official relay lacks one explicit event date and time")
            hour, minute = map(int, time.groups())
            stamp = local_stamp(year, month, int(day[1]), hour, minute)
            uid = f"nyfed:{kind}:{stamp}"
            if uid in events:
                raise ValueError("official relay repeats an economic event")
            events[uid] = {"uid": uid, "kind": kind, "scheduled": stamp}
    if not REQUIRED["bls"] <= {row["kind"] for row in events.values()}:
        raise ValueError("official relay does not establish BLS family coverage")
    return sorted(events.values(), key=lambda row: (row["scheduled"], row["kind"]))
