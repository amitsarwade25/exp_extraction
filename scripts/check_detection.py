#testing script

from scripts.tablestools import read_tables
from scripts.autodetect import find_statements

# the table numbers you chose by hand earlier (your old COMPANIES config)
KNOWN = {
    "SBI":   {"md": "parsed_reports/SBI_AR_25.md",   "basis": "standalone",
              "profit_loss": [128], "balance_sheet": [113], "cash_flow": [218, 219]},
    "SBI_CONSOLIDATED": {
    "md": "parsed_reports/SBI_AR_25.md",
    "basis": "consolidated",
    "profit_loss": [238],
    "balance_sheet": [223],
    "cash_flow": [275, 276]
},
    "ICICI": {"md": "parsed_reports/ICICI_AR_25.md", "basis": "standalone",
              "profit_loss": [141], "balance_sheet": [140], "cash_flow": [142, 143]},
    "ICICI_CONSOLIDATED": {
    "md": "parsed_reports/ICICI_AR_25.md",
    "basis": "consolidated",
    "profit_loss": [289],
    "balance_sheet": [288],
    "cash_flow": [290, 291]
},
    "HDFC":  {"md": "parsed_reports/HDFC_AR_25.md",  "basis": "standalone",
              "profit_loss": [149], "balance_sheet": [148], "cash_flow": [150, 151]},
    "HDFC_CONSOLIDATED": {
    "md": "parsed_reports/HDFC_AR_25.md",
    "basis": "consolidated",
    "profit_loss": [295],
    "balance_sheet": [294],
    "cash_flow": [296, 297],
}
}

all_ok = True
for company, cfg in KNOWN.items():
    tables = read_tables(open(cfg["md"], encoding="utf-8").read())
    found = find_statements(tables, basis=cfg["basis"])
    for statement, info in found.items():
        print(f"  {statement}: {info}")
    print(f"\n{company}")
    for statement in ("profit_loss", "balance_sheet", "cash_flow"):
        auto, manual = found[statement]["indices"], cfg[statement]
        ok = auto == manual
        all_ok &= ok
        print(f"  {statement:14s} auto={auto} manual={manual}  {'MATCH' if ok else '<-- DIFFERENT'}")
        if not ok:
            for s, i, meta in found[statement]["candidates"]:
                print(f"       candidate [{i}] score={s} rows={meta['rows']} | {tables[i]['context'][-70:]}")
print("\nALL MATCH" if all_ok else "\nSome statements differ: check the candidates above.")