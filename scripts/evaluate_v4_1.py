"""
Compare integration_v4 and integration_v4_1 on the same labelled samples. Writes evaluation_v4_1/EVALUATION.md only.

    python -m scripts.evaluate_v4_1                   your labels where you gave one, otherwise Claude's
    python -m scripts.evaluate_v4_1 --human-only      only rows that a person labelled -> EVALUATION_HUMAN.md

The label files hold Claude's labels (LLM judgments). Fill `human_label` in any row and run again: a human label replaces
Claude's for that row, and the report says how many rows a person has labelled.
    concepts    a class name, or several separated by "/" when more than one is right; "noise" if it is no concept
    hierarchy, facts, filter decisions    1 = correct, 0 = wrong
"""
import csv, math, argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ONTOLOGY, LABELS = ROOT / "extracted_data" / "ontology", ROOT / "evaluation_v4_1"
NEW = ("Policy", "Process", "Risk", "Product", "Event")


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def label(row, field):
    return row["human_label"].strip() or row[field].strip()


def rate(good, total):
    """'53 of 55 (96%, 88-99%)': share with a 95% Wilson interval, because the samples are small."""
    if not total:
        return "–"
    p, z = good / total, 1.96
    mid, half = (p + z * z / (2 * total)) / (1 + z * z / total), z * math.sqrt(p * (1 - p) / total + z * z / (4 * total ** 2)) / (1 + z * z / total)
    return f"{good} of {total} ({p:.0%}, {max(mid - half, 0):.0%}–{min(mid + half, 1):.0%})"


class Version:
    def __init__(self, folder):
        d = ONTOLOGY / folder
        self.concepts = {c["concept"]: c for c in read_csv(d / "concepts.csv")}
        self.mapping = {m["v3_concept"]: m for m in read_csv(d / "concept_mapping.csv")}
        self.edges = {(h["v3_child"], h["v3_parent"], h["method"]): h for h in read_csv(d / "hierarchy.csv")}
        self.rows = {(r["v2_subject"], r["relation"], r["v2_object"], r["sentence"]): r for r in read_csv(d / "relation_evidence.csv")}

    def cls(self, term):
        m = self.mapping[term]
        return "noise" if m["action"] == "noise" else self.concepts[m["v4_concept"]]["upper_class"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--human-only", action="store_true", help="use only rows with a human label")
    args = ap.parse_args()
    v4, v41 = Version("integration_v4"), Version("integration_v4_1")
    files = {n: read_csv(LABELS / f"{n}.csv") for n in ("concepts_same_120", "concepts_new_115", "hierarchy_same_110", "facts_same_50", "filter_decisions")}
    human = {n: sum(bool(r["human_label"].strip()) for r in rows) for n, rows in files.items()}
    n_rows = sum(map(len, files.values()))
    agree = {}                                              # Claude and the person, on the rows the person labelled
    for n, rows in files.items():
        field = "claude_label_v4_1_classes" if n == "concepts_same_120" else next(k for k in rows[0] if k.startswith("claude_label"))
        both = [r for r in rows if r["human_label"].strip()]
        agree[n] = (sum(bool(set(r["human_label"].strip().split("/")) & set(r[field].strip().split("/"))) for r in both), len(both))
    if args.human_only:
        files = {n: [r for r in rows if r["human_label"].strip()] for n, rows in files.items()}
        if not any(files.values()):
            raise SystemExit("No human labels yet. Run: python -m scripts.label_v4_1")
    whose = "human" if args.human_only else "Claude's"
    old_view = lambda c: "Concept" if c in NEW else c

    def in_v4_classes(r):
        """A human label uses the new classes too; seen with V4's classes they are all Concept."""
        h = r["human_label"].strip()
        return {old_view(c) for c in h.split("/")} if h else set(r["claude_label_v4_classes"].split("/"))
    ok = lambda c, r, f: c in label(r, f).split("/")
    same, new = files["concepts_same_120"], files["concepts_new_115"]
    f1 = "claude_label_v4_1_classes"
    out = ["# Evaluation: V4 and V4.1 on the same samples", "",
           "**Three kinds of evidence, kept apart**", "",
           "- **Automated checks** (structure, traceability): see `integration_v4_1/REPORT.md`.",
           "- **LLM judgments**: the labels below were given by Claude, the same model that wrote the rules.",
           f"- **Human-validated labels**: {sum(human.values())} of {n_rows} rows so far.", "",
           *(["**This version uses only the rows that a person labelled.**", ""] if args.human_only else []),
           *(["| Sample | Claude and the person agree |", "|---|---:|", *[f"| {n} | {rate(*a)} |" for n, a in agree.items() if a[1]], ""] if any(a[1] for a in agree.values()) else []),
           "Percentages in brackets: share and 95% interval.", "",
           "## 1. Same samples for both versions", "", "| Sample | V4 | V4.1 |", "|---|---:|---:|",
           f"| {len(same)} concepts, V4's classes (new classes count as `Concept`) | {rate(sum(v4.cls(r['concept']) in in_v4_classes(r) for r in same), len(same))} | "
           f"{rate(sum(old_view(v41.cls(r['concept'])) in in_v4_classes(r) for r in same), len(same))} |",
           f"| {len(same)} concepts, all classes including the five new ones | {rate(sum(ok(v4.cls(r['concept']), r, f1) for r in same), len(same))} | "
           f"{rate(sum(ok(v41.cls(r['concept']), r, f1) for r in same), len(same))} |"]
    for name, rows in ((f"{len(files['hierarchy_same_110'])} hierarchy edges: correct among accepted", files["hierarchy_same_110"]),):
        cells = []
        for v in (v4, v41):
            kept = [r for r in rows if v.edges[(r["child"], r["parent"], r["method"])]["status"] in {"accepted", "duplicate"}]
            good = sum(label(r, "claude_label_is_subclass") == "1" or v.edges[(r["child"], r["parent"], r["method"])]["relation"] == "instanceOf" for r in kept)
            cells.append(rate(good, len(kept)))
        out.append(f"| {name} | {cells[0]} | {cells[1]} |")
    cells = []
    for v in (v4, v41):
        kept = [r for r in files["facts_same_50"] for x in [v.rows[(r["subject"], r["relation"], r["object"], r["sentence"])]]
                if x["status"] == "accepted" and x["modality"] == "asserted"]
        cells.append(rate(sum(label(r, "claude_label_stated_as_fact") == "1" for r in kept), len(kept)))
    out += [f"| {len(files['facts_same_50'])} relations: stated as a fact, among those stored as facts | {cells[0]} | {cells[1]} |", "",
            "The second row cannot favour V4: it has no place for the new classes. The first row is the fair test of whether V4.1 broke anything.",
            "The facts row does not change because none of the filtered sentences is in that sample.", "",
            "## 2. New sample for the five classes", "",
            "Half of all concepts were set aside before the rules were written. The rules were tuned on the other half and then locked; this sample comes from the half set aside. "
            "Labels were written before looking at the predictions. Two limits: Claude had seen many of these concept names in earlier work on V4, and one consistency "
            "rule (a weak class that contradicts its parent becomes uncertain) was added after the sample was drawn; it changed no result in the sample.", "",
            "| Class | Correct among those given the class | Found among those labelled with it |", "|---|---:|---:|"]
    f = "claude_label"
    given = [r for r in new if v41.cls(r["concept"]) in NEW]
    for k in NEW:
        p, g = [r for r in given if v41.cls(r["concept"]) == k], [r for r in new if label(r, f) == k]
        out.append(f"| {k} | {rate(sum(ok(k, r, f) for r in p), len(p))} | {sum(v41.cls(r['concept']) == k for r in g)} of {len(g)} |")
    out.append(f"| **All five** | {rate(sum(ok(v41.cls(r['concept']), r, f) for r in given), len(given))} | |")
    left = [r for r in new if v41.cls(r["concept"]) == "Concept"]
    missed = [r["concept"] for r in left if label(r, f) in NEW]
    out += ["", f"Of {len(left)} sampled concepts left as plain `Concept`, {len(missed)} should have had a new class: {', '.join(f'`{m}`' for m in missed) or 'none'}. "
            "The \"found\" column looks better than the ontology as a whole, because the sample was drawn class by class.", "",
            "| Confidence | Correct |", "|---|---:|"]
    for c in ("high", "medium", "low"):
        p = [r for r in given if v41.concepts[r["concept"]]["class_confidence"] == c]
        out.append(f"| {c} | {rate(sum(ok(v41.cls(r['concept']), r, f) for r in p), len(p))} |")
    d = files["filter_decisions"]
    out += ["", "## 3. Filter decisions", "", "Every sentence the filters matched, except auditor sentences that Relations V2 had already skipped.", "",
            "| Rule | Decision | Correct | Of these, sentences that gave relations |", "|---|---|---:|---:|"]
    for rule, dec in dict.fromkeys((r["rule"], r["decision"]) for r in d):
        p = [r for r in d if (r["rule"], r["decision"]) == (rule, dec)]
        q = [r for r in p if r["gave_relations"] == "yes"]
        g = lambda rows: sum(label(r, "claude_label_decision_correct") == "1" for r in rows)
        out.append(f"| {rule} | {dec} | {g(p)} of {len(p)} | {g(q)} of {len(q)} |")
    out += ["", "The rules were written after seeing errors in this corpus, so this table shows that they do what was intended here. It does not measure how they do elsewhere.", "",
            "## 4. What this does and does not show", "", "| Question | Status |", "|---|---|",
            f"| Improvement on the three FY2025 reports | measured above, with {whose} labels |",
            "| Behaviour on sentences that are not in the reports | `test_rules_v4_1.py`: invented sentences, not an accuracy measurement |",
            "| Accuracy on an unseen report (another bank or year) | **not measured**; use `check_unseen_v4_1.py` |",
            "| Effect on GraphRAG answers | **not measured** |",
            "| Fit with the 25 development questions | **not checked**: the questions were not available. The 35 held-out questions were not used |"]
    (LABELS / ("EVALUATION_HUMAN.md" if args.human_only else "EVALUATION.md")).write_text("\n".join(out) + "\n", encoding="utf-8")
    print("\n".join(out))


if __name__ == "__main__":
    main()