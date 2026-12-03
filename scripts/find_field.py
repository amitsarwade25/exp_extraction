import re
import argparse
from scripts.tablestools import read_tables, to_number
from scripts.autodetect import assign_bases, normalise, nearest_heading, table_unit

p = argparse.ArgumentParser(description="Find table rows whose label contains a keyword")
p.add_argument("md")
p.add_argument("keywords", nargs="+", help='for example "gross npa" "capital adequacy"')
p.add_argument("--basis", default="standalone", choices=["standalone", "consolidated", "any"])
p.add_argument("--top", type=int, default=8, help="max rows shown per keyword")
a = p.parse_args()

tables = read_tables(open(a.md, encoding="utf-8").read())
bases = assign_bases(tables)

for kw in a.keywords:
    k = normalise(kw)
    hits = []
    for i, t in enumerate(tables):
        if a.basis != "any" and bases[i] != a.basis:
            continue
        for r, row in enumerate(t["rows"]):
            idx = next((j for j, c in enumerate(row)
                        if len(re.findall(r"[a-z]", normalise(c))) >= 3), None)
            if idx is None or k not in normalise(row[idx]):
                continue
            nums = [n for n in (to_number(c) for c in row[idx + 1:]) if n is not None]
            if not nums:
                continue
            heading, _ = nearest_heading(t["context"])
            hits.append((len(t["rows"]), i, r, row[idx], nums, table_unit(t), heading))
    print(f"\n=== '{kw}': {len(hits)} matching rows")
    # bigger tables first, then document order
    for rows_n, i, r, label, nums, unit, heading in sorted(hits, key=lambda h: (-h[0], h[1]))[:a.top]:
        print(f"  table [{i}] row {r} | unit={unit} | label={label[:60]!r}")
        print(f"      numbers={nums[:5]}")
        print(f"      heading: {heading[-90:]}")