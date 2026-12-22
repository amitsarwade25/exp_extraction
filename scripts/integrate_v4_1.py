"""
Build integration_v4_1 = integration_v4 + five manual upper classes + two general filters. Deterministic, no LLM.
Never writes to integration_v3, relations_v2 or integration_v4.

Run from the project root:
    python -m scripts.integrate_v4_1
    python -m scripts.validate_v4_1

Reuses the functions of integrate_v4.py unchanged, so every difference between V4 and V4.1 comes from this file and from
rules_v4_1.py, where all new manual definitions, word lists and thresholds are.

What is different from V4
    classes     Policy, Process, Risk, Product, Event. A concept is placed by its head noun, WordNet, "such as" lists and how
                sentences use it. Conflicting or thin evidence stays "Concept / uncertain".
    filters     "we" in an outside auditor's report is not the bank; questions and instructions of a form state nothing.
                Filtered relations keep status "excluded", their sentence and the reason (excluded_assertions.csv).
What is the same
    V3 concepts, V2 relation names, cleaning, merging, modality, KPI links, datatype properties.
"""
import re, json, time, argparse, platform
from pathlib import Path
from collections import Counter, defaultdict

from scripts import integrate_v4 as v4, rules_v4_1 as rules
from scripts.integrate_v4 import (
    ONTOLOGY_DIR, SETTINGS, ASPECT_VERBS, INTENT_VERBS, OBLIGATION_VERBS, NAME_LABELS, ABSTRACT_FIELDS, BANK_CODES, BANK_NAMES, BK_NS,
    PREPOSITIONS, PROTECTED, ANCESTORS, PLACES, Lexicon, ParsedOnce, read_csv, write_csv, sha, short_id, parse, rerun_v2, check_v2, observe,
    abbreviation_expansions, clean_concepts, head_of, singular, kpi_labels, own_class, compatible, refine_hierarchy, restore_parent,
    datatype_properties, kpi_definitions, suggest_kpi_links, v3_ids)

ANCESTORS.update({k: set() for k in rules.UPPER_CLASSES_NEW})       # in memory only: the new classes sit directly under Concept
V4_1_IRI = "http://bankkg.local/onto/v4.1"


def observe_context(evidence, docs, ol, v3, terms):
    """V3 concept -> Counter of what it depends on in each sentence. Same term matching as V4's observe()."""
    aliases = {r["alternative_label"]: r["canonical_concept"] for r in read_csv(v3 / "concept_merges.csv")}
    abbreviations = defaultdict(dict)
    for r in read_csv(v3 / "abbreviations.csv"):
        if r["status"] == "accepted":
            abbreviations[r["bank"]][r["abbreviation"].lower()] = r["canonical_concept"]
    context = defaultdict(Counter)
    for meta in evidence:
        ol._SELF = ol.SELF_BY_COMPANY.get(meta["company"], ol.SELF_TERMS)
        ol._ACTIVE_ABBREVIATIONS = abbreviations.get(meta["company"], {})
        for ch in docs[meta["normalized_text"]].noun_chunks:
            term = ol.norm_chunk(ch)
            term = aliases.get(term, term) if term else None
            if term in terms:
                g = rules.governor(ch.root)
                if g:
                    context[term][g] += 1
    return context


def with_new_classes(term, old, decision, new_classes, context, listed, lex):
    """V4's own class if it has one, otherwise one of the five new classes, 'uncertain' or nothing."""
    if decision["action"] == "noise" or decision["action"] == "instance" and decision["target"] in PLACES | {"PERSON"}:
        return old
    if term.capitalize() in rules.UPPER_CLASSES_NEW:
        return term.capitalize(), "high", "the learned concept is the manual class itself"
    if old[0] and old[1] != "low" or not lex.compositional(term):
        return old
    new = new_classes.decide(term, context, listed)
    if old[0]:                                             # V4 had only a word rule: sentences that say otherwise make it uncertain
        if new[1] == "uncertain" and new[2].startswith("possible") and "head noun" not in new[2]:
            return "", "uncertain", f"{old[0]} by word rule only, but {new[2]}"
        return old
    return new if new[0] or new[1] and old[1] != "uncertain" else old


def bank_by_name(ro, v3, out, docs, model):
    """V2 relations that exist without reading 'we' as the bank (V2's own no_we option): (subject, relation, object, sentence)."""
    import spacy
    args = argparse.Namespace(model=model, no_we=True, keep_auditor=False, out=str(out), min_support=3)
    original = spacy.load
    spacy.load = lambda *a, **k: ParsedOnce(docs)
    try:
        rels, participles, *_ = ro.extract(v3, args)
    finally:
        spacy.load = original
    return {(r["s"], ro.camel(ro.label_for(key, participles)), r["o"], e) for key, rows in rels.items() for r in rows for e in r["evidence"]}


def export(out, data):
    """V4's RDF export under V4.1 names, plus the definitions of the new classes."""
    from rdflib import Graph, Literal, Namespace, RDF, OWL, URIRef
    from rdflib.namespace import SKOS
    original = v4.V4_IRI
    v4.V4_IRI = V4_1_IRI
    try:
        counts = v4.export_rdf(out, data)
    finally:
        v4.V4_IRI = original
    renamed = {}
    for old in counts:
        new = old.replace("_v4.ttl", "_v4_1.ttl")
        text = (out / old).read_text(encoding="utf-8").replace("facts_v4.ttl", "facts_v4_1.ttl").replace('"integration_v4"', '"integration_v4_1"')
        (out / old).unlink()
        with open(out / new, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        renamed[new] = counts[old]
    g, BK = Graph().parse(str(out / "ontology_v4_1.ttl"), format="turtle"), Namespace(BK_NS)
    for name, definition in rules.UPPER_CLASSES_NEW.items():
        g.add((BK[name], SKOS.definition, Literal(definition, lang="en")))
        g.add((BK[name], BK.origin, Literal("manual: new in V4.1")))
        g.remove((BK[name], BK.origin, Literal("manual")))
    g.add((URIRef(V4_1_IRI), OWL.priorVersion, URIRef(original)))
    g.add((URIRef(original), RDF.type, OWL.Ontology))
    g.serialize(str(out / "ontology_v4_1.ttl"), format="turtle")
    renamed["ontology_v4_1.ttl"] = len(g)
    return renamed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--v3", default=str(ONTOLOGY_DIR / "integration_v3"))
    ap.add_argument("--v2", default=str(ONTOLOGY_DIR / "relations_v2"))
    ap.add_argument("--v4", default=str(ONTOLOGY_DIR / "integration_v4"), help="frozen V4 baseline: only its hashes are read")
    ap.add_argument("--out", default=str(ONTOLOGY_DIR / "integration_v4_1"))
    ap.add_argument("--model", default="en_core_web_lg", help="must be the model used for relations_v2")
    args = ap.parse_args()
    v3, v2, base, out = (Path(p).resolve() for p in (args.v3, args.v2, args.v4, args.out))
    if any(out == f or f in out.parents for f in (v3, v2, base)):
        raise SystemExit("--out must be outside the frozen V3, V2 and V4 folders")
    inputs = {f"{d.name}/{f}": d / f for d, names in (
        (v3, ("concepts.csv", "relations.csv", "evidence.csv", "evidence_concepts.csv", "concept_merges.csv",
              "abbreviations.csv", "metric_concept_mapping.csv")),
        (v2, ("relation_types.csv", "relation_triples.csv", "relation_merges.csv"))) for f in names}
    missing = [k for k, p in inputs.items() if not p.exists()]
    if missing:
        raise SystemExit("Missing input files: " + ", ".join(missing))
    out.mkdir(parents=True, exist_ok=True)
    before = {k: sha(p) for k, p in inputs.items()}
    baseline = {p.name: sha(p) for p in sorted(base.glob("*")) if p.is_file()} if base.exists() else {}
    started, timing = time.time(), {}

    from nltk.corpus import stopwords
    from wordfreq import zipf_frequency
    from scripts import ontology_learn as ol, relation_ontology as ro

    concept_rows = read_csv(inputs["integration_v3/concepts.csv"])
    relation_rows = read_csv(inputs["integration_v3/relations.csv"])
    evidence = read_csv(inputs["integration_v3/evidence.csv"])
    triples = read_csv(inputs["relations_v2/relation_triples.csv"])
    v2_types = {t["relation"]: t for t in read_csv(inputs["relations_v2/relation_types.csv"])}
    by_id = {r["evidence_id"]: r for r in evidence}
    terms = {r["term"]: r for r in concept_rows}

    print("1 parse")
    docs = parse(evidence, args.model)
    timing["parse"] = time.time() - started
    coarse, fine, lexicon, self_name = rerun_v2(ro, v3, out, docs, args.model)   # V4's own check that V2 is reproduced
    check_v2(coarse, triples)
    print(f"   Relations V2 reproduced exactly: {len(triples)} triples")
    timing["v2_modality"] = time.time() - started - sum(timing.values())

    print("2 clean")
    lex = Lexicon(lexicon.wn)
    fixed = ro.fixed_prepositions(docs.values())
    abbreviation_rows = read_csv(inputs["integration_v3/abbreviations.csv"])
    PROTECTED.update(r["canonical_concept"] for r in abbreviation_rows
                     if r["status"] != "rejected" and r["canonical_concept"] in terms)
    lex.expansions = {k: v[0] for k, v in abbreviation_expansions(abbreviation_rows, lex.wn).items()}
    seen, quantities = observe(evidence, docs, ol, ro, v3, terms, fixed, lexicon)
    context = observe_context(evidence, docs, ol, v3, terms)
    decision, expansions = clean_concepts(concept_rows, seen, abbreviation_rows,
                                          lex, lexicon, ro, set(stopwords.words("english")), self_name, ol.REGULATOR_WORDS)

    def final(t):
        return decision[t]["target"] if decision[t]["action"] == "merge" else t

    for t, d in decision.items():                          # evidence of merged concepts moves to the kept concept
        if d["action"] == "merge":
            a, b = seen[d["target"]], seen[t]
            a["n"] += b["n"]
            for k in ("capital", "plural", "indefinite", "fixed", "per", "possessive", "verb_surface"):
                a[k] += b[k]
            a["labels"].update(b["labels"])
            a["sentences"] |= b["sentences"]
            a["valued"] |= b["valued"]
            context[d["target"]].update(context[t])
    kept = {t for t, d in decision.items() if d["action"] in {"keep", "instance"}}

    print("3 classes from each concept's own evidence")
    metrics, derived = kpi_labels()
    kpi_terms = {final(singular(v, lex.wn)) if singular(v, lex.wn) in terms else singular(v, lex.wn)
                 for m in metrics.values() for v in m["variants"]}
    kpi_terms |= {singular(name.replace("_", " "), lex.wn) for name in derived}
    kpi_terms |= {final(m["concept"]) for m in read_csv(inputs["integration_v3/metric_concept_mapping.csv"])}
    own = {t: own_class(t, seen[t], lex, ol, kpi_terms, d["target"] if d["action"] == "instance" else "")
           for t, d in decision.items()}
    own[self_name] = ("Company", "high", "the reporting bank")
    own_v4 = dict(own)
    listed = defaultdict(set)                              # "risks such as X": X is listed under risk
    for r in relation_rows:
        if r["method"] == "hearst":
            listed[final(r["subject"])].add(head_of(final(r["object"])))
    new_classes = rules.NewClasses(lex.wn, head_of, lex.expansions)
    own = {t: with_new_classes(t, own_v4[t], decision[t], new_classes, context[t], listed[t], lex) for t in decision}
    print("4 hierarchy")
    head_block = set(getattr(ol, "HEAD_BLOCK", {"share"}))
    seeds = ol.METRIC_WORDS | ol.ORG_WORDS | ol.REGULATOR_WORDS | ol.SCHEME_WORDS | set(getattr(ol, "BASE_SEEDS", ()))
    generic = {t for t in kept if len(t.split()) == 1 and not own_v4[t][0] and own_v4[t][1] != "uncertain" and t not in seeds
               and zipf_frequency(t, "en") >= SETTINGS["generic_zipf"] and lex.field(t) in ABSTRACT_FIELDS}
    # a low-confidence new class is no reason to reject an edge
    firm = {t: o if o[0] not in rules.UPPER_CLASSES_NEW or o[1] in {"high", "medium"} else ("", "", "") for t, o in own.items()}
    hierarchy, parents, hierarchy_stats = refine_hierarchy(relation_rows, decision, firm, seen, lex, head_block, generic)
    restored = 0
    lost = {r["child"]: r for r in hierarchy if r["method"] == "subsumption" and r["status"] in {"rejected", "uncertain"}}
    for t in sorted(kept):
        if t in lost and "'non X'" not in lost[t]["reason"] and "endpoint is noise" not in lost[t]["reason"] and "parent is a single" not in lost[t]["reason"]:
            continue                                       # rejected for its meaning: do not put it back
        p = restore_parent(t, kept, parents, decision, head_block)
        if p and decision[p]["action"] == "keep" and compatible(firm[t][0], firm[p][0]) and t != self_name:
            parents[t] = [p]
            restored += 1
            hierarchy.append(dict(child=t, parent=p, relation="instanceOf" if decision[t]["action"] == "instance" else "subclass",
                                  status="accepted", reason="next head-word parent still in the ontology", method="restored",
                                  support=1, v3_child=t, v3_parent="", example=""))
    # 'market value of equity' -> 'market value'
    for t in sorted(kept):
        words = t.split()
        cut = next((i for i, w in enumerate(words) if w in PREPOSITIONS and i), None)
        if cut and t not in parents and t not in PROTECTED and head_of(t) != words[-1]:
            p = " ".join(words[:cut])
            if p in kept and p != t and compatible(firm[t][0], firm[p][0]):
                parents[t] = [p]
                restored += 1
                hierarchy.append(dict(child=t, parent=p, relation="subclass", status="accepted", method="restored", support=1,
                                      reason="head phrase before the preposition", v3_child=t, v3_parent="", example=""))

    print("5 classify")

    def classify(t, path=()):
        c, conf, why = own[t]
        if c in rules.UPPER_CLASSES_NEW and conf == "low":
            for p in parents.get(t, []):
                pc = classify(p, path + (t,))[0] if p not in path else "Concept"
                if pc != "Concept" and not compatible(c, pc):
                    return "Concept", "uncertain", f"{c} ({why}), but its parent '{p}' is {pc}"
        if c:
            return c, conf, why
        found = [(classify(p, path + (t,)), p) for p in parents.get(t, []) if p not in path]
        classes = {f[0][0] for f in found if f[0][0] != "Concept"}
        if conf == "uncertain" and len(classes) == 1 and why.startswith(f"possible {next(iter(classes))}:"):
            p = next(p for f, p in found if f[0] != "Concept")
            return next(iter(classes)), "low", f"{why.split(': ', 1)[1].removesuffix(' only')}, and the same class as its parent '{p}'"
        if len(classes) == 1 and conf != "uncertain":
            (pc, pconf, pwhy), p = next(f for f in found if f[0][0] != "Concept")
            if pc == "Metric" and "given a value with a unit" in pwhy and not seen[t]["valued"]:
                return "Concept", "unclassified", f"parent '{p}' is a metric only through its own values"
            weaker = "low" if pc in rules.UPPER_CLASSES_NEW else pconf          # a new class passes on one step less confidence
            return pc, "medium" if pconf == "high" else weaker, f"inherited from '{p}'"
        if len(classes) > 1:
            return "Concept", "uncertain", "parents have different classes: " + ", ".join(sorted(classes))
        return "Concept", conf or "unclassified", why or "no evidence for a more specific manual class"

    v3_direct = {r["term"]: r["upper_class"] for r in concept_rows}
    v3_parents = {r["term"]: [p.strip() for p in r["parent"].split(";") if p.strip()] for r in concept_rows}

    def v3_class(t, path=()):
        if v3_direct[t]:
            return v3_direct[t]
        return next((v3_class(p, path + (t,)) for p in v3_parents[t] if p not in path), "Concept")

    alt = defaultdict(set)
    for r in read_csv(inputs["integration_v3/concept_merges.csv"]):
        if r["canonical_concept"] in terms:
            alt[final(r["canonical_concept"])].add(r["alternative_label"])
    for t, d in decision.items():
        if d["action"] == "merge":
            alt[d["target"]].add(t)
    for short, (long, share, _) in expansions.items():
        if long in terms and share >= SETTINGS["abbreviation_share"]:
            alt[final(long)].add(short.upper())
        if short in kept and share < SETTINGS["abbreviation_share"]:
            decision[short]["reason"] = f"ambiguous abbreviation, best expansion '{long}' has only {share:.0%}: not merged"

    concepts = []
    for t in sorted(kept):
        c, conf, why = classify(t)
        ps = parents.get(t, [])
        inherited = any(classify(p)[0] == c or c in ANCESTORS.get(classify(p)[0], set()) for p in ps)
        concepts.append(dict(
            concept=t, kind="instance" if decision[t]["action"] == "instance" else "class", upper_class=c,
            class_confidence=conf, class_evidence=why, v3_class=v3_class(t), semantic_field=lex.field(t),
            generic="1" if t in generic else "", parents="; ".join(ps), alt_labels="; ".join(sorted(alt[t] - {t})),
            freq=sum(int(terms[x]["freq"]) for x, d in decision.items() if x == t or d["action"] == "merge" and d["target"] == t),
            valued_sentences=len(seen[t]["valued"]), banks=terms[t]["banks"], needs_class_link=not ps or not inherited,
            note=decision[t]["reason"]))
    class_of = {c["concept"]: c for c in concepts}
    for c in concepts:
        c["own_v4_class"] = own_v4[c["concept"]][0]

    mapping = [dict(v3_concept=t, action=d["action"], v4_concept="" if d["action"] == "noise" else final(t),
                    reason=d["reason"], v3_freq=terms[t]["freq"], v3_banks=terms[t]["banks"])
               for t, d in sorted(decision.items())]

    print("6 filters and relations")
    auditor = rules.auditor_sentences(evidence, ro.AUDITOR_VOICE)
    form, near_misses = rules.form_sentences(evidence, docs)
    named = bank_by_name(ro, v3, out, docs, args.model)
    rel_evidence, grouped, excluded = [], defaultdict(list), []
    for r in triples:
        for e, mod in fine[(r["subject"], r["relation"], r["object"])].items():
            meta, bank = by_id[e], by_id[e]["company"]

            def place(t):
                if t == self_name:
                    return bank
                f = final(t)
                return BANK_CODES.get(f, f) if decision[t]["action"] != "noise" else ""
            s, o = place(r["subject"]), place(r["object"])
            status = v2_types[r["relation"]]["status"]
            reason = "" if status == "accepted" else "relation name is only a candidate in V2"
            if not s or not o:
                status, reason = "excluded", f"noise concept: {r['subject'] if not s else r['object']}"
            elif s == o:
                status, reason = "excluded", "subject and object are now the same"
            rule = ""
            if e in form:
                rule = "form prompt"
                why = form[e]
            elif e in auditor and self_name in (r["subject"], r["object"]) and (r["subject"], r["relation"], r["object"], e) not in named:
                rule = "auditor speaking"
                why = auditor[e]
            if rule:
                before_rule, status, reason = status, "excluded", f"{rule}: {why}"
            v4_id = short_id(s or r["subject"], r["relation"], o or r["object"], bank, mod)
            # an excluded sentence gets its own assertion, so the same relation keeps its other sentences
            row = dict(assertion_id=short_id(v4_id, rule) if rule else v4_id, status=status,
                       reason=reason, subject=s, relation=r["relation"], object=o, bank=bank, modality=mod,
                       v2_modality=coarse[(r["subject"], r["relation"], r["object"])][e], v2_subject=r["subject"],
                       v2_object=r["object"], evidence_id=e, fiscal_year=meta["report_year"], source_file=meta["source_file"],
                       section=meta["section"], sentence=meta["text"])
            rel_evidence.append(row)
            if rule:
                excluded.append(dict(rule=rule, why=why, v4_status=before_rule, v4_assertion_id=v4_id, **row))
            grouped[row["assertion_id"]].append(row)

    def kind(t):
        return "Company" if t in BANK_NAMES else class_of[t]["upper_class"]

    assertions = []
    for aid, rows in grouped.items():
        a = rows[0]
        ids_ = sorted({r["evidence_id"] for r in rows})
        flags = []
        if a["status"] != "excluded":
            if len(ids_) == 1:
                flags.append("single sentence")
            if any(t not in BANK_NAMES and class_of[t]["generic"] for t in (a["subject"], a["object"])):
                flags.append("generic concept")
            if a["modality"] == "uncertain":
                flags.append("modality unclear")
        assertions.append(dict(
            assertion_id=aid, status=a["status"], reason=a["reason"], subject=a["subject"] or a["v2_subject"], relation=a["relation"],
            object=a["object"] or a["v2_object"], bank=a["bank"], modality=a["modality"], support=len(ids_), flags="; ".join(flags),
            subject_class=kind(a["subject"]) if a["subject"] else "", object_class=kind(a["object"]) if a["object"] else "",
            v2_triples="; ".join(sorted({f"{r['v2_subject']} | {r['relation']} | {r['v2_object']}" for r in rows})),
            evidence_ids=";".join(ids_)))
    order = {"accepted": 0, "candidate": 1, "excluded": 2}
    assertions.sort(key=lambda a: (order[a["status"]], a["modality"] != "asserted", -a["support"], a["relation"], a["subject"],
                                   a["object"], a["bank"]))

    print("7 domain and range")
    types = []
    use = defaultdict(list)
    for a in assertions:
        if a["status"] != "excluded":
            use[a["relation"]].append(a)
    synonyms = defaultdict(list)
    for m in read_csv(inputs["relations_v2/relation_merges.csv"]):
        synonyms[m["merged"]].append(m["canonical"])
    reverse = defaultdict(set)
    for a in assertions:
        if a["status"] != "excluded":
            reverse[a["relation"]].add((a["subject"], a["object"]))
    first_verb = {n: re.split(r"(?=[A-Z])", n)[0] for n in v2_types}

    def share(rows, field):
        c = Counter()
        for a in rows:
            c[a[field]] += a["support"]
        total = sum(c.values())
        return [k for k, n in c.most_common() if n / total >= SETTINGS["class_share"]]

    for name, t in v2_types.items():
        rows, facts = use[name], [a for a in use[name] if a["modality"] == "asserted"]
        basis = facts or rows
        sig = Counter()
        for a in basis:
            sig[f"{a['subject_class']} -> {a['object_class']}"] += a["support"]
        inverse = []
        if t["status"] == "accepted":
            swapped = {(o, s) for s, o in reverse[name]}
            for other, pairs in reverse.items():
                if other != name and v2_types[other]["status"] == "accepted" and len(swapped & pairs) >= 2:
                    inverse.append(f"{other} ({len(swapped & pairs)} shared pairs)")
        types.append(dict(
            relation=name, label=t["label"], neo4j_type=t["neo4j_type"], status=t["status"],
            factual_sentences=len({e for a in facts for e in a["evidence_ids"].split(";")}),
            other_sentences=len({e for a in rows if a["modality"] != "asserted" for e in a["evidence_ids"].split(";")}),
            assertions=len(rows), banks=";".join(sorted({a["bank"] for a in rows})),
            observed_domain=";".join(share(basis, "subject_class")) if basis else "",
            observed_range=";".join(share(basis, "object_class")) if basis else "",
            main_signature=sig.most_common(1)[0][0] if sig else "", v2_domain=t["domain"], v2_range=t["range"],
            v2_signature=t["main_signature"], synonym_suggestion="; ".join(sorted(set(synonyms.get(name, []) + synonyms.get(t["label"], [])))),
            inverse_suggestion="; ".join(inverse), suggestion_decision="not applied: names and evidence kept separate"
            if synonyms.get(name) or synonyms.get(t["label"]) or inverse else ""))

    print("8 datatype properties")
    datatypes, observations, data_source = datatype_properties()
    kpis = kpi_definitions(read_csv(inputs["integration_v3/metric_concept_mapping.csv"]), final, kept, observations)
    suggest_kpi_links(kpis, {x: c["concept"] for c in concepts for x in [c["concept"], *c["alt_labels"].split("; ")] if x}, lex.wn)
    quantity_rows = [dict(q, concept=final(q["concept"]), v3_concept=q["concept"], upper_class=class_of[final(q["concept"])]["upper_class"])
                     for q in quantities if decision[q["concept"]]["action"] != "noise"]

    print("9 export")
    upper = {**ol.UPPER_CLASSES, **dict.fromkeys(rules.UPPER_CLASSES_NEW, "Concept")}
    ids = v3_ids(concept_rows, upper)
    parts = sorted({(r["child"], r["parent"], r["relation"]) for r in hierarchy
                    if r["status"] == "accepted" and r["relation"] in {"partOf", "memberOf"}})
    rdf = export(out, dict(ids=ids, concepts=concepts, decision=decision, upper=upper, types=types, kpis=kpis,
                               datatypes=datatypes, assertions=assertions, evidence=by_id, parts=parts))
    ev_links = sorted({(r["evidence_id"], final(r["concept"])) for r in read_csv(inputs["integration_v3/evidence_concepts.csv"])
                       if decision[r["concept"]]["action"] != "noise"})
    for c in concepts:
        c["iri"] = BK_NS + ids[c["concept"]]
    write_csv(out / "concepts.csv", concepts, [f for f in concepts[0] if f != "needs_class_link"])
    write_csv(out / "concept_mapping.csv", mapping)
    write_csv(out / "hierarchy.csv", sorted(hierarchy, key=lambda r: (r["status"], r["relation"], r["child"], r["parent"])))
    write_csv(out / "relation_types.csv", types)
    write_csv(out / "assertions.csv", assertions)
    write_csv(out / "relation_evidence.csv", rel_evidence)
    write_csv(out / "evidence_concepts.csv", [dict(evidence_id=e, concept=c) for e, c in ev_links])
    write_csv(out / "datatype_properties.csv", datatypes)
    write_csv(out / "kpi_definitions.csv", kpis)
    write_csv(out / "quantity_mentions.csv", quantity_rows)
    write_csv(out / "excluded_assertions.csv", excluded, ["rule", "why", "v4_status", "v4_assertion_id", *rel_evidence[0]])
    write_csv(out / "filtered_sentences.csv", [
        dict(evidence_id=e, bank=by_id[e]["company"], section=by_id[e]["section"], rule=rule, decision=decision_, why=why,
             gave_relations="yes" if any(x["evidence_id"] == e for x in rel_evidence) else "no", sentence=by_id[e]["text"])
        for rule, decision_, table in (("auditor speaking", "'we' is not the bank", auditor), ("form prompt", "states nothing", form),
                                       ("form prompt", "kept", near_misses)) for e, why in table.items()])
    write_csv(out / "upper_classes.csv", [
        dict(upper_class=k, parent=v or "", origin="manual, new in V4.1" if k in rules.UPPER_CLASSES_NEW else "manual, since V3",
             definition=rules.UPPER_CLASSES_NEW.get(k, ""), concepts=sum(c["upper_class"] == k for c in concepts)) for k, v in upper.items()])

    after = {k: sha(p) for k, p in inputs.items()}
    if after != before or baseline != ({p.name: sha(p) for p in sorted(base.glob("*")) if p.is_file()} if base.exists() else {}):
        raise SystemExit("A frozen file changed during the run")
    factual = [a for a in assertions if a["status"] == "accepted" and a["modality"] == "asserted"]
    subclass = [r for r in hierarchy if r["status"] == "accepted" and r["relation"] == "subclass"]
    summary = dict(
        v3_concepts=len(concept_rows), v4_concepts=len(concepts), new_upper_classes=list(rules.UPPER_CLASSES_NEW), classes=sum(c["kind"] == "class" for c in concepts),
        instances=sum(c["kind"] == "instance" for c in concepts),
        noise=sum(d["action"] == "noise" for d in decision.values()), merged=sum(d["action"] == "merge" for d in decision.values()),
        generic_flagged=len(generic),
        class_distribution_v3=dict(Counter(v3_class(t) for t in terms)),
        class_distribution_v4=dict(Counter(c["upper_class"] for c in concepts)),
        class_confidence=dict(Counter(c["class_confidence"] for c in concepts)),
        v3_isa_rows=sum(r["predicate"] == "isA" for r in relation_rows), subclass_edges=len(subclass),
        instance_edges=sum(r["status"] == "accepted" and r["relation"] == "instanceOf" for r in hierarchy),
        part_edges=sum(p[2] == "partOf" for p in parts), member_edges=sum(p[2] == "memberOf" for p in parts),
        hierarchy_status=dict(Counter(r["status"] for r in hierarchy)), **hierarchy_stats, parents_restored=restored,
        relation_names_accepted=sum(t["status"] == "accepted" for t in types),
        v2_accepted_triples=sum(r["status"] == "accepted" for r in triples),
        factual_assertions=len(factual), factual_triples=len({(a["subject"], a["relation"], a["object"]) for a in factual}),
        accepted_by_modality=dict(Counter(a["modality"] for a in assertions if a["status"] == "accepted")),
        assertions_by_status=dict(Counter(a["status"] for a in assertions)),
        factual_single_sentence=sum(a["support"] == 1 for a in factual),
        evidence_rows=len(rel_evidence), modality_changed_from_v2=sum(
            (r["modality"] == "asserted") != (r["v2_modality"] == "asserted") for r in rel_evidence),
        range_only_concept_v2=sum(t["v2_range"] == "Concept" and t["status"] == "accepted" for t in types),
        range_only_concept_v4=sum(t["observed_range"] == "Concept" and t["status"] == "accepted" for t in types),
        concept_concept_signature_v2=sum(t["v2_signature"] == "Concept -> Concept" and t["status"] == "accepted" for t in types),
        concept_concept_signature_v4=sum(t["main_signature"] == "Concept -> Concept" and t["status"] == "accepted" for t in types),
        datatype_properties=len(datatypes), quantity_mentions=len(quantity_rows), kpis=len(kpis),
        kpis_mapped=sum(bool(k["concept"]) for k in kpis), observations_file=data_source, rdf_triples=rdf,
        filters=dict(auditor_sentences=len(auditor), form_sentences=len(form), form_near_misses_kept=len(near_misses),
                     excluded_rows=dict(Counter(x["rule"] for x in excluded)),
                     facts_removed=dict(Counter(x["rule"] for x in {
                         (x["rule"], x["v4_assertion_id"]): x for x in excluded if x["v4_status"] == "accepted" and x["modality"] == "asserted"
                         and x["v4_assertion_id"] not in {a["assertion_id"] for a in factual}}.values()))))
    timing["total"] = time.time() - started
    versions = {}
    for package in ("spacy", "en-core-web-lg", "nltk", "rdflib", "wordfreq"):
        from importlib.metadata import version, PackageNotFoundError
        try:
            versions[package] = version(package)
        except PackageNotFoundError:
            versions[package] = "not found"
    record = dict(version="integration_v4_1", settings=SETTINGS, class_settings=rules.CLASS_SETTINGS, filter_settings=rules.FILTER_SETTINGS,
                  new_class_definitions=rules.UPPER_CLASSES_NEW, manual_lists=dict(
        head_words={k: sorted(v) for k, v in rules.HEAD_WORDS.items()}, wordnet_anchors=rules.ANCHORS, context_cues=rules.CONTEXT,
        request_verbs=sorted(rules.REQUEST_VERBS), form_labels=sorted(rules.FORM_LABELS),
        filter_patterns={n: getattr(rules, n).pattern for n in ("ASSURANCE", "ENGAGEMENT", "THIRD_PERSON", "OUTSIDE_HEADING", "ANSWER_BOX", "RESPONDENT")},
        aspect_verbs=sorted(ASPECT_VERBS), intent_verbs=sorted(INTENT_VERBS), obligation_verbs=sorted(OBLIGATION_VERBS),
        name_labels=sorted(NAME_LABELS), abstract_fields=sorted(ABSTRACT_FIELDS), bank_codes=BANK_CODES,
        partitives=sorted(ro.TRANSPARENT | ro.QUANTITY)), summary=summary,
        seconds={k: round(v, 1) for k, v in timing.items()}, python=platform.python_version(), packages=versions,
        input_sha256=before, v4_baseline_sha256=baseline, output_sha256={p.name: sha(p) for p in sorted(out.iterdir())
                                            if p.suffix in {".csv", ".ttl"}})
    (out / "run_record.json").write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    (out / "ontology_v4_1.json").write_text(json.dumps(dict(
        concepts=[{k: v for k, v in c.items() if k != "needs_class_link"} for c in concepts],
        relations=[t for t in types if t["status"] == "accepted"], datatype_properties=datatypes, kpis=kpis),
        indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"\n{timing['total']:.0f}s. Saved: {out}")


if __name__ == "__main__":
    main()
