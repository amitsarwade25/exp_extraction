"""
Check integration_v4_1 and write validation_report.json and REPORT.md into the same folder. Changes no other file.

    python -m scripts.validate_v4_1
    python -m scripts.validate_v4_1 --reasoner       # also run HermiT (needs Java and owlready2)

Runs every check of validate_v4.py unchanged on the V4.1 files, then the checks that are specific to V4.1.
These checks show that the ontology is well formed and traceable, not that it is true. Accuracy: evaluate_v4_1.py.
"""
import json, shutil, hashlib, argparse, tempfile
from pathlib import Path
from collections import Counter, defaultdict

from scripts import validate_v4 as base, rules_v4_1 as rules

ONTOLOGY_DIR = base.ONTOLOGY_DIR
NEW = set(rules.UPPER_CLASSES_NEW)
OLD_USED = {"Concept", "Metric", "Entity", "Regulator", "Scheme", "Company", "Report"}
FILES = {"ontology_v4.ttl": "ontology_v4_1.ttl", "facts_v4.ttl": "facts_v4_1.ttl", "statements_v4.ttl": "statements_v4_1.ttl"}
read_csv = base.read_csv


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate(v3, v2, v4, out, reasoner):
    # the V4 checks expect the V4 file names, so they run on a temporary copy that has both names
    with tempfile.TemporaryDirectory() as d:
        copy = Path(d) / "v4_1"
        shutil.copytree(out, copy)
        for old, new in FILES.items():
            shutil.copy(copy / new, copy / old)
        checks, record = base.validate(v3, v2, copy, reasoner)
    for c in checks:
        c["check"] = c["check"].replace("V4 files", "V4.1 files").replace("exists in V4", "exists in V4.1")
        c["detail"] = c["detail"].replace("_v4.ttl", "_v4_1.ttl")
    checks = [c for c in checks if c["check"] != "Observed domain and range use manual upper classes only"]      # V4's list of classes; redone below

    R = base.Report()
    concepts, types = {c["concept"]: c for c in read_csv(out / "concepts.csv")}, read_csv(out / "relation_types.csv")
    rows, excluded = read_csv(out / "relation_evidence.csv"), read_csv(out / "excluded_assertions.csv")
    filtered = read_csv(out / "filtered_sentences.csv")
    upper = OLD_USED | NEW
    R.add("Classes", "Every class is one of the manual upper classes", [c for c in concepts.values() if c["upper_class"] not in upper])
    R.add("Classes", "All V4 upper classes are still there", (OLD_USED | {"FiscalYear", "Finding", "Category", "Observation"})
          - {u["upper_class"] for u in read_csv(out / "upper_classes.csv")})
    R.add("Classes", "No new class rests on the last word alone", [
        (n, c["class_evidence"]) for n, c in concepts.items() if c["upper_class"] in NEW and c["class_evidence"].startswith("head noun")
        and not any(x in c["class_evidence"] for x in ("WordNet", "context", "such as", "same class as its parent"))])
    R.add("Classes", "Uncertain concepts are not forced into a class", [n for n, c in concepts.items() if c["class_confidence"] == "uncertain" and c["upper_class"] != "Concept"])
    R.add("Properties", "Observed domain and range use manual upper classes only", [
        t["relation"] for t in types for f in ("observed_domain", "observed_range") for c in filter(None, t[f].split(";")) if c not in upper])
    parents = defaultdict(set)
    for h in read_csv(out / "hierarchy.csv"):
        if h["status"] == "accepted" and h["relation"] in {"subclass", "instanceOf"}:
            parents[h["child"]].add(h["parent"])
    specific = upper - {"Concept"}
    R.add("Hierarchy", "Child and parent do not have different specific classes", [
        (c, concepts[c]["upper_class"], p, concepts[p]["upper_class"]) for c, ps in parents.items() for p in ps
        if concepts[c]["upper_class"] in specific and concepts[p]["upper_class"] in specific and concepts[c]["upper_class"] != concepts[p]["upper_class"]
        and {concepts[c]["upper_class"], concepts[p]["upper_class"]} & NEW], warning=True)

    # ---------- filters ----------
    dropped = {r["evidence_id"]: r["rule"] for r in filtered if r["decision"] != "kept"}
    form = {e for e, rule in dropped.items() if rule == "form prompt"}
    R.add("Filters", "No question or form instruction supports a relation", [r["evidence_id"] for r in rows if r["evidence_id"] in form and r["status"] != "excluded"])
    R.add("Filters", "Every excluded relation keeps its sentence, reason and V4 id", [
        r["assertion_id"] for r in excluded if not (r["sentence"] and r["why"] and r["v4_assertion_id"] and r["evidence_id"])])
    key = lambda r: (r["v2_subject"], r["relation"], r["v2_object"], r["evidence_id"])
    R.add("Filters", "Excluded relations are in the main table with status 'excluded'",
          {key(r) for r in excluded} - {key(r) for r in rows if r["status"] == "excluded"})

    # ---------- against the frozen V4 ----------
    if v4.exists():
        R.add("Baseline", "integration_v4 is unchanged since the V4.1 build",
              [n for n, h in record["v4_baseline_sha256"].items() if not n.startswith(("REPORT", "validation_report")) and digest(v4 / n) != h])
        own = json.loads((v4 / "run_record.json").read_text(encoding="utf-8"))["output_sha256"]
        R.add("Baseline", "integration_v4 is still the original V4 build", [n for n, h in own.items() if digest(v4 / n) != h])
        old_rows = read_csv(v4 / "relation_evidence.csv")
        gone = {key(r) for r in excluded}
        R.add("Baseline", "Nothing else was removed: V4 relations = V4.1 relations + filtered ones",
              {(key(r), r["status"], r["modality"]) for r in old_rows if key(r) not in gone} ^ {(key(r), r["status"], r["modality"]) for r in rows if key(r) not in gone})
        R.add("Baseline", "Same concepts as V4", set(concepts) ^ {c["concept"] for c in read_csv(v4 / "concepts.csv")})
        edges = lambda d: {(h["child"], h["parent"], h["relation"]) for h in read_csv(d / "hierarchy.csv") if h["status"] == "accepted"}
        R.add("Baseline", "Same accepted hierarchy edges as V4", edges(v4) ^ edges(out), warning=True)
    else:
        R.info("Baseline", "Comparison with integration_v4", "folder not found")
    return checks + R.checks, record


def write_report(v4, out, checks, record):
    s = record["summary"]
    old = json.loads((v4 / "run_record.json").read_text(encoding="utf-8"))["summary"] if v4.exists() else None
    count = Counter(c["status"] for c in checks)
    cell = lambda f: f(old) if old else "–"
    n = s["v4_concepts"]
    lines = ["# Ontology integration_v4_1: report", "",
             "Generated by `validate_v4_1.py`. Automated counts: they measure structure and traceability, **not accuracy**. For accuracy see `evaluation_v4_1/EVALUATION.md`.", "",
             "## V4 compared with V4.1", "", "| Measure | V4 | V4.1 |", "|---|---:|---:|",
             f"| Concepts | {cell(lambda x: x['v4_concepts'])} | {n} |"]
    for k in ("Concept", "Metric", "Entity", "Regulator", "Scheme", "Report", "Company", *rules.UPPER_CLASSES_NEW):
        lines.append(f"| `{k}`{' (new)' if k in NEW else ''} | {cell(lambda x: x['class_distribution_v4'].get(k, '–'))} | {s['class_distribution_v4'].get(k, 0)} |")
    for label, k in (("Accepted subclass edges", "subclass_edges"), ("Relation names", "relation_names_accepted"), ("Factual assertions", "factual_assertions"),
                     ("Relations whose range is only `Concept`", "range_only_concept_v4"), ("Relations mainly `Concept -> Concept`", "concept_concept_signature_v4"),
                     ("KPIs linked to a concept", "kpis_mapped")):
        lines.append(f"| {label} | {cell(lambda x: x[k])} | {s[k]} |")
    f = s["filters"]
    lines += ["", "## Filters", "", "| Rule | Sentences matched | Relation rows excluded | Facts removed |", "|---|---:|---:|---:|",
              f"| Auditor speaking | {f['auditor_sentences']} | {f['excluded_rows'].get('auditor speaking', 0)} | {f['facts_removed'].get('auditor speaking', 0)} |",
              f"| Form prompt | {f['form_sentences']} | {f['excluded_rows'].get('form prompt', 0)} | {f['facts_removed'].get('form prompt', 0)} |", "",
              "Most auditor sentences were already skipped by Relations V2. Everything excluded is in `excluded_assertions.csv` with its sentence and reason; every matched "
              "sentence, and every near miss that was kept, is in `filtered_sentences.csv`.", "", "## Validation", "",
              f"{count['pass']} checks passed, {count['FAIL']} failed, {count['warning']} warnings.", "", "| Area | Check | Result | Details |", "|---|---|---|---|"]
    for c in checks:
        d = c["detail"] or ("; ".join(c["examples"][:4]) if c["count"] else "")
        number = f" ({c['count']})" if c["count"] else ""
        lines.append(f"| {c['area']} | {c['check']} | {c['status']}{number} | {d.replace('|', '/')[:220]} |")
    lines += ["", "## New upper classes (manual)", "", "| Class | Definition |", "|---|---|", *[f"| {k} | {v} |" for k, v in rules.UPPER_CLASSES_NEW.items()],
              "", "## How a concept gets one of them (automatic)", "",
              "1. V4's own classes come first. A new class is considered only when V4 found none.",
              "2. Four signals: the head noun is a general type word; WordNet puts most uses of the word under the class; the text lists it as an example (\"risks such as X\"); "
              "sentences use it in a typical way (\"mitigate X\", \"in accordance with X\", \"offer X\").",
              "3. The head noun alone is never enough. `high` / `medium` need support from the text. `low` means head noun plus WordNet, or head noun plus a parent of the same class.",
              "4. Conflicting signals, or only one signal, stay `Concept` with confidence `uncertain` and the reason.", "",
              "## Everything set by hand in V4.1", "", "| Item | Value |", "|---|---|"]
    for k, v in {**record["class_settings"], **record["filter_settings"]}.items():
        lines.append(f"| `{k}` | {v} |")
    for k, v in record["manual_lists"]["head_words"].items():
        lines.append(f"| Head nouns: {k} | {', '.join(v)} |")
    for k, v in record["manual_lists"]["context_cues"].items():
        lines.append(f"| Context cues: {k} | {'; '.join(kind + ': ' + ', '.join(w) for kind, w in v.items())} |")
    lines += [f"| Form request verbs | {', '.join(record['manual_lists']['request_verbs'])} |",
              "| WordNet senses, filter patterns | in `run_record.json` and `scripts/rules_v4_1.py` |", "| Everything set by hand in V4 | unchanged, see the V4 report |", "",
              "## Known limits", "",
              "- The rules were written after reading errors in these three reports. How well they work on other reports has not been measured. Use `check_unseen_v4_1.py`.",
              "- Concepts without a general type word in their name are often left as `Concept` (for example `trade finance`, `alternative investment fund`).",
              "- `security`, `provision`, `account` and `facility` are not used as type words because they have two meanings.",
              "- The auditor filter treats any first-person sentence under an auditor or assurance heading as the auditor's. A bank's reply printed under such a heading would be lost, "
              "and so would a bank sentence that mentions an audit (other than \"internal audit\") directly beside an auditor's report. Both would be listed as excluded.",
              "- Errors of the V2 extraction itself remain. V4.1 only removes the two groups above.",
              "- The five learned concepts `policy`, `process`, `risk`, `product` and `event` have new IRIs ending in `_`, because the manual classes now use the plain names.",
              "", f"Build time {record['seconds']['total']:.0f} s on CPU. No LLM, no GPU."]
    (out / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    for name, folder in (("--v3", "integration_v3"), ("--v2", "relations_v2"), ("--v4", "integration_v4"), ("--v4-1", "integration_v4_1")):
        ap.add_argument(name, default=str(ONTOLOGY_DIR / folder))
    ap.add_argument("--reasoner", action="store_true", help="run HermiT through owlready2 (needs Java)")
    args = ap.parse_args()
    v4, out = Path(args.v4), Path(args.v4_1)
    checks, record = validate(Path(args.v3), Path(args.v2), v4, out, args.reasoner)
    (out / "validation_report.json").write_text(json.dumps(checks, indent=2, ensure_ascii=False), encoding="utf-8")
    write_report(v4, out, checks, record)
    for c in checks:
        print(f"{c['status']:>7}  {c['area']:<13} {c['check']}" + (f"  [{c['count']}] {c['examples'][:3]}" if c["count"] else ""))
    failed = sum(c["status"] == "FAIL" for c in checks)
    print(f"\n{sum(c['status'] == 'pass' for c in checks)} passed, {failed} failed, {sum(c['status'] == 'warning' for c in checks)} warnings. Report: {out / 'REPORT.md'}")
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()