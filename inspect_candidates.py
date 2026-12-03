
import sys
from scripts.tablestools import read_tables

md = open(sys.argv[1], encoding="utf-8").read()
tables = read_tables(md)

for idx in map(int, sys.argv[2:]):
    t = tables[idx]

    print("\n" + "=" * 70)
    print(f"TABLE {idx}")
    print("CONTEXT:", t["context"])

    print("\nFIRST 12 ROWS:")
    for row in t["rows"][:12]:
        print(row)
