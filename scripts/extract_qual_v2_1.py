"""
Qualitative extraction from parsed annual reports: any bank, any year, no LLM.
Every finding is a sentence copied from the report, with line number, page number, topic, status and whom it is about.

    python -m scripts.extract_qual_v2_1                     every report in parsed_reports/
    python -m scripts.extract_qual_v2_1 --only SBI AXIS     only these banks
    python -m scripts.extract_qual_v2_1 --no-pdf            without page numbers (faster)

Input: the same parsed_reports/*.md as extract_quant_v2 (name and year as there, or from parsed_reports/reports.csv).
Page numbers need PyMuPDF and the PDF anywhere in the project under the same name as the .md; without them "page" stays empty.

Output (--out, default extracted_data/qual_v2_1; the output of version 2 in extracted_data/qual_v2 is only read, never changed):
qualitative_v2_1.json / .csv  the findings, now also with assertion, polarity, certainty, causes and previous sentence
rejected_sentences.csv        every sentence that was not used, with the reason
summary.csv                   findings per bank and topic
esg_v2_1.csv, esg_summary.csv the findings on environment, social matters and governance
initiatives_v2_1.json / .csv  one record per initiative; results and expected effects are kept apart
cause_effect_v2_1.csv         causes and effects that a sentence states itself
changes_from_v2.csv           what is read differently than in version 2
human_check.csv               rows drawn at random for a person to check; then: python -m scripts.extract_qual_v2_1 --score
"""
import argparse
import csv
import hashlib
import html
import json
import re
from bisect import bisect_right
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

from scripts import qual_enrich_v2_1 as enrich
from scripts import qual_rules_v2 as R
from scripts import qual_semantics_v2_1 as sem
from scripts.extract_quant_v2 import ROOT, find_reports, read_report, write_csv

I = re.I
SAMPLE, SEED = 15, "qual_v2_1"                                # rows per area in human_check.csv
PARTS = [(n, use, re.compile(p, I)) for n, use, p in R.PARTS]
USED = {n: use for n, use, _ in PARTS}
TOPICS = {k: {"category": v["category"], "strong": re.compile(v["strong"], I), "weak": re.compile(rf"\b(?:{v['weak']})\b", I) if v["weak"] else None,
              "heading": re.compile(v["heading"], I) if v["heading"] else None} for k, v in R.TOPICS.items()}
FILTERS = [(n, re.compile(p, I)) for n, p in R.FILTERS]
STATUS = [(n, re.compile(p, I)) for n, p in R.STATUS]
KEEP, PROMO, NUMBER, DATE, CHANGE, RISK, BANK, ECONOMY = (re.compile(p, I) for p in (
    R.KEEP_ANYWAY, R.PROMOTION, R.NUMBER, R.DATE, R.CHANGE, R.RISK_WORDS, R.ABOUT_BANK, R.ABOUT_ECONOMY))
COMPANY = re.compile(R.COMPANY)
PAST, AUX = re.compile(R.PAST_VERBS, I), re.compile(R.AUXILIARIES, I)
PRIORITY = [(n, re.compile(p, I)) for n, p in R.PRIORITY]
AUDITOR_WORK = re.compile(R.AUDITOR_WORK, I)
FIGURE_LINE = re.compile(R.FIGURE_LINE, I)


NOUN_BEFORE = re.compile(r"(?:^\W*|\b(?:the|our|its|their|your|this|a|an|of|and|for|in|by|with|on|from|any|all|various|financial|key|strong)\s+)$", I)   # "the results": a noun


def present(v):
    return v[:-1] + "ies" if re.search(r"[^aeiou]y$", v) else v + "es" if re.search(r"(?:s|x|sh|ch|o)$", v) else v + "s"


PRESENT = re.compile(r"\b(?:" + "|".join(f"{v}|{present(v)}" for v in R.PRESENT_VERBS.split()) + r")\b", I)
PERSON = re.compile(R.PERSON)
INSTITUTIONS = {k: re.compile(v) for k, v in R.INSTITUTIONS.items()}

BULLET = re.compile(r"^\s*(?:[-*•▪‣●○◦➢✓–]|\(?[a-z0-9]{1,3}[.)]|\(?[ivx]{1,5}[.)])\s+(?=\S)", I)
PICTURE = re.compile(r"^\s*(?:!\[|\[?(?:photo|icon|image|logo|figure|chart|picture|illustration|graph|infographic|diagram|flow[ _]?chart|qr code|code)\b[^:]{0,20}:)", I)
ABBREVIATION = re.compile(r"(?:\b(?:mr|mrs|ms|dr|shri|smt|prof|ltd|pvt|co|inc|no|nos|viz|vs|i\.e|e\.g|etc|rs|st|sr|jr|govt|dept|approx|fig|sec|reg|cl|para|w\.e\.f|cr|mn|bn|p\.a|u\.s|m/s|ca|cs|hon|gen|asst|dy|incl|excl)|\b[A-Z]|\b\d{1,2})\.$", I)


# ------------------------------------------------------------------------------------------------ text
def plain(text):
    text = re.sub(r"<br\s*/?>", " ", text)
    text = re.sub(r"</?[a-zA-Z][^>]*>", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\bicon: [a-z][a-z /-]*(?=[A-Z▲\d₹])", "", text)      # the parser's description of a picture
    text = re.sub(r"\*+|(?<!\w)_+|_+(?!\w)|`(?!\s?\d)|^#+\s*", "", text)
    text = html.unescape(text).replace("\u00ad", "").replace("\u00a0", " ")
    return re.sub(r"\s+", " ", text).strip()


def sentences(text):
    """[(start, sentence)]; a full stop after an abbreviation, an initial or a list number does not end a sentence"""
    out, start = [], 0
    for m in re.finditer(r"[.!?;][\"'”’)]*\s+(?=[\"'“‘(]*[A-Z0-9₹•])", text):
        before = text[start:m.start() + 1]
        if text[m.start()] == "." and (ABBREVIATION.search(before) and not re.search(r"\b(?:fy|fiscal|march|june|september|december) ?\d*\.$|\d{2,}\.$", before, I)):
            continue
        if text[m.start()] == ";" and len(before) < 60:
            continue
        out.append((start, text[start:m.end()].strip()))
        start = m.end()
    if text[start:].strip():
        out.append((start, text[start:].strip()))
    return out


def blocks(text):
    """[(line, kind, text, lead)] in reading order; kind: heading, text, bullet, cell. lead: the line that introduces a list, or
    the first cell of the table row. A paragraph that runs on after a page break or a picture is put together again."""
    out, table_at, raw = [], 0, text
    # tables: long cells hold sentences too (risks and measures, penalties, answers in the sustainability report)
    cells = []
    for m in re.finditer(r"<table.*?</table>", raw, flags=re.S | I):
        for row in re.finditer(r"<tr.*?(?=<tr|</table>)", m.group(0), flags=re.S | I):
            got = [(m.start() + row.start() + c.start(), plain(c.group(1))) for c in re.finditer(r"<t[dh][^>]*>(.*?)(?=</t[dh]>|<t[dh]|$)", row.group(0), flags=re.S | I)]
            first = next((x for _, x in got if len(x) > 2 and not re.fullmatch(r"[\W\d]+", x)), "")
            for at, x in got:
                if len(x) >= 70 and re.search(r"[a-z]{3,} [a-z]{2,} [a-z]{2,}", x):
                    cells.append((raw.count("\n", 0, at) + 1, "cell", x, "" if x == first else first[:150]))
    blank = re.sub(r"<table.*?</table>|```.*?```", lambda m: re.sub(r"[^\n]", " ", m.group(0)), raw, flags=re.S | I)
    lead, lines = "", blank.split("\n")
    count = Counter(re.sub(r"\W+|\d+", "", plain(x).lower()) for x in lines if x.strip() and len(x) < 110)      # longer lines are repeated footnotes, not headers
    header = {k for k, v in count.items() if v >= R.REPEATED_LINE and len(k) > 3}
    figure = None                                               # (line, text) of a big number that waits for its text
    broken = False                                              # a heading stands between two pieces of text
    fresh = True                                                # a new paragraph begins after an empty line
    for n, line in enumerate(lines, 1):
        s = plain(line)
        if not s or re.fullmatch(r"-{3,}|\W+", s):
            fresh = True
            continue
        if PICTURE.match(line) or PICTURE.match(s):
            fresh = True
            continue
        key = re.sub(r"\W+|\d+", "", s.lower())
        if FIGURE_LINE.match(s) and not BULLET.match(line):
            figure, fresh = (n, s), True
            continue
        if line.lstrip().startswith("#"):
            if key not in header:
                broken, figure = True, None
            out.append((n, "heading", s, len(re.match(r"\s*(#+)", line).group(1))))
            lead, fresh = "", True
            continue
        if key in header and fresh:
            continue
        if line.lstrip().startswith("|"):
            for x in dict.fromkeys(plain(c) for c in line.strip().strip("|").split("|")):
                if len(x) >= 70:
                    cells.append((n, "cell", x, ""))
            continue
        bullet = BULLET.match(line)
        if bullet:
            s = plain(line[bullet.end():])
            out.append((n, "bullet", s, lead))
            figure = None
        elif figure:                                            # "4.54 Lakh" + "loans issued to street vendors"
            if out and out[-1][1] == "text" and re.match(r"[a-z(]", s) and re.search(r"[a-z,]$", out[-1][2]) and len(out[-1][2]) > 20 and n - out[-1][0] < 12:
                out[-1] = (out[-1][0], "card", f"{out[-1][2]} {figure[1]} {s}", "")
            else:
                out.append((figure[0], "card", f"{figure[1]} {s}", ""))
            figure, broken = None, False
        elif (not broken or len(s) > 60 and re.match(r"[a-z(,&]", s) and any(len(x[2]) > 100 for x in out[-4:])) and (last := next((k for k in range(len(out) - 1, max(-1, len(out) - 4), -1) if out[k][1] != "heading"), None)) is not None \
                and (not fresh or re.match(r"[a-z(,&]", s)) and not re.search(r"[.:!?]$", out[last][2]) and len(out[last][2]) > 40 and n - out[last][0] < 60:
            k = out[last]
            out[last] = (k[0], k[1], k[2] + " " + s, k[3])
        else:
            out.append((n, "text", s, ""))
            lead = s if re.search(r":$", s) and len(s) < 260 else "" if len(s) > 60 else lead
        fresh = broken = False
    for i, (n, kind, s, extra) in enumerate(out):              # the last sentence before a list is its lead
        if kind == "bullet" and not extra:
            for k in range(i - 1, max(-1, i - 15), -1):
                if out[k][1] == "heading":
                    break
                if out[k][1] == "text":
                    if out[k][2].endswith(":"):
                        out[i] = (n, kind, s, sentences(out[k][2])[-1][1])
                    break
    return sorted(out + cells, key=lambda x: x[0])


def running_headers(bl):
    """headings printed on many pages: they name the part of the report, not the section"""
    c = Counter(re.sub(r"\W+|\d+", "", s.lower()) for _, k, s, _ in bl if k == "heading")
    return {k for k, v in c.items() if v >= 4}


def own_names(text, company):
    """the names the bank uses for itself: the most frequent "... Bank ..." of the report, its initials, the short name of the file"""
    c = Counter()
    for m in re.finditer(r"\b(?:[A-Z][A-Za-z&]+ ){1,4}Bank(?: of [A-Z][a-z]+)?\b|\bBank of [A-Z][a-z]+\b", text):
        name = re.sub(r"^(?:(?:The|Your|Our|This|At|In|Of|For|And|By|With|As|To|On|Dear|About) )+", "", m.group(0))
        if len(name.split()) > 1 and not re.search(r"Reserve|World|Central|Development|Settlements|Payments|Your|Our |The ", name):
            c[name] += 1
    own = {company} if len(re.findall(rf"\b{re.escape(company)}\b", text)) > 20 else set()
    if c:
        best = c.most_common(1)[0][0]
        short = "".join(w[0] for w in best.split() if w[0].isupper())
        own |= {best} | ({short} if len(short) > 2 and len(re.findall(rf"\b{short}\b", text)) > 20 else set())
    return own


class Companies:
    """other companies named in the report, with their short names: "X Asset Management Company Limited (X AMC)" """

    def __init__(self, text, own):
        self.own, self.short, self.full = own, {}, Counter()
        flat = plain(re.sub(r"<[^>]+>", " | ", text))
        for m in COMPANY.finditer(flat):
            name = self.clean(m.group(0))
            if name:
                self.full[name] += 1
                a = re.match(r"\s*\(\s*[‘“\"']?([A-Z][\w&-]*(?: [A-Z][\w&-]*){0,3})[’”\"']?(?: or [^)]{1,40})?\)", flat[m.end():m.end() + 70])
                if a and a.group(1) not in own and len(a.group(1)) > 2 and not re.search(r"Bank$|Company$|Ltd|Formerly|India$|Act\b", a.group(1)):
                    self.short.setdefault(a.group(1), Counter())[name] += 1
        def fits(short, name, uses):
            """the short name is made of the name's words or initials and is not mostly introduced for something else (KMP: key managerial personnel)"""
            first = "".join(w[0] for w in re.findall(r"[A-Za-z&]+", name)).lower()
            left = iter(first)
            made = any(w.lower() in name.lower().split() for w in short.split()) or all(c in left for c in letters(short)) or name.lower().startswith(short[:3].lower())
            return made and 2 * uses > len(re.findall(rf"\(\W*{re.escape(short)}\W*\)", flat)) and len(re.findall(rf"\b{re.escape(short)}\b", flat)) >= 3

        self.short = {k: v.most_common(1)[0][0] for k, v in self.short.items() if fits(k, v.most_common(1)[0][0], sum(v.values()))}
        self.aliases = re.compile(r"\b(?:" + "|".join(sorted(map(re.escape, self.short), key=len, reverse=True)) + r")\b") if self.short else None
        banks = "|".join(re.escape(o) for o in own)
        self.abroad = re.compile(rf"\b(?:{banks})(?: Bank)? \(?(?:{R.COUNTRIES})\b\)?(?: Bank| Limited| Ltd| PLC| plc)*") if own else None

    def clean(self, name):
        name = re.sub(R.NOT_A_COMPANY, "", name)
        name = re.sub(r"^(?:(?:The|In|Of|And|and|of|During|For|M/s|With|By|&|From|To|At|Subsidiary|Company|Name|Through|Other) )+", "", name).strip(" .,")
        if name.isupper():
            name = re.sub(r"\b(Of|And|For)\b", lambda m: m.group(0).lower(), name.title())
        name = re.sub(r"\bLtd\b\.?", "Limited", re.sub(r"\bPvt\b\.?", "Private", name))
        if name.count("(") != name.count(")"):
            return None
        if len(name.split()) < 2 or any(name.lower().startswith(o.lower()) and re.fullmatch(r"\W*(?:bank)?\W*(?:limited|ltd)?", name[len(o):], I) for o in self.own):
            return None
        return name

    def named(self, s):
        """[(position, name)] of other companies in a text"""
        out = [(m.start(), self.clean(m.group(0))) for m in COMPANY.finditer(s)]
        if self.aliases:
            out += [(m.start(), self.short[m.group(0)]) for m in self.aliases.finditer(s)]
        if self.abroad:
            out += [(m.start(), m.group(0)) for m in self.abroad.finditer(s)]
        return sorted((at, n) for at, n in out if n)

    def heading(self, s):
        """the company a heading introduces, also without "Limited": the heading is the beginning of a known name"""
        t = s.title() if s.isupper() else s
        got = self.named(s) or self.named(t)
        if got:
            return next((n for n, _ in self.full.most_common() if n.lower() == got[0][1].lower()), got[0][1])
        for bare in [re.sub(r"\s*\(.*", "", s)] + re.findall(r"\(([^)]+)\)", s):
            w = bare.strip(" .:*•-").lower().split()
            if len(w) < 2 or not any(w[0] == o.split()[0].lower() for o in self.own):
                continue
            for n, k in self.full.most_common():               # "X Home Finance", "X Life Insurance": all words of the known name but one at most
                have = [x for x in n.lower().split() if x not in ("company", "co", "private", "limited", "plc", "llp", "corporation")]
                if k > 1 and have[:1] == w[:1] and set(w) <= set(have) and len(have) - len(w) <= 1:
                    return n
        return None


# ------------------------------------------------------------------------------------------------ one sentence
def part_of(heading):
    return next((n for n, _, p in PARTS if p.search(heading)), None)


def topic_scores(s, lead, heads):
    """points per topic: 3 for a telling expression (1 more for each further one, at most 2), 1 for a weak word, 2 from the heading"""
    out = {}
    for name, t in TOPICS.items():
        hits = {m.group(0).lower() for m in t["strong"].finditer(s)}
        p = 3 + min(2, len(hits) - 1) if hits else 0
        if t["weak"] and t["weak"].search(s):
            p += 1
        if t["heading"] and p and t["heading"].search(heads):
            p += 2
        if not hits and lead and t["strong"].search(lead):
            p += 3
        if p >= R.MIN_TOPIC:
            out[name] = p
    for name, p in PRIORITY:
        if p.search(s):
            out[name] = max(6, out.get(name, 0))
    if not out and (NUMBER.search(s) or DATE.search(s) or CHANGE.search(s)):       # the last heading names the topic
        last = " | ".join(heads.split(" | ")[-2:])
        out = {name: R.FROM_HEADING for name, t in TOPICS.items() if t["heading"] and t["heading"].search(last)}
    return out


def has_verb(s):
    return bool(AUX.search(s) or PAST.search(s) or PRESENT.search(s) or any(p.search(s) for _, p in STATUS))


def reject_reason(s, lead, part, has_topic, kind):
    if not re.search(r"[a-z]{3}", s) or sum(c.isalpha() for c in s) < 0.55 * len(s.replace(" ", "")):
        return "no sentence"
    if s.endswith(":") and not (len(s) > 60 and NUMBER.search(s)):
        return "introduces a list"
    if s.endswith("?"):
        return "question"
    if part == "key audit matters" and AUDITOR_WORK.search(s):
        return "standard wording of an audit report"
    if lead and re.match(r"\W*(?:definitions?|abbreviations?|glossary)\b", lead, I):
        return "definition or reference"
    keep = KEEP.search(s)
    for name, p in FILTERS:
        if p.search(s) and not (keep and name not in R.STRICT) and not (name == "legal reference" and CHANGE.search(s)):
            return name
    if not has_topic:
        return "no topic found"
    whole = s.endswith(".") and len(s.split()) >= 8            # a label has no full stop
    if not has_verb(s) and not whole and (not NUMBER.search(s) or re.match(r"\d{1,3} [A-Z]", s)) and not (kind == "bullet" and lead):
        return "label without a statement"
    if PROMO.search(s) and not re.search(R.AWARD, s, I) and not (NUMBER.search(s) or DATE.search(s)):
        rest = PROMO.sub(" ", s)
        if not CHANGE.search(rest) and not RISK.search(rest):
            return "promotion without a fact"
    return None


def status_of(s, lead):
    for text in (s, lead):
        if not text:
            continue
        for name, p in STATUS:
            if p.search(text):
                return name
        verb = next((m for m in PRESENT.finditer(text) if not NOUN_BEFORE.search(text[:m.start()])), None)
        past, now = PAST.search(text), min((m.start() for m in (verb, AUX.search(text), re.match(r"\W*\w+ing\b", text)) if m), default=None)
        if past or now is not None:
            return "completed" if past and (now is None or past.start() < now) else "ongoing"
    return "not_stated"


def detail_of(s, status):
    """figure: the sentence has an amount, a share or a number; event: something that happened or is planned; practice: how the bank works"""
    if NUMBER.search(s):
        return "figure"
    return "event" if status in ("completed", "planned") and (CHANGE.search(s) or DATE.search(s) or KEEP.search(s)) else "practice"


def entities(s, own, firms):
    """institutions, companies and other names (two or more capitalised words, or a word like DigiEase) in the sentence"""
    out = [k for k, p in INSTITUTIONS.items() if p.search(s)] + [n for _, n in firms.named(s)]
    for m in re.finditer(r"(?<![.\w])(?:[A-Z][\w&’'-]+)(?: (?:(?:of|for|and|&|to) )?[A-Z][\w&’'-]+)+", s):
        name = re.sub(r"['’]s$", "", m.group(0))
        ws = [w for w in re.findall(r"[\w&-]+", name.lower())]
        while ws and ws[0] in R.NO_NAME and " " in name:
            name, ws = name.split(" ", 1)[1], ws[1:]
        if name and name[0].isupper() and len(name) > 3 and sum(w not in R.NO_NAME for w in ws) >= 2:
            out.append(name)
    out += [m.group(0) for m in re.finditer(r"\b[A-Za-z]+[a-z][A-Z]\w*\b", s) if not re.fullmatch(r"(?:Rs|Cr|Ro[AE]|Co|Km|Mn|Bn|Kw|KWh|MWh|GWh|NIMs|ATMs|NPAs|PhD|LLMs|tCO\w*|CASA)\w*|\w*(?:PAs|TMs|Es|As|Is)", m.group(0))]
    out = [x for x in dict.fromkeys(x.strip("’‘'\"“” ") for x in out) if x not in own]
    return [x for x in out if not any(x != y and x in y for y in out)][:12]


# ------------------------------------------------------------------------------------------------ pages of the PDF
def letters(text):
    return re.sub(r"[^a-z0-9]", "", text.lower().replace("ﬁ", "fi").replace("ﬂ", "fl"))


class Pages:
    """the PDF as one string of letters and digits, to find the page of a sentence"""

    def __init__(self, path):
        import pymupdf
        self.starts, parts, at = [], [], 0
        with pymupdf.open(path) as doc:
            for page in doc:
                p = letters(page.get_text())
                self.starts.append(at)
                parts.append(p)
                at += len(p)
        self.text = "".join(parts)

    def find(self, s):
        """([pages], whole sentence found)"""
        k = letters(s)
        for piece, whole in ((k, True), (k[:45], False), (k[-45:], False), (k[len(k) // 2 - 20:len(k) // 2 + 20], False)):
            if len(piece) < 25:
                continue
            at, out = self.text.find(piece), []
            while at >= 0 and len(out) < 40:
                out.append(bisect_right(self.starts, at))
                at = self.text.find(piece, at + 1)
            if out and (whole or not re.search(r"[₹`]", s)):
                return sorted(set(out)), whole
            if out:                                             # some PDFs store the rupee sign as another character
                ends = [out_ for out_ in out if self.pieces(s, out_)]
                return (sorted(set(ends)), True) if ends else (sorted(set(out)), False)
        parts = [x for x in map(letters, re.split(r"[₹`]", s)) if x]
        if len(parts) > 1:
            longest, at = max(parts, key=len), -1
            while len(longest) > 11 and (at := self.text.find(longest, at + 1)) >= 0:
                p = bisect_right(self.starts, at)
                if self.pieces(s, p):
                    return [p], True
        return [], False

    def pieces(self, s, page):
        """all pieces between the rupee signs stand one after the other on this page"""
        a = self.starts[page - 1]
        b = self.starts[page] if page < len(self.starts) else len(self.text)
        parts = [x for x in map(letters, re.split(r"[₹`]", s)) if x]
        at = self.text.find(parts[0], a, b + 200)
        while at >= 0:
            end = at + len(parts[0])
            for x in parts[1:]:
                k = self.text.find(x, end, end + len(x) + 3)
                if k < 0:
                    break
                end = k + len(x)
            else:
                return True
            at = self.text.find(parts[0], at + 1, b + 200)
        return False


def open_pages(name):
    for p in sorted(ROOT.rglob("*.pdf")):
        if p.name.lower() == name.lower() and "venv" not in p.parts:
            try:
                return Pages(p)
            except ImportError:
                print("NOTE: PyMuPDF is not installed (pip install pymupdf): no page numbers.")
                return None
    print(f"NOTE: {name} not found in the project folder: no page numbers for this report.")
    return None


def set_pages(rows, pdf):
    """page of each finding; if a sentence is printed on several pages, the page that fits the findings around it"""
    found = [pdf.find(r["source_text"]) for r in rows]
    sure = [(i, f[0][0]) for i, f in enumerate(found) if len(f[0]) == 1]
    at = [i for i, _ in sure]
    for i, (r, (pages, whole)) in enumerate(zip(rows, found)):
        if pages:
            if len(pages) > 1 and sure:
                k = bisect_right(at, i)
                near = sorted(p for _, p in sure[max(0, k - 3):k + 3])
                pages = sorted(pages, key=lambda p: abs(p - near[len(near) // 2]))
            r["page"] = pages[0]
        r["found_in_pdf"] = "yes" if whole else "in part" if pages else "no"
        r["source_verified"] = whole


# ------------------------------------------------------------------------------------------------ one report
@lru_cache(maxsize=None)
def bag(s):
    return frozenset(re.findall(r"[a-z]{3,}", s.lower()))


def figures(s):
    return frozenset(re.findall(r"\d[\d,.]*\d|\d", s))


def same_firm(bl, at, firm, firms):
    """does the text after this heading still speak of the company? "The Company" or its name says yes, "the Bank" or another company no"""
    names = [k for k, v in firms.short.items() if v == firm] + [firm]
    for _, kind, body, _ in bl[at + 1:at + 40]:
        if kind == "heading":
            if firms.heading(body) not in (None, firm):
                return False
        elif re.search(r"\bthe company\b", body, I) or any(x in body for x in names):
            return True
        elif re.search(r"\b(?:the|your) bank\b|\bour\b", body, I):
            return False
    return False


def extract(company, path, year):
    text = path.read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n")
    fy = read_report(path, year)[-1]
    own = own_names(text, company)
    firms = Companies(text, own)
    bl = blocks(text)
    running = running_headers(bl)
    rows, rejected, seq = [], [], []                             # seq: all sentences in order, for the initiatives
    trail, part, firm, firm_level, sticky, before = [], "front pages", None, 0, False, None
    for at, (line, kind, body, extra) in enumerate(bl):
        if kind == "heading":
            p = part_of(body)
            if p in ("notice", "profiles") and part in ("notes to accounts", "accounting policies") and re.match(r"\W*\d+[.)]?\d*\W", body):
                p = None                                        # a numbered note, e.g. "57. Investor Education and Protection Fund"
            if p == "auditor" and re.search(R.STICKY[p], body, I) and part != "auditor" and not any(re.search(R.AUDIT_REPORT, x[2], I) for x in bl[at + 1:at + 13]):
                p = "governance"
            again = re.sub(r"\W+|\d+", "", body.lower()) in running
            if sticky and p != part:
                if part == "accounting policies":
                    leave = re.search(R.AFTER_POLICIES, body, I) and not again or p not in (None, "notes to accounts") + R.WEAK or re.search(R.CERTAIN, body, I)
                else:
                    leave = p not in (None, "accounting policies") + R.WEAK or re.search(R.CERTAIN, body, I)
                if leave:
                    sticky = False
                    p = p or ("notes to accounts" if part == "accounting policies" else None)
                else:
                    p = None
            if p in R.STICKY and re.search(R.STICKY[p], body, I):
                sticky = True
            if again:
                part = p or part
                continue
            if len(re.findall(r"[a-zA-Z]{2,}", body)) == 0:
                continue
            level = extra
            seq.append({"kind": "heading", "line": line, "section": body, "lead": "", "text": body, "row": None, "block": at, "why": None, "firm": ""})
            trail = [(lv, h) for lv, h in trail if lv < level][-2:] + [(level, body)]
            named = firms.heading(body) if not re.search(r"scheme|amalgamation|merger|notes?\b|certificate|stake|transfer|acquisition|report\b|policy|responsibility", body, I) else None
            if named:
                firm, firm_level = named, level
            elif firm and (level < firm_level or level == firm_level and (p not in (None, "strategy and business", "people and sustainability") or not same_firm(bl, at, firm, firms))
                           or p in ("notice", "auditor", "governance", "accounting policies", "notes to accounts", "management report")):
                firm = None
            part = p or part
            continue
        lead = extra
        heads = " | ".join(h for _, h in trail)
        for _, s in sentences(body):
            s = s.strip(" ;")
            base = {"company": company, "line": line, "part": part, "section": heads[:200]}
            entry = {"kind": kind, "line": line, "section": heads[:200], "lead": lead, "text": s, "row": None, "block": at, "why": None, "firm": firm or ""}
            if USED.get(part, True):
                seq.append(entry)
            scores = topic_scores(s, lead, heads)
            if len(s) < R.MIN_LENGTH and not (len(s) >= R.MIN_WITH_FIGURE and scores and NUMBER.search(s)):
                entry["why"] = "too short"
                if len(s) > 14:
                    rejected.append({**base, "reason": "too short", "sentence": s})
                continue
            why = "too long" if len(s) > R.MAX_LENGTH else reject_reason(s, lead, part, bool(scores), kind)
            # parts that are not used: only facts of KEEP_ANYWAY with a figure or a date; under a profile also sentences about the bank
            if not USED.get(part, True) and why != "no sentence" and not (
                    why is None and (part != "notice" and KEEP.search(s) and (NUMBER.search(s) or DATE.search(s)) or part == "profiles" and BANK.search(s) and not PERSON.search(s))):
                why = f"part of the report: {part}"
            if why:
                entry["why"] = why
                rejected.append({**base, "reason": why, "sentence": s})
                continue
            bank = bool(BANK.search(s)) or any(re.search(rf"\b{re.escape(o)}\b(?! (?:{R.COUNTRIES}))", re.sub(r"\s*\(.*?\)", "", s)) for o in own if " " in o)
            order = sorted(scores, key=lambda k: (-scores[k], list(TOPICS).index(k)))
            # whom the sentence is about
            top = next((n for n, p in PRIORITY if p.search(s)), None)
            if top:
                order = [top] + [k for k in order if k != top]
            others = firms.named(s)
            by_name = re.search(r"\b(?:the|your) (?:bank|group)\b", s, I) or any(o in s for o in own)      # "we" in the chapter on the economy is not the bank
            if firm and not re.search(r"\b(?:the|your|our) bank\b", s, I) or others and others[0][0] < 60 and (not bank or others[0][0] < 5 or firms.abroad and firms.abroad.match(s)):
                about, name = "other company", others[0][1] if others and others[0][0] < 60 else firm
            elif part == "economy" and not by_name and not lead or not bank and (ECONOMY.search(s) and (order[0] == "economy and banking sector" or not NUMBER.search(s) and part != "governance")):
                about, name = "economy or banking sector", ""
            else:
                about, name = "bank", ""
            if before and before[0] == body and before[1] == "other company" and about == "bank" and not bank and re.match(r"\W*(?:It|Its|They|Their|The [Cc]ompany)\b", s):
                about, name = before[1:]                        # "Its net profit ...": the company of the sentence before
            before = (body, about, name)
            if about == "economy or banking sector":
                order = ["economy and banking sector"] + [k for k in order if k != "economy and banking sector"]
            elif order[0] == "economy and banking sector" and len(order) > 1 and bank:
                order = order[1:] + order[:1]
            if order[0] == "outlook and guidance" and len(order) > 1 and not re.search(r"outlook|forward|ahead|future", heads, I):
                order = order[1:2] + order[:1] + order[2:]
            status = status_of(s, lead)
            rows.append({
                "company": company, "fiscal_year": f"FY{fy}", "source_file": path.stem + ".pdf", "page": None, "line": line, "part": part, "section": heads[:200],
                "category": TOPICS[order[0]]["category"], "topic": order[0], "other_topics": order[1:4], "status": status, "detail": detail_of(s, status),
                "about": about, "about_name": name, "statement": f"{lead.rstrip(':')}: {s}" if lead else s, "source_text": s, "kind": kind,
                "entities": entities(s, own, firms), "topic_points": scores.get(order[0], 0), "also_on_lines": []})
            cl = sem.semantics(rows[-1], enrich.target_year(s, fy))
            enrich.esg_tags(rows[-1], fy, cl)
            rows[-1]["cause_effect"] = sem.causes(s, cl)
            rows[-1].update(previous_sentence="", context="", refers_back=False)
            entry["clauses"] = cl
            entry["row"] = rows[-1]
    sem.add_context(seq)
    # the same information printed again: the finding with the longer sentence outside tables stays, the other lines are noted
    kept, index = [], defaultdict(list)
    for r in sorted(rows, key=lambda r: (r["part"] in ("notes to accounts", "sustainability questionnaire", "risk disclosures"), r["kind"] == "cell", -len(r["source_text"]), r["line"])):
        words, nums = bag(r["statement"]), figures(r["statement"])
        same = next((k for k in index[nums] if len(words & bag(k["statement"])) >= R.NEAR_DUPLICATE * len(words | bag(k["statement"]))), None)
        if same:
            same["also_on_lines"].append(r["line"])
            r["same_as"] = same
            rejected.append({"company": company, "line": r["line"], "part": r["part"], "section": r["section"], "reason": f"repeats line {same['line']}", "sentence": r["source_text"]})
            continue
        index[nums].append(r)
        kept.append(r)
    kept.sort(key=lambda r: r["line"])
    flat = plain(re.sub(r"<[^>]+>", " ", text))
    found = enrich.initiatives([x for x in seq if x["row"] is None or "same_as" not in x["row"]], enrich.Names(seq, flat, own, firms, entities), company, fy, own, firms)
    return kept, sorted(rejected, key=lambda r: r["line"]), fy, found


def write_table(path, rows, first):
    """findings as a table; causes as "cause -> effect" """
    def cell(k, v):
        if k == "cause_effect":
            return " | ".join(f"{c['cause']} -> {c['effect']}" for c in v)
        return "; ".join(map(str, v)) if isinstance(v, list) else v
    write_csv(path, [{k: cell(k, v) for k, v in {**{c: r[c] for c in first}, **r}.items()} for r in rows])


def compare(findings, initiatives, out, old):
    """changes against version 2, if its output is still there"""
    if not (old / "qualitative_v2.json").exists():
        return
    before = {r["finding_id"]: r for r in json.loads((old / "qualitative_v2.json").read_text(encoding="utf-8"))}
    now = {r["finding_id"]: r for r in findings}
    rows = [{"company": r["company"], "record": "finding", "field": "esg_type", "version_2": before[k]["esg_type"], "version_2_1": r["esg_type"], "assertion": r["assertion"], "page": r["page"], "text": r["statement"], "id": k}
            for k, r in now.items() if k in before and before[k]["esg_type"] != r["esg_type"]]
    done = {(r["company"], r["name"]): r for r in json.loads((old / "initiatives_v2.json").read_text(encoding="utf-8")) if r["name"]}
    for r in initiatives:
        b = done.get((r["company"], r["name"])) if r["name"] else None
        for v in r["expected_impact"] if b else []:
            if any(v["text"] == x["text"] for x in b.get(v["of"], [])):
                rows.append({"company": r["company"], "record": f"initiative {r['name']}", "field": v["of"], "version_2": "listed as a result", "version_2_1": "expected_impact", "assertion": v["assertion"],
                             "page": r["evidence"][v["evidence"]]["page"], "text": v["text"], "id": r["initiative_id"]})
    write_csv(out / "changes_from_v2.csv", rows, ["company", "record", "field", "version_2", "version_2_1", "assertion", "page", "text", "id"])
    print(f"Against version 2: {len(set(now) - set(before))} findings new, {len(set(before) - set(now))} gone, {len(rows)} fields read differently -> changes_from_v2.csv")


def finish_initiatives(found, rows, pdf):
    """page and finding of each sentence behind an initiative"""
    ids = {id(r): r for r in rows}
    rest = []
    for f in found:
        for e in f["evidence"]:
            r = ids.get(id(e.pop("_row")))
            if r:
                e["finding_id"], e["page"] = r["finding_id"], r["page"]
                r.setdefault("initiatives", []).append(f["name"] or f["initiative_id"])
            else:
                rest.append(e)
    if pdf and rest:                                            # sentences that are no findings themselves
        rest.sort(key=lambda e: e["line"])
        copies = [dict(e) for e in rest]
        set_pages(copies, pdf)
        for e, c in zip(rest, copies):
            e["page"] = c["page"]
    for r in rows:
        r.setdefault("initiatives", [])


def draw_sample(findings, initiatives, path):
    """one question per row, drawn at random (always the same ones), for a person to answer from the report; an answered file is kept"""
    if path.exists() and any(r.get("right_y_n", "").strip() for r in csv.DictReader(open(path, encoding="utf-8-sig"))):
        print(f"{path.name} has answers and is kept.")
        return
    rows = []

    def add(area, question, items, text):
        """items: (key, company, page, line, sentence, x); drawn in turn from each bank"""
        queues = defaultdict(list)
        for x in items:
            queues[x[1]].append((hashlib.sha1(f"{SEED}{area}{x[0]}".encode()).hexdigest(), x))
        queues, n = [sorted(q, key=lambda x: x[0]) for _, q in sorted(queues.items())], 0
        while n < SAMPLE and any(queues):
            for q in queues:
                if q and n < SAMPLE:
                    key, company, page, line, sentence, x = q.pop(0)[1]
                    rows.append({"right_y_n": "", "remark": "", "area": area, "question": question, "program_says": text(x), "sentence": sentence, "company": company, "page": page, "line": line, "id": key})
                    n += 1

    def of(r):
        return r["finding_id"], r["company"], r["page"], r["line"], r["statement"]

    add("topic", "Is it useful for an investor, and are topic and company right?", [(*of(r), r) for r in findings], lambda r: f"{r['topic']}; about: {r['about_name'] or r['about']}")
    add("esg", "Are pillar, theme and type right?", [(*of(r), r) for r in findings if r["esg"]], lambda r: f"{'/'.join(r['esg'])}: {', '.join(r['esg_themes'])}; type: {r['esg_type'] or '-'}")
    add("initiative", "Is it an initiative of this bank or company, and are name and type right?", [(i["initiative_id"], i["company"], i["evidence"][0]["page"], i["evidence"][0]["line"], i["description"], i) for i in initiatives], lambda i: f"{i['name'] or '(no name)'}; type: {i['type']}")
    add("grouping", "Is the sentence really about this initiative?", [(f"{i['initiative_id']}-{k}", i["company"], e.get("page", ""), e.get("line", ""), (e["lead"] + " // " if e.get("lead") else "") + e["source_text"], i)
                                                                   for i in initiatives if i["name"] and len(i["evidence"]) > 1 for k, e in enumerate(i["evidence"])], lambda i: i["name"])
    add("digital", "Is it right to call the initiative digital / not digital, and are the areas right?", [(f"{i['initiative_id']}d", i["company"], i["evidence"][0]["page"], i["evidence"][0]["line"], i["description"], i) for i in initiatives],
        lambda i: ("digital: " + ", ".join(i["digital_areas"] + i["technologies"])) if i["digital"] else "not digital")
    add("attribute", "Is the value a right attribute of the initiative (reached, or only expected / intended)?",
        [(f"{i['initiative_id']}-{k}-{n}", i["company"], i["evidence"][v["evidence"]]["page"], i["evidence"][v["evidence"]]["line"], i["evidence"][v["evidence"]]["source_text"], (k, v)) for i in initiatives for k in ("adoption", "outcome", "business_impact", "beneficiaries", "expected_impact") for n, v in enumerate(i[k])],
        lambda x: f"{x[0].replace('_', ' ')}: {x[1]['text']} ({x[1]['assertion']})")
    # two thirds of the readings other than "actual", otherwise nearly every row would be "actual"
    add("reading", "Did it happen / is it so (actual), or is it expected, a target, a commitment, a purpose, possible or negated?",
        [(*of(r), r) for r in findings if r["assertion"] != "actual" or int(r["finding_id"][:4], 16) % 90 == 0], lambda r: r["assertion"] + (f"; negated part: {r['negated_part']}" if r["negated_part"] else ""))
    add("cause and effect", "Does the sentence itself say that the cause led to the effect, and are both parts right?", [(f"{r['finding_id']}-{n}", *of(r)[1:], c) for r in findings for n, c in enumerate(r["cause_effect"])], lambda c: f"CAUSE: {c['cause']}  EFFECT: {c['effect']}")
    write_csv(path, rows)


def score(path):
    if not path.exists():
        raise SystemExit(f"{path} not found. Run the extraction first.")
    rows = list(csv.DictReader(open(path, encoding="utf-8-sig")))
    for area in dict.fromkeys(r["area"] for r in rows):
        got = [r["right_y_n"].strip().lower()[:1] for r in rows if r["area"] == area and r["right_y_n"].strip()]
        yes, of = got.count("y"), sum(r["area"] == area for r in rows)
        print(f"{area:<17} {yes} right of {len(got)} answered ({100 * yes / len(got):.0f}%), {of - len(got)} open" if got else f"{area:<17} no answers yet, {of} open")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reports", default="parsed_reports", help="folder with the parsed reports")
    ap.add_argument("--only", nargs="+", help="short names of the banks to read, e.g. SBI AXIS")
    ap.add_argument("--out", default="extracted_data/qual_v2_1")
    ap.add_argument("--compare", default="extracted_data/qual_v2", help="output of version 2, only read, for changes_from_v2.csv")
    ap.add_argument("--no-pdf", action="store_true", help="do not look up page numbers")
    ap.add_argument("--score", action="store_true", help="only evaluate the answers in human_check.csv")
    a = ap.parse_args()
    if a.score:
        return score(ROOT / a.out / "human_check.csv")
    reports = find_reports(ROOT / a.reports, a.only)
    if not reports:
        raise SystemExit(f"No reports (*.md) found in {ROOT / a.reports}" + (f" for {' '.join(a.only)}" if a.only else ""))
    findings, rejected, initiatives = [], [], []
    for company, path, year in reports:
        rows, rej, fy, found = extract(company, path, year)
        pdf = None if a.no_pdf else open_pages(path.stem + ".pdf")
        if pdf:
            set_pages(rows, pdf)
            loose = [r for r in rows if r["kind"] == "card" and r["found_in_pdf"] != "yes"]      # is it the right text to the number?
            rej += [{"company": company, "line": r["line"], "part": r["part"], "section": r["section"], "reason": "figure and text not confirmed as one by the PDF", "sentence": r["source_text"]} for r in loose]
            rows = [r for r in rows if r not in loose]
        for r in rows:
            r["finding_id"] = hashlib.sha1(f"{company}|FY{fy}|{r['line']}|{r['statement']}".encode()).hexdigest()[:12]
        finish_initiatives(found, rows, pdf)
        initiatives += found
        findings += rows
        rejected += rej
        about = Counter(r["about"].split()[0] for r in rows)
        pages = f"; in the PDF: {sum(r['found_in_pdf'] == 'yes' for r in rows)} word for word, {sum(r['found_in_pdf'] == 'in part' for r in rows)} in part, {sum(r['found_in_pdf'] == 'no' for r in rows)} not found" if pdf else ""
        print(f"{company:<9} FY{fy}: {len(rows)} findings ({about['bank']} bank, {about['other']} other companies, {about['economy']} economy), {len(rej)} sentences not used{pages}")
    out = ROOT / a.out
    out.mkdir(parents=True, exist_ok=True)
    (out / "qualitative_v2_1.json").write_text(json.dumps(findings, ensure_ascii=False, indent=1), encoding="utf-8")
    first = ["finding_id", "company", "fiscal_year", "page", "line", "category", "topic", "status", "detail", "assertion", "polarity", "certainty", "about", "about_name", "statement"]
    write_table(out / "qualitative_v2_1.csv", findings, first)
    # ESG and initiatives
    (out / "initiatives_v2_1.json").write_text(json.dumps(initiatives, ensure_ascii=False, indent=1), encoding="utf-8")
    write_csv(out / "initiatives_v2_1.csv", [enrich.flat(r) for r in initiatives])
    tagged = [r for r in findings if r["esg"]]
    write_csv(out / "esg_v2_1.csv", [{"company": r["company"], "fiscal_year": r["fiscal_year"], "pillar": "; ".join(r["esg"]), "themes": "; ".join(r["esg_themes"]), "type": r["esg_type"], "assertion": r["assertion"], "polarity": r["polarity"], "target_year": r["target_year"] or "",
                                    "beneficiaries": " | ".join(r["beneficiaries"]), "statement": r["statement"], "about": r["about_name"] or r["about"], "page": r["page"], "line": r["line"], "finding_id": r["finding_id"]} for r in tagged])
    write_csv(out / "cause_effect_v2_1.csv", [{"company": r["company"], "fiscal_year": r["fiscal_year"], **{k: c[k] for k in ("cause", "effect", "marker", "degree", "offset_by", "assertion", "scope")}, "topic": r["topic"],
                                               "about": r["about_name"] or r["about"], "page": r["page"], "line": r["line"], "sentence": r["source_text"], "finding_id": r["finding_id"]} for r in findings for c in r["cause_effect"]],
              ["company", "fiscal_year", "cause", "effect", "marker", "degree", "offset_by", "assertion", "scope", "topic", "about", "page", "line", "sentence", "finding_id"])
    pillar_of = {t: p for p, t, _ in enrich.THEMES}
    kinds = ("target", "commitment", "expected", "outcome", "figure", "action", "practice", "risk", "absence")
    n = Counter((r["company"], r["fiscal_year"], t, r["esg_type"]) for r in tagged for t in r["esg_themes"])
    write_csv(out / "esg_summary.csv", [{"company": c, "fiscal_year": y, "pillar": pillar_of.get(t, "E"), "theme": t, "findings": sum(n[(c, y, t, k)] for k in kinds), **{k: n[(c, y, t, k)] for k in kinds}}
                                        for c, y in dict.fromkeys((r["company"], r["fiscal_year"]) for r in tagged) for t in dict.fromkeys([*pillar_of, "other environmental"]) if any(n[(c, y, t, k)] for k in kinds)])
    write_csv(out / "rejected_sentences.csv", rejected, ["company", "line", "part", "section", "reason", "sentence"])
    banks = list(dict.fromkeys(r["company"] for r in findings))
    c = Counter((r["topic"], r["company"]) for r in findings)
    write_csv(out / "summary.csv", [{"category": TOPICS[k]["category"], "topic": k, **{b: c[(k, b)] for b in banks}} for k in TOPICS])
    draw_sample(findings, initiatives, out / "human_check.csv")
    named = [r for r in initiatives if r["name"]]
    print(f"ESG: " + ", ".join(f"{p} {sum(p in r['esg'] for r in findings)}" for p in ("E", "S", "G")) + f"; targets {sum(r['esg_type'] == 'target' for r in findings)}, commitments {sum(r['esg_type'] == 'commitment' for r in findings)}, outcomes {sum(r['esg_type'] == 'outcome' for r in findings)}")
    print(f"Initiatives: {len(named)} with a name, {len(initiatives) - len(named)} without; {sum(r['digital'] for r in initiatives)} digital")
    c = Counter(r["assertion"] for r in findings)
    print("Reading of the findings: " + ", ".join(f"{k} {c[k]}" for k in ("actual", "expected", "target", "commitment", "intended", "possible", "negated")) + f"; with a negated part {sum(r['polarity'] == 'partly negated' for r in findings)}")
    print(f"Cause and effect: {sum(len(r['cause_effect']) for r in findings)}, of these reported {sum(c['scope'] == 'reported' for r in findings for c in r['cause_effect'])}; previous sentence stored for {sum(bool(r['previous_sentence']) for r in findings)} findings")
    compare(findings, initiatives, out, ROOT / a.compare)
    print(f"{len(findings)} findings, {len(rejected)} sentences not used -> {a.out}/")


if __name__ == "__main__":
    main()