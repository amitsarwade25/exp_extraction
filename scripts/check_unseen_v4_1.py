"""
Try the locked V4.1 rules on a report that was not used to write them (another bank, or another year), and draw samples to label.
Reads one parsed Markdown report. Writes only to evaluation_v4_1/unseen_<name>/. Does not change any ontology.

    python -m scripts.check_unseen_v4_1 --report parsed_reports/AXIS_AR_25.md --name AXIS

Then fill `human_label` (1 = the decision is right, 0 = wrong) in the two files and run
    python -m scripts.check_unseen_v4_1 --name AXIS --score

Do not edit rules_v4_1.py after looking at the result. If you do, that report is no longer unseen and a new one is needed.
"""
import csv, random, hashlib, argparse
from pathlib import Path
from collections import Counter, defaultdict

ROOT = Path(__file__).resolve().parent.parent
RULES = Path(__file__).with_name("rules_v4_1.py")


def write_csv(path, rows):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def score(out):
    for name in ("filter_sample.csv", "class_sample.csv"):
        rows = [r for r in read_csv(out / name) if r["human_label"].strip() in {"0", "1"}]
        print(f"\n{name}: {len(rows)} labelled rows")
        for d in sorted({r["decision"] for r in rows}):
            p = [r for r in rows if r["decision"] == d]
            print(f"   {d:<34} correct {sum(r['human_label'].strip() == '1' for r in p)} of {len(p)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", help="parsed Markdown of the unseen report")
    ap.add_argument("--name", required=True, help="short name, used for the output folder")
    ap.add_argument("--score", action="store_true", help="count the human labels")
    ap.add_argument("--min-freq", type=int, default=5, help="mentions needed before a concept is classified (V3 used 5)")
    ap.add_argument("--sample", type=int, default=20, help="rows per decision")
    ap.add_argument("--model", default="en_core_web_lg")
    args = ap.parse_args()
    out = ROOT / "evaluation_v4_1" / f"unseen_{args.name}"
    if args.score:
        return score(out)
    if not args.report:
        raise SystemExit("--report is needed")

    from nltk.corpus import wordnet as wn
    from scripts import ontology_learn as ol, relation_ontology as ro, rules_v4_1 as rules
    from scripts.integrate_v4 import parse, head_of
    evidence = [dict(evidence_id=str(i), company=args.name, section=s.get("section", ""), text=s.get("source_text", s["text"]), normalized_text=s["text"])
                for i, s in enumerate(ol.load_md_sentences(args.name, Path(args.report)))]
    if not evidence:
        raise SystemExit("No usable sentences in this report")
    docs = parse(evidence, args.model)
    rnd = random.Random(0)

    # ---------- filters ----------
    auditor = rules.auditor_sentences(evidence, ro.AUDITOR_VOICE)
    form, near = rules.form_sentences(evidence, docs)
    groups = defaultdict(list)
    for r in evidence:
        e, text = r["evidence_id"], r["text"]
        first, asks = bool(rules.FIRST_PERSON.search(text)), text.split()[0].lower().strip("(") in rules.REQUEST_VERBS | {
            "whether", "what", "how", "details", "percentage", "number", "name", "does", "is", "are", "if"}
        d = "auditor speaking: excluded" if e in auditor else "form prompt: excluded" if e in form else "form prompt: near miss, kept" if e in near \
            else "hard case kept (audit words)" if first and rules.ASSURANCE.search(text) else "hard case kept (question words)" if asks \
            else "ordinary first person, kept" if first else ""
        if d:
            groups[d].append(dict(decision=d, why=auditor.get(e) or form.get(e) or near.get(e, ""), section=r["section"], sentence=text, human_label=""))
    out.mkdir(parents=True, exist_ok=True)
    rows = [r for d in sorted(groups) for r in (groups[d] if len(groups[d]) <= args.sample else rnd.sample(groups[d], args.sample))]
    write_csv(out / "filter_sample.csv", rows)

    # ---------- classes ----------
    ol._SELF, ol._ACTIVE_ABBREVIATIONS = ol.SELF_TERMS | {args.name.lower(), f"{args.name.lower()} bank"}, {}
    context, freq, example = defaultdict(Counter), Counter(), {}
    for r in evidence:
        for ch in docs[r["normalized_text"]].noun_chunks:
            t = ol.norm_chunk(ch)
            if t and t != ol.SELF_NAME:
                freq[t] += 1
                example.setdefault(t, r["text"])
                g = rules.governor(ch.root)
                if g:
                    context[t][g] += 1
    classes = rules.NewClasses(wn, head_of, {})
    groups = defaultdict(list)
    for t in sorted(t for t, n in freq.items() if n >= args.min_freq):
        c, conf, why = classes.decide(t, context[t], set())
        groups[c or conf or "none of the five"].append(dict(concept=t, decision=c or conf or "none of the five", confidence=conf, why=why, mentions=freq[t], example=example[t], human_label=""))
    rows = [r for d in sorted(groups) for r in (groups[d] if len(groups[d]) <= args.sample else rnd.sample(groups[d], args.sample))]
    write_csv(out / "class_sample.csv", rows)
    print(f"{len(evidence)} sentences, {len(auditor)} auditor, {len(form)} form prompts, {len(near)} near misses kept")
    print("Concepts:", {d: len(g) for d, g in sorted(groups.items())})
    print(f"Rules file: sha256 {hashlib.sha256(RULES.read_bytes()).hexdigest()[:16]}\nLabel the files in {out}")
    print("Note: here a concept is judged without the hierarchy, KPI links and abbreviations of a full build.")


if __name__ == "__main__":
    main()
