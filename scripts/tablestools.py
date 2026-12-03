import re
from bs4 import BeautifulSoup

# how many crore one unit is worth (1 crore = 10 million = 100 lakh)
UNIT_TO_CRORE = {"crore": 1.0, "lakh": 0.01, "million": 0.1,
                 "billion": 100.0, "thousand": 0.0001}

def _clean_cell(text):
    return re.sub(r"\s+", " ", text).strip()

def _read_html_tables(md_text):
    tables, last_end = [], 0
    for m in re.finditer(r"<table.*?</table>", md_text, flags=re.S | re.I):
        before = md_text[max(last_end, m.start() - 1500):m.start()]
        lines = [ln.strip() for ln in re.sub(r"<[^>]+>", "\n", before).splitlines()
                 if ln.strip()]
        context = " ".join(lines[-4:])           # heading / unit text before the table
        soup = BeautifulSoup(m.group(0), "lxml")
        rows = []
        for tr in soup.find_all("tr"):
            cells = [_clean_cell(td.get_text(" ")) for td in tr.find_all(["td", "th"])]
            if any(cells):
                rows.append(cells)
        tables.append({"context": context, "rows": rows})
        last_end = m.end()
    return tables

def _make_pipe_table(lines, context):
    rows = []
    for ln in lines:
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c) or c == "" for c in cells):
            continue
        rows.append(cells)
    return {"context": " ".join(context), "rows": rows}

def _read_pipe_tables(md_text):
    tables, current, context = [], [], []
    for line in md_text.splitlines():
        s = line.strip()
        if s.startswith("|"):
            current.append(s)
            continue
        if current:
            tables.append(_make_pipe_table(current, context))
            current, context = [], []
        if s:
            context = (context + [s])[-4:]
    if current:
        tables.append(_make_pipe_table(current, context))
    return tables

def read_tables(md_text):
    return _read_html_tables(md_text) + _read_pipe_tables(md_text)

def to_number(text):
    """'(1,234.5)' -> -1234.5 ; '-' -> None ; '1.49%' -> 1.49 ; '4,82,797' -> 482797"""
    t = (text.replace("−", "-").replace("₹", "").replace(",", "")
             .replace(" ", "").replace("*", ""))
    t = re.sub(r"(?i)^rs\.?", "", t)
    if t in ("", "-", "–", "—") or t.lower() in ("na", "n/a", "nil"):
        return None
    neg = t.startswith("(") and t.endswith(")")
    t = t.strip("()").rstrip("%")
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v

def detect_unit(text):
    t = text.lower().replace("‘", "'").replace("’", "'")

    if (re.search(r"000['’]?s\s+omitted", t)
            or "'000" in t
            or "in thousand" in t):
        return "thousand"

    m = re.search(
        r"(?:\bin\s+|₹\s*|rs\.?\s*)(crores?|lakhs?|millions?|billions?|thousands?)",
        t
    )
    if m:
        return m.group(1).rstrip("s")

    return None

def clean_label(text):
    """'**I. Net Profit**' -> 'net profit' """
    t = text.lower()
    t = re.sub(r"\*+|\[.*?\]", "", t)
    t = re.sub(r"^\s*(\(?[ivxlc]+\)|\(?[a-z]\)|\d+[.)]|[ivxlc]+\.)\s*", "", t)
    return re.sub(r"\s+", " ", t).strip(" :-")