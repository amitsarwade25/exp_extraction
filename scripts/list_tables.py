
import argparse
from scripts.tablestools import read_tables, detect_unit

p = argparse.ArgumentParser()
p.add_argument("md")
p.add_argument("keyword", nargs="?")
p.add_argument("--min-rows", type=int, default=0)
p.add_argument("--show", type=int)
p.add_argument("--range", nargs=2, type=int, metavar=("START", "END"))

a = p.parse_args()

with open(a.md, encoding="utf-8") as f:
    tables = read_tables(f.read())


def show_table(index):
    t = tables[index]
    print(f"\n========== TABLE {index} ==========")
    print("CONTEXT:", t["context"])
    for i, r in enumerate(t["rows"]):
        print(i, r)


if a.show is not None:
    show_table(a.show)

elif a.range is not None:
    start, end = a.range

    if start < 0 or end >= len(tables) or start > end:
        p.error(f"Invalid range. Available table indices: 0 to {len(tables)-1}")

    for index in range(start, end + 1):
        show_table(index)

else:
    print(f"{len(tables)} tables found\n")
    for i, t in enumerate(tables):
        if len(t["rows"]) < a.min_rows:
            continue

        head = (t["context"] + " " + " ".join(
            " ".join(r) for r in t["rows"][:3]
        )).lower()

        if a.keyword and a.keyword.lower() not in head:
            continue

        first = " ".join(t["rows"][0]) if t["rows"] else ""
        print(f"[{i}] rows={len(t['rows'])} unit={detect_unit(t['context'] + ' ' + first)}")
        print("    context:", t["context"][-150:])
        print("    first row:", t["rows"][0][:4] if t["rows"] else [])
