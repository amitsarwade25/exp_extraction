"""
Quantitative extraction V2: any bank, any fiscal year. Run from the project root:

    python -m scripts.extract_quant_v2

It reads every parsed annual report (.md with HTML tables) in parsed_reports/ and finds out by itself which fiscal year
a report is for, on which date the bank's year ends, and in which currency and units it is written. The short name of
the bank comes from the file name, e.g. AXIS_AR_24.md -> AXIS. To set name or year by hand, add parsed_reports/reports.csv
with the columns file, company, fiscal_year.

    python -m scripts.extract_quant_v2 --only AXIS KOTAK      only these banks
    python -m scripts.extract_quant_v2 --reports other_folder --out extracted_data/quant_other
    python -m scripts.extract_quant_v2 --years 3              three fiscal years from each report, where printed

Several reports of one bank are combined: the value for a year is taken from the report of that year, and
restatements.csv lists where a later report prints another figure for it.

Writes extracted_data/quant_v2/ only (V1 scripts, their outputs and Neo4j are not touched). The year of a number comes
from the heading of its own column, the basis from the section the table is in, a value found in several places is
compared across them, and every record keeps its line number and the text it was read from. Standard library only.
"""
import argparse, csv, json, re
from collections import defaultdict
from html.parser import HTMLParser
from pathlib import Path

from scripts.quant_rules_v2 import (UNIT_TO_CRORE, METRICS, TEXT_METRICS, TEXT_RANGE, NOT_A_VALUE,
                                    OTHER_COMPANY, DERIVED, GROUPS, FIELD_GROUP, TEXT_COUNTS, COUNT_DEFINITION, EXCEPTIONAL,
                                    DERIVED_NOTE, LOOSE_PL, LOOSE_BS, DATED_COUNTS, STAFF_TABLE, FRAUD_SENTENCE)

ROOT = Path(__file__).resolve().parent.parent
CAL = {"month": 3}                   # month in which the fiscal year of the report being read ends (set by calendar_of)
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
DATES = [re.compile(p, re.I) for p in (
    r"\b(?P<d>\d{1,2})\s*(?:st|nd|rd|th)?\s*[-/., ]?\s*(?P<m>" + MON + r")\s*,?\s*[-/.’'` ]?\s*(?P<y>\d{4}|\d{2})\b(?!\s*[-–]\s*\d{2}\b)",
    r"\b(?P<m>" + MON + r")\s*(?P<d>\d{1,2})\s*(?:st|nd|rd|th)?\s*,?\s*(?P<y>\d{4})\b",
    r"\b(?P<d>\d{1,2})\s*[./-]\s*(?P<n>\d{1,2})\s*[./-]\s*(?P<y>\d{4}|\d{2})\b",
    r"\b(?P<m>" + MON + r")\s*[-,’'` ]\s*(?P<y>\d{4}|\d{2})\b(?!\s*,?\s*\d)")]


def dates_in(text):
    """all calendar dates in a text as (year, month), in reading order"""
    found, t = [], text
    for p in DATES:
        def take(m):
            g = m.groupdict()
            y = int(g["y"]) + (2000 if len(g["y"]) == 2 else 0)
            mo = MONTHS.index(g["m"][:3].lower()) + 1 if g.get("m") else int(g["n"])
            if 1 <= mo <= 12 and 1950 <= y <= 2099 and 1 <= int(g.get("d") or 1) <= 31:
                found.append((m.start(), y, mo))
                return " " * len(m.group(0))
            return m.group(0)
        t = p.sub(take, t)
    return [(y, mo) for _, y, mo in sorted(found)], t


# ------------------------------------------------------------------ 1. tables
class TableParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows, self.cell, self.sup = [], None, False

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.close_cell()
            self.rows.append([])
        elif tag in ("td", "th"):
            self.close_cell()
            a = dict(attrs)
            self.cell = [[], span(a.get("colspan")), span(a.get("rowspan"))]
        elif tag == "br" and self.cell:
            self.cell[0].append(" ")
        elif tag == "sup":
            self.sup = True

    def handle_endtag(self, tag):
        if tag in ("td", "th", "tr", "table"):
            self.close_cell()
        elif tag == "sup":
            self.sup = False

    def handle_data(self, data):
        if self.cell and not (self.sup and "".join(self.cell[0]).strip() and re.fullmatch(r"[\d\s,.&*#$@^()]+", data)):
            self.cell[0].append(data)                          # a raised number is the number of a footnote, not part of the text

    def close_cell(self):
        if self.cell:
            if not self.rows:
                self.rows.append([])
            self.sup = False
            self.rows[-1].append((re.sub(r"\s+", " ", "".join(self.cell[0])).strip(), self.cell[1], self.cell[2]))
            self.cell = None


def span(v):
    v = re.sub(r"\D", "", v or "")
    return max(1, int(v)) if v else 1


def expand(raw):
    """rowspan and colspan written out, so that column i of a data row stands under column i of the heading"""
    carry, out = {}, []
    for cells in raw:
        row, c, k = [], 0, 0
        while k < len(cells) or c in carry:
            if c in carry:
                left, text = carry[c]
                row.append(text)
                if left > 1:
                    carry[c] = (left - 1, text)
                else:
                    del carry[c]
                c += 1
                continue
            text, cs, rs = cells[k]
            k += 1
            for _ in range(cs):
                row.append(text)
                if rs > 1:
                    carry[c] = (rs - 1, text)
                c += 1
        out.append(row)
    return out


def clean_label(raw):
    """row label without numbering ("III", "A. (i)", "5.1"), notes, unit and "(I - II)" """
    t = re.sub(r"\([^)]*\b(?:note|refer|schedule)\b[^)]*\)", " ", str(raw), flags=re.I)
    t = re.sub(r"\(\s*(?:in\s*)?(?:₹|`|rs\b\.?|rupees|inr|%)[^)]*\)", " ", t, flags=re.I)
    t = re.sub(r"\(\s*(?:[IVXLCivxlc]+|[A-Za-z]{1,2}\d*|\d{1,2})(?:\s*[-+/&,–]\s*(?:[IVXLCivxlc]+|[A-Za-z]{1,2}\d*|\d{1,2}))*\s*\)(?!\s*\w)", " ", t)
    number_ = re.compile(r"^[\s*•–\-]*(?:\(?(?:[ivxlc]{1,6}|[IVXLC]{1,6}|[A-Za-z]|\d{1,2}(?:\.\d{1,2})*)[).:]\)?(?=\s*\S)|\((?:[ivxlc]{1,6}|[IVXLC]{1,6}|[A-Za-z]|\d{1,2})\)"
                         r"|(?:I{1,3}|IV|VI{0,3}|IX|XI{0,2}|XI?V|X)(?=\s+[A-Z(])|[A-H](?=\s+[IVX]{1,4}\s+[A-Z])|(?:[IVX]{1,5}|[B-H])(?=\s+[A-Z(]{2})|\d{1,2}(?:\.\d{1,2})+(?=\s)"
                         r"|\d{1,2}(?=\s+[A-Z][a-z])(?!\s+(?:Largest|Top|Months?|Years?|Days?)\b))\s*")
    while True:
        new = number_.sub("", t, count=1)
        if new == t or len(re.findall(r"[A-Za-z]", new)) < 3:
            return t
        t = new


def norm(t):
    t = clean_label(t).translate(str.maketrans("", "", "¹²³⁴⁵⁶⁷⁸⁹⁰")).lower().replace("&", " and ")
    t = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", t)).strip()
    t = re.sub(r"\b(tier|cet) ?(iii|ii|i|[123])\b", lambda m: f"{m.group(1)} {len(m.group(2)) if m.group(2)[0] == 'i' else m.group(2)}", t)
    return re.sub(r"\bnonperforming\b", "non performing", t)


def number(cell):
    s = re.sub(r"[₹`*$£€@#^¹²³⁴⁵⁶⁷⁸⁹⁰\s]|\brs\.?", "", str(cell), flags=re.I).replace("–", "-").replace("−", "-")
    neg = s.startswith(("(", "-"))
    s = re.sub(r"^\(?-?\)?", "", s).rstrip(")").rstrip("%").rstrip(")")
    if not re.fullmatch(r"\d[\d,]*(?:\.\d+)?", s):
        return None
    v = float(s.replace(",", ""))
    return -v if neg else v


def figure(cell):
    """a number, also when the unit is printed in the same cell ("₹24.48 crores")"""
    v = number(cell)
    return v if v is not None else number(re.sub(r"\s*(?:crores?|lakhs?|lacs?|millions?|billions?|cr\.?|mn|bn)\s*$", "", str(cell), flags=re.I))


UNITS = [(re.compile(p, re.I), u) for p, u in (
    (r"(?<![\d,])000\s*[’'‘]?\s*s\b|[‘'’]\s*000\b|\bin\s+000\b|\bthousands?\b", "thousand"), (r"\blakhs?\b|\blacs?\b", "lakh"),
    (r"\bmillions?\b|\bmn\b|\bmio\b|\$\s*m\b|£\s*m\b|€\s*m\b", "million"), (r"\bcrores?\b|\bcrs?\b\.?", "crore"),
    (r"\bbillions?\b|\bbn\b", "billion"), (r"\btrillions?\b", "trillion"))]


def unit_of(text):
    hits = [(m.start(), u) for p, u in UNITS for m in p.finditer(text)]
    return max(hits)[1] if hits else None


def currency_of(text):
    """currency of the report: the one named most often"""
    n = {c: len(re.findall(p, text)) for c, p in {
        "INR": r"₹|\bRs\b|\bINR\b|(?i:\bcrores?\b|\blakhs?\b|\brupees?\b)", "USD": r"\bUSD\b|US\$|\bUS dollars?\b", "$": r"(?<![A-Z])\$", "GBP": r"£|\bGBP\b",
        "EUR": r"€|\bEUR\b", "PKR": r"\bPKR\b", "BDT": r"\bBDT\b|\bTaka\b", "LKR": r"\bLKR\b", "NPR": r"\bNPR\b|\bNRs\b", "AED": r"\bAED\b",
        "SGD": r"\bSGD\b|S\$", "AUD": r"\bAUD\b|A\$", "CAD": r"\bCAD\b|C\$", "CHF": r"\bCHF\b", "JPY": r"¥|\bJPY\b", "CNY": r"\bRMB\b|\bCNY\b"}.items()}
    return max(n, key=n.get) if max(n.values()) else "INR"     # "$" = dollars, but the report does not say of which country


def period(text, fy):
    """fiscal year a column heading refers to; None = no year given; 0 = another date or more than one year.
    A fiscal year is named after the calendar year in which it ends."""
    ds, t = dates_in(text)
    if ds:
        if len(set(ds)) == 2 and re.search(r"\bto\b|[-–]", text) and max(ds)[1] == CAL["month"] and min(ds)[1] % 12 == (CAL["month"] + 1) % 12:
            ds = [max(ds)]                                     # "1 April 2023 to 31 March 2024"
        return ds[0][0] if len(set(ds)) == 1 and ds[0][1] == CAL["month"] else 0
    t = t.lower()
    ys = {int(a[:2] + b[-2:]) for a, b in re.findall(r"\b((?:19|20)\d{2})\s*[-–/]\s*(\d{4}|\d{2})\b", t)}
    if not ys:
        ys |= {2000 + int(y[-2:]) for y in re.findall(r"\b(?:f\.?y\.?|fiscal(?: year)?)\s*[’'-]?\s*(20\d{2}|\d{2})\b", t)}
    if not ys:
        ys |= {int(y) for y in re.findall(r"\b((?:19[5-9]|20\d)\d)\b", t)}
    if not ys and re.search(r"\bcurrent (?:financial |fiscal |reporting )?(?:year|period)\b", t):
        return fy
    if not ys and re.search(r"\bprevious (?:financial |fiscal |reporting )?(?:year|period)\b|\bprior year\b", t):
        return fy - 1
    return (ys.pop() if len(ys) == 1 else 0) if ys else None


def calendar_of(text, raw_tables, name):
    """(fiscal year, month in which it ends) from the dates over the statements; else from the text; else the file name"""
    votes = defaultdict(int)
    for rows, ctx in raw_tables:
        s = " | ".join(norm(first_label(r)[1]) for r in rows)
        if re.search(r"deposits", s) and re.search(r"advances|loans", s) and re.search(r"other assets|total assets", s) \
                or re.search(r"interest (earned|income)", s) and re.search(r"interest exp", s) and re.search(r"profit|income tax", s):
            ds = dates_in(" ".join(" ".join(dict.fromkeys(r)) for r in rows[:4]))[0] or dates_in(ctx[-200:])[0]
            if ds:
                votes[max(ds)] += 1
    if not votes:
        for m in re.finditer(r"(?:as (?:at|on|of)|year ended|ended)\s+(.{6,24})", text, re.I):
            for d in dates_in(m.group(1))[0][:1]:
                votes[d] += 1
    in_name = re.search(r"(?:20)?(\d{2})(?!.*\d)", name)
    if not votes:
        return (2000 + int(in_name.group(1)), 3) if in_name else (None, 3)
    month = max(range(1, 13), key=lambda mo: sum(n for (y, m_), n in votes.items() if m_ == mo))
    years = {y: n for (y, m_), n in votes.items() if m_ == month}
    top = max(years.values())
    return max(y for y, n in years.items() if n * 4 >= top), month


def pipe_tables(text):
    """Some parsers write tables as "| a | b |" lines. They are turned into HTML tables, line by line, so that line numbers stay."""
    lines = text.split("\n")
    split = lambda x: [c.replace("\\|", "|").strip() for c in re.split(r"(?<!\\)\|", x.strip().removeprefix("|").removesuffix("|"))]
    rule = re.compile(r"\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
    i = 1
    while i < len(lines):
        if not ("|" in lines[i] and rule.match(lines[i]) and "|" in lines[i - 1] and "<t" not in lines[i - 1]):
            i += 1
            continue
        end = i + 1
        while end < len(lines) and "|" in lines[end] and "<t" not in lines[end]:
            end += 1
        for k in range(i - 1, end):
            cells = "".join("<td>" + c.replace("<br>", " ").replace("<", "&lt;") + "</td>" for c in split(lines[k]))
            lines[k] = "" if k == i else f"<tr>{cells}</tr>"
        lines[i - 1] = "<table>" + lines[i - 1]
        lines[end - 1] += "</table>"
        i = end + 1
    return "\n".join(lines)


def read_report(path, fy=None):
    text = pipe_tables(path.read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n"))
    tables, last = [], 0
    # (position, basis, sure): the title of a statement is sure. A heading that only names "Consolidated Financial Statements"
    # (a paragraph of the directors' report, for example) counts only if the next title of a statement has the same basis.
    basis_marks = [(0, "standalone", True)]
    blank = re.sub(r"<table.*?</table>", lambda m: re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.S | re.I)
    pos = 0
    for line in blank.split("\n"):
        s = re.sub(r"<[^>]+>|[*#]", " ", line).strip()
        if 0 < len(s) < 170 and re.search(r"\b(?:consolidated|standalone)\b", s, re.I) \
                and (line.lstrip().startswith("#")) and re.search(
                    r"balance sheet|profit and loss|profit & loss|cash flow|financial statements|income statement|statements? of (?:income|profit|financial position)|pillar", s, re.I):
            sure = not re.search(r"financial statements", s, re.I)
            basis_marks.append((pos, "consolidated" if re.search(r"consolidated", s, re.I) else "standalone", sure))
        elif line.lstrip().startswith("#") and re.search(r"pillar (?:3|III) disclosures", s, re.I):
            basis_marks.append((pos, "consolidated", True))
        elif re.match(r"(?:Consolidated|Standalone) (?:Balance Sheet|Profit (?:and|&) Loss Account|Cash Flow Statement) (?:as at|as on|for the)\b", s, re.I):
            basis_marks.append((pos, s.split()[0].lower(), True))
        pos += len(line) + 1
    titles = [(p_, b) for p_, b, sure in basis_marks[1:] if sure]
    basis_marks = [(p_, b) for p_, b, sure in basis_marks if sure or b == "standalone" or next((b2 for p2, b2 in titles if p2 > p_), b) == b]
    raw, other = [], None
    for i, m in enumerate(re.finditer(r"<table.*?</table>", text, flags=re.S | re.I)):
        p = TableParser()
        p.feed(m.group(0))
        p.close_cell()
        rows = expand(p.rows)
        full = re.sub(r"(?m)^\s*-{3,}\s*$", "", re.sub(r"<[^>]+>", "", blank[last:m.start()])).strip()      # "---" = new page
        ctx = full[-500:]
        heading = [x for x in full.split("\n") if x.strip()][-3:]    # the lines that introduce the table
        region = [b for at, b in basis_marks if at <= m.start()][-1]
        near = norm(" ".join(x for x in heading if len(x) < 170) + " " + " ".join(" ".join(r) for r in rows[:2]))
        if re.search(r"\bconsolidated\b|\bthe group\b(?! compan| entit)|\bgroup lcr\b|\b(?:bank|limited|ltd|india|ratio) group\b", near):
            basis = "consolidated"
        elif re.search(r"\bstandalone\b", near):
            basis = "standalone"
        else:
            basis = region
        for h in re.finditer(r"(?m)^[ \t]*(#+)[ \t]*(.+)$", blank[last:m.start()]):
            level, name = len(h.group(1)), re.sub(r"<[^>]+>|\*", "", h.group(2))
            if re.search(r"\b(?:limited|ltd)\b", name, re.I) and not re.search(r"\bbank\b", name, re.I):
                other = (level, name)                          # a section about a subsidiary, with all headings below it
            elif other and level <= other[0]:
                other = None
        tables.append({"index": i, "line": text.count("\n", 0, m.start()) + 1, "other_company": other[1] if other else "", "rows": rows, "context": ctx, "basis": basis})
        raw.append((rows, ctx))
        last = m.end()
    found, CAL["month"] = calendar_of(blank, raw, path.stem)
    fy = fy or found
    if fy is None:
        raise SystemExit(f"{path.name}: fiscal year not found. Name it in parsed_reports/reports.csv (file, company, fiscal_year).")
    for a, b in zip(tables, tables[1:]):
        label_continuation(a, b, fy)
    prev = None
    for t in tables:
        prepare(t, fy)
        if prev and prev["type"] == "cf" and t["type"] is None and t["basis"] == prev["basis"] and not t["context"] \
                and "activities" in norm(" ".join(first_label(r)[1] for r in t["rows"])):
            t["type"], t["unit"] = "cf", t["unit"] or prev["unit"]
        if prev and t["unit"] is None and t["type"] and t["type"] == prev["type"] and t["basis"] == prev["basis"] and not t["context"]:
            t["note"] = "unit taken from the first half of the table"
            t["unit"] = prev["unit"]                           # second half of a table that was split over two pages
        if prev and t["type"] == "npa" and prev["type"] == "npa" and not t["context"]:
            t["context"] = prev["context"]                     # the year is named over the first half only
        prev = t
    home = currency_of(text)
    for t in tables:                                           # the statements again, converted into another currency
        about = " ".join(t["rows"][0] if t["rows"] else []) + " " + t["context"][-200:]
        if t["type"] in ("pl", "bs", "cf") and home == "INR" and re.search(r"\bUSD\b|US\$|\bUS dollars?\b", about, re.I) \
                and not re.search(r"₹|\brupees?\b|\bcrores?\b|\blakhs?\b", about, re.I):
            t["type"], t["other_company"] = None, "statement converted into another currency"
    find_statements(tables)
    find_units(tables)
    find_note_units(tables)
    region = lambda at: [b for p_, b in basis_marks if p_ <= at][-1]
    return text, blank, tables, region, fy


def find_statements(tables):
    """If the RBI format did not identify a statement, take the first table that has all its rows and two years."""
    for basis in ("standalone", "consolidated"):
        for kind, words in (("pl", LOOSE_PL), ("bs", LOOSE_BS)):
            mine = [t for t in tables if t["basis"] == basis]
            if any(t["type"] == kind for t in mine):
                continue
            for t in mine:
                s = " | ".join(norm(first_label(r)[1]) for r in t["rows"])
                years = {y for y in t["periods"] if y}
                if t["type"] is None and 1 <= len(years) <= 3 and not any(t["partial"]) and len(t["rows"]) >= 8 \
                        and "segment" not in s and all(re.search(w, s) for w in words):
                    t["type"], t["note"] = kind, "statement recognised by its rows, not by the RBI format"
                    break


def find_units(tables):
    """A statement or schedule without a unit: the unit in which its figures equal figures of tables that have one. If
    nothing can be compared, the unit most statements and schedules of the report use; such values are marked."""
    known = defaultdict(set)
    for t in tables:
        if t["type"] and t["unit"]:
            for row in t["rows"]:
                for c, x in enumerate(row):
                    v = number(x)
                    if v and c < len(t["periods"]) and t["periods"][c] and abs(v) > 99:
                        known[(t["basis"], t["periods"][c])].add(round(v * UNIT_TO_CRORE[t["unit"]], 1))
    use = defaultdict(int)
    for t in tables:
        if t["type"] in ("pl", "bs", "dep", "adv", "cf") and t["unit"]:
            use[t["unit"]] += 1
    for t in (x for x in tables if x["type"] and x["unit"] is None):
        hits = {u: sum(round(number(x) * f, 1) in known[(t["basis"], t["periods"][c])] for row in t["rows"] for c, x in enumerate(row)
                       if number(x) and abs(number(x)) > 99 and c < len(t["periods"]) and t["periods"][c]) for u, f in UNIT_TO_CRORE.items()}
        best = max(hits, key=hits.get)
        if hits[best] >= 2 and list(hits.values()).count(hits[best]) == 1:
            t["unit"], t["note"] = best, "unit found by comparing the figures with other tables"
        elif use:
            t["unit"], t["note"] = max(use, key=use.get), "UNIT ASSUMED: not printed near the table"


def find_note_units(tables):
    """The same for the other tables. If no figure can be compared: the unit of the table before and the table after, if
    both have the same one and stand close by."""
    known = defaultdict(set)
    for t in tables:
        if t["type"] and t["unit"] and "ASSUMED" not in t.get("note", ""):
            for row in t["rows"]:
                for c, x in enumerate(row):
                    v = number(x)
                    if v and c < len(t["periods"]) and t["periods"][c] and abs(v) > 99:
                        known[(t["basis"], t["periods"][c])].add(round(v * UNIT_TO_CRORE[t["unit"]], 1))
    printed = [t["unit"] for t in tables]
    for i, t in enumerate(tables):
        if t["type"] or t["unit"] or not any(t["periods"]):
            continue
        cells = [(t["periods"][c], abs(number(x))) for row in t["rows"] for c, x in enumerate(row)
                 if c < len(t["periods"]) and t["periods"][c] and number(x) and abs(number(x)) > 99]
        hits = {u: len({(p, v) for p, v in cells if round(v * f, 1) in known[(t["basis"], p)] and v * f > 10}) for u, f in UNIT_TO_CRORE.items()}
        best = max(hits, key=hits.get)
        if hits[best] >= 2 and list(hits.values()).count(hits[best]) == 1:
            t["unit"], t["note"] = best, "unit found by comparing the figures with other tables"
            continue
        near = [next((printed[k] for k in ks if printed[k] and abs(tables[k]["line"] - t["line"]) <= 60 and tables[k]["basis"] == t["basis"]), None)
                for ks in (range(i - 1, max(i - 4, -1), -1), range(i + 1, min(i + 4, len(tables))))]
        if near[0] and near[0] == near[1]:
            t["unit"], t["note"] = near[0], "unit not printed on this table; the tables before and after have it"


def first_label(row):
    for i, c in enumerate(row[:4]):
        if re.match(r"\s*(?:icon|photo|image|logo|picture)\s*:", c, re.I):
            continue                                           # the parser's description of a picture
        if len(re.findall(r"[A-Za-z]", c)) >= 3 and not re.fullmatch(r"\(?[ivxlIVXL]+[).\s]*", c):
            return i, c                                        # "viii)" is a row number, not a label
    return None, ""


def is_heading_row(row, fy):
    """no figures except years"""
    vals = [c for c in row if number(c) is not None]
    return all(re.fullmatch(r"(?:19|20)\d{2}", re.sub(r"\D", "", c) or "x") and "," not in c for c in vals)


def label_continuation(a, b, fy):
    """A wide table split over two pages repeats no row labels. They are taken from the first part only when both
    parts have exactly the same number of rows with figures."""
    if b["context"] or any(r[0] for r in b["rows"][2:]) or len(b["rows"]) < 8:
        return
    # rows with any entry are counted, because "Nil" or "NA" can stand where the other part has a figure
    src = [r for r in a["rows"][1:] if any(c for c in r[1:])]
    dst = [r for r in b["rows"][2:] if any(c for c in r[1:])]
    if len(src) == len(dst):
        for s, d in zip(src, dst):
            d[0] = s[0]
        b["labels_from"] = a["index"]
        b["context"] = a["context"]


def prepare(t, fy):
    rows = t["rows"]
    n = 0
    while n < min(len(rows), 6) and is_heading_row(rows[n], fy):
        n += 1
    width = max((len(r) for r in rows), default=0)
    head = [" ".join(dict.fromkeys(r[c] for r in rows[:n] if c < len(r) and r[c])) for c in range(width)]
    t["head"], t["first"] = head, n
    t["periods"] = [period(h, fy) for h in head]
    t["partial"] = [bool(re.search(r"quarter|three months|six months|nine months|half.?year|\bq[1-4]\b", h, re.I)) for h in head]
    # the dates of the heading in reading order, one entry per block of columns
    def key(h):
        ds = dates_in(h)[0]
        if ds:
            return " / ".join(f"{MONTHS[m - 1]} {y}" for y, m in ds)
        m = re.search(r"current \w*\s*(?:year|period)|(?:previous|prior) \w*\s*(?:year|period)|(?:f\.?y\.?|fiscal(?: year)?)\s*[’'-]?\s*\d{2,4}(?:\s*[-–/]\s*\d{2,4})?|(?:19|20)\d{2}(?:\s*[-–/]\s*\d{2,4})?", h.lower())
        return re.sub(r"\W+", " ", m.group(0)).strip() if m else None
    dates = [key(h) for h in head]
    t["blocks"] = [(d, y) for i, (d, y) in enumerate(zip(dates, t["periods"])) if d and (i == 0 or d != dates[i - 1])]
    t["unit"] = unit_of(" ".join(rows[0]) if rows else "") or unit_of(" ".join(" ".join(r) for r in rows[:n])) or unit_of(t["context"][-160:])
    if t["unit"] is None and rows:                             # a unit printed in a corner cell of the first rows
        t["unit"] = unit_of(" ".join(c for r in rows[:3] for c in r if number(c) is None and len(c) < 60))
    labels = [norm(first_label(r)[1]) for r in rows]
    s = " | ".join(labels)
    t["type"] = None
    schedule = "sch" in norm(" ".join(head))
    if all(x in s for x in ("interest earned", "interest expended", "operating expenses")) and "segment" not in s and ("appropriation" in s or schedule):
        t["type"] = "pl"
    elif all(x in s for x in ("deposits", "borrowings", "advances", "fixed assets", "reserves")) \
            and (schedule or {"reserves and surplus", "deposits", "advances"} <= set(labels) and "capital" in labels):
        t["type"] = "bs"
    elif "cash flow" in norm(t["context"][-300:]) and re.search(r"activities", s) \
            or re.search(r"net cash (?:flow )?.*(?:operating|investing|financing) activities", s) and len({p for p in t["periods"] if p}) <= 3:
        t["type"] = "cf"
    elif re.search(r"opening balance of provisions", s) and re.search(r"net (?:npas?|non performing)", s) \
            or re.search(r"total standard advances", norm(" ".join(head))) and re.search(r"total non performing|total npas?", norm(" ".join(head))) \
            and re.search(r"(?:opening|closing) balance", s):
        t["type"] = "npa"
    elif re.search(r"demand deposits", s) and re.search(r"savings? (?:banks? )?deposits", s) and re.search(r"term deposits", s) and "segment" not in s:
        t["type"] = "dep"
    elif re.search(r"secured by tangible assets", s) or (re.search(r"\bpriority sector\b", s) and re.search(r"\bpublic sector\b", s)):
        t["type"] = "adv"
    elif "risk weighted assets" in s and re.search(r"tier 2( capital)?\b", s) and re.search(r"leverage ratio|crar|capital ratio|tier 1 ratio", s):
        t["type"] = "cap"


# ------------------------------------------------------------------ 2. candidates from tables
def split_consolidated_profit(cands):
    """Consolidated accounts print "net profit for the year" first and the part "attributable to the group" after the share
    of associates and the minority interest. The first is kept under its own name, so that the two are not mixed."""
    name = "net_profit_before_associates_and_minority"
    own = [c for c in cands if c["field"] == "net_profit" and c["rank"] == 1 and c["basis"] == "consolidated"]
    has = {(c["table"], c["year"]) for c in cands if c["field"] == name}
    for a in (c for c in own if c["pref"] <= 2):
        first = next((c for c in own if (c["table"], c["year"]) == (a["table"], a["year"]) and c["pref"] > 2 and c["row"] < a["row"]), None)
        if first and first["value"] != a["value"] and (a["table"], a["year"]) not in has:
            cands.append({**first, "field": name, "pref": 0})
            has.add((a["table"], a["year"]))
    return cands


def unit_only(line):
    """a line over a table that gives only the unit"""
    return bool(unit_of(line)) and len(re.findall(r"[A-Za-z]{2,}", line)) <= 5


def label_matches(rule, label, full):
    """position of the first label pattern of the rule that fits, else None ("> " = tested with the sub-heading)"""
    if rule["exclude"] and re.search(rule["exclude"], label):
        return None
    for i, p in enumerate(rule["labels"]):
        if re.fullmatch(p[2:], full) if p.startswith("> ") else re.fullmatch(p, label):
            return i
    return None


def date_npa_tables(tables, fy):
    """The year of a classification table is named above it. If that line is missing, the table is dated only when its
    closing gross NPA equals the opening gross NPA of a dated table."""
    ends = []
    for t in (x for x in tables if x["type"] == "npa"):
        t["npa_year"] = period(t["context"][-160:], fy) or None
        cols = [c for c in range(len(t["head"])) if re.search(r"total (?:npas?|non performing)", norm(t["head"][c]))]
        header, v = "", {}
        for row in t["rows"]:
            label = norm(first_label(row)[1])
            if label and not any(row[1:]):
                header = label
            for k in ("opening balance", "closing balance"):
                if k in label and header.startswith("gross") and cols and cols[-1] < len(row):
                    v.setdefault(k, number(row[cols[-1]]))
        ends.append((t, v))
    for t, v in ends:
        if t["npa_year"] is None and v.get("closing balance"):
            t["npa_year"] = next((d["npa_year"] - 1 for d, w in ends if d["npa_year"] and d["basis"] == t["basis"]
                                  and w.get("opening balance") == v["closing balance"]), None)
            t["npa_note"] = "undated table: year found because its closing balance is the next year's opening balance"


def table_candidates(tables, fy):
    out = []
    date_npa_tables(tables, fy)
    for t in tables:
        if t["other_company"] and t["type"] is None:
            continue
        header = ""
        lines = [x for x in t["context"].split("\n") if x.strip() and not unit_only(x)]
        title = norm(next((x for x in reversed(lines) if x.lstrip().startswith(("#", "**"))), lines[-1] if lines else ""))
        for ri, row in enumerate(t["rows"]):
            li, raw = first_label(row)
            if li is None:
                continue
            label = norm(raw)
            if ri < t["first"]:
                header = label
                continue
            cells = [(c, figure(row[c]), row[c]) for c in range(li + 1, len(row)) if figure(row[c]) is not None]
            if not cells:
                if not any(row[li + 1:]):                      # "-" or "Nil" is an entry, so that row is no sub-heading
                    header = label
                continue
            for field, rule in METRICS.items():
                if rule["about"] and re.search(rule["about"], title):
                    continue
                full = f"{header} {label}".strip()
                also = "any" not in rule["where"] and t["type"] not in rule["where"]
                pref = 0
                if also:
                    many = len({p for p in t["periods"] if p}) >= 5
                    if not (rule["also"] and many and re.fullmatch(rule["also"], label)) \
                            and not (rule["full"] and (many or field != "total_assets") and re.fullmatch(rule["full"], full)):
                        continue
                else:
                    pref = label_matches(rule, label, full)
                    if pref is None:
                        continue
                if field == "total_assets" and "total" == label and not also and not any(norm(first_label(x)[1]) == "other assets" for x in t["rows"][:ri]):
                    continue                                   # the first "Total" of a balance sheet is liabilities
                if rule["where"] == ("npa",) and not also:
                    out += npa_cells(t, ri, row, raw, header, label, field, fy, cells)
                    continue
                # some rows of a parsed table are shifted by a column. If a row has exactly one figure per dated
                # block of columns, the figures belong to the blocks in order; otherwise the column decides.
                ordered = len(t["blocks"]) > 1 and len(cells) == len(t["blocks"])
                for k, (c, v, shown) in enumerate(cells):
                    y = t["blocks"][k][1] if ordered else (t["periods"][c] if c < len(t["periods"]) else None)
                    if y in (None, 0) or y > fy:
                        continue
                    by_column = t["periods"][c] if c < len(t["periods"]) else None
                    if field not in ("lcr", "nsfr") and c < len(t["partial"]) and t["partial"][c]:
                        continue                               # figures of a quarter or a half year
                    if c < len(t["head"]) and re.search(r"\bq[1-3]\b", t["head"][c], re.I):
                        continue                               # LCR: only the last quarter of the year
                    if t["type"] == "cf" and re.match(r"\W*\(\s*(?:profit|gain|increase)", raw, re.I):
                        continue                               # an adjustment with the opposite sign: "(Profit) / Loss on sale"
                    if rule["kind"] == "ratio" and "%" not in shown + raw + (t["head"][c] if c < len(t["head"]) else ""):
                        if t["unit"] and "percentage" not in label or abs(v) > 200 or "." not in shown:
                            continue                           # an amount in a ratio row
                    if rule["kind"] == "amount" and not unit_of(shown) and "%" in shown + (t["head"][c] if c < len(t["head"]) else ""):
                        continue
                    if rule["range"] and not rule["range"][0] <= v <= rule["range"][1]:
                        continue
                    out.append(candidate(t, ri, field, rule, y, v, shown, raw, t["blocks"][k][0] if ordered else t["head"][c],
                                         "shifted row: figures assigned to the dates in order" if ordered and by_column != y else "", pref))
    return out


def npa_cells(t, ri, row, raw, header, label, field, fy, cells):
    """'Closing balance' under 'Gross NPAs' or 'Net NPAs' in the column for total non-performing advances.
    The table covers one year, named in the text above it."""
    if field in ("gross_npa_amount", "net_npa_amount", "gross_npa_additions", "npa_added_by_merger", "npa_moved_from_investments", "opening_standard_advances"):
        want = "net n" if field == "net_npa_amount" else "gross"
        if not header.startswith(want) or "provision" in label:
            return []
    cols = [c for c in range(len(t["head"])) if re.search(r"total (?:npas?|non performing)", norm(t["head"][c]))]
    y = t["npa_year"]
    cols = [x for x in cells if x[0] in cols]
    if not cols or not y:
        return []
    if field == "opening_standard_advances":
        cols = cells[:1]                                       # standard advances are the first column of this table
    elif "opening balance" in label:
        y -= 1                                                 # opening balance = closing balance of the year before
    c, v, shown = cols[-1]
    v = v if field == "npa_moved_from_investments" else abs(v) # reductions are printed in brackets by some banks
    return [candidate(t, ri, field, METRICS[field], y, v, shown, raw, t["head"][c], t.get("npa_note", ""))]


def candidate(t, ri, field, rule, y, v, shown, raw, head, note="", pref=0):
    rank = {"pl": 1, "bs": 1, "cf": 1, "npa": 1, "dep": 1, "adv": 1, "cap": 1}.get(t["type"], 2)
    years = {p for p in t["periods"] if p}
    if rank == 2 and len(years) > 3:
        rank = 3                                               # multi-year highlights: rounded, and in the front part
    unit = unit_of(shown) or unit_of(raw) or t["unit"]                           # "(₹ in Lakh)" in the row label goes before the table's unit
    factor = UNIT_TO_CRORE.get(unit) if rule["kind"] == "amount" else None
    u = {"amount": unit, "ratio": "percent", "per_share": "rupees", "count": "count"}[rule["kind"]]
    return {"field": field, "year": y, "basis": t["basis"], "value": v, "unit": u,
            "canonical": round(v * factor, 2 if abs(v * factor) >= 100 else 4) if factor else (None if rule["kind"] == "amount" else v),
            "rank": rank, "pref": pref, "label": raw, "column": head, "shown": shown, "table": t["index"], "line": t["line"], "row": ri,
            "method": "table", "evidence": f"{raw} | {head} | {shown}",
            "note": note or (t.get("note") if factor or not str(t.get("note")).startswith("unit") else "") or ("row labels taken from the first half of the table" if t.get("labels_from") is not None else ""),
            "decimals": len(shown.split(".")[1].rstrip("%) ")) if "." in shown else 0}


# ------------------------------------------------------------------ 3. candidates from sentences
def text_candidates(blank, fy):
    out, rejected, heads, recent = [], [], [], []
    for ln, line in enumerate(blank.split("\n"), 1):
        s = re.sub(r"<[^>]+>|\*|\$", "", line).strip()
        if not s:
            continue
        if line.lstrip().startswith("#"):
            heads = (heads + [s.lstrip("# ")])[-2:]
            continue
        recent.append(s)
        for sent in re.split(r"(?<=[.!?])\s+(?=[A-Z₹])", s):
            for field, pat in TEXT_METRICS.items():
                m = re.search(pat, sent, re.I)
                if not m:
                    continue
                per_share = METRICS[field]["kind"] == "per_share"
                num = r"(?:₹|`|\bRs\.?)\s*(\d[\d,]*\.?\d*)" if per_share else r"(\d{1,3}(?:\.\d+)?)\s*(?:%|per cent)"
                rng = TEXT_RANGE.get(field) or METRICS[field]["range"]
                found = []
                for x in re.finditer(num, sent[m.end():m.end() + 170]):
                    before = sent[m.end():m.end() + x.start()]
                    v = float(x.group(1).replace(",", ""))
                    if re.search(NOT_A_VALUE, before, re.I) and not (found and re.search(r"\bover\s*$", before)):
                        rejected.append((field, ln, sent, "limit, change or approximation"))
                        continue
                    if not rng[0] <= v <= rng[1]:
                        continue
                    found.append((x, v, before))
                if not found or found[0][0].start() > 110:
                    continue
                near = " ".join(recent[-8:])                  # a company named shortly before, and the bank not named since
                others = [x.end() for x in re.finditer(r"\b[A-Z]\w+(?: [A-Z&]\w*)* (?:Limited|Ltd)\b", near) if "Bank" not in x.group(0)]
                about = near[others[-1]:] if others else ""
                if others and not re.search(r"\b(?:the|your) bank\b", about + sent, re.I):
                    rejected.append((field, ln, sent, "stands under the text about another company"))
                    continue
                own = re.search(r"\b(?:your bank|the bank|our|bank['’]s)\b", sent, re.I)
                if re.search(OTHER_COMPANY, heads[-1] if heads else "", re.I) and not own:
                    rejected.append((field, ln, sent, f"section about another company: {heads[-1][:60]}"))
                    continue
                if re.search(r"\bASCBs?\b|system.level|scheduled commercial|industry", sent, re.I):
                    rejected.append((field, ln, sent, "about the banking system"))
                    continue
                for k, (x, v, before) in enumerate(found[:4]):
                    tail = sent[m.end() + x.end():m.end() + x.end() + 45]
                    if k == 0:
                        y = fy
                    elif re.search(r"(?:against|compared to|compared with|from|over)\s*$", before[-22:], re.I) and period(tail, fy) == fy - 1 \
                            or re.search(r"\bprevious year:?\s*$", before, re.I):
                        y = fy - 1
                    else:
                        continue
                    avg = "average" in sent[max(0, m.start() - 20):m.start()].lower()
                    out.append({"field": "casa_ratio_average_reported" if avg and field.startswith("casa") else field,
                                "year": y, "basis": "consolidated" if re.search(r"\bconsolidated\b|\bgroup\b", sent, re.I) else "standalone",
                                "value": v, "unit": "rupees" if per_share else "percent",
                                "canonical": v, "rank": 4, "pref": 0, "label": m.group(0), "column": "", "shown": x.group(0), "table": None,
                                "line": ln, "row": None, "method": "text", "evidence": sent[:400], "note": "read from a sentence",
                                "decimals": len(x.group(1).split(".")[1]) if "." in x.group(1) else 0})
    return out, rejected


def plain(x):
    return float(re.sub(r"[^\d.]", "", x).rstrip("."))


def text_record(field, y, basis, v, unit, canonical, ln, shown, evidence, note):
    return {"field": field, "year": y, "basis": basis, "value": v, "unit": unit, "canonical": canonical, "rank": 4, "pref": 0, "label": field.replace("_", " "),
            "column": "", "shown": shown, "table": None, "line": ln, "row": None, "method": "text", "evidence": evidence[:400], "note": note, "decimals": 0}


def year_before(field, t, n, fy):
    """last year's count, from a dated table row that has this year's count"""
    out = []
    for row in t["rows"]:
        here = {t["periods"][c]: number(v) for c, v in reversed(list(enumerate(row))) if c < len(t["periods"]) and t["periods"][c] and number(v) is not None}
        if here.get(fy) == n and 0.5 <= (here.get(fy - 1) or 0) / n <= 2:
            out.append(text_record(field, fy - 1, "standalone", here[fy - 1], "count", here[fy - 1], t["line"], str(here[fy - 1]),
                                   " | ".join(dict.fromkeys(row)), "previous year in the table row that has this year's count"))
            out[-1]["pref"] = 0 if field[:-1] in first_label(row)[1].lower() else 1
    return out


def fraud_candidates(blank, region, fy):
    """the RBI note on frauds when it is written as a sentence"""
    out, at = [], 0
    for ln, line in enumerate(blank.split("\n"), 1):
        s = re.sub(r"<[^>]+>|\*", "", line)
        m = re.search(FRAUD_SENTENCE[0], s, re.I)
        a = m and re.search(FRAUD_SENTENCE[1], s[m.end():m.end() + 250], re.I)
        if m:
            for y, x in ((fy, m.group(1)), (fy - 1, m.group(2))):
                if x:
                    out.append(text_record("fraud_count", y, region(at), plain(x), "count", plain(x), ln, x, s.strip(), "read from a sentence"))
            for y, x in ((fy, a.group(1)), (fy - 1, a.group(3))) if a else ():
                if x:
                    u = a.group(2).lower()
                    out.append(text_record("fraud_amount", y, region(at), plain(x), u, round(plain(x) * UNIT_TO_CRORE[u], 4), ln, x, s.strip(), "read from a sentence"))
        at += len(line) + 1
    return out


def count_candidates(text, blank, tables, fy):
    """branches, ATMs and staff: see TEXT_COUNTS"""
    out = []
    everywhere = defaultdict(int)
    for x in re.findall(r"\b\d[\d,]{2,}\b", text):
        everywhere[x.replace(",", "")] += 1
    lines = [re.sub(r"<[^>]+>|\*", "", x) for x in blank.split("\n")]
    plain_text = [re.sub(r"(\d)\s*(?:st|nd|rd|th)\b", r"\1", x) for x in lines]
    for field, p in DATED_COUNTS.items():
        hits = []
        for ln, line in enumerate(plain_text, 1):
            for sent in re.split(r"(?<=[.!?])\s+(?=[A-Z])", line):
                m = re.search(p, sent, re.I)
                when = m and re.search(r"\b(?:as (?:on|at|of)|at the end of)\b(.{4,30})", sent[:m.start(1)], re.I)
                if when and period(when.group(1).replace("the end of", ""), fy) == fy and not re.search(NOT_A_VALUE, sent[:m.start(1)], re.I) \
                        and not re.search(r"\bLimited\b|\bLtd\b|subsidiar", sent[:m.start(1)]):
                    hits.append((ln, m.group(1), sent, sent[m.end(1):]))
        if not hits or len({h[1] for h in hits}) > 1:
            continue
        ln, shown, sent, tail = hits[0]
        n = float(shown.replace(",", ""))
        out.append(text_record(field, fy, "standalone", n, "count", n, ln, shown, sent.strip(), "count of the whole bank at the year end, read from a sentence"))
        b = re.search(r"(?:compared (?:to|with)|against|from)\s+(\d[\d,]{2,})(.{0,60})", tail)
        if b and period(b.group(2), fy) == fy - 1:
            n = float(b.group(1).replace(",", ""))
            out.append(text_record(field, fy - 1, "standalone", n, "count", n, ln, b.group(1), sent.strip(), "count of the whole bank at the year end, read from a sentence"))
        for t in tables:
            out += year_before(field, t, out[-1]["value"], fy) if out[-1]["year"] == fy else []
    done = {c["field"] for c in out}
    for field, patterns in TEXT_COUNTS.items():
        if field in done:
            continue
        seen = defaultdict(list)
        for ln, line in enumerate(lines, 1):
            for p in patterns:
                for m in re.finditer(p, line, re.I):
                    if int(m.group(1).replace(",", "")) % 100 == 0 or re.fullmatch(r"(?:19|20)\d{2}", m.group(1)) or re.search(NOT_A_VALUE, line[:m.start(1)], re.I):
                        continue
                    seen[m.group(1).replace(",", "").strip()].append((ln, m.group(1), line[max(0, m.start() - 120):m.end() + 120].strip()))
        rank = sorted(((len(hits), everywhere[n], n) for n, hits in seen.items() if everywhere[n] >= 2 and (int(n) >= 1000 or len(hits) >= 2)), reverse=True)
        if not rank or (len(rank) > 1 and rank[0][:2] == rank[1][:2]):
            continue
        n = rank[0][2]
        ln, shown, ev = seen[n][0]
        note = f"count read from a sentence; the number occurs {everywhere[n]} times in the report"
        larger = [int(x) for _, _, x in rank[1:] if int(x) > 1.1 * int(n) and any(re.search(r"\bbank\b", h[2], re.I) for h in seen[x])]
        if larger:                                             # the chosen one may count a part of the bank only
            note += f"; LARGER COUNT in the report: {max(larger):,}"
        out.append(text_record(field, fy, "standalone", float(n), "count", float(n), ln, shown, ev, note))
        for t in tables:
            out += year_before(field, t, float(n), fy)
    done = {c["field"] for c in out}
    for t in tables if "employees" not in done else []:        # the staff table of the BRSR format
        labels = {norm(first_label(r)[1] + " " + re.sub(r"\W+", " ", first_label(r)[1])): r for r in t["rows"]}
        row = [next((r for k, r in labels.items() if re.search(w, k)), None) for w in STAFF_TABLE]
        v = [next((number(c) for c in r or [] if (number(c) or 0) >= 50), None) for r in row]
        if None not in (v[0], v[2]) and v[2] == v[0] + (v[1] or 0) and "employees" not in done:
            out.append({**text_record("employees", fy, "standalone", v[2], "count", v[2], t["line"], str(int(v[2])), " | ".join(row[2][:4]),
                                      "from the staff table of the sustainability report (permanent and other staff)"), "method": "table", "table": t["index"]})
            done.add("employees")
            for t2 in tables:
                out += year_before("employees", t2, v[2], fy)
    return out


def exceptional_candidates(blank, region, fy):
    out, at = [], 0
    for ln, line in enumerate(blank.split("\n"), 1):
        s = re.sub(r"<[^>]+>|\*", "", line)
        for p in EXCEPTIONAL:
            m = re.search(p, s, re.I)
            if m:
                y = period(m.group(3), fy) if m.group(3) else fy - 1
                v, u = plain(m.group(1)), m.group(2).lower()
                out.append(text_record("exceptional_items", y, region(at), v, u, round(v * UNIT_TO_CRORE[u], 2), ln, m.group(1), s.strip(), "read from a sentence"))
        at += len(line) + 1
    return out


def face_values(tables, fy):
    """printed once, in the earnings per share rows of the profit and loss account"""
    out = []
    for t in (x for x in tables if x["type"] == "pl"):
        for row in t["rows"]:
            m = re.search(r"face value[^\d]{0,25}(\d+(?:\.\d+)?)", " ".join(dict.fromkeys(row)), re.I)
            if m:
                for y in (fy, fy - 1):
                    out.append({**text_record("face_value", y, t["basis"], float(m.group(1)), "rupees", float(m.group(1)), t["line"], m.group(1),
                                              " ".join(dict.fromkeys(row)).strip(), ""), "method": "table", "rank": 1, "table": t["index"]})
                break
    return out


def table_sums(company, tables):
    """Do the printed items add up to the printed total? This finds digits the PDF parser misread."""
    rows = []
    for t in (x for x in tables if x["type"] in ("bs", "pl") and "not by the RBI format" not in x.get("note", "")):
        acc, items, header = defaultdict(float), defaultdict(int), ""
        for row in t["rows"][t["first"]:]:
            li, raw = first_label(row)
            if li is None:
                continue
            cells = [(c, number(row[c])) for c in range(li + 1, len(row)) if c < len(t["periods"]) and t["periods"][c] and number(row[c]) is not None]
            label = norm(raw)
            if "profit" in header.lower():                     # this part has sub-totals of its own
                if not any(row[li + 1:]):
                    acc, items, header = defaultdict(float), defaultdict(int), raw
                continue
            if label.startswith("total") and label != "total capital":
                for c, v in cells:
                    if items[c] > 1:
                        ok = abs(acc[c] - v) <= 0.02 + items[c] * (0.01 if t["unit"] == "crore" else 1)
                        rows.append((company, t["basis"], f"FY{t['periods'][c]}", f"line {t['line']}: items under '{header}' add up to the printed total",
                                     round(acc[c], 2), v, "ok" if ok else "DIFFERENT"))
                acc, items = defaultdict(float), defaultdict(int)
            elif cells:
                for c, v in cells:
                    acc[c] += v
                    items[c] += 1
            elif not any(row[li + 1:]):
                acc, items, header = defaultdict(float), defaultdict(int), raw
    return rows


def merger_years(tables):
    """years in which the profit and loss account has an amount added on amalgamation"""
    return {t["periods"][c] for t in tables if t["type"] == "pl" for row in t["rows"] if "amalgamation" in norm(" ".join(row[:2]))
            for c in range(len(row)) if c < len(t["periods"]) and t["periods"][c] and number(row[c])}


# ------------------------------------------------------------------ 4. choose, derive, compare
def agree(a, b):
    """equal after rounding to the coarser of the two printed precisions"""
    if a["canonical"] is None or b["canonical"] is None:
        return False
    def step(c):
        f = UNIT_TO_CRORE.get(c["unit"], 1.0)
        return f * 10 ** -c["decimals"]
    return abs(a["canonical"] - b["canonical"]) <= 0.51 * max(step(a), step(b)) + 0.011


def choose(company, cfg, cands):
    groups = defaultdict(list)
    for c in cands:
        groups[(c["year"], c["basis"], c["field"])].append(c)
    records, conflicts = [], []
    for (y, basis, field), g in sorted(groups.items(), key=lambda x: (x[0][1] != "standalone", -x[0][0], x[0][2])):
        g.sort(key=lambda c: (c["rank"], c["pref"], c["line"], c["row"] or 0))
        # of equally good places that agree, the one printed with more digits (schedule in thousands, not a rounded table)
        fine = lambda c: UNIT_TO_CRORE.get(c["unit"], 1.0) * 10 ** -c["decimals"]
        best = min((c for c in g if (c["rank"], c["pref"]) == (g[0]["rank"], g[0]["pref"]) and (c is g[0] or agree(g[0], c))), key=fine)
        others = [c for c in g if c is not best and (c["line"], c["row"]) != (best["line"], best["row"]) and not (c["table"] == best["table"] and c["pref"] > best["pref"])]
        diff = [c for c in others if not agree(best, c) and not (c["canonical"] is None and best["canonical"] is not None)]
        reasons = []
        if best["canonical"] is None:
            reasons.append("unit not found")
        if "LARGER COUNT" in best["note"]:
            reasons.append("the report also has a larger count, so this one may be for a part of the bank")
        if "ASSUMED" in best["note"]:
            reasons.append("unit not printed near the table")
        if diff:
            reasons.append(f"{len(diff)} other place(s) give a different value")
        for c in diff:
            conflicts.append({"company": company, "fiscal_year": f"FY{y}", "basis": basis, "field": field,
                              "chosen": best["canonical"], "chosen_line": best["line"], "other": c["canonical"],
                              "other_line": c["line"], "other_evidence": c["evidence"][:300]})
        amount = best["unit"] not in ("percent", "rupees", "count")
        records.append({
            "company": company, "fiscal_year": f"FY{y}", "basis": basis, "field": field, "value": best["value"],
            "unit": best["unit"], "value_crore": best["canonical"] if amount else None,
            "matched_label": best["label"], "column_heading": best["column"], "evidence": best["evidence"],
            "source_file": cfg["source_file"], "report_line": best["line"], "table_index": best["table"],
            "method": best["method"], "kind": "amount" if amount else {"percent": "ratio", "rupees": "per_share", "count": "count"}[best["unit"]],
            "definition": METRICS.get(field, {}).get("definition", "") or COUNT_DEFINITION.get(field, "") or
                          ("average over the year, not the year-end ratio" if "average" in field else ""),
            "confirmed_by": sum(agree(best, c) for c in others), "inputs": "", "read_note": best["note"],
            "report_fiscal_year": f"FY{cfg['fy']}", "currency": cfg["currency"], "needs_review": bool(reasons), "review_reason": "; ".join(reasons)})
    return records, conflicts


def derive(records, mergers):
    have = {(r["company"], r["basis"], r["fiscal_year"], r["field"]): r for r in records}
    val = lambda r: r["value_crore"] if r["kind"] == "amount" or r["unit"] == "crore" else r["value"]
    out = []
    keys = list(dict.fromkeys(k[:3] for k in have))
    for field, (formula, unit, needs, fn) in DERIVED.items():
        for company, basis, fy in keys:
            if (company, basis, fy, field) in have:
                continue
            ins = []
            for x in needs:
                y = f"FY{int(fy[2:]) - 1}" if x.startswith("prev:") else fy
                name = re.sub(r"^(?:prev:|\?)", "", x)
                i = have.get((company, basis, y, name))
                if i is None and x.startswith("?"):            # printed as "Nil" or left empty: counted as zero
                    i = {"field": name, "fiscal_year": y, "value": 0.0, "value_crore": 0.0, "kind": "amount", "unit": "crore",
                         "report_line": None, "needs_review": False, "source_file": None, "currency": None, "report_fiscal_year": None}
                ins.append(i)
            if any(i is None or val(i) is None for i in ins):
                continue
            v = round(fn(*[val(i) for i in ins]), 2)
            lines = "; ".join(f"{i['field']} {i['fiscal_year']} = {val(i)}" + (f" (line {i['report_line']})" if i["report_line"] else "") for i in ins)
            rec = {"company": company, "fiscal_year": fy, "basis": basis, "field": field, "value": v, "unit": unit,
                   "value_crore": v if unit == "crore" else None, "matched_label": formula, "column_heading": "",
                   "evidence": f"{formula}: {lines}", "report_fiscal_year": ins[0].get("report_fiscal_year"), "currency": ins[0].get("currency"), "source_file": next(i["source_file"] for i in ins if i["source_file"]), "report_line": None,
                   "table_index": None, "method": "derived", "kind": "derived", "definition": "calculated: " + formula + (f"; {DERIVED_NOTE[field]}" if field in DERIVED_NOTE else ""),
                   "confirmed_by": 0, "read_note": "a merger falls in this year, so it is not like for like"
                   if any(x.startswith("prev:") or "opening" in x for x in needs) and int(fy[2:]) in mergers.get(company, ()) else "", "inputs": lines, "needs_review": any(i["needs_review"] for i in ins),
                   "review_reason": "an input needs review" if any(i["needs_review"] for i in ins) else ""}
            out.append(rec)
            have[(company, basis, fy, field)] = rec
    return out


CHECKED = {"net NPA / advances": "net_npa_amount", "gross NPA / (net": "gross_npa_amount", "opening gross NPA": "gross_npa_amount", "net profit / total": "roa",
           "CET 1 capital": "cet1", "total capital": "crar", "return on equity": "roe", "cost to income": "cost_to_income_reported"}


def identities(records):
    g = {(r["company"], r["basis"], r["fiscal_year"], r["field"]): (r["value_crore"] if r["value_crore"] is not None else r["value"]) for r in records}
    rows = []
    def check(k, name, a, b, tol):
        if a is None or b is None:
            rows.append((*k, name, a, b, "skipped"))
        else:
            rows.append((*k, name, round(a, 2), round(b, 2), "ok" if abs(a - b) <= tol else "DIFFERENT"))
    for k in dict.fromkeys(x[:3] for x in g):
        f = lambda n: g.get((*k, n))
        after = f("net_profit_before_associates_and_minority") or f("net_profit_before_minority") or f("net_profit")
        op, pv = f("operating_profit"), f("provisions")
        check(k, "operating profit - provisions (with tax) = profit after tax", None if None in (op, pv) else op - pv, after, 1)
        for n, d, r in (("net NPA / advances = net NPA ratio", ("net_npa_amount", "advances"), "net_npa_ratio"),
                        ("net profit / total assets is near return on assets", ("net_profit", "total_assets"), "roa")):
            a, b = f(d[0]), f(d[1])
            check(k, n, None if None in (a, b) else a / b * 100, f(r), 0.011 if "NPA" in n else 0.35)
        gn, nn, adv = f("gross_npa_amount"), f("net_npa_amount"), f("advances")
        check(k, "gross NPA / (net advances + NPA provisions) = gross NPA ratio",
              None if None in (gn, nn, adv) else gn / (adv + gn - nn) * 100, f("gross_npa_ratio"), 0.02)
        prev = g.get((k[0], k[1], f"FY{int(k[2][2:]) - 1}", "gross_npa_amount"))
        part = [f(x) for x in ("gross_npa_additions", "npa_upgradations", "npa_recoveries", "npa_write_offs")]
        check(k, "opening gross NPA + additions - upgraded - recovered - written off = closing",
              None if prev is None or None in part else prev + part[0] + (f("npa_added_by_merger") or 0) + (f("npa_moved_from_investments") or 0) - sum(part[1:]), gn, 1)
        check(k, "CET 1 capital / risk weighted assets = CET 1 ratio",
              None if None in (f("cet1_capital"), f("risk_weighted_assets")) else f("cet1_capital") / f("risk_weighted_assets") * 100, f("cet1"), 0.011)
        check(k, "total capital / risk weighted assets = CRAR",
              None if None in (f("total_capital_funds"), f("risk_weighted_assets")) else f("total_capital_funds") / f("risk_weighted_assets") * 100, f("crar"), 0.011)
        pbt, tax = f("profit_before_tax"), f("tax_expense")
        check(k, "tax rate (tax / profit before tax) between 5% and 45%; outside only in unusual years", None if None in (pbt, tax) else tax / pbt * 100, 25, 20)
        check(k, "return on equity: net profit / average net worth is within 3 points of the reported one", None if None in (
            f("net_profit"), f("net_worth")) or (k[0], k[1], f"FY{int(k[2][2:]) - 1}", "net_worth") not in g else
              f("net_profit") / ((f("net_worth") + g[(k[0], k[1], f"FY{int(k[2][2:]) - 1}", "net_worth")]) / 2) * 100, f("roe"), 3)
        check(k, "net NPA: ratio x advances = amount", None if None in (f("net_npa_ratio"), adv) else f("net_npa_ratio") * adv / 100, nn, 0.0051 * (adv or 0) / 100 + 1)
        check(k, "cost to income: calculated (before exceptional items) = reported", f("cost_to_income_before_exceptional") or f("cost_to_income"), f("cost_to_income_reported"),
              0.51 if f("cost_to_income_reported") == int(f("cost_to_income_reported") or 0) else 0.1)
    return rows


def compare_v1(records, path):
    if not path.exists():
        return None
    new = {(r["company"], r["basis"], r["fiscal_year"], r["field"]): r for r in records}
    rows, seen, banks = [], set(), {k[0] for k in new}
    for o in csv.DictReader(open(path, encoding="utf-8-sig")):
        field, label = o["field"], norm(o["matched_label"])
        if o["company"].replace("_CONSOLIDATED", "") not in banks:
            continue
        if field == "provision_coverage_ratio":
            field = "pcr_incl_auca" if "including auca" in label else "pcr_excl_auca"
        if field == "net_profit" and "minority" in label:
            field = "net_profit_before_minority" if "deducting" in label else "net_profit_before_associates_and_minority"
        if field == "casa_ratio":
            k_ = (o["company"], o["basis"], o["fiscal_year"])
            field = "casa_ratio_reported" if (*k_, "casa_ratio_reported") in new else "casa_ratio_average_reported"
        k = (o["company"].replace("_CONSOLIDATED", ""), o["basis"], o["fiscal_year"], field)
        v1 = float(o["value_crore"]) if o["value_crore"] else float(o["value"])
        n = new.get(k)
        v2 = None if n is None else (n["value_crore"] if n["value_crore"] is not None else n["value"])
        status = "not in V2" if n is None else ("same" if abs(v1 - v2) <= 0.011 else "changed")
        if k in seen and status == "same":
            status = "duplicate removed"
        seen.add(k)
        rows.append({"company": k[0], "basis": k[1], "fiscal_year": k[2], "field": field, "v1": v1, "v2": v2, "status": status,
                     "v2_evidence": n["evidence"][:300] if n else ""})
    old = {(r["company"], r["fiscal_year"]) for r in rows}
    for k, n in new.items():
        if k not in seen and (k[0], k[2]) in old:
            rows.append({"company": k[0], "basis": k[1], "fiscal_year": k[2], "field": k[3], "v1": None,
                         "v2": n["value_crore"] if n["value_crore"] is not None else n["value"], "status": "new", "v2_evidence": n["evidence"][:300]})
    return rows


def grouped(records):
    """one row per field, in the order of GROUPS, with the banks and years side by side"""
    val = lambda r: r["value_crore"] if r["value_crore"] is not None else r["value"]
    unit = lambda r: "crore" if r["value_crore"] is not None else r["unit"]
    cols = list(dict.fromkeys((r["company"], r["fiscal_year"]) for r in records))
    order = list(dict.fromkeys(r["company"] for r in records))
    cols.sort(key=lambda c: (order.index(c[0]), -int(c[1][2:])))
    rows = []
    for basis in ("standalone", "consolidated"):
        have = {(r["field"], r["company"], r["fiscal_year"]): r for r in records if r["basis"] == basis}
        for group, metrics in GROUPS.items():
            for metric, fields in metrics.items():
                for measure, field in fields.items():
                    hit = [have.get((field, *c)) for c in cols]
                    first = next((h for h in hit if h), None)
                    if first:
                        rows.append({"basis": basis, "group": group, "metric": metric, "measure": measure, "field": field, "unit": unit(first),
                                     **{f"{c[0]} {c[1]}": val(h) if h else "" for c, h in zip(cols, hit)}, "definition": first["definition"]})
    return rows


def keep_answers(new, path):
    """a new run keeps the y/n answers already filled in: the same value stays answered, an answered row that is no longer
    on the list is kept at the end"""
    if not path.exists():
        return new
    def key(r):
        try:
            v = float(str(r["value_to_check"]).replace(",", ""))
        except ValueError:
            v = r["value_to_check"]
        return r["company"], r["fiscal_year"], r["basis"], r["field"], v
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as f:
        old = {key(r): r for r in csv.DictReader(f) if (r.get("same_as_pdf_y_n") or "").strip()}
    for r in new:
        if key(r) in old:
            r["same_as_pdf_y_n"] = old.pop(key(r))["same_as_pdf_y_n"]
    return new + [{c: r.get(c, "") for c in (new[0] if new else r)} for r in old.values()]


def pdf_list(records):
    """values worth comparing with the PDF by eye: all that needed a repair rule or came from a sentence, and every
    twentieth of the others"""
    read = [r for r in records if r["method"] != "derived"]
    repaired = [r for r in read if r["read_note"]]
    others = sorted((r for r in read if not r["read_note"]), key=lambda r: (r["company"], r["report_line"], r["field"], r["fiscal_year"]))[::20]
    return [{"company": r["company"], "fiscal_year": r["fiscal_year"], "basis": r["basis"], "field": r["field"], "value_to_check": r["value"], "unit": r["unit"],
             "search_for_in_the_pdf": r["matched_label"] if r["method"] == "table" else r["evidence"][:160], "column": r["column_heading"],
             "why_listed": r["read_note"] or "random check", "same_as_pdf_y_n": ""} for r in repaired + others]


def write_csv(path, rows, cols=None):
    cols = cols or (list(rows[0]) if rows else ["empty"])
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, cols)
        w.writeheader()
        w.writerows(rows)


def find_reports(folder, only):
    """the reports in a folder, with the short name of the bank (from the file name or from reports.csv)"""
    given = {}
    if (folder / "reports.csv").exists():
        given = {x["file"].strip(): x for x in csv.DictReader(open(folder / "reports.csv", encoding="utf-8-sig"))}
    out = []
    for path in sorted(folder.glob("*.md")):
        g = given.get(path.name, {})
        name = re.sub(r"(?i)[\s_-]*(?:\(.*\)|annual|integrated|report|financials?|parsed|final|ar|fy|bank ltd|limited|ltd|\d{2,4})(?=[\s_-]|\d|$)", " ", path.stem)
        company = (g.get("company") or "").strip() or re.sub(r"[\s_-]+", "_", name.strip(" _-")).upper() or path.stem.upper()
        year = re.sub(r"\D", "", g.get("fiscal_year") or "")
        if not only or company in {x.upper() for x in only}:
            out.append((company, path, int(year) + (2000 if len(year) == 2 else 0) if year else None))
    return out


def combine(records):
    """One record per bank, year, basis and field when a bank has several reports. The report of the year itself goes
    first, then the next later one. Differences between reports are listed: the later report restated the figure."""
    groups = defaultdict(list)
    for r in records:
        groups[(r["company"], r["fiscal_year"], r["basis"], r["field"])].append(r)
    kept, restated = [], []
    val = lambda r: r["value_crore"] if r["value_crore"] is not None else r["value"]
    for g in groups.values():
        g.sort(key=lambda r: r["report_fiscal_year"])
        kept.append(g[0])
        for r in g[1:]:
            a, b = val(g[0]), val(r)
            if a is not None and b is not None and abs(a - b) > 0.0051 * max(1, abs(a) if r["kind"] == "amount" and abs(a) < 1 else 1) + 0.006:
                restated.append({"company": r["company"], "fiscal_year": r["fiscal_year"], "basis": r["basis"], "field": r["field"],
                                 "value_used": a, "from_report": g[0]["report_fiscal_year"], "value_in_later_report": b, "later_report": r["report_fiscal_year"],
                                 "later_evidence": r["evidence"][:300]})
    return kept, restated


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reports", default="parsed_reports", help="folder with the parsed reports")
    ap.add_argument("--only", nargs="+", help="short names of the banks to read, e.g. SBI AXIS")
    ap.add_argument("--out", default="extracted_data/quant_v2")
    ap.add_argument("--years", type=int, default=2, help="fiscal years to take from each report, newest first (default 2)")
    a = ap.parse_args()
    reports = find_reports(ROOT / a.reports, a.only)
    records, conflicts, rejected, sums, mergers, wanted, used = [], [], [], [], {}, set(), {}
    for company, path, year in reports:
        text, blank, tables, region, fy = read_report(path, year)
        if (company, fy) in used:
            raise SystemExit(f"{path.name} and {used[(company, fy)]} are both read as {company} FY{fy}. Name them in {a.reports}/reports.csv (file, company, fiscal_year).")
        used[(company, fy)] = path.name
        cfg = {"fy": fy, "source_file": path.stem + ".pdf", "currency": currency_of(text)}
        cands = split_consolidated_profit(table_candidates(tables, fy))
        more, rej = text_candidates(blank, fy)
        cands += [c for c in count_candidates(text, blank, tables, fy) if c["field"] not in {x["field"] for x in cands}]
        cands += more + exceptional_candidates(blank, region, fy) + fraud_candidates(blank, region, fy) + face_values(tables, fy)
        cands = [c for c in cands if c["year"] > fy - a.years - 1]           # one year more, for growth and averages
        wanted |= {(company, f"FY{y}") for y in range(fy - a.years + 1, fy + 1)}
        sums += table_sums(company, tables)
        mergers.setdefault(company, set()).update(merger_years(tables))
        recs, conf = choose(company, cfg, cands)
        records += recs
        conflicts += conf
        rejected += [{"company": company, "field": f, "report_line": ln, "reason": why, "sentence": s[:400]} for f, ln, s, why in rej]
        have = {t["type"] + " " + t["basis"] for t in tables if t["type"] in ("pl", "bs", "cf")}
        lost = [f"{b} {n}" for b in ("standalone", "consolidated") for k, n in (("pl", "profit and loss"), ("bs", "balance sheet"), ("cf", "cash flow")) if f"{k} {b}" not in have]
        named = re.search(r"(?:20)?(\d{2})(?:[-_](?:20)?(\d{2}))?(?!.*\d)", path.stem)
        if year is None and named and 2000 + int(named.group(2) or named.group(1)) != fy:
            print(f"NOTE: {path.name}: the report itself is for FY{fy}, although the file name says {named.group(0).strip('_-')}. FY{fy} is used.")
        print(f"{company:<8} FY{fy} (year ends in {MONTHS[CAL['month'] - 1].title()}, {cfg['currency']})  {path.name}: {len(tables)} tables, "
              f"{sum(1 for r in recs if int(r['fiscal_year'][2:]) > fy - a.years)} values" + (f"  NOT FOUND: {', '.join(lost)}" if lost else ""))
    if not records:
        raise SystemExit(f"No values found. Are there parsed reports (.md with HTML tables) in {a.reports}/ ?")
    records, restated = combine(records)
    printed = {(r["company"], r["basis"], r["fiscal_year"]): r for r in records if r["field"] == "net_interest_income"}
    full = {(r["company"], r["basis"], r["fiscal_year"]) for r in records if r["field"] == "interest_expended"}
    records = [r for r in records if r["field"] != "net_interest_income" or (r["company"], r["basis"], r["fiscal_year"]) not in full]
    records += derive(records, mergers)
    ids = identities(records)
    for r in records:
        p_ = printed.get((r["company"], r["basis"], r["fiscal_year"]))
        if r["field"] == "net_interest_income" and p_ and r["method"] == "derived" and p_["value_crore"] is not None:
            ids.append((r["company"], r["basis"], r["fiscal_year"], "net interest income: calculated = printed", r["value"], p_["value_crore"],
                        "ok" if abs(r["value"] - p_["value_crore"]) <= 1 else "DIFFERENT"))
    for x in ids:                                              # a value that fails a check is marked, not only listed
        for name, field in CHECKED.items():
            if x[-1] == "DIFFERENT" and x[3].startswith(name):
                for r in records:
                    if (r["company"], r["basis"], r["fiscal_year"], r["field"]) == (x[0], x[1], x[2], field):
                        r["needs_review"], r["review_reason"] = True, "; ".join(y for y in (r.get("review_reason"), f"fails the check: {x[3]}") if y)
    ids = [x for x in ids if (x[0], x[2]) in wanted] + sums
    records = [r for r in records if (r["company"], r["fiscal_year"]) in wanted]
    conflicts = [c for c in conflicts if (c["company"], c["fiscal_year"]) in wanted]
    missing = sorted({r["field"] for r in records} - set(FIELD_GROUP))
    if missing:
        raise SystemExit(f"These fields have no group in GROUPS: {missing}")
    for r in records:
        if r["unit"] == "rupees" and r["currency"] not in (None, "INR"):
            r["unit"] = r["currency"]
    records = [{**{k: r[k] for k in ("company", "fiscal_year", "basis")}, "group": FIELD_GROUP[r["field"]][0],
                "metric": FIELD_GROUP[r["field"]][1], "measure": FIELD_GROUP[r["field"]][2], **r} for r in records]
    out = ROOT / a.out
    out.mkdir(parents=True, exist_ok=True)
    write_csv(out / "conflicts.csv", conflicts, ["company", "fiscal_year", "basis", "field", "chosen", "chosen_line", "other", "other_line", "other_evidence"])
    write_csv(out / "restatements.csv", restated, ["company", "fiscal_year", "basis", "field", "value_used", "from_report", "value_in_later_report", "later_report", "later_evidence"])
    write_csv(out / "rejected_sentences.csv", rejected, ["company", "field", "report_line", "reason", "sentence"])
    (out / "quantitative_v2.json").write_text(json.dumps(records, indent=1, ensure_ascii=False), encoding="utf-8")
    write_csv(out / "quantitative_v2.csv", records)
    write_csv(out / "quantitative_v2_grouped.csv", grouped(records))
    write_csv(out / "checks.csv", [dict(zip(("company", "basis", "fiscal_year", "check", "calculated", "reported", "result"), x)) for x in ids])
    write_csv(out / "pdf_check_list.csv", keep_answers(pdf_list(records), out / "pdf_check_list.csv"))
    cmp_ = compare_v1(records, ROOT / "extracted_data" / "extracted_all.csv")
    if cmp_:
        write_csv(out / "changes_from_v1.csv", cmp_)
    dup = len(records) - len({(r["company"], r["fiscal_year"], r["basis"], r["field"]) for r in records})
    print(f"\n{len({r['field'] for r in records})} fields in {len({(r['group'], r['metric']) for r in records})} metrics and "
          f"{len({r['group'] for r in records})} groups")
    print(f"{len(records)} records, {dup} duplicates, {sum(not r['source_file'] for r in records)} without a source, "
          f"{sum(r['needs_review'] for r in records)} to review" + (f", {len(restated)} restated in a later report" if restated else ""))
    print("checks:", {k: sum(x[-1] == k for x in ids) for k in ("ok", "DIFFERENT", "skipped")})
    if cmp_:
        print("against V1:", {k: sum(x["status"] == k for x in cmp_) for k in ("same", "duplicate removed", "changed", "not in V2", "new")})
    print(f"written to {out}")


if __name__ == "__main__":
    main()