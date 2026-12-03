import sys
from scripts.tablestools import read_tables

md = open(sys.argv[1], encoding="utf-8").read()
tables = read_tables(md)

for idx in map(int, sys.argv[2:]):
    t = tables[idx]

    print("\n" + "=" * 70)
    print(f"TABLE {idx}")
    print("FULL CONTEXT:", repr(t["context"]))

    print("\nFIRST 3 ROWS:")
    for row in t["rows"][:3]:
        print(row)