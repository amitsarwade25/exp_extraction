"""
Load the accepted relation ontology into the same Neo4j graph as kg_loader.py. Run kg_loader.py first.

Run from the project root:
    python -m scripts.load_relations --dry-run            # counts only, no database needed
    python -m scripts.load_relations
    python -m scripts.load_relations --min-support 2      # only relations found in 2 or more sentences
    python -m scripts.load_relations --replace            # first remove what an earlier run of THIS script loaded

Reads
    extracted_data/ontology/relations_v2/    relation_types.csv, relation_triples.csv
    extracted_data/ontology/integration_v3/  concepts.csv, evidence.csv, evidence_concepts.csv,
                                             metric_concept_mapping.csv (optional)
Adds
    (:Concept {name, upper_class})
    (:Evidence {id, text, section, company})          the sentences behind the relations
    (a)-[:APPROVES {support, banks, modality, evidence_ids, name, layer}]->(b)     one type per accepted name
    (:Concept)-[:SUBCLASS_OF]->(:Concept)             V3 hierarchy
    (:Evidence)-[:MENTIONS]->(:Concept), (:Evidence)-[:EXTRACTED_FROM]->(:Report)
    (:Metric)-[:MEASURES_CONCEPT]->(:Concept)             V3 KPI mapping; joins relations to the numbers

"reporting bank" is not loaded as a concept. Each of its relations goes to the Company node (SBI, ICICI, HDFC)
whose report contains the sentence, so support is counted per bank.
"""
import os, re, csv, argparse
from pathlib import Path
from collections import defaultdict

BASE_DIR = Path(__file__).resolve().parent.parent
ONTOLOGY_DIR = BASE_DIR / "extracted_data" / "ontology"
LAYER = "relation_ontology"                       # marks everything this script writes
SELF_NAME = "reporting bank"
COMPANY_CONCEPTS = {"state bank of india": "SBI", "icici bank": "ICICI", "hdfc bank": "HDFC"}
KG_LOADER_TYPES = {"HAS_OBSERVATION", "OF_METRIC", "FOR_PERIOD", "EXTRACTED_FROM", "HAS_FINDING", "IN_CATEGORY",
                   "MENTIONS", "SUBCLASS_OF", "MEASURES_CONCEPT"}
KEY = {"Concept": "name", "Company": "code"}
BATCH = 1000


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


# --------------------------------------------------
# 1. Prepare
# --------------------------------------------------

def prepare(relations_dir, v3, min_support):
    types = {t["relation"]: t["neo4j_type"] for t in read_csv(relations_dir / "relation_types.csv")
             if t["status"] == "accepted"}
    for name, t in types.items():                 # types go into the query text, so only plain names are allowed
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*", t) or t in KG_LOADER_TYPES:
            raise ValueError(f"Relation {name} has an unusable Neo4j type: {t}")
    if len(set(types.values())) != len(types):
        raise ValueError("Two relation names share one Neo4j type")

    evidence = {r["evidence_id"]: r for r in read_csv(v3 / "evidence.csv")}
    parents, direct = {}, {}
    for r in read_csv(v3 / "concepts.csv"):
        parents[r["term"]] = [p.strip() for p in r["parent"].split(";") if p.strip()]
        direct[r["term"]] = r["upper_class"]

    def node(term, bank):
        if term == SELF_NAME:
            return "Company", bank
        if term in COMPANY_CONCEPTS:
            return "Company", COMPANY_CONCEPTS[term]
        return "Concept", term

    edges, unknown = {}, set()
    for r in read_csv(relations_dir / "relation_triples.csv"):
        if r["relation"] not in types:
            continue
        for e in r["evidence_ids"].split(";"):
            if e not in evidence:
                unknown.add(e)
                continue
            bank = evidence[e]["company"]
            s, o = node(r["subject"], bank), node(r["object"], bank)
            if s == o:
                continue
            row = edges.setdefault((s, r["relation"], o), {"evidence": set(), "banks": set(), "modality": set()})
            row["evidence"].add(e)
            row["banks"].add(bank)
            row["modality"].add(r["modality"])
    if unknown:
        raise ValueError(f"{len(unknown)} evidence ids are not in {v3 / 'evidence.csv'}. "
                         "relations_v2 and integration_v3 do not belong together.")
    edges = {k: v for k, v in edges.items() if len(v["evidence"]) >= min_support}

    relations = defaultdict(list)                 # (type, subject label, object label) -> rows
    for (s, name, o), v in sorted(edges.items()):
        relations[(types[name], s[0], o[0])].append(dict(
            s=s[1], o=o[1], props=dict(
                name=name, support=len(v["evidence"]), banks=sorted(v["banks"]),
                modality="asserted" if "asserted" in v["modality"] else "planned",
                evidence_ids=sorted(v["evidence"]), layer=LAYER)))

    concepts = {x[1] for s, _, o in edges for x in (s, o) if x[0] == "Concept"}

    def loadable(term):
        return term != SELF_NAME and term not in COMPANY_CONCEPTS

    metrics = []
    mapping = v3 / "metric_concept_mapping.csv"
    if mapping.exists():
        metrics = [dict(metric=r["metric"], concept=r["concept"]) for r in read_csv(mapping) if loadable(r["concept"])]
        concepts |= {m["concept"] for m in metrics}

    hierarchy, queue = set(), sorted(concepts)
    while queue:                                  # add the V3 ancestors of every loaded concept
        child = queue.pop()
        for p in parents.get(child, []):
            if loadable(p):
                hierarchy.add((child, p))
                if p not in concepts:
                    concepts.add(p)
                    queue.append(p)

    def upper(term):
        seen, todo = {term}, [term]
        while todo:
            t = todo.pop(0)
            if direct.get(t):
                return direct[t]
            new = [p for p in parents.get(t, []) if p not in seen]
            seen.update(new)
            todo += new
        return "Concept"

    used = {e for v in edges.values() for e in v["evidence"]}
    return dict(
        concepts=[dict(name=c, upper_class=upper(c)) for c in sorted(concepts)],
        hierarchy=[dict(child=c, parent=p) for c, p in sorted(hierarchy)],
        evidence=[dict(id=e, report=str(Path(evidence[e]["source_file"]).with_suffix(".pdf")),
                       props=dict(text=evidence[e]["text"], section=evidence[e]["section"],
                                  company=evidence[e]["company"], fiscal_year=evidence[e]["report_year"]))
                  for e in sorted(used)],
        mentions=[dict(id=r["evidence_id"], concept=r["concept"]) for r in read_csv(v3 / "evidence_concepts.csv")
                  if r["evidence_id"] in used and r["concept"] in concepts],
        metrics=metrics, relations=dict(relations))


# --------------------------------------------------
# 2. Load
# --------------------------------------------------

CONSTRAINTS = [
    "CREATE CONSTRAINT concept_unique IF NOT EXISTS FOR (n:Concept) REQUIRE n.name IS UNIQUE",
    "CREATE CONSTRAINT evidence_unique IF NOT EXISTS FOR (n:Evidence) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT company_unique IF NOT EXISTS FOR (n:Company) REQUIRE n.code IS UNIQUE",
    "CREATE CONSTRAINT report_unique IF NOT EXISTS FOR (n:Report) REQUIRE n.file IS UNIQUE",
]

REMOVE = [
    "MATCH ()-[r]->() WHERE r.layer = $layer DELETE r",
    "MATCH (n:Evidence) WHERE n.layer = $layer DETACH DELETE n",
    "MATCH (n:Concept) WHERE n.layer = $layer DETACH DELETE n",
]

CONCEPTS = """
    UNWIND $rows AS row
    MERGE (c:Concept {name: row.name})
    SET c.upper_class = row.upper_class, c.layer = $layer
"""
HIERARCHY = """
    UNWIND $rows AS row
    MATCH (c:Concept {name: row.child})
    MATCH (p:Concept {name: row.parent})
    MERGE (c)-[r:SUBCLASS_OF]->(p)
    SET r.layer = $layer
"""
EVIDENCE = """
    UNWIND $rows AS row
    MERGE (e:Evidence {id: row.id})
    SET e += row.props
    SET e.layer = $layer
    MERGE (d:Report {file: row.report})
    MERGE (e)-[r:EXTRACTED_FROM]->(d)
    SET r.layer = $layer
"""
MENTIONS = """
    UNWIND $rows AS row
    MATCH (e:Evidence {id: row.id})
    MATCH (c:Concept {name: row.concept})
    MERGE (e)-[r:MENTIONS]->(c)
    SET r.layer = $layer
"""
METRICS = """
    UNWIND $rows AS row
    MATCH (m:Metric {name: row.metric})
    MATCH (c:Concept {name: row.concept})
    MERGE (m)-[r:MEASURES_CONCEPT]->(c)
    SET r.layer = $layer
"""


def relation_query(rel_type, s_label, o_label):
    """Labels and types cannot be query parameters. Both are checked in prepare()."""
    def match(var, label, value):                 # a bank without numbers yet still gets its Company node
        verb = "MERGE" if label == "Company" else "MATCH"
        return f"{verb} ({var}:{label} {{{KEY[label]}: row.{value}}})"
    lines = [(s_label, match("a", s_label, "s")), (o_label, match("b", o_label, "o"))]
    lines.sort(key=lambda x: x[0] == "Company")   # MATCH has to come before MERGE
    return "\n".join(["UNWIND $rows AS row", *(l for _, l in lines),
                      f"MERGE (a)-[r:{rel_type}]->(b)", "SET r += row.props"])


def load(run, data, replace=False):
    """run(query, **parameters) executes one statement."""
    if replace:
        for q in REMOVE:
            run(q, layer=LAYER)

    def batches(query, rows):
        for i in range(0, len(rows), BATCH):
            run(query, rows=rows[i:i + BATCH], layer=LAYER)

    batches(CONCEPTS, data["concepts"])
    batches(HIERARCHY, data["hierarchy"])
    batches(EVIDENCE, data["evidence"])
    batches(MENTIONS, data["mentions"])
    batches(METRICS, data["metrics"])
    for (rel_type, s_label, o_label), rows in data["relations"].items():
        batches(relation_query(rel_type, s_label, o_label), rows)


# --------------------------------------------------
# 3. Main
# --------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--relations", default=str(ONTOLOGY_DIR / "relations_v2"))
    ap.add_argument("--v3", default=str(ONTOLOGY_DIR / "integration_v3"))
    ap.add_argument("--min-support", type=int, default=1, help="sentences needed per relation (counted per bank)")
    ap.add_argument("--replace", action="store_true",
                    help="delete the concepts, evidence and relations loaded by an earlier run of this script first")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    data = prepare(Path(args.relations), Path(args.v3), args.min_support)
    n_edges = sum(len(rows) for rows in data["relations"].values())
    print(f"Concepts: {len(data['concepts'])}\nHierarchy edges: {len(data['hierarchy'])}\n"
          f"Evidence sentences: {len(data['evidence'])}\nEvidence-concept links: {len(data['mentions'])}\n"
          f"Metric-concept links: {len(data['metrics'])}\n"
          f"Relations: {n_edges} in {len({k[0] for k in data['relations']})} types")
    if args.dry_run:
        return

    from dotenv import load_dotenv
    from neo4j import GraphDatabase
    load_dotenv(BASE_DIR / ".env")
    uri, user, password = (os.getenv(k) for k in ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD"))
    if not all([uri, user, password]):
        raise ValueError("Missing Neo4j credentials in .env")

    with GraphDatabase.driver(uri, auth=(user, password)) as driver:
        driver.verify_connectivity()
        with driver.session() as session:
            for q in CONSTRAINTS:
                session.run(q).consume()
            # one transaction: a failure leaves the graph as it was
            session.execute_write(lambda tx: load(lambda q, **p: tx.run(q, **p).consume(), data, args.replace))
            found = session.run("MATCH ()-[r]->() WHERE r.layer = $layer AND r.support IS NOT NULL "
                                "RETURN count(r) AS n", layer=LAYER).single()["n"]
            aligned = session.run("MATCH (:Metric)-[r:MEASURES_CONCEPT]->(:Concept) RETURN count(r) AS n").single()["n"]
    print(f"\nIn Neo4j now: {found} ontology relations, {aligned} metric-concept links")
    if found != n_edges:
        print("   Differs from this run: an earlier load is still there. Use --replace to remove it.")
    if aligned < len(data["metrics"]):
        print("   Some metrics are not in the graph. Run kg_loader.py first, then this script again.")


if __name__ == "__main__":
    main()