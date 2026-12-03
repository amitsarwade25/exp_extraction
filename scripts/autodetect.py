import re
import argparse
from turtle import heading
from unittest import result

try:                                   # normal use: python -m scripts.autodetect ... or imported
    from scripts.tablestools import read_tables, clean_label, detect_unit
except ModuleNotFoundError:            # python scripts/autodetect.py ...
    from tablestools import read_tables, clean_label, detect_unit


# --------------------------------------------------
# 1. What each statement looks like
#    signatures = groups of synonyms; a group counts once if ANY variant is found
# --------------------------------------------------

TABLE_CATEGORIES = {
    "profit_loss": {
        "headings": [
            "profit and loss account",
            "statement of profit and loss",
            "profit and loss statement",
            "income statement",
        ],
        "signatures": [
            ["interest earned", "interest income"],
            ["interest expended", "interest expense"],
            ["other income", "non interest income"],
            ["operating expenses"],
            ["operating profit"],
            ["provisions and contingencies", "provisions"],
            ["profit before tax", "profit before taxation"],
            ["net profit", "profit after tax", "profit for the year"],
            ["earnings per share"],
        ],
    },
    "balance_sheet": {
        "headings": [
            "balance sheet",
            "statement of financial position",
        ],
        "signatures": [
            ["capital"],
            ["reserves and surplus", "reserves"],
            ["deposits"],
            ["borrowings"],
            ["other liabilities"],
            ["investments"],
            ["advances", "loans"],
            ["fixed assets", "property plant"],
            ["other assets"],
        ],
    },
    "cash_flow": {
        "headings": [
            "cash flow statement",
            "statement of cash flows",
        ],
        "signatures": [
            ["operating activities"],
            ["investing activities"],
            ["financing activities"],
            ["cash and cash equivalents"],
            ["net increase", "net decrease", "net change"],
        ],
    },
    "asset_quality": {
    "headings": [
        "asset quality",
        "asset quality ratios",
        "npa ratios",
        "non performing assets",
    ],
    "signatures": [
        [
            "gross npa to gross advances",
            "gross non performing assets to gross advances",
            "gross non performing advances to gross advances",
        ],
        [
            "net npa to net advances",
            "net non performing assets to net advances",
        ],
        ["provision coverage ratio"],
    ],
    "weights": {
        "heading": 0.35,
        "signature": 0.55,
        "size": 0.10,
    },
    "min_score": 0.45,
    "value_pattern": r"\d+(?:,\d{3})*(?:\.\d+)?\s*%",
},
}

# a heading containing any of these marks a supporting table, not the primary statement
SUPPORTING_PATTERNS = [
    r"\bschedules?\b", r"forming part", r"break ?up", r"notes? to",
    r"pillar 3", r"reconciliation", r"disclosure", r"\bsegment",
]

# a row label containing any of these marks the table as something else
NEGATIVE_LABELS = ["business segment"]

MIN_SCORE = 0.5            # a table must score at least this to be chosen
CANDIDATE_MIN = 0.25       # shown in the diagnostic report

FY_PATTERNS = [
    r"31\s*(?:st)?\s*march[\s,]*(\d{4})",
    r"march\s*31\s*(?:st)?[\s,]*(\d{4})",
    r"31[./-]0?3[./-](\d{4})",
]


# --------------------------------------------------
# 2. Text helpers
# --------------------------------------------------

def normalise(text):
    text = clean_label(str(text)).lower()
    text = re.sub(r"[^a-z0-9 ]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def get_row_labels(table):
    labels = []
    for row in table["rows"]:
        for cell in row:
            label = normalise(cell)
            if len(re.findall(r"[a-z]", label)) >= 3:
                labels.append(label)
                break
    return labels


def nearest_heading(context):
    """Return the nearest heading along with relevant descriptive context."""
    raw = context.strip()

    parts = re.split(r"#+\s*", raw)

    if len(parts) > 1:
        heading = normalise(parts[-1])
        description = normalise(raw[-300:])

        combined = f"{heading} {description}"
        return combined, True

    return normalise(raw[-300:]), False


# --------------------------------------------------
# 3. Basis (standalone / consolidated) and fiscal year
# --------------------------------------------------

def detect_basis(table):
    heading, _ = nearest_heading(table["context"])
    first = normalise(" ".join(" ".join(r) for r in table["rows"][:2]))
    text = heading + " " + first
    if "consolidated" in text:
        return "consolidated"
    if "standalone" in text:
        return "standalone"
    return None


def assign_bases(tables, default="standalone"):
    """Basis for every table. A table with no text before it is a continuation of the
    previous table and inherits its basis. Otherwise unknown means `default`."""
    bases, prev = [], default
    for t in tables:
        b = detect_basis(t)
        if b is None:
            b = prev if not t["context"].strip() else default
        bases.append(b)
        prev = b
    return bases


def detect_fy(table):
    text = (table["context"][-300:] + " " +
            " ".join(" ".join(r) for r in table["rows"][:3])).lower()
    for pattern in FY_PATTERNS:
        m = re.search(pattern, text)
        if m:
            y = int(m.group(1))
            return (f"FY{y}", f"FY{y - 1}")
    return None


def table_unit(table):
    first = " ".join(table["rows"][0]) if table["rows"] else ""
    return detect_unit(first) or detect_unit(table["context"])


# --------------------------------------------------
# 4. Score a table for a statement type
# --------------------------------------------------

def score_table(table, statement_type):
    spec = TABLE_CATEGORIES[statement_type]
    heading, is_real = nearest_heading(table["context"])
    labels = get_row_labels(table)

    result = {
        "score": 0.0,
        "heading_score": 0.0,
        "signature_score": 0.0,
        "matched": [],
        "heading": heading,
        "rows": len(table["rows"]),
    }

    supporting_patterns = SUPPORTING_PATTERNS.copy()

    if statement_type == "asset_quality":
        supporting_patterns = [
            p for p in supporting_patterns
            if p not in (r"\bschedules?\b", r"forming part")
        ]

    if any(re.search(p, heading) for p in supporting_patterns):
        return result

    if any(neg in label for label in labels for neg in NEGATIVE_LABELS):
        return result

    # Apply an optional value-pattern requirement for this category.
    value_pattern = spec.get("value_pattern")

    if value_pattern:
        has_required_value = any(
            re.search(value_pattern, str(cell), re.IGNORECASE)
            for row in table["rows"]
            for cell in row
        )

        if not has_required_value:
            return result

    if any(h in heading for h in spec["headings"]):
        result["heading_score"] = 1.0 if is_real else 0.7

    matched = [
        group[0]
        for group in spec["signatures"]
        if any(
            variant in label
            for label in labels
            for variant in group
        )
    ]

    result["matched"] = matched
    result["signature_score"] = round(
        len(matched) / len(spec["signatures"]), 3
    )

    size_score = min(len(table["rows"]) / 25, 1.0)

    weights = spec.get("weights", {
        "heading": 0.45,
        "signature": 0.45,
        "size": 0.10,
    })

    result["score"] = round(
        weights["heading"] * result["heading_score"]
        + weights["signature"] * result["signature_score"]
        + weights["size"] * size_score,
        3
    )

    return result


# --------------------------------------------------
# 5. Pick the statement tables (this is what extract.py calls)
# --------------------------------------------------

def find_statements(tables, basis="standalone"):
    bases = assign_bases(tables)
    found = {}

    for name in TABLE_CATEGORIES:
        scored = []
        for i, t in enumerate(tables):
            if bases[i] == basis:
                info = score_table(t, name)
                scored.append((info["score"], i, info))
        scored.sort(key=lambda x: (-x[0], -x[2]["rows"], x[1]))

        entry = {"indices": [], "score": 0.0, "fy": None, "unit": None,
                 "ambiguous": False, "warnings": [],
                 "candidates": [(s, i, info) for s, i, info in scored[:5]
                                if s >= CANDIDATE_MIN]}

        minimum = TABLE_CATEGORIES[name].get("min_score", MIN_SCORE)

        if not scored or scored[0][0] < minimum:
            entry["warnings"].append("no table scored above the minimum; statement not detected")
            found[name] = entry
            continue

        best_s, best_i, _ = scored[0]
        chosen = {best_i}

        # Include nearby tables only when they also have the correct statement heading
        for s, i, info in scored[1:]:
            if (
                s >= MIN_SCORE
                and info["heading_score"] > 0
                and 0 < abs(i - best_i) <= 3
            ):
                chosen.add(i)

        # continuation tables: no text before them, directly after a chosen table
        j = max(chosen) + 1
        while (j < len(tables) and j - best_i <= 4 and bases[j] == basis
               and not tables[j]["context"].strip()):
            if score_table(tables[j], name)["matched"]:
                chosen.add(j)
                j += 1
            else:
                break

        entry["indices"] = sorted(chosen)
        entry["score"] = best_s
        entry["fy"] = detect_fy(tables[best_i])
        entry["unit"] = table_unit(tables[best_i])

        if len(scored) > 1:
            s2, i2, _ = scored[1]
            if best_s - s2 < 0.05 and abs(i2 - best_i) > 4:
                entry["ambiguous"] = True
                entry["warnings"].append(f"table {i2} scores almost the same as table {best_i}")
        if entry["fy"] is None:
            entry["warnings"].append("fiscal year not detected")
        if entry["unit"] is None:
            entry["warnings"].append("unit not detected")
        found[name] = entry

    return found


# --------------------------------------------------
# 6. Diagnostic report
# --------------------------------------------------

def detect_statements(md_path, basis="standalone"):
    with open(md_path, encoding="utf-8") as f:
        tables = read_tables(f.read())
    found = find_statements(tables, basis=basis)

    print(f"\nTotal tables: {len(tables)} | basis: {basis}")
    for name, info in found.items():
        print("\n" + "=" * 65)
        print(f"STATEMENT: {name.upper()}")
        print("=" * 65)
        print(f"Chosen tables: {info['indices']} | score={info['score']} | "
              f"fy={info['fy']} | unit={info['unit']}")
        for w in info["warnings"]:
            print("WARNING:", w)
        for rank, (s, i, meta) in enumerate(info["candidates"], 1):
            print(f"\n  Rank {rank} | table {i} | score {s} | rows={meta['rows']} | "
                  f"heading={meta['heading_score']} | signatures={meta['signature_score']}")
            print("  matched:", meta["matched"])
            print("  context:", tables[i]["context"][-140:])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Automatically detect financial statements")
    parser.add_argument("md", help="Path to parsed Markdown report")
    parser.add_argument("--basis", default="standalone",
                        choices=["standalone", "consolidated"])
    args = parser.parse_args()
    detect_statements(args.md, args.basis)