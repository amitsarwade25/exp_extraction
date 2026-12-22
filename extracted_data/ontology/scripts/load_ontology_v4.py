"""
Load integration_v4 into the Neo4j graph built by kg_loader.py. Run kg_loader.py first. Replaces load_relations.py.

Run from the project root:
    python -m scripts.load_ontology_v4 --dry-run          # checks files and prints counts, no database
    python -m scripts.load_ontology_v4 --check            # also reads the database and reports what would match; writes nothing
    python -m scripts.load_ontology_v4
    python -m scripts.load_ontology_v4 --replace          # first removes what THIS script created earlier
    python -m scripts.load_ontology_v4 --min-support 2    # only relations with 2 or more sentences in one bank

What it writes
    (:Concept {name, upper_class, ...})-[:SUBCLASS_OF | INSTANCE_OF | PART_OF]->(:Concept)
    (a)-[:APPROVES {assertion_id, support, bank, evidence_ids, flags}]->(b)              facts only
    (a)-[:STATED_AS {relation, modality, assertion_id, support, bank, evidence_ids}]->(b)  planned, possible, required, unclear
    (:Evidence)-[:MENTIONS]->(:Concept), (:Evidence)-[:EXTRACTED_FROM]->(:Report), (:Metric)-[:MEASURES_CONCEPT]->(:Concept)
A question that follows APPROVES can therefore never return a plan as a fact.

Ownership
    Everything this script CREATES gets created_by = "ontology_v4". A node or relationship that already existed keeps all its
    properties and is never marked. --replace deletes only marked relationships, then marked nodes that nothing else is
    connected to. If something else is connected to a marked node, the node stays and is reported.
"""
import os, re, csv, argparse
from pathlib import Path
from collections import defaultdict

BASE_DIR = Path(__file__).resolve().parent.parent
ONTOLOGY_DIR = BASE_DIR / "extracted_data" / "ontology"
OWNER = "ontology_v4"
BANKS = {"SBI", "ICICI", "HDFC"}
RESERVED = {"HAS_OBSERVATION", "OF_METRIC", "FOR_PERIOD", "EXTRACTED_FROM", "HAS_FINDING", "IN_CATEGORY", "MENTIONS",
            "SUBCLASS_OF", "INSTANCE_OF", "PART_OF", "MEMBER_OF", "MEASURES_CONCEPT", "STATED_AS"}
KEY = {"Concept": "name", "Company": "code"}
BATCH = 1000


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


# --------------------------------------------------
# 1. Prepare and check
# --------------------------------------------------

def prepare(v4, v3, min_support=1):
    types = {t["relation"]: t["neo4j_type"] for t in read_csv(v4 / "relation_types.csv") if t["status"] == "accepted"}
    bad = [t for t in types.values() if not re.fullmatch(r"[A-Z][A-Z0-9_]*", t) or t in RESERVED]
    if bad or len(set(types.values())) != len(types):
        raise ValueError(f"Relation types that cannot be used in Neo4j or are not unique: {bad}")
    concepts = {c["concept"]: c for c in read_csv(v4 / "concepts.csv")}
    evidence = {r["evidence_id"]: r for r in read_csv(v3 / "evidence.csv")}
    problems = []

    def node(term):
        if term in BANKS:
            return "Company", term
        if term not in concepts:
            problems.append(f"missing endpoint: {term}")
        return "Concept", term

    relations, used = defaultdict(list), set()
    for a in read_csv(v4 / "assertions.csv"):
        if a["status"] != "accepted" or int(a["support"]) < min_support:
            continue
        ids = a["evidence_ids"].split(";")
        for e in ids:
            if e not in evidence:
                problems.append(f"missing evidence: {e}")
            elif evidence[e]["company"] != a["bank"]:
                problems.append(f"evidence {e} is from {evidence[e]['company']}, assertion says {a['bank']}")
        used.update(ids)
        s, o, fact = node(a["subject"]), node(a["object"]), a["modality"] == "asserted"
        props = dict(relation=a["relation"], modality=a["modality"], support=int(a["support"]), bank=a["bank"],
                     fiscal_year=evidence[ids[0]]["report_year"] if ids[0] in evidence else "", evidence_ids=ids,
                     flags=[f for f in a["flags"].split("; ") if f])
        relations[(types[a["relation"]] if fact else "STATED_AS", s[0], o[0])].append(
            dict(s=s[1], o=o[1], id=a["assertion_id"], props=props))
    skip = {"reporting bank", "state bank of india", "icici bank", "hdfc bank"}      # these are Company nodes
    links = defaultdict(list)
    for h in read_csv(v4 / "hierarchy.csv"):
        kind = {"subclass": "SUBCLASS_OF", "instanceOf": "INSTANCE_OF", "partOf": "PART_OF", "memberOf": "MEMBER_OF"}.get(h["relation"])
        if h["status"] == "accepted" and kind and not {h["child"], h["parent"]} & skip:
            for t in (h["child"], h["parent"]):
                node(t)
            links[kind].append(dict(s=h["child"], o=h["parent"]))
    kpis = read_csv(v4 / "kpi_definitions.csv")
    if problems:
        raise ValueError(f"{len(problems)} unresolved references, nothing was loaded. First: {problems[:5]}")
    return dict(
        concepts=[dict(name=n, props=dict(upper_class=c["upper_class"], class_confidence=c["class_confidence"], kind=c["kind"],
                                         generic=c["generic"] == "1", alt_labels=[a for a in c["alt_labels"].split("; ") if a], iri=c["iri"]))
                  for n, c in concepts.items() if n not in skip],
        links=dict(links), relations=dict(relations),
        evidence=[dict(id=e, report=Path(evidence[e]["source_file"]).stem + ".pdf",        # kg_loader.py stores the .pdf name
                       props=dict(text=evidence[e]["text"], section=evidence[e]["section"], bank=evidence[e]["company"],
                                  fiscal_year=evidence[e]["report_year"], parsed_file=evidence[e]["source_file"])) for e in sorted(used)],
        mentions=[dict(id=r["evidence_id"], concept=r["concept"]) for r in read_csv(v4 / "evidence_concepts.csv")
                  if r["evidence_id"] in used and r["concept"] in concepts and r["concept"] not in skip],
        metrics=[dict(metric=k["metric"], concept=c) for k in kpis for c in k["concept"].split("; ") if c],
        unmapped=[k["metric"] for k in kpis if not k["concept"]])


# --------------------------------------------------
# 2. Queries
# --------------------------------------------------

CONSTRAINTS = [f"CREATE CONSTRAINT {label.lower()}_unique IF NOT EXISTS FOR (n:{label}) REQUIRE n.{key} IS UNIQUE"
               for label, key in (("Concept", "name"), ("Evidence", "id"), ("Company", "code"), ("Report", "file"))]
# ON CREATE marks ownership. Properties are refreshed only on nodes this script owns.
NODE = """
    UNWIND $rows AS row
    MERGE (n:{label} {{{key}: row.{key}}})
    ON CREATE SET n.created_by = $owner
    WITH n, row WHERE n.created_by = $owner
    SET n += row.props
"""
REPORTS = """
    UNWIND $rows AS row
    MERGE (n:Report {file: row.report})
    ON CREATE SET n.created_by = $owner
"""
COMPANIES = """
    UNWIND $rows AS row
    MERGE (n:Company {code: row.code})
    ON CREATE SET n.created_by = $owner
"""


def link(kind, a, a_field, b, b_field, key=None):
    """MATCH both ends (they must exist), MERGE the relationship, mark it only if it is new."""
    a_key, b_key = ("id" if a == "Evidence" else KEY.get(a, "name")), ("file" if b == "Report" else KEY.get(b, "name"))
    identity = " {assertion_id: row.id}" if key else ""
    refresh = "\nWITH r, row WHERE r.created_by = $owner\nSET r += row.props" if key else ""
    return (f"UNWIND $rows AS row\nMATCH (a:{a} {{{a_key}: row.{a_field}}})\nMATCH (b:{b} {{{b_key}: row.{b_field}}})\n"
            f"MERGE (a)-[r:{kind}{identity}]->(b)\nON CREATE SET r.created_by = $owner{refresh}")


REMOVE = [
    "MATCH ()-[r]->() WHERE r.created_by = $owner DELETE r",
    "MATCH (n) WHERE n.created_by = $owner AND NOT (n)--() DELETE n",       # no DETACH: never cuts someone else's links
]


def load(run, data, replace=False):
    """run(query, **parameters) executes one statement."""
    if replace:
        for q in REMOVE:
            run(q, owner=OWNER)

    def batches(query, rows):
        for i in range(0, len(rows), BATCH):
            run(query, rows=rows[i:i + BATCH], owner=OWNER)
    batches(COMPANIES, [dict(code=b) for b in sorted(BANKS)])
    batches(REPORTS, [dict(report=r) for r in sorted({e["report"] for e in data["evidence"]})])
    batches(NODE.format(label="Concept", key="name"), data["concepts"])
    batches(NODE.format(label="Evidence", key="id"), data["evidence"])
    for kind, rows in data["links"].items():
        batches(link(kind, "Concept", "s", "Concept", "o"), rows)
    batches(link("EXTRACTED_FROM", "Evidence", "id", "Report", "report"), data["evidence"])
    batches(link("MENTIONS", "Evidence", "id", "Concept", "concept"), data["mentions"])
    batches(link("MEASURES_CONCEPT", "Metric", "metric", "Concept", "concept"), data["metrics"])
    for (kind, a, b), rows in data["relations"].items():
        batches(link(kind, a, "s", b, "o", key=True), rows)


def inspect(ask, data):
    """Read-only comparison with the database. ask(query, **parameters) -> list of rows."""
    out = []

    def existing(label, key, values):
        rows = ask(f"MATCH (n:{label}) WHERE n.{key} IN $values RETURN n.{key}, n.created_by", values=list(values))
        return {r[0] for r in rows}, {r[0] for r in rows if r[1] == OWNER}
    for label, key, values in (("Company", "code", BANKS), ("Report", "file", {e["report"] for e in data["evidence"]}),
                               ("Concept", "name", {c["name"] for c in data["concepts"]}), ("Evidence", "id", {e["id"] for e in data["evidence"]}),
                               ("Metric", "name", {m["metric"] for m in data["metrics"]})):
        found, mine = existing(label, key, values)
        missing = sorted(set(values) - found)
        note = f": {missing[:5]}" if missing and label in {"Company", "Report", "Metric"} else ""
        out.append(f"{label}: {len(found)} of {len(values)} exist ({len(mine)} created by this script), {len(missing)} missing{note}")
    others = [r[0] for r in ask("MATCH (n:Company) RETURN n.code") if r[0] not in BANKS]
    if others:
        out.append(f"Other Company nodes, not linked to the ontology: {sorted(others)}. If one is the same bank (such as "
                   "SBI_CONSOLIDATED), its numbers are not reachable from the ontology's bank node.")
    old = ask("MATCH (n) WHERE n.layer = 'relation_ontology' RETURN count(n)")[0][0]
    if old:
        out.append(f"{old} nodes come from the older load_relations.py. They are kept as they are; mixed results are possible.")
    return out


# --------------------------------------------------
# 3. Main
# --------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--v4", default=str(ONTOLOGY_DIR / "integration_v4"))
    ap.add_argument("--v3", default=str(ONTOLOGY_DIR / "integration_v3"))
    ap.add_argument("--min-support", type=int, default=1, help="sentences needed per relation, bank and modality")
    ap.add_argument("--replace", action="store_true", help="first remove what an earlier run of this script created")
    ap.add_argument("--dry-run", action="store_true", help="check the files and print counts; no database")
    ap.add_argument("--check", action="store_true", help="also read the database and report matches; writes nothing")
    args = ap.parse_args()
    data = prepare(Path(args.v4), Path(args.v3), args.min_support)
    facts = sum(len(r) for k, r in data["relations"].items() if k[0] != "STATED_AS")
    other = sum(len(r) for k, r in data["relations"].items() if k[0] == "STATED_AS")
    print(f"Concepts {len(data['concepts'])}, hierarchy links {sum(map(len, data['links'].values()))}, evidence {len(data['evidence'])}, "
          f"mentions {len(data['mentions'])}\nFacts {facts} in {len({k[0] for k in data['relations']} - {'STATED_AS'})} types, "
          f"other statements {other}\nKPI links {len(data['metrics'])}; KPIs without a concept: {', '.join(data['unmapped'])}")
    print("References: all endpoints, evidence ids and banks resolve")
    if args.dry_run:
        return

    from dotenv import load_dotenv
    from neo4j import GraphDatabase
    load_dotenv(BASE_DIR / ".env")
    uri, user, password = (os.getenv(k) for k in ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD"))
    if not all([uri, user, password]):
        raise SystemExit("Missing Neo4j credentials in .env")
    with GraphDatabase.driver(uri, auth=(user, password)) as driver:
        driver.verify_connectivity()
        with driver.session() as session:
            def ask(q, **p):
                return session.execute_read(lambda tx: [r.values() for r in tx.run(q, **p)])
            print("\nDatabase:\n   " + "\n   ".join(inspect(ask, data)))
            if args.check:
                return
            for q in CONSTRAINTS:
                session.run(q).consume()
            # one transaction: if anything fails, the graph stays as it was
            session.execute_write(lambda tx: load(lambda q, **p: tx.run(q, **p).consume(), data, args.replace))
            loaded = ask("MATCH ()-[r]->() WHERE r.created_by = $owner AND r.assertion_id IS NOT NULL RETURN count(r)", owner=OWNER)[0][0]
            linked = ask("MATCH (:Metric)-[r:MEASURES_CONCEPT]->(:Concept) RETURN count(r)")[0][0]
    print(f"\nLoaded: {loaded} relations (expected {facts + other}), {linked} KPI links (expected {len(data['metrics'])})")
    if loaded > facts + other:
        print("   An earlier load with other settings is still there. Use --replace.")
    if linked < len(data["metrics"]):
        print("   Some Metric nodes do not exist yet. Run kg_loader.py, then this script again.")


if __name__ == "__main__":
    main()
