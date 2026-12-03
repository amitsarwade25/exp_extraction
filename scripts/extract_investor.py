"""
Investor-focused extraction: ratios, per-share data, extra amounts, plus derived metrics.

Run from the project root (same place as extract.py):
    python extract_investor.py                  # all companies
    python extract_investor.py --company SBI    # one company
    python extract_investor.py --diagnose       # for anything NOT found, show the closest rows

Reads : parsed_reports/*.md, extracted_data/extracted.csv (from extract.py, optional)
Writes: extracted_data/extracted_investor.csv / .json   (new fields only)
        extracted_data/extracted_all.csv                (old + new + derived, for the Neo4j loader)
"""
import re, os, json, argparse
import pandas as pd
from scripts.tablestools import read_tables, to_number, detect_unit, UNIT_TO_CRORE
from scripts.autodetect import find_statements, assign_bases, nearest_heading, normalise, detect_fy, table_unit
from scripts.kpi_dictionary import METRICS, DERIVED, DERIVED_VS_REPORTED

ASSUME_NEWEST_FIRST = False      # set by --assume-newest-first

# keep in sync with COMPANIES in extract.py
COMPANIES = {
    "SBI":   {"md": "parsed_reports/SBI_AR_25.md",   "source_file": "SBI_AR_25.pdf",   "basis": "standalone"},
    #"SBI_CONSOLIDATED": {"md": "parsed_reports/SBI_AR_25.md", "source_file": "SBI_AR_25.pdf", "basis": "consolidated"},
    "ICICI": {"md": "parsed_reports/ICICI_AR_25.md", "source_file": "ICICI_AR_25.pdf", "basis": "standalone"},
    #"ICICI_CONSOLIDATED": {"md": "parsed_reports/ICICI_AR_25.md", "source_file": "ICICI_AR_25.pdf", "basis": "consolidated"},
    "HDFC":  {"md": "parsed_reports/HDFC_AR_25.md",  "source_file": "HDFC_AR_25.pdf",  "basis": "standalone"},
    #"HDFC_CONSOLIDATED": {"md": "parsed_reports/HDFC_AR_25.md", "source_file": "HDFC_AR_25.pdf", "basis": "consolidated"},
    # optional per-company overrides, e.g. force a table for one metric:
    #   "overrides": {"crar": 412}   (put it inside that company's dict)
}


# --------------------------------------------------
# 1. Row matching
# --------------------------------------------------

def norm(text):
    text = re.sub(r"\([^)]*(?:note|refer)[^)]*\)", " ", str(text), flags=re.I)   # drop "(refer note 18.4)"
    return normalise(text)


def label_index(row):
    return next((i for i, c in enumerate(row) if len(re.findall(r"[a-z]", norm(c))) >= 3), None)


def has_phrase(label, phrase):
    """whole-word match, so 'nim' does not hit 'minimum'"""
    return f" {phrase.strip()} " in f" {label} "


def label_matches(label, header, m):
    if any(x in f" {label} " for x in m.get("exclude", [])):
        return False
    nested = m.get("nested")
    if nested and any(h in header for h in nested[0]) and any(label == p or label.startswith(p + " ") for p in nested[1]):
        return True
    if m.get("mode") == "exact":
        return label in m["variants"]
    return any(has_phrase(label, v) for v in m["variants"])


def scan_table(table, m):
    """yield (row_no, label, numbers) for rows that match metric m"""
    hits, header = [], ""
    for r, row in enumerate(table["rows"]):
        idx = label_index(row)
        if idx is None:
            continue
        label = norm(row[idx])
        nums = [n for n in (to_number(c) for c in row[idx + 1:]) if n is not None]
        if not nums:
            header = label                       # text-only row = sub-heading for the rows below it
            continue
        min_nums = 1      # Pillar 3 templates have one column
        if len(nums) >= min_nums and label_matches(label, header, m):
            hits.append((r, label, nums))
    return hits


def years_order(table):
    """'asc' if the header lists the older year first, 'desc' if newest first, None if no years in header."""
    text = " ".join(" ".join(r) for r in table["rows"][:5])
    seq = []
    for a, b in re.findall(r"\b(20\d{2})\b|\bFY\s?'?(\d{2})\b", text):
        v = int(a) if a else 2000 + int(b)
        if v not in seq:
            seq.append(v)
    if len(seq) < 2:
        return None
    return "asc" if seq[0] < seq[1] else "desc"


# rows whose values we already trust from the statements; used to tell which column of a multi-year table is the newest
ANCHOR_LABELS = {
    "net_profit": ["net profit", "profit after tax", "net profit for the year", "profit for the year"],
    "deposits": ["deposits", "total deposits"],
    "advances": ["advances", "net advances", "total advances"],
    "interest_earned": ["interest earned", "interest income", "total interest income"],
    "operating_expenses": ["operating expenses"],
    "other_income": ["other income"],
    "borrowings": ["borrowings"],
    "investments": ["investments"],
}


def anchor_orientation(table, anchors):
    unit = table_unit(table)
    factors = [UNIT_TO_CRORE[unit]] if unit in UNIT_TO_CRORE else list(UNIT_TO_CRORE.values())
    votes = {"desc": 0, "asc": 0}
    close = lambda a, b: b is not None and abs(b) > 0 and abs(a - b) <= 0.01 * abs(b)
    for row in table["rows"]:
        idx = label_index(row)
        if idx is None:
            continue
        label = norm(row[idx])
        field = next((f for f, ls in ANCHOR_LABELS.items() if label in ls), None)
        nums = [n for n in (to_number(c) for c in row[idx + 1:]) if n is not None]
        if field is None or field not in anchors or len(nums) < 2:
            continue
        cur = anchors[field][0]
        for f in factors:
            votes["desc"] += close(nums[0] * f, cur)
            votes["asc"] += close(nums[-1] * f, cur)
    if votes["desc"] == votes["asc"]:
        return None
    return "desc" if votes["desc"] > votes["asc"] else "asc"


def is_quarterly(table):
    return bool(re.search(r"\bq[1-4]\b|quarter", " ".join(" ".join(r) for r in table["rows"][:3]).lower()))



def pick_values(nums, ascending=False):
    """
    Select current and previous year only when the table's year order
    has been established. A single value is retained as one observation.
    """
    if len(nums) == 1:
        return nums[0], None, False

    if len(nums) == 2:
        a, b = nums
        return (b, a, False) if ascending else (a, b, False)

    if len(nums) == 3:
        # Three numeric cells may include a note/reference column.
        # Do not guess which two represent the financial years.
        return None, None, True

    # Multi-year table: use the two newest values only when
    # the header order has been identified.
    if ascending:
        return nums[-1], nums[-2], True

    return nums[0], nums[1], True



# --------------------------------------------------
# 2. Candidate search and scoring
# --------------------------------------------------

def find_candidates(tables, pool, m, anchors=None):
    lo, hi = m.get("range", (None, None))
    cands = []
    for i in pool:
        t = tables[i]
        heading, _ = nearest_heading(t["context"])
        ctx = heading + " " + norm(t["context"][-300:])
        hdr_order = years_order(t)
        anchor_order = "unset"

# If the header has no year order, try matching known statement
# values to identify which end of the table is the newest year.
        if hdr_order is None:
            anchor_order = anchor_orientation(t, anchors or {})
        for r, label, nums in scan_table(t, m):
            
            quarterly = is_quarterly(t)

# Never use quarterly tables as annual observations.
            if quarterly:
                continue

            order = hdr_order or anchor_order
            order_known = order is not None

# Two or more values need a known year order.
            if len(nums) > 1 and not order_known:
                if not ASSUME_NEWEST_FIRST:
                    continue
                order = "desc"

            cur, prev, multi = pick_values(nums, order == "asc")

# Three numeric cells are ambiguous in this version.
            if cur is None:
                continue

            range_ok = lo is None or lo <= cur <= hi
            if not range_ok:
                continue                                            # e.g. an amount row mistaken for a ratio
            score = 0.0
            if any(h in ctx for h in m.get("hints", [])):
                score += 2
            if label in m["variants"]:
                score += 0.5
            if lo is not None:
                score += 1
            if multi and not order_known:
                score -= 1.5
            cands.append({"score": score, "table": i, "row": r, "label": label, "cur": cur, "prev": prev,
                          "multi": multi, "range_ok": True, "asc": order == "asc", "quarterly": quarterly,
                          "order_known": order_known})
    cands.sort(key=lambda c: (-c["score"], c["table"], c["row"]))
    return cands


def text_fallback(md_text, m):
    """For ratios printed only in narrative ('NIM stood at 3.09%'). Returns (value, snippet) or None."""
    text = re.sub(r"<table.*?</table>", " ", md_text, flags=re.S | re.I)
    text = "\n".join(l for l in text.splitlines() if not l.strip().startswith("|"))
    lo, hi = m.get("range", (None, None))
    gap = r"(?:FY\s?'?\d{2,4}|\d{4}\s?-\s?\d{2,4}|[^0-9\n]){0,80}?"
    for v in m["variants"]:
        phrase = re.escape(v).replace(r"\ ", r"[\s\-]+")
        for mt in re.finditer(r"\b" + phrase + r"\b" + gap + r"(\d{1,3}(?:\.\d{1,2})?)\s*(?:%|per\s?cent|percent)",
                              text, flags=re.I):
            val = float(mt.group(1))
            window = text[max(0, mt.start() - 60): mt.end()]
            if re.search(r"requirement|required|minimum|stipulat|regulatory|threshold|mandate|prescribed|at least|not less",
                         window, re.I):
                continue                                            # a rule, not the bank's actual ratio
            if lo is None or lo <= val <= hi:
                return val, " ".join(mt.group(0).split())[:140]
    return None


# --------------------------------------------------
# 3. Extraction for one company
# --------------------------------------------------

def detect_fy_any(table, cap_year=9999):
    """Current fiscal year = the NEWEST year mentioned in the table's heading/header rows
    ('31 March 2025', '2024-25', 'FY25'), never later than cap_year. Works whichever order the columns are in."""
    text = (table["context"][-300:] + " " + " ".join(" ".join(r) for r in table["rows"][:3])).lower()
    ys = [int(y) for p in (r"31\s*(?:st)?\s*march[\s,]*(20\d{2})", r"march\s*31\s*(?:st)?[\s,]*(20\d{2})",
                           r"31[./-]0?3[./-](20\d{2})") for y in re.findall(p, text)]
    for a, b in re.findall(r"\b(20\d{2})\s*[-\u2013/]\s*(\d{2,4})\b", text):
        ys.append(int(b) if len(b) == 4 else int(a[:2] + b))
    ys += [2000 + int(y) for y in re.findall(r"\bfy\s?'?(\d{2})\b", text)]
    ys = [y for y in ys if y <= cap_year]
    return (f"FY{max(ys)}", f"FY{max(ys) - 1}") if ys else None


def company_fy(found, cfg):
    for st in ("profit_loss", "balance_sheet", "cash_flow"):
        if found.get(st, {}).get("fy"):
            return found[st]["fy"]
    return cfg.get("fy")


def extract_company(company, cfg, anchors=None, diagnose=False):
    md_text = open(cfg["md"], encoding="utf-8").read()
    tables = read_tables(md_text)
    basis = cfg.get("basis", "standalone")
    found = find_statements(tables, basis=basis)
    bases = assign_bases(tables)
    all_pool = [i for i in range(len(tables)) if bases[i] == basis]
    default_fy = company_fy(found, cfg)
    overrides = cfg.get("overrides", {})
    records, missing = [], []

    applicable = 0
    for name, m in METRICS.items():
        if m.get("only_for") and company.split("_")[0] not in m["only_for"]:
            continue
        applicable += 1
        if m["scope"] == "any":
            pool = all_pool
        else:
            pool = found.get(m["scope"], {}).get("indices", [])
        if name in overrides:
            pool = [overrides[name]]

        cands = find_candidates(tables, pool, m, anchors)
        if not cands:
            hit = (text_fallback(md_text, m)
                   if m["kind"] == "ratio" and default_fy and basis == "standalone" else None)
            if hit:
                records.append({
                    "company": company, "fiscal_year": default_fy[0], "basis": basis, "field": name,
                    "value": hit[0], "unit": "percent", "value_crore": None, "matched_label": hit[1],
                    "table_index": None, "source_file": cfg["source_file"], "method": "text_regex",
                    "kind": m["kind"], "n_candidates": 1, "fy_source": "company_default",
                    "range_ok": True, "multi_year_table": False, "needs_review": True,
                    "review_reason": "from narrative text: verify against the PDF"})
            else:
                missing.append((name, m))
            continue
        best = cands[0]
        t = tables[best["table"]]

        # fiscal year
        fy_pair, fy_source = None, "table"
        if m["scope"] != "any":
            fy_pair = found[m["scope"]].get("fy")
        cap = int(default_fy[0][2:]) if default_fy else 9999
        fy_pair = fy_pair or detect_fy_any(t, cap)
        if not fy_pair:
            fy_pair, fy_source = default_fy, "company_default"
        if not fy_pair:
            print(f"SKIPPED (fiscal year unknown): {company} / {name}")
            continue

        # unit
        if m["kind"] == "amount":
            unit = (detect_unit(" ".join(t["rows"][0])) or detect_unit(t["context"])
                    or found.get(m["scope"], {}).get("unit"))
            factor = UNIT_TO_CRORE.get(unit)
        else:
            unit, factor = ("percent" if m["kind"] == "ratio" else "rupees"), None

        # ambiguity: a different value from a second table with almost the same score
        ambiguous = any(abs(c["score"] - best["score"]) < 1 and c["cur"] != best["cur"]
                        for c in cands[1:6])
        reasons = [r for r, bad in (("quarterly table: first column used, confirm which quarter", best["quarterly"]),
                                    ("multi-year table: column order assumed", best["multi"] and not best["quarterly"] and not best["order_known"]),
                                    ("value outside plausible range", not best["range_ok"]),
                                    ("another table gives a different value", ambiguous),
                                    ("unit not detected", m["kind"] == "amount" and factor is None)) if bad]
        review = bool(reasons)

        for fy, v in zip(fy_pair, (best["cur"], best["prev"])):
            if v is None:
                continue
            records.append({
                "company": company, "fiscal_year": fy, "basis": basis, "field": name,
                "value": v, "unit": unit,
                "value_crore": round(v * factor, 2) if factor else None,
                "matched_label": best["label"], "table_index": best["table"],
                "source_file": cfg["source_file"], "method": "table_lookup",
                "kind": m["kind"], "n_candidates": len(cands), "fy_source": fy_source,
                "range_ok": True, "multi_year_table": best["multi"],
                "columns_reversed": best["asc"], "needs_review": review,
                "review_reason": "; ".join(reasons),
            })

    print(f"\n{company} ({basis}): found {len({r['field'] for r in records})}/{applicable} fields, "
          f"{len(missing)} not found")
    if missing:
        print("  NOT FOUND:", ", ".join(n for n, _ in missing))
        if diagnose:
            for name, m in missing:
                show_closest(tables, all_pool, name, m)
    return records


def show_closest(tables, pool, name, m):
    """rows that contain the metric's probe words (or all words of its first variant) and have numbers"""
    probes = m.get("probe") or [m["variants"][0]]
    print(f"\n  -- closest rows for '{name}' (looking for: {probes})")
    shown = 0
    for i in pool:
        for r, row in enumerate(tables[i]["rows"]):
            idx = label_index(row)
            if idx is None:
                continue
            label = norm(row[idx])
            if not any(all(w in label for w in p.split()) for p in probes):
                continue
            nums = [n for n in (to_number(c) for c in row[idx + 1:]) if n is not None]
            if not nums:
                continue
            heading, _ = nearest_heading(tables[i]["context"])
            print(f"     table [{i}] row {r} | {label[:60]!r} | nums={nums[:4]} | {heading[-60:]}")
            shown += 1
            if shown >= 8:
                return
    if not shown:
        print("     (no table row with numbers; probably only in narrative text/charts)")


# --------------------------------------------------
# 4. Derived metrics and cross-checks
# --------------------------------------------------


def add_derived(df, source_by_company):
    """
    Derive metrics only when every input is unambiguous.
    Never mix standalone and consolidated records.
    Conflicting duplicate values are skipped instead of choosing one.
    """

    def get(company, fy, basis, field):
        r = df[
            (df["company"] == company)
            & (df["fiscal_year"] == fy)
            & (df["basis"] == basis)
            & (df["field"] == field)
        ]

        if r.empty:
            return None

        # Ignore exact duplicate values, but reject conflicting values.
        value_cols = ["value", "unit"]
        unique = r[value_cols].drop_duplicates()

        if len(unique) != 1:
            return None

        row = r.iloc[0]

        if row["unit"] in ("percent", "rupees"):
            return float(row["value"])

        return (
            None if pd.isna(row["value_crore"])
            else float(row["value_crore"])
        )

    out, checks = [], []

    for (company, basis, fy), group in df.groupby(
        ["company", "basis", "fiscal_year"]
    ):
        def have(field):
            return get(company, fy, basis, field)

        local = {}

        for field, (formula, unit, needs, fn) in DERIVED.items():
            reported = have(field)

            vals = {
                name: (
                    local[name]
                    if name in local
                    else have(name)
                )
                for name in needs
            }

            if any(value is None for value in vals.values()):
                continue

            try:
                d = round(fn(vals), 2)
            except (ZeroDivisionError, TypeError):
                continue

            local[field] = d

            if reported is not None:
                checks.append((company, fy, field, reported, d))
                continue

            if field in DERIVED_VS_REPORTED:
                rep = have(DERIVED_VS_REPORTED[field])
                if rep is not None:
                    checks.append((company, fy, field, rep, d))

            out.append({
                "company": company,
                "fiscal_year": fy,
                "basis": basis,
                "field": field,
                "value": d,
                "unit": unit,
                "value_crore": d if unit == "crore" else None,
                "matched_label": formula,
                "table_index": None,
                "source_file": source_by_company.get(company),
                "method": "derived",
                "kind": "derived",
                "needs_review": False,
                "review_reason": ""
            })

    return out, checks



def print_checks(checks):
    print("\nDerived vs reported (tolerance: 0.5% for amounts, 1.5 points for ratios)")
    for company, fy, field, rep, d in checks:
        is_ratio = DERIVED[field][1] == "percent"
        ok = abs(rep - d) <= (1.5 if is_ratio else 0.005 * max(abs(rep), abs(d), 1))
        note = "  [definitions differ: reported may use domestic/average figures]" if (field == "credit_deposit_ratio" and not ok) else ""
        print(f"  {'OK  ' if ok else 'FAIL'} {company} {fy} {field}: reported {rep:,.2f} vs derived {d:,.2f}{note}")


def print_duplicates(df):
    d = df[df.duplicated(["company", "fiscal_year", "field"], keep=False)]
    if d.empty:
        return
    print("\nDUPLICATES (same company/year/field from two sources: decide which to trust)")
    for (c, fy, f), g in list(d.groupby(["company", "fiscal_year", "field"]))[:30]:
        print(f"  {c} {fy} {f}: " + " | ".join(f"{v} ({m})" for v, m in zip(g.value, g.method)))


def print_review(new):
    sub = new[new.needs_review & (new.fiscal_year == new.groupby(["company", "field"]).fiscal_year.transform("max"))]
    print("\nREVIEW details (latest year only)")
    for _, r in sub.iterrows():
        print(f"  {r.company:6s} {r.field:28s} {r.value:>12,.2f} | table {r.table_index} | "
              f"{str(r.matched_label)[:45]!r} | {r.review_reason}")


def coverage(df):
    print("\nCoverage (ok = found, REVIEW = found but check, - = missing)")
    fields = list(METRICS) + list(DERIVED)
    latest = df.sort_values("fiscal_year").groupby(["company", "field"]).tail(1)
    table = {}
    for company in df.company.unique():
        sub = latest[latest.company == company].set_index("field")
        table[company] = {f: ("-" if f not in sub.index else ("REVIEW" if sub.loc[f, "needs_review"] else "ok"))
                          for f in fields}
    print(pd.DataFrame(table).to_string())


# --------------------------------------------------
# 5. Main
# --------------------------------------------------

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--company")
    ap.add_argument("--diagnose", action="store_true")
    ap.add_argument("--assume-newest-first", action="store_true",
                    help="accept multi-year tables whose column order cannot be determined (flagged for review)")
    args = ap.parse_args()
    ASSUME_NEWEST_FIRST = args.assume_newest_first

    base_path = "extracted_data/extracted.csv"
    base = pd.read_csv(base_path) if os.path.exists(base_path) else pd.DataFrame()

    def build_anchors(company):
        out = {}
        if base.empty:
            return out
        sub = base[(base.company == company) & base.value_crore.notna()]
        for field, g in sub.groupby("field"):
            g = g.sort_values("fiscal_year", ascending=False)
            out[field] = (g.iloc[0].value_crore, g.iloc[1].value_crore if len(g) > 1 else None)
        return out

    records = []
    for company, cfg in COMPANIES.items():
        if args.company and company != args.company:
            continue
        if not os.path.exists(cfg["md"]):
            print(f"SKIPPED: {cfg['md']} not found")
            continue
        records += extract_company(company, cfg, build_anchors(company), diagnose=args.diagnose)

    if not records:
        raise SystemExit("No investor fields extracted. Run with --diagnose to see closest rows.")

    new = pd.DataFrame(records)
    os.makedirs("extracted_data", exist_ok=True)
    new.to_csv("extracted_data/extracted_investor.csv", index=False)
    json.dump(records, open("extracted_data/extracted_investor.json", "w", encoding="utf-8"),
              indent=2, ensure_ascii=False, default=str)

    combined = pd.concat([base, new], ignore_index=True)
    # Remove exact duplicate observations only.
    # Conflicting values are retained so they can be reviewed.
    combined = combined.drop_duplicates(
        subset=["company", "fiscal_year", "basis", "field", "value", "unit"]
    ).reset_index(drop=True)
    combined["needs_review"] = combined["needs_review"].fillna(False).astype(bool)

    src = {c: cfg["source_file"] for c, cfg in COMPANIES.items()}
    derived, checks = add_derived(combined, src)
    if derived:
        combined = pd.concat([combined, pd.DataFrame(derived)], ignore_index=True)

    combined.to_csv("extracted_data/extracted_all.csv", index=False)
    print_checks(checks)
    print_duplicates(combined)
    print_review(new)
    coverage(combined)
    print(f"\nSaved {len(new)} extracted + {len(derived)} derived records. Combined file: "
          f"extracted_data/extracted_all.csv ({len(combined)} rows)")