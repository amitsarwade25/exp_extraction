"""
Check integration_v4 and write validation_report.json and REPORT.md into the same folder. Changes no other file.

Run from the project root, after integrate_v4:
    python -m scripts.validate_v4
    python -m scripts.validate_v4 --reasoner        # also run the HermiT OWL reasoner (needs Java and owlready2)

Needs rdflib. Optional: pyshacl (RDF shape checks), owlready2 + Java (OWL consistency).
Everything here is an automated check. It shows that the ontology is well formed and traceable, not that it is true.
"""
import re, csv, json, argparse, hashlib, tempfile
from pathlib import Path
from collections import Counter, defaultdict

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ONTOLOGY_DIR = PROJECT_ROOT / "extracted_data" / "ontology"
MODALITIES = {"asserted", "planned", "possible", "obligation", "uncertain"}

SHAPES = """
@prefix sh: <http://www.w3.org/ns/shacl#> . @prefix bk: <http://bankkg.local/onto#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> . @prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix dcterms: <http://purl.org/dc/terms/> .
bk:FactShape a sh:NodeShape ; sh:targetClass bk:FactualStatement ;
  sh:property [ sh:path bk:subjectTerm ; sh:minCount 1 ; sh:maxCount 1 ; sh:nodeKind sh:IRI ] ;
  sh:property [ sh:path bk:relationTerm ; sh:minCount 1 ; sh:maxCount 1 ; sh:class owl:ObjectProperty ] ;
  sh:property [ sh:path bk:objectTerm ; sh:minCount 1 ; sh:maxCount 1 ; sh:nodeKind sh:IRI ] ;
  sh:property [ sh:path bk:reportedBy ; sh:minCount 1 ; sh:maxCount 1 ; sh:class bk:Company ] ;
  sh:property [ sh:path bk:modality ; sh:minCount 1 ; sh:maxCount 1 ; sh:hasValue "asserted" ] ;
  sh:property [ sh:path bk:evidence ; sh:minCount 1 ; sh:class bk:Evidence ] ;
  sh:property [ sh:path bk:sentenceSupport ; sh:minCount 1 ; sh:maxCount 1 ; sh:datatype xsd:integer ; sh:minInclusive 1 ] .
bk:OtherShape a sh:NodeShape ; sh:targetClass bk:NonFactualStatement ;
  sh:property [ sh:path bk:modality ; sh:minCount 1 ; sh:maxCount 1 ; sh:in ("planned" "possible" "obligation" "uncertain") ] ;
  sh:property [ sh:path bk:evidence ; sh:minCount 1 ; sh:class bk:Evidence ] .
bk:EvidenceShape a sh:NodeShape ; sh:targetClass bk:Evidence ;
  sh:property [ sh:path bk:sentenceText ; sh:minCount 1 ; sh:maxCount 1 ; sh:datatype xsd:string ] ;
  sh:property [ sh:path bk:reportedBy ; sh:minCount 1 ; sh:maxCount 1 ; sh:class bk:Company ] ;
  sh:property [ sh:path dcterms:source ; sh:minCount 1 ] ; sh:property [ sh:path dcterms:temporal ; sh:minCount 1 ] .
bk:PropertyShape a sh:NodeShape ; sh:targetClass owl:DatatypeProperty ;
  sh:property [ sh:path <http://www.w3.org/2000/01/rdf-schema#range> ; sh:minCount 1 ; sh:maxCount 1 ] .
"""


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


class Report:
    def __init__(self):
        self.checks = []

    def add(self, area, check, problems, detail="", warning=False):
        problems = list(problems)
        status = "pass" if not problems else "warning" if warning else "FAIL"
        self.checks.append(dict(area=area, check=check, status=status, count=len(problems), examples=[str(p) for p in problems[:8]],
                                detail=detail))

    def info(self, area, check, detail):
        self.checks.append(dict(area=area, check=check, status="info", count=0, examples=[], detail=detail))


def circles(edges):
    """Nodes on a directed circle, by repeatedly removing nodes without parents."""
    parents = defaultdict(set)
    for c, p in edges:
        parents[c].add(p)
    todo = True
    while todo:
        todo = [c for c, ps in parents.items() if not any(p in parents for p in ps)]
        for c in todo:
            del parents[c]
    return sorted(parents)


def validate(v3, v2, v4, reasoner=False):
    R = Report()
    concepts, mapping = read_csv(v4 / "concepts.csv"), read_csv(v4 / "concept_mapping.csv")
    hierarchy, types = read_csv(v4 / "hierarchy.csv"), read_csv(v4 / "relation_types.csv")
    assertions, rows = read_csv(v4 / "assertions.csv"), read_csv(v4 / "relation_evidence.csv")
    kpis, datatypes = read_csv(v4 / "kpi_definitions.csv"), read_csv(v4 / "datatype_properties.csv")
    record = json.loads((v4 / "run_record.json").read_text(encoding="utf-8"))
    evidence = {r["evidence_id"]: r for r in read_csv(v3 / "evidence.csv")}
    v3_terms = {r["term"] for r in read_csv(v3 / "concepts.csv")}
    v2_triples = read_csv(v2 / "relation_triples.csv")
    names = {c["concept"]: c for c in concepts}
    banks = {"SBI", "ICICI", "HDFC"}

    # ---------- inputs ----------
    changed = [k for k, h in record["input_sha256"].items()
               if hashlib.sha256(({"integration_v3": v3, "relations_v2": v2}[k.split("/")[0]] / k.split("/")[1]).read_bytes()).hexdigest() != h]
    R.add("Inputs", "Frozen V3 and V2 files are unchanged since the build", changed)
    stale = [k for k, h in record["output_sha256"].items() if hashlib.sha256((v4 / k).read_bytes()).hexdigest() != h]
    R.add("Inputs", "V4 files are the ones the build wrote", stale)

    # ---------- concepts ----------
    R.add("Concepts", "Every V3 concept has a recorded decision", v3_terms ^ {m["v3_concept"] for m in mapping})
    R.add("Concepts", "Every mapping target exists in V4", [m["v3_concept"] for m in mapping if m["action"] != "noise" and m["v4_concept"] not in names])
    squeezed = defaultdict(list)
    for c in names:
        squeezed[re.sub(r"[^a-z0-9]", "", c)].append(c)
    R.add("Concepts", "No duplicate concepts", [v for v in squeezed.values() if len(v) > 1])
    labels = defaultdict(set)
    for c in concepts:
        for a in filter(None, c["alt_labels"].split("; ")):
            labels[a].add(c["concept"])
    R.add("Concepts", "No alternative label points at two concepts", [(a, sorted(cs)) for a, cs in labels.items() if len(cs) > 1 or a in names])
    R.add("Concepts", "IRIs are unique", [i for i, n in Counter(c["iri"] for c in concepts).items() if n > 1])

    # ---------- hierarchy ----------
    kept = [h for h in hierarchy if h["status"] == "accepted" and h["relation"] in {"subclass", "instanceOf"}]
    edges = {(h["child"], h["parent"]) for h in kept}
    R.add("Hierarchy", "Endpoints exist", [e for e in edges if e[0] not in names or e[1] not in names])
    R.add("Hierarchy", "No circles", circles(edges))
    above = defaultdict(set)
    for c, p in edges:
        above[c].add(p)

    def ancestors(x):
        found, todo = set(), list(above[x])
        while todo:
            q = todo.pop()
            if q not in found:
                found.add(q)
                todo += above[q]
        return found
    R.add("Hierarchy", "No redundant edges", [(c, p) for c, p in edges if any(p in ancestors(q) for q in above[c] - {p})])
    R.add("Hierarchy", "Instances are never parents", [e for e in edges if names[e[1]]["kind"] == "instance"])
    R.add("Hierarchy", "Edge type fits class or instance", [(h["child"], h["relation"]) for h in kept
                                                           if (names[h["child"]]["kind"] == "instance") != (h["relation"] == "instanceOf")])
    exclusive = [{"Metric", "Entity"}, {"Metric", "Regulator"}, {"Metric", "Report"}, {"Metric", "Scheme"}, {"Report", "Entity"}, {"Metric", "Company"}]
    R.add("Hierarchy", "No concept sits under a conflicting upper class",
          [(c, names[c]["upper_class"], a, names[a]["upper_class"]) for c in names for a in ancestors(c)
           if {names[c]["upper_class"], names[a]["upper_class"]} in exclusive])
    R.add("Hierarchy", "Every V3 isA and partOf row has a decision",
          [] if len([r for r in read_csv(v3 / "relations.csv") if r["predicate"] in {"isA", "partOf"}])
          == sum(h["method"] != "restored" for h in hierarchy) else ["row counts differ"])

    # ---------- relations and provenance ----------
    accepted_types = {t["relation"] for t in types if t["status"] == "accepted"}
    live = [a for a in assertions if a["status"] != "excluded"]
    R.add("Relations", "Subject and object exist", [a["assertion_id"] for a in live for t in (a["subject"], a["object"]) if t not in names and t not in banks])
    R.add("Relations", "'reporting bank' never appears in an assertion", [a["assertion_id"] for a in live if "reporting bank" in (a["subject"], a["object"])])
    R.add("Relations", "Accepted assertions use accepted relation names", [a["relation"] for a in assertions if a["status"] == "accepted" and a["relation"] not in accepted_types])
    R.add("Relations", "Assertion ids are unique", [i for i, n in Counter(a["assertion_id"] for a in assertions).items() if n > 1])
    v2_pairs = {(r["subject"], r["relation"], r["object"], e) for r in v2_triples for e in r["evidence_ids"].split(";")}
    v4_pairs = {(r["v2_subject"], r["relation"], r["v2_object"], r["evidence_id"]) for r in rows}
    R.add("Provenance", "Every V2 triple-sentence pair is still traceable", v2_pairs ^ v4_pairs, f"{len(v2_pairs)} pairs")
    R.add("Provenance", "Every evidence id exists", {r["evidence_id"] for r in rows} - set(evidence))
    R.add("Provenance", "The bank of an assertion is the bank of its sentence", [r["assertion_id"] for r in rows if evidence[r["evidence_id"]]["company"] != r["bank"]])
    by_assertion = defaultdict(list)
    for r in rows:
        by_assertion[r["assertion_id"]].append(r)
    R.add("Provenance", "Support equals the number of distinct sentences", [
        a["assertion_id"] for a in assertions if int(a["support"]) != len({r["evidence_id"] for r in by_assertion[a["assertion_id"]]})])
    for field in ("bank", "fiscal_year", "source_file", "sentence"):
        R.add("Provenance", f"Every row has a {field}", [r["evidence_id"] for r in rows if not r[field]])
    R.add("Provenance", "Every row has a section", {r["evidence_id"] for r in rows if not r["section"]}, warning=True)
    R.add("Modality", "Only known values", {r["modality"] for r in rows} - MODALITIES)
    R.add("Modality", "One modality per assertion", [k for k, v in by_assertion.items() if len({r["modality"] for r in v}) > 1])
    R.add("Modality", "Nothing V2 called planned became factual without aspect wording ('continue to', 'help')", [
        r["sentence"][:120] for r in rows if r["v2_modality"] == "planned" and r["modality"] == "asserted"
        and not re.search(r"\b(continu|help|start|beg[iau]n|keep|kept|serv|manag|proceed|remain|use|go|went|goes|came|come|ceas|going)", r["sentence"], re.I)], warning=True)

    # ---------- domain, range, datatypes ----------
    upper = {"Concept", "Metric", "Entity", "Regulator", "Scheme", "Company", "Report"}
    R.add("Properties", "Observed domain and range use manual upper classes only", [
        t["relation"] for t in types for f in ("observed_domain", "observed_range") for c in filter(None, t[f].split(";")) if c not in upper])
    R.add("Properties", "Accepted relations have an observed domain and range", [t["relation"] for t in types if t["status"] == "accepted" and not (t["observed_domain"] and t["observed_range"])])
    R.add("Properties", "Datatypes are XSD types", [d["property"] for d in datatypes if d["datatype"] not in {"xsd:decimal", "xsd:integer", "xsd:string", "xsd:boolean"}])
    data = PROJECT_ROOT / "extracted_data" / "extracted_all.csv"
    if data.exists():
        observations = read_csv(data)
        known = {k["metric"]: k for k in kpis}
        R.add("Observations", "Every observed field has a KPI definition", {o["field"] for o in observations} - set(known), warning=True)
        out = []
        for o in observations:
            k = known.get(o["field"])
            try:
                value = float(o["value"])
            except (TypeError, ValueError):
                continue
            if k and k["plausible_low"] != "" and not float(k["plausible_low"]) <= value <= float(k["plausible_high"]):
                out.append((o["company"], o["fiscal_year"], o["field"], value))
        R.add("Observations", "Values are inside the KPI dictionary's plausible range", out, warning=True)
        R.add("Observations", "Every observation has a source file", [(o["company"], o["fiscal_year"], o["field"]) for o in observations if not o.get("source_file")], warning=True)
    else:
        R.info("Observations", "Quantitative data", "extracted_all.csv not found: datatype properties come from field names in the code, values were not checked")
    R.add("KPIs", "Every KPI is linked to a concept", [k["metric"] for k in kpis if not k["concept"]],
          "missing because the KPI is rare or absent in the report text", warning=True)

    # ---------- RDF ----------
    from rdflib import Graph, Namespace, RDF, RDFS, OWL, URIRef
    BK = Namespace("http://bankkg.local/onto#")
    graphs = {f: Graph().parse(str(v4 / f), format="turtle") for f in ("ontology_v4.ttl", "facts_v4.ttl", "statements_v4.ttl")}
    schema, everything = graphs["ontology_v4.ttl"], Graph()
    for g in graphs.values():
        for t in g:
            everything.add(t)
    R.info("RDF", "Files parse", ", ".join(f"{k}: {len(g)} triples" for k, g in graphs.items()))
    declared = set(everything.subjects(RDF.type, None))
    used = {x for s, p, o in everything for x in (s, p, o) if isinstance(x, URIRef) and "bankkg.local" in x}
    ontologies = set(everything.subjects(RDF.type, OWL.Ontology))
    R.add("RDF", "No undeclared bank IRIs", used - declared - ontologies)
    R.add("RDF", "Nothing is both a class and a named individual", set(everything.subjects(RDF.type, OWL.Class)) & set(everything.subjects(RDF.type, OWL.NamedIndividual)))
    kinds = [set(everything.subjects(RDF.type, k)) for k in (OWL.ObjectProperty, OWL.DatatypeProperty, OWL.AnnotationProperty)]
    R.add("RDF", "Every property has one kind", (kinds[0] & kinds[1]) | (kinds[0] & kinds[2]) | (kinds[1] & kinds[2]))
    R.add("RDF", "Facts are not in the schema file", list(schema.subjects(RDF.type, BK.FactualStatement)) + list(schema.subjects(RDF.type, BK.NonFactualStatement)))
    R.add("RDF", "The fact file holds only facts", list(graphs["facts_v4.ttl"].subjects(RDF.type, BK.NonFactualStatement)))
    learned = [p for p in schema.subjects(RDF.type, OWL.ObjectProperty) if "relation#" in p]
    R.add("RDF", "Learned relations carry no formal rdfs:domain or rdfs:range", [p for p in learned if (p, RDFS.domain, None) in schema or (p, RDFS.range, None) in schema])
    try:
        from pyshacl import validate as shacl
        ok, _, text = shacl(everything, shacl_graph=Graph().parse(data=SHAPES, format="turtle"), advanced=False)
        R.add("RDF", "SHACL shapes for facts, statements, evidence and datatype properties", [] if ok else [text[:600]])
    except ImportError:
        R.info("RDF", "SHACL shapes", "skipped: pip install pyshacl")
    if reasoner:
        R_reason(R, everything)
    else:
        R.info("OWL", "HermiT reasoner", "not run (use --reasoner)")
    return R.checks, record


def R_reason(R, graph):
    try:
        import owlready2
        world = owlready2.World()
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "all.nt"
            from rdflib import Graph, OWL
            local = Graph()                              # without owl:imports: everything is already in this one graph
            for t in graph:
                if t[1] != OWL.imports:
                    local.add(t)
            local.serialize(str(f), format="nt", encoding="utf-8")
            onto = world.get_ontology(f.as_uri()).load()
            with onto:
                owlready2.sync_reasoner(world, debug=0)
        bad = [str(c) for c in world.inconsistent_classes()]
        R.add("OWL", "HermiT: consistent, no unsatisfiable class", bad)
    except ImportError:
        R.info("OWL", "HermiT reasoner", "skipped: pip install owlready2 (Java needed)")
    except Exception as e:
        R.add("OWL", "HermiT reasoner", [f"{type(e).__name__}: {str(e)[:300]}"])


def percent(n, total):
    return f"{n:,} ({n / total:.1%})" if total else str(n)


def write_report(v4, checks, record):
    s, st = record["summary"], record["settings"]
    c3, c4, n3, n4 = s["class_distribution_v3"], s["class_distribution_v4"], s["v3_concepts"], s["v4_concepts"]
    m, accepted = s["accepted_by_modality"], s["assertions_by_status"].get("accepted", 0)
    count = Counter(c["status"] for c in checks)
    lines = ["# Ontology integration_v4: report", "",
             "Generated by `validate_v4.py`. All numbers are automated counts. **They measure structure and traceability, not "
             "accuracy.** Accuracy needs labels from a person.", "",
             "## V3 / Relations V2 compared with V4", "", "| Measure | V3 / V2 | V4 |", "|---|---:|---:|",
             f"| Concepts | {n3:,} | {n4:,} |", f"| – removed as noise | – | {s['noise']} |", f"| – merged into another concept | – | {s['merged']} |",
             f"| – classes / named instances | {n3:,} / 0 | {s['classes']} / {s['instances']} |"]
    for k in ("Concept", "Metric", "Entity", "Regulator", "Scheme", "Report", "Company"):
        lines.append(f"| Upper class `{k}` | {percent(c3.get(k, 0), n3)} | {percent(c4.get(k, 0), n4)} |")
    lines += [f"| isA rows / accepted subclass edges | {s['v3_isa_rows']} | {s['subclass_edges']} |",
              f"| instanceOf / partOf / memberOf edges | 0 / – / 0 | {s['instance_edges']} / {s['part_edges']} / {s['member_edges']} |",
              f"| Circles resolved / redundant edges removed | – | {s['cycles_resolved']} / {s['redundant_removed']} |",
              f"| Accepted relation names | {s['relation_names_accepted']} | {s['relation_names_accepted']} |",
              f"| Accepted triples, all modalities | {s['v2_accepted_triples']:,} | – |",
              f"| Factual triples / per-bank assertions | – | {s['factual_triples']:,} / {s['factual_assertions']:,} |",
              f"| – supported by one sentence | – | {s['factual_single_sentence']:,} |",
              f"| Relations whose range is only `Concept` | {s['range_only_concept_v2']} | {s['range_only_concept_v4']} |",
              f"| Relations mainly `Concept -> Concept` | {s['concept_concept_signature_v2']} | {s['concept_concept_signature_v4']} |",
              f"| Datatype properties | 0 | {s['datatype_properties']} |", f"| KPIs linked to a concept | {s['kpis_mapped']} | {s['kpis_mapped']} of {s['kpis']} |", "",
              "## Modality of accepted per-bank assertions", "", "| Modality | Assertions | Stored in |", "|---|---:|---|"]
    for k in ("asserted", "planned", "possible", "obligation", "uncertain"):
        lines.append(f"| {k} | {percent(m.get(k, 0), accepted)} | {'facts_v4.ttl' if k == 'asserted' else 'statements_v4.ttl'} |")
    lines += ["", f"Compared with V2, {s['modality_changed_from_v2']} sentence-level rows changed from planned to factual, for wording such as "
              "\"continues to invest\". None changed the other way.", "", "## Validation", "",
              f"{count['pass']} checks passed, {count['FAIL']} failed, {count['warning']} warnings.", "", "| Area | Check | Result | Details |", "|---|---|---|---|"]
    for c in checks:
        d = c["detail"] or ("; ".join(c["examples"][:3]) if c["count"] else "")
        number = f" ({c['count']})" if c["count"] else ""
        lines.append(f"| {c['area']} | {c['check']} | {c['status']}{number} | {d.replace('|', '/')[:170]} |")
    lines += ["", "## Method", "",
              "1. **Cleaning.** Noise: function-word fragments, adverbs, measure nouns, units after \"per\", verbs parsed as nouns, nouns used mainly in fixed "
              "phrases. Merged: dominant abbreviation expansions, plurals, \"the Bank's X\", exact WordNet synonyms. Terms of art with a defined abbreviation are protected.",
              "2. **Classes.** Your manual classes only. Evidence: your V3 word rules applied to the head word, WordNet senses, name labels, values in the text. "
              "Confidence is `high` (two signals), `medium` (one), `low` (word rule only), `uncertain` (conflict) or `unclassified`.",
              "3. **Hierarchy.** A head-word edge is kept unless it breaks a rule. \"Such as/including\" counts as subclass only when WordNet or a second "
              "text pattern agrees. The rest stays in `hierarchy.csv` as `uncertain`.",
              "4. **Relations.** Names come from V2 unchanged. Assertions are grouped by subject, relation, object, bank **and modality**, so one bank or "
              "sentence cannot change another's modality.",
              "5. **Domain and range.** Written as `schema:domainIncludes/rangeIncludes`: what was observed, not a rule a reasoner would apply.",
              "", "## Rules and thresholds set by hand", "", "| Setting | Value |", "|---|---|", *[f"| `{k}` | {v} |" for k, v in st.items()],
              "| V3 rules reused | metric, organisation, regulator and scheme words, `HEAD_BLOCK`, seed words, upper classes |",
              "| English word lists | aspect, intention and obligation verbs, modal verbs, measure nouns (in `run_record.json`) |",
              "| Bank names | State Bank of India, ICICI Bank, HDFC Bank |",
              "", "## Files", "", "| File | Content |", "|---|---|",
              "| `ontology_v4.ttl` | Schema: classes, hierarchy, relations, datatype properties, KPI definitions |",
              "| `facts_v4.ttl` | Factual statements with bank and evidence |", "| `statements_v4.ttl` | Planned, possible, required and unclear statements |",
              "| `ontology_v4.json` | The schema as JSON |", "| `concepts.csv`, `concept_mapping.csv` | V4 concepts; the decision for every V3 concept |",
              "| `hierarchy.csv` | The decision for every V3 isA and partOf row |", "| `relation_types.csv`, `assertions.csv`, `relation_evidence.csv` | Names; per-bank assertions; one row per sentence |",
              "| `datatype_properties.csv`, `kpi_definitions.csv`, `quantity_mentions.csv` | Properties; KPIs; values found in sentences (not verified observations) |",
              "| `evidence_concepts.csv`, `skipped_auditor_sentences.csv` | Concept mentions; auditor text left out |", "| `run_record.json`, `validation_report.json` | Settings, versions, hashes; check results |", "",
              f"Build time {record['seconds']['total']:.0f} s on CPU. No LLM, no GPU."]
    (v4 / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--v3", default=str(ONTOLOGY_DIR / "integration_v3"))
    ap.add_argument("--v2", default=str(ONTOLOGY_DIR / "relations_v2"))
    ap.add_argument("--v4", default=str(ONTOLOGY_DIR / "integration_v4"))
    ap.add_argument("--reasoner", action="store_true", help="run HermiT through owlready2 (needs Java)")
    args = ap.parse_args()
    v4 = Path(args.v4)
    checks, record = validate(Path(args.v3), Path(args.v2), v4, args.reasoner)
    (v4 / "validation_report.json").write_text(json.dumps(checks, indent=2, ensure_ascii=False), encoding="utf-8")
    write_report(v4, checks, record)
    for c in checks:
        print(f"{c['status']:>7}  {c['area']:<13} {c['check']}" + (f"  [{c['count']}] {c['examples'][:3]}" if c["count"] else ""))
    failed = sum(c["status"] == "FAIL" for c in checks)
    print(f"\n{sum(c['status'] == 'pass' for c in checks)} passed, {failed} failed, {sum(c['status'] == 'warning' for c in checks)} warnings. "
          f"Report: {v4 / 'REPORT.md'}")
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()