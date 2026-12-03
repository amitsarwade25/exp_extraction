
import re
from scripts.tablestools import read_tables, clean_label

REPORTS = {
    "SBI": "parsed_reports/SBI_AR_25.md",
    # We'll add ICICI and HDFC after testing SBI.
}


def normalise(text):
    text = clean_label(text)
    text = re.sub(r"[^a-z0-9 ]", " ", text)
    return re.sub(r"\s+", " ", text).strip()



def classify_table(table):

    context = normalise(table["context"])

    # Ignore supporting schedules
    if "forming part of" in context:
        return None

    # Identify reporting basis
    basis = (
        "consolidated"
        if "consolidated" in context
        else "standalone"
    )

    # Identify the actual statement title
    if "profit and loss account for the year ended" in context:
        return "profit_loss", basis

    if "balance sheet as at" in context:
        return "balance_sheet", basis

    if "cash flow statement for the year ended" in context:
        return "cash_flow", basis

    return None




for company, path in REPORTS.items():

    print(f"\n{'=' * 60}")
    print(f"DISCOVERING STATEMENTS: {company}")
    print(f"{'=' * 60}")

    with open(path, encoding="utf-8") as f:
        tables = read_tables(f.read())

    discovered = {
        "standalone": {
            "profit_loss": [],
            "balance_sheet": [],
            "cash_flow": []
        },
        "consolidated": {
            "profit_loss": [],
            "balance_sheet": [],
            "cash_flow": []
        }
    }

    for idx, table in enumerate(tables):

        result = classify_table(table)

        if result is None:
            continue

        statement, basis = result
        discovered[basis][statement].append(idx)

    for basis, statements in discovered.items():

        print(f"\n{basis.upper()}")

        for statement, indices in statements.items():
            print(f"{statement}: {indices}")

