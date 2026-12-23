"""
Label the V4.1 evaluation samples one at a time. Fills `human_label` in evaluation_v4_1/*.csv and nothing else.
Claude's label and the ontology's answer are not shown, so they cannot influence you. Every answer is saved at once;
stop with q and start again later, it continues where you stopped.

    python -m scripts.label_v4_1                          all samples, most useful first
    python -m scripts.label_v4_1 --file facts_same_50     one sample
    python -m scripts.label_v4_1 --status                 how many are done
"""
import csv, sys, argparse, textwrap
from pathlib import Path
from collections import defaultdict

ROOT = Path(__file__).resolve().parent.parent
LABELS, V3 = ROOT / "evaluation_v4_1", ROOT / "extracted_data" / "ontology" / "integration_v3"
ORDER = ["concepts_new_115", "facts_same_50", "filter_decisions", "concepts_same_120", "hierarchy_same_110"]
CLASSES = [
    ("Policy", "a rule, law, standard, framework or formal requirement"),
    ("Process", "an activity, procedure, function or programme carried out over time"),
    ("Risk", "a possible loss, threat or harmful exposure"),
    ("Product", "a product, service or financial instrument that is offered, issued, bought or held"),
    ("Event", "something that happens at a point in time: a merger, meeting, penalty"),
    ("Metric", "an amount, ratio, score or other number that is measured or reported"),
    ("Entity", "a person, group, organisation, committee or department"),
    ("Regulator", "an authority or government body that regulates"),
    ("Scheme", "a named government or employee scheme"),
    ("Company", "a bank or company"),
    ("Report", "a report or financial statement"),
    ("Concept", "a real term, but none of the above fits"),
    ("noise", "not a useful term at all: a fragment or a parsing error"),
]


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def save(path, rows):
    try:
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        return True
    except PermissionError:
        print(f"\n   Not saved: {path.name} is open in another program (Excel?). Close it and answer again.")
        return False


def wrap(text, lead="   "):
    return "\n".join(textwrap.wrap(" ".join(text.split()), 100, initial_indent=lead, subsequent_indent=" " * len(lead)))


def examples():
    text = {r["evidence_id"]: r["text"] for r in read_csv(V3 / "evidence.csv")}
    found = defaultdict(list)
    for r in read_csv(V3 / "evidence_concepts.csv"):
        if len(found[r["concept"]]) < 3 and r["evidence_id"] in text:
            found[r["concept"]].append(text[r["evidence_id"]])
    return found


def show_classes():
    for i, (name, meaning) in enumerate(CLASSES, 1):
        print(f"   {i:>2} {name:<10} {meaning}")


def class_answer(answer):
    """'3' -> Risk, '1/2' -> Policy/Process, None if it is not a valid answer."""
    parts = answer.replace(",", "/").replace(" ", "/").split("/")
    if all(p.isdigit() and 1 <= int(p) <= len(CLASSES) for p in parts):
        return "/".join(dict.fromkeys(CLASSES[int(p) - 1][0] for p in parts))
    return None


def question(name, row, shown):
    """Print one item; returns the function that turns the typed answer into the stored label."""
    yes_no = {"y": "1", "n": "0"}
    if name.startswith("concepts"):
        print(f"   Concept: {row['concept'].upper()}\n")
        for s in shown.get(row["concept"], [])[:3]:
            print(wrap(s if len(s) <= 420 else s[:420] + " ...", "     - "))
        print("\n   Which class fits? Type the number. Two may be right: 1/2")
        return class_answer
    if name.startswith("facts"):
        print(f"   {row['subject']}  --{row['relation']}-->  {row['object']}\n\n{wrap(row['sentence'])}")
        print("\n   Does the sentence state this as a fact? y / n\n   n if the relation is wrong, or if it is only planned, required, possible or a definition.")
        return yes_no.get
    if name.startswith("hierarchy"):
        print(f"   {row['child'].upper()}   is a kind of   {row['parent'].upper()}")
        print("\n   True for every one of them? y / n\n   n for parts, members, single named things, or words that only appear together.")
        return yes_no.get
    print(wrap(row["sentence"]))
    if row["rule"].startswith("auditor"):
        print("\n   Is 'we' / 'our' an outside auditor or assurance firm, not the bank? y / n")
    else:
        print("\n   Is this only a question or instruction from a form, so that it states nothing about the bank? y / n")
    kept = row["decision"] == "kept"
    return lambda a: {"y": "0", "n": "1"}.get(a) if kept else yes_no.get(a)


def label_file(name, shown):
    path = LABELS / f"{name}.csv"
    rows = read_csv(path)
    todo = [i for i, r in enumerate(rows) if not r["human_label"].strip()]
    at = 0
    while at < len(todo):
        row = rows[todo[at]]
        print("\n" + "=" * 104 + f"\n{name}: {len(rows) - len(todo) + at + 1} of {len(rows)}\n")
        convert = question(name, row, shown)
        while True:
            answer = input("   answer  (s = skip, b = back, q = stop" + (", ? = classes" if name.startswith("concepts") else "") + ")  > ").strip().lower()
            if answer == "q":
                return False
            if answer == "?":
                show_classes()
                continue
            if answer == "s":
                at += 1
                break
            if answer == "b":
                at = max(at - 1, 0)
                break
            value = convert(answer)
            if value is None:
                print("   Please type one of the offered answers.")
                continue
            before, row["human_label"] = row["human_label"], value
            if save(path, rows):
                at += 1
                break
            row["human_label"] = before
    return True


def status():
    total = done = 0
    for name in ORDER:
        rows = read_csv(LABELS / f"{name}.csv")
        n = sum(bool(r["human_label"].strip()) for r in rows)
        total, done = total + len(rows), done + n
        print(f"   {name:<20} {n:>3} of {len(rows)}")
    print(f"   {'all':<20} {done:>3} of {total}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", choices=ORDER)
    ap.add_argument("--status", action="store_true")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    if args.status:
        return status()
    names = [args.file] if args.file else ORDER
    shown = examples() if any(n.startswith("concepts") for n in names) else {}
    if shown:
        print("\nThe classes:\n")
        show_classes()
    try:
        for name in names:
            if not label_file(name, shown):
                break
    except (KeyboardInterrupt, EOFError):
        print()
    print("\nSaved so far:")
    status()
    print("\nResult with your labels only:  python -m scripts.evaluate_v4_1 --human-only")


if __name__ == "__main__":
    main()