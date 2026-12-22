"""Turn the parsed reports into evidence units. Structure only: no domain interpretation.
Run from the project root:   python ontology_llm/build_evidence.py
Writes ontology_llm/outputs/evidence.jsonl and table_review.html (standard library only)."""
import html
import json
import random
import re
import sys
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

OUT = Path("ontology_llm/outputs")
BLOCK = re.compile(r"(?P<table><table\b.*?</table>)|(?P<heading>^[ \t]*#{1,6}[ \t]+[^\n]*)", re.S | re.I | re.M)
PARAGRAPH = re.compile(r"\S(?:.*?\S)??(?=[ \t]*\n\s*\n|\s*\Z)", re.S)
IMAGE_NOTE = re.compile(r"(logo|photo)\s*:", re.I)


def plain(s):
    """Readable text. Numeric superscripts are marked so footnotes do not merge into numbers."""
    s = re.sub(r"<sup>\s*(\d+)\s*</sup>", r"^\1", s, flags=re.I)
    s = re.sub(r"<br\s*/?>", " ", s, flags=re.I)
    s = re.sub(r"<(s|del|strike)\b[^>]*>(.*?)</\1>", r"~~\2~~", s, flags=re.I | re.S)
    s = re.sub(r"</?[a-zA-Z][^>]*>", "", s)
    s = re.sub(r"\*\*|__", "", html.unescape(s))
    return " ".join(s.split())


class TableParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.rows, self.cell, self.in_head = [], None, False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "thead":
            self.in_head = True
        elif tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th"):
            if not self.rows:
                self.rows.append([])
            span = lambda k: int(a[k]) if str(a.get(k, "")).isdigit() and int(a[k]) > 0 else 1
            self.cell = {"raw": [], "rowspan": span("rowspan"), "colspan": span("colspan"),
                         "header": self.in_head or tag == "th"}
        elif self.cell is not None:
            self.cell["raw"].append(self.get_starttag_text())

    def handle_endtag(self, tag):
        if tag == "thead":
            self.in_head = False
        elif tag in ("td", "th") and self.cell is not None:
            self.cell["text"] = plain("".join(self.cell.pop("raw")))
            self.rows[-1].append(self.cell)
            self.cell = None
        elif self.cell is not None:
            self.cell["raw"].append(f"</{tag}>")

    def handle_data(self, data):
        if self.cell is not None:
            self.cell["raw"].append(data)

    def handle_entityref(self, name):
        self.handle_data(f"&{name};")

    def handle_charref(self, name):
        self.handle_data(f"&#{name};")


def parse_table(raw):
    p = TableParser()
    p.feed(raw)
    grid = {}
    for r, row in enumerate(p.rows):              # expand merged cells into a grid
        c = 0
        for cell in row:
            while (r, c) in grid:
                c += 1
            for dr in range(cell["rowspan"]):
                for dc in range(cell["colspan"]):
                    grid[r + dr, c + dc] = cell
            c += cell["colspan"]
    n_rows = len(p.rows)
    n_cols = max((c for _, c in grid), default=-1) + 1

    n_head = 0
    while n_head < n_rows and p.rows[n_head] and all(x["header"] for x in p.rows[n_head]):
        n_head += 1
    header_incomplete = n_head > 0 and n_cols > 1 and all(
        len(p.rows[r]) == 1 and p.rows[r][0]["colspan"] >= n_cols for r in range(n_head))
    columns = []
    for c in range(n_cols):
        path = []
        for r in range(n_head):
            text = grid.get((r, c), {}).get("text", "")
            if text and text not in path:
                path.append(text)
        columns.append(path)

    rows, group = [], None
    for r in range(n_head, n_rows):
        cells = [grid.get((r, c), {}).get("text", "") for c in range(n_cols)]
        if n_cols > 1 and len(p.rows[r]) == 1 and p.rows[r][0]["colspan"] >= n_cols:
            group = cells[0]                      # a full-width row labels the rows below it
        else:
            rows.append({"row": r, "group": group, "cells": cells})

    issues = []
    if not grid:
        issues.append("no cells")
    elif any((r, c) not in grid for r in range(n_rows) for c in range(n_cols)):
        issues.append("uneven row widths")
    if len(re.findall(r"<table\b", raw, re.I)) > 1:
        issues.append("nested table")
    if not n_head:
        issues.append("no header rows marked")
    if header_incomplete:
        issues.append("header may be incomplete")
    full = [[grid.get((r, c), {}).get("text", "") for c in range(n_cols)] for r in range(n_rows)]
    return {"n_rows": n_rows, "n_cols": n_cols, "column_paths": columns, "grid": full, "rows": rows, "issues": issues}


def units_from(text, bank, source):
    units, stack, pos, last_text = [], [], 0, ""

    def add(kind, start, end, **extra):
        raw = text[start:end]
        units.append({"id": f"{bank}-{len(units) + 1:05d}", "bank": bank, "source": source, "type": kind,
                      "section": [t for _, t in stack], "line_start": text.count("\n", 0, start) + 1,
                      "line_end": text.count("\n", 0, end) + 1, "raw": raw, **extra})

    def paragraphs(start, end):
        nonlocal last_text
        for m in PARAGRAPH.finditer(text[start:end]):
            clean = plain(m.group(0))
            if not re.search(r"\w", clean):
                continue
            kind = "image_note" if IMAGE_NOTE.match(clean) else "text"
            extra = {"text": clean}
            if "<table" in m.group(0).lower():
                extra["issues"] = ["unclosed table"]
            add(kind, start + m.start(), start + m.end(), **extra)
            last_text = clean

    for m in BLOCK.finditer(text):
        paragraphs(pos, m.start())
        if m.group("heading"):
            marks, title = m.group("heading").strip().split(None, 1)
            stack[:] = [x for x in stack if x[0] < len(marks)] + [(len(marks), plain(title))]
            add("heading", m.start(), m.end(), text=plain(title), level=len(marks))
            last_text = plain(title)
        else:
            follows = bool(units) and units[-1]["type"] == "table"
            add("table", m.start(), m.end(), preceding_text=last_text[-400:],
                follows_table=follows, **parse_table(m.group(0)))
        pos = m.end()
    paragraphs(pos, len(text))
    for i, u in enumerate(units):                 # notes usually sit right after their table
        if u["type"] == "table":
            after = []
            for v in units[i + 1:]:
                if v["type"] in ("table", "heading") or len(after) == 3:
                    break
                if v["type"] == "text":
                    after.append(v)
            u["following_ids"] = [v["id"] for v in after]
            u["following_text"] = " ".join(v["text"] for v in after)[:600]
    return units


def review_page(tables, n=10, always=()):
    parts = ['<meta charset="utf-8"><style>table{border-collapse:collapse}td,th{border:1px solid #888;'
             'padding:3px 6px;vertical-align:top}pre{white-space:pre-wrap}.two{display:flex;gap:16px}'
             '.two>div{flex:1;min-width:0;overflow:auto}</style>']
    random.seed(0)
    picked = [t for t in tables if t["id"] in always]
    for bank in sorted({t["bank"] for t in tables}):
        mine = [t for t in tables if t["bank"] == bank and t["id"] not in always]
        picked += random.sample(mine, min(n, len(mine)))
    for t in picked:
        rebuilt = "".join("<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in row) + "</tr>"
                          for row in t["grid"])
        info = {k: t[k] for k in ("section", "preceding_text", "column_paths", "following_text", "issues")}
        info["row_groups"] = sorted({r["group"] for r in t["rows"] if r["group"]})
        parts.append(f"<h3>{t['id']} (lines {t['line_start']}-{t['line_end']})</h3>"
                     f"<pre>{html.escape(json.dumps(info, ensure_ascii=False, indent=1))}</pre>"
                     f"<div class='two'><div><b>Original</b>{t['raw']}</div>"
                     f"<div><b>Rebuilt grid</b><table>{rebuilt}</table></div></div>")
    return "\n".join(parts)


def main():
    files = sorted(Path("parsed_reports").glob("*.md"))
    if not files:
        sys.exit("No .md files in parsed_reports/. Run this from the project root.")
    OUT.mkdir(parents=True, exist_ok=True)
    everything = []
    for f in files:
        units = units_from(f.read_text(encoding="utf-8"), f.stem.split("_")[0], f.name)
        everything += units
        tables = [u for u in units if u["type"] == "table"]
        print(f.name, dict(Counter(u["type"] for u in units)))
        print("   table issues:", dict(Counter(i for t in tables for i in t["issues"])),
              "| follow another table:", sum(t["follows_table"] for t in tables))
    with open(OUT / "evidence.jsonl", "w", encoding="utf-8") as out:
        for u in everything:
            out.write(json.dumps(u, ensure_ascii=False) + "\n")
    (OUT / "table_review.html").write_text(
        review_page([u for u in everything if u["type"] == "table"], always=set(sys.argv[1:])), encoding="utf-8")
    print(f"{len(everything)} units -> {OUT / 'evidence.jsonl'}")


if __name__ == "__main__":
    main()