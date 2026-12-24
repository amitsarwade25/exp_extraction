"""
Checks the output of extract_quant_v2. Run it after every extraction. No value is changed, no LLM is used.

    python -m scripts.verify_quant_v2                      gap report, PDF check and random sample
    python -m scripts.verify_quant_v2 --only INDUSIND      only this bank (the others still serve as comparison)
    python -m scripts.verify_quant_v2 --score              error rate from the answers in random_sample_100.csv

It writes into the folder of the extraction (--out, default extracted_data/quant_v2):

gaps.csv                fields that other banks have and this bank does not, with the rows of the report that use similar words
pdf_check.csv           every value read from a report, looked up in the text of the original PDF, with the page number.
                        Needs PyMuPDF (pip install pymupdf) and the PDF anywhere in the project folder under the same name as
                        the parsed report (AXIS_AR_26.md -> AXIS_AR_26.pdf). Without them this part is left out.
random_sample_100.csv   100 values drawn at random, to compare with the PDF by eye

Manual settings: the constants below. They only decide what is listed for a person to look at.
"""
import argparse
import csv
import difflib
import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

from scripts.extract_quant_v2 import ROOT, figure, find_reports, first_label, label_matches, norm, read_report, write_csv
from scripts.quant_rules_v2 import FIELD_GROUP, METRICS

SIMILAR = 0.55          # a row is suggested if it shares this much of the weight of the words of a known label
TELLING = True          # and only if the rarest word of the label (among those the report uses) is in the row
SUGGESTIONS = 3         # rows suggested for a gap
EXPECTED = 0.5          # a field is expected if at least this share of the other banks has it
LABEL_NEAR = 0.6        # share of the words of a label that must stand next to the number in the PDF
SAMPLE = 100
SEED = "quant_v2"       # fixed, so that a repeated run draws the same sample

NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
STOP = set("the of and in to for on by from as at a an is with or per total net amount year during".split())


@lru_cache(maxsize=200000)
def words(text, every=False):
    """the words of a text that say something; a footnote number stuck to a word ("employee4") is cut off"""
    w = [re.sub(r"(?<=[a-z]{3})\d+$", "", x) for x in norm(text).split()]
    return [x for x in w if not x.isdigit()] if every else [x for x in w if len(x) > 2 and not x.isdigit() and x not in STOP]


def keys(text):
    """the numbers in a text, without commas"""
    return [m.replace(",", "") for m in NUM.findall(str(text))]


# ------------------------------------------------------------------------------------------------ gap report
def rule_words(rule):
    """words of the first label pattern of a rule, without its optional parts"""
    out = []
    for p in rule["labels"][:3]:
        while re.search(r"\([^()]*\)[?*]", p):
            p = re.sub(r"\([^()]*\)[?*]", " ", p)
        p = re.sub(r"\(([^()|]*)\|[^()]*\)", r"\1", p)
        out.append(" ".join(words(re.sub(r"\\.|[^a-z0-9 ]", " ", p.lower().replace("?", "")))))
    return [x for x in out if x]


def gaps(company, tables, fy, records, years):
    others = {r["company"] for r in records} - {company}
    have = defaultdict(set)                                    # (basis, field) -> banks
    mine = defaultdict(set)                                    # (basis, field) -> years
    labels = defaultdict(set)
    for r in records:
        if r["method"] == "derived":
            continue
        have[(r["basis"], r["field"])].add(r["company"])
        if r["company"] == company:
            mine[(r["basis"], r["field"])].add(int(r["fiscal_year"][2:]))
        if r["method"] == "table":
            labels[r["field"]].add(" ".join(words(r["matched_label"])))
    rows, df = [], Counter()
    for t in tables:
        if t["other_company"]:
            continue
        header = ""
        about = set(words(t["context"][-300:], True)) | {w for x in t["rows"][:3] for c in set(x) for w in words(c, True)}
        for ri, row in enumerate(t["rows"]):
            li, raw = first_label(row)
            if li is None:
                continue
            nil = [c for c in row[li + 1:] if re.fullmatch(r"\s*(?:-+|–|—|nil)\s*", c, re.I)]
            if not any(re.search(r"\d", c) for c in row[li + 1:]) and not nil:
                header = norm(raw)
                continue
            w = {x for c in set(row) if figure(c) is None for x in words(c)}
            if w and len(w) <= 25:
                rows.append((t, row, raw, header, w, about | set(words(header, True)) | set(words(raw, True))))
                df.update(w)
    weight = lambda w: math.log(1 + len(rows) / (1 + df[w]))
    out = []
    for (basis, field), banks in sorted(have.items(), key=lambda x: (x[0][0], FIELD_GROUP[x[0][1]])):
        known = len(banks - {company})
        missing = [y for y in years if y not in mine[(basis, field)]]
        if not missing or not others or known < max(1, EXPECTED * len(others)):
            continue
        rule = METRICS.get(field)
        refs = [set(x.split()) for x in labels[field] | set(rule_words(rule) if rule else []) if x]
        topic = {x.rstrip("s") for x in re.split(r"[_\W]+", f"{field} {FIELD_GROUP[field][1]}".lower()) if len(x) > 2 and x not in STOP}
        found = []
        for t, row, raw, header, w, around in rows:
            exact = bool(rule) and label_matches(rule, norm(raw), f"{header} {norm(raw)}".strip()) is not None
            best = 0
            for ref in refs:
                telling = max((x for x in ref if df[x]), key=lambda x: (weight(x), x), default=None)     # x: same choice in every run
                if TELLING and telling not in w:
                    continue
                common = math.fsum(map(weight, ref & w))
                best = max(best, 0.75 * common / math.fsum(map(weight, ref)) + 0.25 * common / math.fsum(map(weight, w)))
            if exact or best >= SIMILAR:
                on_topic = len(topic & {x.rstrip("s") for x in around}) / len(topic)
                found.append((t["basis"] == basis, exact, round(on_topic + best, 6), t["line"], t["basis"], raw, row))
        found.sort(key=lambda x: (not x[0], -x[2], not x[1], x[3]))
        same = [x for x in found if x[0]]
        empty = [x for x in same if x[1] and not any(re.search(r"\d", c) for c in x[6][first_label(x[6])[0] + 1:])]
        other = "standalone" if basis == "consolidated" else "consolidated"
        if len(missing) < len(years) and mine[(basis, field)]:
            what = f"only FY{max(mine[(basis, field)])} found"
        elif empty and empty[0] is same[0]:
            what = "the bank prints - or Nil"
        elif any(x[1] for x in same):
            what = "LOOK: a row with a known label was not used"
        elif same:
            what = "LOOK: similar rows"
        elif mine[(other, field)]:
            what = f"found for {other} only"
        else:
            what = "nothing similar, probably not printed in a table"
        line = {"company": company, "report": f"FY{fy}", "basis": basis, "group": FIELD_GROUP[field][0], "field": field,
                "missing_for": " ".join(f"FY{y}" for y in missing), "other_banks_that_have_it": f"{known} of {len(others)}", "result": what}
        for k in range(SUGGESTIONS):
            x = (same or found)[k] if k < len(same or found) else None
            line[f"row_{k + 1}"] = f"line {x[3]} ({x[4]}): " + " | ".join(dict.fromkeys(c for c in x[6] if c.strip()))[:220] if x else ""
        out.append(line)
    return out


# ------------------------------------------------------------------------------------------------ PDF check
def open_pdf(path):
    """the pages of a PDF as lines of words: [(y, height, [(x0, x1, word)])]"""
    try:
        import pymupdf
    except ImportError:
        try:
            import fitz as pymupdf
        except ImportError:
            return None
    pages = []
    with pymupdf.open(path) as doc:
        for page in doc:
            turn = page.rotation_matrix if page.rotation else None
            # tables printed sideways: the direction of the text is known for each line
            sideways = {(b["number"], n): line["dir"] for b in page.get_text("dict", flags=pymupdf.TEXTFLAGS_WORDS)["blocks"]
                        for n, line in enumerate(b.get("lines", [])) if abs(line["dir"][1]) > 0.7}
            got = defaultdict(list)
            for x0, y0, x1, y1, w, block, line, _ in page.get_text("words"):
                d = sideways.get((block, line))
                if d:                                          # turned so that the text runs from left to right
                    x0, y0, x1, y1 = (-y1, x0, -y0, x1) if d[1] < 0 else (y0, -x1, y1, -x0)
                    got["sideways"].append(((y0 + y1) / 2, max(y1 - y0, 1), x0, x1, w))
                    continue
                if turn:
                    x0, y0, x1, y1 = pymupdf.Rect(x0, y0, x1, y1) * turn
                got["normal"].append(((y0 + y1) / 2, max(y1 - y0, 1), x0, x1, w))
            lines = []
            for part in got.values():
                first = len(lines)
                for y, h, x0, x1, w in sorted(part):
                    if len(lines) > first and abs(y - lines[-1][0]) <= 0.45 * min(h, lines[-1][1]):
                        lines[-1][2].append((x0, x1, w))
                    else:
                        lines.append((y, h, [(x0, x1, w)]))
            pages.append((page.rect.width, [(y, h, join_numbers(sorted(ws))) for y, h, ws in lines]))
    return pages


def join_numbers(ws):
    """"12,335, 698,765" -> one word: some PDFs cut a long number into pieces"""
    out = []
    for x0, x1, w in ws:
        if out and x0 - out[-1][1] < 2.5 and re.search(r"\d[,.]$", out[-1][2]) and re.match(r"\d", w) \
                or out and x0 - out[-1][1] < 2.5 and re.search(r"\d$", out[-1][2]) and re.match(r"[,.]\d", w):
            out[-1] = (out[-1][0], x1, out[-1][2] + w)
        else:
            out.append((x0, x1, w))
    return out


def years_in(ws, fy):
    """[(middle of the word, fiscal year)] of the years printed on a line"""
    out = []
    for x0, x1, w in ws:
        m = re.search(r"(20\d\d)\s*[-–/]\s*(?:20)?(\d\d)(?!\d)", w)
        y = 2000 + int(m.group(2)) if m and 2000 + int(m.group(2)) == int(m.group(1)) + 1 else None
        if y is None:
            m = re.search(r"(?<!\d)(20[0-4]\d)(?![\d,]\d)", w) or re.search(r"(?:FY|['’]|[A-Za-z]{3}[-.])(\d\d)(?!\d)", w)
            y = (int(m.group(1)) + (2000 if len(m.group(1)) == 2 else 0)) if m else None
        if y is None and re.fullmatch(r"\W*(current|previous)\W*", w, re.I):
            y = fy if "urrent" in w else fy - 1
        if y:
            out.append(((x0 + x1) / 2, y))
    return out


class Pdf:
    def __init__(self, pages):
        self.pages = pages
        self.tokens, self.at = [], defaultdict(list)           # words of each page; number -> [(page, line, x0, x1)]
        self.line_words = []
        for p, (_, lines) in enumerate(pages):
            t, by_line = set(), []
            for n, (_, _, ws) in enumerate(lines):
                by_line.append([(x0, set(words(w, True))) for x0, _, w in ws])
                t.update(words(" ".join(w for _, _, w in ws)))
                for x0, x1, w in ws:
                    m = re.search(r"\d,\d{3}(\d)$", w)            # "29,9932": the number of a footnote stuck to a number
                    for k in keys(w) + (keys(w[:-1]) if m else []):
                        t.add(k)
                        self.at[k].append((p, n, x0, x1))
            self.tokens.append(t)
            self.line_words.append(by_line)
        self.df = Counter(x for t in self.tokens for x in t)
        self.readable = sum(len(t) > 20 for t in self.tokens)

    def weight(self, x):
        return math.log(1 + len(self.pages) / (1 + self.df[x]))

    def find(self, tokens):
        """the pages that have most of these numbers and words, best first: [(share, page)]"""
        tokens = set(tokens)
        full = math.fsum(map(self.weight, tokens)) or 1
        s = sorted(((round(math.fsum(self.weight(x) for x in tokens & t) / full, 9), -i) for i, t in enumerate(self.tokens)), reverse=True)
        return [(share, -i) for share, i in s[:4] if share >= 0.6 * s[0][0] and share > 0]

    def label_share(self, page, at, label, x_number=None):
        """share of the words of a label that stand on the line of a number or on the lines just above and below it"""
        _, lines = self.pages[page]
        y, h, _ = lines[at]
        near = set()
        for n in range(max(0, at - 4), min(len(lines), at + 5)):
            if abs(lines[n][0] - y) <= 2.6 * max(h, lines[n][1]):
                for x0, w in self.line_words[page][n]:
                    if x_number is None or x0 < x_number:
                        near |= w
        want = set(words(label)) or set(words(label, True))
        return len(want & near) / max(len(want), 1)

    def column_year(self, page, at, x, fy):
        """year in the heading over a number: the nearest line above with two different years, and there the nearest year"""
        width, lines = self.pages[page]
        for y, h, ws in reversed(lines[:at]):
            ys = years_in(ws, fy)
            if len({v for _, v in ys}) >= 2:
                d, v = min((abs(m - x), v) for m, v in ys)
                return v if d < 0.12 * width else None
        return None


def printed(r):
    """the number of a record as it stands in the report"""
    if r["method"] == "table" and " | " in r["evidence"]:
        k = keys(r["evidence"].split(" | ")[-1])
        if k:
            return k[-1] if len(k) == 1 else next((x for x in k if float(x) == abs(r["value"])), k[0])
    return next((x for x in keys(r["evidence"]) if float(x) == abs(r["value"])), None)


def check_record(r, pdf, table, fy):
    """(result, page, what the PDF has)"""
    key = printed(r)
    if key is None:
        return "not checked: the number is not in the evidence", "", ""
    label = r["matched_label"] if r["method"] == "table" else r["evidence"]
    if table and r["method"] == "table":
        cells = [c for row in table["rows"] for c in dict.fromkeys(row)]
        tokens = [k for c in cells if figure(c) is not None for k in keys(c) if len(k) > 2] + [w for c in cells for w in words(c)]
    else:
        tokens = keys(label) + words(label)
    ranked = [p for _, p in pdf.find(tokens)]
    where = list(dict.fromkeys(ranked + [p + d for p in ranked[:1] for d in (1, -1) if 0 <= p + d < len(pdf.pages)]))
    if r["method"] != "table":                                 # a sentence
        for p in where:
            if key in pdf.tokens[p]:
                want = set(words(label))
                if len(want & pdf.tokens[p]) >= 0.7 * len(want):
                    return "ok, year not checked", p + 1, ""
        return "CHECK: number not in the PDF next to this sentence", where[0] + 1 if where else "", ""
    m = re.search(r"\d{2,4}", r["column_heading"] or "")
    dated = bool(m) and re.search(rf"(?<!\d)(?:20)?{int(r['fiscal_year'][2:]) % 100:02d}(?!\d)", r["column_heading"]) is not None
    best = None
    for p, at, x0, x1 in pdf.at[key]:
        share = pdf.label_share(p, at, label, x0)
        y = pdf.column_year(p, at, (x0 + x1) / 2, fy) if dated and share >= LABEL_NEAR else None
        right = None if y is None else y == int(r["fiscal_year"][2:])
        rank = (share >= LABEL_NEAR, right is not False, p in where, right is True, share)
        if best is None or rank > best[0]:
            best = (rank, p, y, " ".join(w for _, _, w in pdf.pages[p][1][at][2])[:200], pdf.pages[p][1][at][2])
    if best and best[0][0]:
        order = same_order(r, key, table, best[4])
        if order is False:
            return "CHECK: the numbers of this row stand in another order in the PDF", best[1] + 1, best[3]
        if best[0][3]:
            return "ok", best[1] + 1, ""
        if best[0][1]:
            return "ok, same columns" if order else "ok, year not checked", best[1] + 1, ""
        return f"CHECK: the column says FY{best[2]}", best[1] + 1, best[3]
    if best and best[0][2]:
        return "CHECK: label not next to the number", best[1] + 1, best[3]
    # the number is not there: what does the PDF print in the row with this label?
    rows = []
    for p in where:
        for at, (_, _, ws) in enumerate(pdf.pages[p][1]):
            line = " ".join(w for _, _, w in ws)
            if keys(line) and pdf.label_share(p, at, label) >= 0.8:
                close = max((difflib.SequenceMatcher(None, key, k).ratio() for k in keys(line)), default=0)
                rows.append((close, -where.index(p), p, line))
    if rows and max(rows)[0] >= 0.5:
        _, _, p, line = max(rows)
        return "CHECK: number not in the PDF", p + 1, line[:200]
    return "CHECK: number not in the PDF", where[0] + 1 if where else "", ""


def same_order(r, key, table, ws):
    """Do the numbers of the parsed row stand in the same order on the line of the PDF? None = fewer than two to compare"""
    if not table:
        return None
    for row in table["rows"]:
        li, raw = first_label(row)
        if li is None or norm(raw) != norm(r["matched_label"]):
            continue
        parsed = [k for i, c in enumerate(row[li + 1:]) if (i == 0 or c != row[li + i]) and figure(c) is not None for k in keys(c)[:1]]
        if key not in parsed:
            continue
        line = [k for _, _, w in ws for k in keys(w)]
        both = [k for k in parsed if parsed.count(k) == 1 and line.count(k) == 1]
        if key not in both or len(both) < 2:
            return None
        return both == [k for k in line if k in both]
    return None


def find_pdf(name, folder):
    """the PDF with this name, anywhere in the project folder"""
    want = re.sub(r"\W+", "", Path(name).stem).lower()
    for p in sorted(folder.rglob("*.[pP][dD][fF]")):
        if re.sub(r"\W+", "", p.stem).lower() == want:
            return p
    return None


# ------------------------------------------------------------------------------------------------ random sample
def draw_sample(records, pages, path, new):
    """a simple random sample of the values read from the reports. An answered sample is never replaced without --new-sample."""
    if path.exists() and not new:
        old = list(csv.DictReader(open(path, encoding="utf-8-sig", errors="replace")))
        if any((r.get("same_as_pdf_y_n") or "").strip() for r in old):
            return None
    read = [r for r in records if r["method"] != "derived"]
    draw = lambda r: hashlib.sha1("|".join((SEED, r["company"], r["fiscal_year"], r["basis"], r["field"])).encode()).hexdigest()
    chosen = sorted(sorted(read, key=draw)[:SAMPLE], key=lambda r: (r["source_file"], pages.get(id(r)) or 0, r["report_line"] or 0))
    rows = [{"pdf": r["source_file"], "pdf_page": pages.get(id(r)) or "", "fiscal_year": r["fiscal_year"], "basis": r["basis"], "field": r["field"],
             "value_to_check": printed(r) or r["value"], "unit": r["unit"], "row_label_or_sentence": r["matched_label"] if r["method"] == "table" else r["evidence"][:300],
             "column": r["column_heading"], "same_as_pdf_y_n": "", "remark": ""} for r in chosen]
    write_csv(path, rows)
    return len(rows), len(read)


def upper_bound(wrong, n, sure=0.95):
    """largest error rate that still fits the sample (exact binomial, one-sided)"""
    if wrong >= n:
        return 1.0
    low, high = wrong / n, 1.0
    for _ in range(60):
        p = (low + high) / 2
        chance = sum(math.comb(n, k) * p ** k * (1 - p) ** (n - k) for k in range(wrong + 1))
        low, high = (p, high) if chance > 1 - sure else (low, p)
    return high


def score(path):
    rows = list(csv.DictReader(open(path, encoding="utf-8-sig", errors="replace")))
    answers = [(r.get("same_as_pdf_y_n") or "").strip().lower()[:1] for r in rows]
    n, wrong = sum(a in ("y", "n") for a in answers), answers.count("n")
    if not n:
        raise SystemExit(f"No answers yet in {path.name}. Fill in y or n in the column same_as_pdf_y_n.")
    print(f"{n} of {len(rows)} values compared with the PDF, {wrong} wrong: {100 * wrong / n:.1f}%")
    print(f"With 95% certainty the error rate of all values is below {100 * upper_bound(wrong, n):.1f}%")
    if n < len(rows):
        print("Not all rows are answered. The result is only valid if no rows were left out on purpose.")
    for r, a in zip(rows, answers):
        if a == "n":
            print("  wrong:", r["pdf"], r["fiscal_year"], r["basis"], r["field"], r["value_to_check"], "|", r.get("remark", ""))


# ------------------------------------------------------------------------------------------------ run
def with_others(rows, path, only):
    """after a run with --only: keep the rows of the other banks that are in the file already"""
    if not only or not path.exists():
        return rows
    done = {x.upper() for x in only}
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as f:
        return rows + [r for r in csv.DictReader(f) if r.get("company") and r["company"] not in done]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reports", default="parsed_reports", help="folder with the parsed reports")
    ap.add_argument("--out", default="extracted_data/quant_v2", help="folder with the output of extract_quant_v2")
    ap.add_argument("--pdfs", default=".", help="folder with the original PDFs (default: search the project folder)")
    ap.add_argument("--only", nargs="+", help="short names of the banks to check")
    ap.add_argument("--new-sample", action="store_true", help="draw the sample again although it has answers")
    ap.add_argument("--score", action="store_true", help="error rate from the answered sample")
    a = ap.parse_args()
    out = ROOT / a.out
    if a.score:
        return score(out / "random_sample_100.csv")
    if not (out / "quantitative_v2.json").exists():
        raise SystemExit(f"{out / 'quantitative_v2.json'} not found. Run python -m scripts.extract_quant_v2 first.")
    records = json.loads((out / "quantitative_v2.json").read_text(encoding="utf-8"))
    missing, checked, pages, skipped = [], [], {}, []
    print(f"{'bank':<10}{'gaps to look at':>16}{'other gaps':>12}   PDF check")
    for company, path, year in find_reports(ROOT / a.reports, a.only):
        mine = [r for r in records if r["company"] == company and Path(r["source_file"]).stem == path.stem and r["method"] != "derived"]
        if not mine:
            continue
        _, _, tables, _, fy = read_report(path, year)
        g = gaps(company, tables, fy, records, sorted({int(r["fiscal_year"][2:]) for r in mine}, reverse=True))
        missing += g
        pdf_path, note = find_pdf(path.name, ROOT / a.pdfs), ""
        content = open_pdf(pdf_path) if pdf_path else None
        if not pdf_path:
            note = f"no {path.stem}.pdf found"
        elif content is None:
            note = "PyMuPDF is missing (pip install pymupdf)"
        else:
            pdf = Pdf(content)
            if pdf.readable < 0.5 * len(pdf.pages):
                note = f"{pdf_path.name} has almost no readable text (scanned?)"
            else:
                by_index = {t["index"]: t for t in tables}
                res = Counter()
                for r in mine:
                    result, page, has = check_record(r, pdf, by_index.get(r["table_index"]), fy)
                    pages[id(r)] = page
                    res["CHECK" if result.startswith("CHECK") else result.split(":")[0]] += 1
                    checked.append({"company": company, "fiscal_year": r["fiscal_year"], "basis": r["basis"], "field": r["field"], "value": r["value"], "unit": r["unit"],
                                    "printed": printed(r) or "", "result": result, "pdf_page": page, "pdf_row": has, "label": r["matched_label"],
                                    "column": r["column_heading"], "report_line": r["report_line"], "pdf": pdf_path.name})
                note = f"{len(mine)} values: {sum(n for k, n in res.items() if k.startswith('ok'))} found with their label ({res['ok'] + res['ok, same columns']} also in the right column), {res['CHECK']} to check"
        if not checked or checked[-1]["company"] != company:
            skipped.append(company)
        look = sum(x["result"].startswith("LOOK") for x in g)
        print(f"{company:<10}{look:>16}{len(g) - look:>12}   {note}")
    missing = with_others(missing, out / "gaps.csv", a.only)
    checked = with_others(checked, out / "pdf_check.csv", a.only)
    missing.sort(key=lambda x: (x["company"], not x["result"].startswith("LOOK")))
    write_csv(out / "gaps.csv", missing, None if missing else ["company", "field", "result"])
    if checked:
        checked.sort(key=lambda x: not x["result"].startswith("CHECK"))
        write_csv(out / "pdf_check.csv", checked)
    if not a.only:
        s = draw_sample(records, pages, out / "random_sample_100.csv", a.new_sample)
        print(f"\nrandom sample: {s[0]} of {s[1]} values drawn" if s else "\nrandom sample: already has answers, kept as it is (--new-sample draws a new one)")
    print(f"written to {out}")


if __name__ == "__main__":
    main()