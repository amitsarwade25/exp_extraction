import sys, re
from scripts.tablestools import read_tables, to_number, clean_label, detect_unit

md = open(sys.argv[1], encoding="utf-8").read()
tables = read_tables(md)
for idx in map(int, sys.argv[2:]):
    t = tables[idx]
    unit = detect_unit(" ".join(t["rows"][0]) + " " + t["context"])
    print(f"\n=== table {idx} | rows={len(t['rows'])} | unit={unit}")
    print("context:", t["context"][-150:])
    for r, row in enumerate(t["rows"][:60]):
        li = next((i for i, c in enumerate(row)
                   if len(re.findall(r"[A-Za-z]", clean_label(c))) >= 3), None)
        label = clean_label(row[li]) if li is not None else None
        nums = [] if li is None else [n for n in (to_number(c) for c in row[li + 1:]) if n is not None]
        print(f"{r:>2} | label={label!r} | numbers={nums} | raw={row[:5]}")

print("\n--- CONTEXT INSPECTION ---")

for idx in [113, 128, 129, 134, 143, 188, 218, 219]:
    t = tables[idx]

    print(f"\n{'=' * 60}")
    print(f"TABLE {idx}")
    print("FULL CONTEXT:")
    print(repr(t["context"]))

    print("\nFIRST 3 ROWS:")
    for row in t["rows"][:3]:
        print(row)