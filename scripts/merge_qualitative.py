"""
Rebuild qualitative_all.json from every per-company file, so a trial run of one bank can never
overwrite the findings of the others.

Run from the project root:
    python -m scripts.merge_qualitative

What it does
  1. reads qualitative_all.json and every qualitative_<COMPANY>.json in extracted_data/
  2. removes exact duplicates (same finding_id)
  3. writes one qualitative_<COMPANY>.json per company, and the merged qualitative_all.json (+ .csv)
"""
import json, hashlib
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUT = PROJECT_ROOT / "extracted_data"


def finding_key(r):
    if r.get("finding_id"):
        return r["finding_id"]
    raw = f"{r.get('company')}|{r.get('fiscal_year')}|{r.get('statement')}"
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


def main():
    files = sorted(OUT.glob("qualitative_*.json"))
    if not files:
        raise SystemExit(f"No qualitative_*.json files found in {OUT}")

    merged, seen, per_file = [], set(), {}
    for f in files:
        records = json.loads(f.read_text(encoding="utf-8"))
        per_file[f.name] = len(records)
        for r in records:
            key = finding_key(r)
            if key in seen:
                continue
            seen.add(key)
            r.setdefault("finding_id", key)
            merged.append(r)

    print("Read:")
    for name, n in per_file.items():
        print(f"  {name}: {n} findings")

    by_company = {}
    for r in merged:
        by_company.setdefault(r["company"], []).append(r)

    for company, recs in by_company.items():
        (OUT / f"qualitative_{company}.json").write_text(
            json.dumps(recs, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUT / "qualitative_all.json").write_text(
        json.dumps(merged, indent=2, ensure_ascii=False), encoding="utf-8")

    df = pd.DataFrame(merged)
    df["entities"] = df["entities"].apply(lambda e: "; ".join(e) if isinstance(e, list) else e)
    df.to_csv(OUT / "qualitative_all.csv", index=False, encoding="utf-8-sig")

    print("\nAfter merge (duplicates removed):")
    for company, recs in by_company.items():
        print(f"  {company}: {len(recs)} findings")
    print(f"  TOTAL: {len(merged)}  -> {OUT / 'qualitative_all.json'}")
    missing = {"SBI", "ICICI", "HDFC"} - set(by_company)
    if missing:
        print(f"\nNote: no findings yet for {', '.join(sorted(missing))}.")


if __name__ == "__main__":
    main()