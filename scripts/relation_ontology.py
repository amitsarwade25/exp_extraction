"""
Automatic relation-name ontology on top of the frozen V3 concept ontology (deterministic, no LLM).

No relation name is predefined. Names are read from the grammar of the report sentences:
    "The Board approved the policy"            board  -[approves]->          policy
    "The policy was approved by the Board"     board  -[approves]->          policy      (same relation)
    "Loans are extended to MSMEs"              loan   -[extendedTo]->        msme
    "The Bank invests in green bonds"          bank   -[investsIn]->         green bond
    "The Bank has exposure to agriculture"     bank   -[hasExposureTo]->     agriculture

Run from the project root:
    python -m scripts.relation_ontology
    python -m scripts.relation_ontology --min-support 4
    python -m scripts.relation_ontology --score extracted_data/ontology/relations_v2/review_sample.csv

Needs what ontology_learn.py needs, plus:
    pip install nltk && python -m nltk.downloader wordnet stopwords
    python -m spacy download en_core_web_lg        (or pass --model en_core_web_sm)

Reads (never writes) extracted_data/ontology/integration_v3/
    evidence.csv, concepts.csv, concept_merges.csv, abbreviations.csv, bank_ontology.ttl, relations.csv

Writes extracted_data/ontology/relations_v2/
    relation_types.csv      one row per relation name: status, support, domain, range, aliases, example
    relation_triples.csv    concept -relation-> concept, with support, banks and evidence ids
    relation_merges.csv     synonym names suggested for merging, and why (applied only with --apply-merges)
    relation_ontology.ttl   accepted relations as owl:ObjectProperty (imports the V3 ontology)
    relation_schema.json    the same accepted relations with Neo4j relationship types
    review_sample.csv       rows to label 1/0, then pass to --score
    skipped_auditor_sentences.csv   what step 0 removed, for checking
    run_record.json         settings, counts and input hashes

Steps
    0 clean       skip sentences written by the auditors: their "we" is not the bank
    1 parse       V3 evidence sentences, V3 concept mapping (functions imported from ontology_learn)
    2 extract     voice-aware triples; negated clauses skipped; subjects recovered for "launched X and
                  expanded Y", "aims to improve X", "committee that oversees X", "scheme launched by X"
    3 name        verb + particle/preposition (+ noun for light verbs), inflected from the corpus itself
    4 merge       suggest synonym verbs when WordNet AND the corpus agree, and they are not antonyms
    5 select      accepted = enough distinct sentences AND enough distinct concept pairs; else candidate
    6 type        domain/range = V3 upper classes seen on each side
"""
import re, csv, json, math, random, argparse, hashlib
from pathlib import Path
from collections import Counter, defaultdict

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ONTOLOGY_DIR = PROJECT_ROOT / "extracted_data" / "ontology"
REL_NS = "http://bankkg.local/relation#"

# --------------------------------------------------
# 0. Settings
# --------------------------------------------------

LIGHT_VERBS = {"have", "take", "make", "play", "give", "hold", "do", "get"}   # named with their noun: hasExposureTo
SKIP_VERBS = {"be", "see", "say", "seem", "become", "remain", "go", "come", "know", "want", "need"}
PREPS = {"with", "through", "to", "in", "on", "by", "from", "under", "into", "across", "via", "against",
         "for", "towards", "toward", "over", "upon"}
NOUN_PREPS = PREPS | {"of"}
# "a wide range of products" is about products: these words are looked through, never used as a concept.
# They are English grammar (measure and partitive nouns), not banking terms.
TRANSPARENT = {"range", "variety", "set", "suite", "majority", "series", "spectrum", "bouquet", "array",
               "host", "lot", "type", "kind", "bulk", "mix"}
QUANTITY = {"number", "percentage", "proportion", "portion", "cent"}   # "raised the number of X" says nothing about X
FIXED_PREP_SHARE = 0.4      # "accordance" occurs mostly as "in accordance with" -> read as one long preposition
FIXED_PREP_COUNT = 5
AUDITOR_VOICE = re.compile(
    r"\b(in|for|forming|on|modify|issue|separate|basis for) our (audit |audit's )?(opinion|conclusion)|\bour (reasonable assurance|"
    r"audit\b|audits\b|auditor|verification|examination|opinion)|\b(our|the auditors?[\u2019']?s?[\u2019']?) (objectives?|responsibilit\w+) "
    r"(is|are) to (obtain|express|read)|\bwe\b.*\b(audit evidence|professional (judge?ment|sceptic\w+|skeptic\w+)|misstatements?|"
    r"key audit matters?|charged with governance|ethical requirements?|certify)|\bwe are the independent auditors", re.I)
AUDITOR_SECTION_SHARE = 0.25   # a section with this share of auditor sentences is skipped completely
MODAL_AUX = {"will", "would", "may", "might", "can", "could", "should", "shall", "must"}
RELATIVE = {"that", "which", "who"}
TRANSFER_FRAMES = {14, 15, 16, 17, 21}   # WordNet sentence frames, e.g. 15 = "Somebody ----s something to somebody"
SYNONYM_SENSES = 3          # only the most common WordNet senses of each verb are compared
SIGNATURE_COSINE = 0.5      # merged verbs must connect similar upper classes
CLASS_SHARE = 0.10          # an upper class enters domain/range only with this share of the support


# --------------------------------------------------
# 1. Grammar -> raw relations
# --------------------------------------------------
# A relation key is (voice, verb, noun, prep):
#   ("active", "invest", "", "in")  ("passive", "extend", "", "to")  ("active", "have", "exposure", "to")

def british(word):
    """One spelling per verb, so recognize/recognise and fulfill/fulfil do not become two relations."""
    word = re.sub(r"(?<=[a-z]{3}[^e])iz(e|es|ed|ing)$", r"is\1", word)
    return re.sub(r"^(fulfil|enrol|instal|instil)l(s?)$", r"\1\2", word)


def verb_key(v):
    particles = [c.lower_ for c in v.children if c.dep_ == "prt"]
    return " ".join([british(v.lemma_.lower())] + particles)


def is_passive(v):
    if any(c.dep_ in {"nsubjpass", "auxpass", "csubjpass"} for c in v.children):
        return True
    if v.dep_ == "acl" and v.tag_ == "VBN":
        return True
    # "was reviewed and approved": the second participle has no auxiliary of its own
    if v.dep_ == "conj" and v.tag_ == "VBN" and v.head.pos_ == "VERB" \
            and not any(c.dep_ in {"dobj", "aux", "nsubj"} for c in v.children):
        return is_passive(v.head)
    return False


def subjects_of(v, depth=0):
    """Subject tokens of a verb, following coordination, control and relative clauses."""
    own = [c for c in v.children if c.dep_ in {"nsubj", "nsubjpass"}]
    if own:
        out = []
        for s in own:
            if s.lower_ in RELATIVE and v.dep_ == "relcl":
                out.append(v.head)
            else:
                out.append(s)
        return out
    if depth > 3:
        return []
    if v.dep_ == "acl" and v.tag_ in {"VBN", "VBG"}:
        return [v.head]
    if v.dep_ == "conj" and v.head.pos_ in {"VERB", "AUX"}:
        # "was approved by the Board and strengthened X": voices differ, the subject is not shared safely
        return subjects_of(v.head, depth + 1) if is_passive(v) == is_passive(v.head) else []
    if v.dep_ == "xcomp" and v.head.lemma_ == "be":
        return []                                                # "our objective is to obtain X": objectives obtain nothing
    if v.dep_ == "xcomp" and v.head.pos_ in {"VERB", "AUX", "ADJ"} \
            and not any(c.dep_ == "dobj" for c in v.head.children):
        return subjects_of(v.head, depth + 1)
    return []


def modality(v):
    """asserted = stated as a fact; planned = future, possible or intended."""
    x = v
    for _ in range(4):
        if any(c.dep_ == "aux" and c.lower_ in MODAL_AUX for c in x.children) or x.dep_ == "xcomp":
            return "planned"
        if x.dep_ == "conj" and x.head.pos_ in {"VERB", "AUX"}:
            x = x.head
        else:
            break
    return "asserted"


def is_negated(v):
    if any(c.dep_ == "neg" for c in v.children):
        return True
    return v.dep_ in {"xcomp", "conj"} and v.head.pos_ in {"VERB", "AUX"} \
        and any(c.dep_ == "neg" for c in v.head.children)


def agents_of(v):
    """Tokens after "by". In "reviewed and approved by X" the agent hangs on the last verb but covers both."""
    own = [p for c in v.children if c.dep_ == "agent" for p in c.children if p.dep_ == "pobj"]
    if own:
        return own
    for c in v.children:
        if c.dep_ == "conj" and c.tag_ == "VBN" and is_passive(c) \
                and not any(x.dep_ in {"prep", "dobj"} for x in v.children):
            return agents_of(c)
    return []


def look_through(tok):
    """'a wide range of products' -> products."""
    for _ in range(3):
        if tok.lemma_.lower() in QUANTITY:
            return None
        if tok.lemma_.lower() not in TRANSPARENT:
            return tok
        inner = [p for c in tok.children if c.lower_ == "of" for p in c.children if p.dep_ == "pobj"]
        if not inner:
            return None                                          # "a full range", "14 per cent": nothing to link
        tok = inner[0]
    return None


def bare(noun):
    return noun.tag_ == "NN" and not any(c.dep_ in {"det", "amod", "compound", "poss", "nummod"} for c in noun.children)


def fixed_prepositions(docs):
    """Learn 'in accordance with', 'on behalf of', ... from the corpus: the noun rarely occurs in any other way."""
    uses, total = Counter(), Counter()
    for doc in docs:
        for n in doc:
            if n.pos_ != "NOUN":
                continue
            total[n.lemma_.lower()] += 1
            if n.dep_ == "pobj" and bare(n) and n.i + 1 < len(doc) and doc[n.i + 1].dep_ == "prep" \
                    and doc[n.i + 1].head.i == n.i and n.head.i == n.i - 1:
                uses[(n.head.lower_, n.lemma_.lower(), doc[n.i + 1].lower_)] += 1
    return {k for k, c in uses.items() if c >= FIXED_PREP_COUNT and c / total[k[1]] >= FIXED_PREP_SHARE
            and k[1] not in TRANSPARENT | QUANTITY}


def raw_relations(doc, concepts_of, is_verb, is_transfer, fixed=frozenset(), is_adverb=lambda phrase: False):
    """Yield (subject concept, key, object concept, modality). concepts_of(token) -> list of V3 concepts."""
    out = []

    def pobjs(parent, allowed):
        for c in parent.children:
            if c.pos_ in {"ADP", "SCONJ"} and c.dep_ in {"prep", "dative"} and c.lower_ in allowed:
                if c.i < parent.i:                               # "Through these efforts, the Bank continues ..."
                    continue
                for p in c.children:
                    if p.dep_ != "pobj":
                        continue
                    noun = p.lemma_.lower()
                    longer = [(x, q) for x in p.children if x.dep_ == "prep" and (c.lower_, noun, x.lower_) in fixed
                              for q in x.children if q.dep_ == "pobj"]
                    if longer:                                   # "in accordance with RBI norms"
                        for x, q in longer:
                            yield f"{c.lower_} {noun} {x.lower_}", q
                    elif any(noun == n and c.lower_ == a for a, n, _ in fixed) \
                            or (bare(p) and is_adverb(f"{c.lower_} {noun}")):
                        continue                                 # "in place", "in advance": adverbs, not objects
                    else:
                        yield c.lower_, p

    def emit(subs, key, objs, mod):
        for s in subs:
            for o in objs:
                if s != o:
                    out.append((s, key, o, mod))

    for v in doc:
        if v.pos_ != "VERB":
            continue
        lemma = v.lemma_.lower()
        if lemma in SKIP_VERBS or not is_verb(lemma) or is_negated(v):
            continue
        verb, mod = verb_key(v), modality(v)
        subs = [c for t in subjects_of(v) for c in concepts_of(t)]

        if is_passive(v):
            if lemma in LIGHT_VERBS or any(c.dep_ == "xcomp" for c in v.children):
                continue
            for p in agents_of(v):                               # agent becomes the active subject
                emit(concepts_of(p), ("active", verb, "", ""), subs, mod)
            for prep, p in pobjs(v, PREPS - {"by"}):             # leftover "by" is a manner or a date
                emit(subs, ("passive", verb, "", prep), concepts_of(p), mod)
            continue

        dobjs = [c for c in v.children if c.dep_ == "dobj"]
        if not dobjs:                                            # "increased gross NPAs": object parsed as adverbial
            dobjs = [c for c in v.children if c.dep_ == "npadvmod" and c.i > v.i
                     and c.pos_ in {"NOUN", "PROPN"} and concepts_of(c)][:1]
        if not dobjs:
            if lemma not in LIGHT_VERBS and not any(c.dep_ == "xcomp" for c in v.children):
                for prep, p in pobjs(v, PREPS):
                    emit(subs, ("active", verb, "", prep), concepts_of(p), mod)
            continue

        for d in dobjs:
            theme = concepts_of(d)
            if theme and lemma not in LIGHT_VERBS:
                emit(subs, ("active", verb, "", ""), theme, mod)
                for prep, p in pobjs(v, PREPS - {"by"}):         # "extends loans to MSMEs" -> loan extendedTo msme
                    if prep in {"to", "into", "from"} and is_transfer(lemma):
                        emit(theme, ("passive", verb, "", prep), concepts_of(p), mod)
                for c in v.children:                             # "offers customers loans"
                    if c.dep_ == "dative" and c.pos_ in {"NOUN", "PROPN"}:
                        emit(theme, ("passive", verb, "", "to"), concepts_of(c), mod)
            elif d.pos_ == "NOUN" and d.lemma_.lower() not in TRANSPARENT | QUANTITY and d.lemma_.isalpha() and len(d.lemma_) > 2:
                noun = d.lemma_.lower()                          # "provides support to X", "has exposure to X"
                for parent in (d, v):
                    for prep, p in pobjs(parent, NOUN_PREPS if parent is d else PREPS - {"by"}):
                        emit(subs, ("active", verb, noun, prep), concepts_of(p), mod)
    return out


# --------------------------------------------------
# 2. Names
# --------------------------------------------------

def third_person(verb):
    if verb == "have":
        return "has"
    if verb == "do":
        return "does"
    if re.search(r"[^aeiou]y$", verb):
        return verb[:-1] + "ies"
    return verb + ("es" if re.search(r"(s|sh|ch|x|z|o)$", verb) else "s")


def rule_participle(verb):
    if verb.endswith("e"):
        return verb + "d"
    if re.search(r"[^aeiou]y$", verb):
        return verb[:-1] + "ied"
    return verb + "ed"


def label_for(key, participles):
    voice, verb, noun, prep = key
    head, *particle = verb.split()
    if voice == "passive":
        seen = participles.get(head)
        first = seen.most_common(1)[0][0] if seen else rule_participle(head)
    else:
        first = third_person(head)
    return " ".join([first] + particle + [w for w in (noun, prep) if w])


def camel(label):
    first, *rest = label.split()
    return first + "".join(w.capitalize() for w in rest)


# --------------------------------------------------
# 3. Conservative synonym merging
# --------------------------------------------------

class VerbLexicon:
    def __init__(self):
        try:
            from nltk.corpus import wordnet as wn
            wn.synsets("lend")
        except (ImportError, LookupError):
            raise SystemExit("WordNet missing. Run: pip install nltk && python -m nltk.downloader wordnet")
        self.wn = wn

    def is_verb(self, lemma):
        return bool(self.wn.synsets(lemma, pos="v"))

    def senses(self, verb):
        return self.wn.synsets(verb.replace(" ", "_"), pos="v")

    def is_adverb(self, phrase):
        found = self.wn.synsets(phrase.replace(" ", "_"))
        return bool(found) and all(s.pos() in {"r", "s", "a"} for s in found)

    def is_transfer(self, verb):
        """Verb takes "something to/from/into someone" (extend, infuse), unlike monitor or govern."""
        return any(f in TRANSFER_FRAMES for s in self.senses(verb)[:6]
                   for l in s.lemmas() if l.name() == verb for f in l.frame_ids() + s.frame_ids())

    def shared_sense(self, a, b):
        common = set(self.senses(a)[:SYNONYM_SENSES]) & set(self.senses(b)[:SYNONYM_SENSES])
        return sorted(common, key=lambda s: s.name())[0].name() if common else None

    def antonyms(self, a, b):
        return any(ant.name() == b.replace(" ", "_")
                   for s in self.senses(a) for l in s.lemmas() if l.name() == a.replace(" ", "_")
                   for ant in l.antonyms())


def broader_verb(lexicon, a, b):
    """True if a common sense of b is the direct WordNet parent of a common sense of a (reduce -> decrease)."""
    parents = {h for s in lexicon.senses(a)[:2] for h in s.hypernyms()}
    return a != b and bool(parents & set(lexicon.senses(b)[:2])) and not lexicon.antonyms(a, b)


def cosine(a, b):
    dot = sum(a[k] * b[k] for k in a if k in b)
    na, nb = (math.sqrt(sum(x * x for x in c.values())) for c in (a, b))
    return dot / (na * nb) if na and nb else 0.0


def merge_synonyms(rels, upper, lexicon, self_name):
    """{key: canonical key}, records. Every pair inside a merged group must pass (complete linkage)."""
    support = {k: len({e for r in rows for e in r["evidence"]}) for k, rows in rels.items()}
    signature = {k: Counter() for k in rels}
    args = {k: set() for k in rels}
    for k, rows in rels.items():
        for r in rows:
            signature[k][(upper(r["s"]), upper(r["o"]))] += len(r["evidence"])
            args[k] |= {("s", r["s"]), ("o", r["o"])}
        args[k] -= {("s", self_name), ("o", self_name)}          # the bank does almost everything: no evidence

    def why(a, b):
        if (a[0], a[2], a[3]) != (b[0], b[2], b[3]) or lexicon.antonyms(a[1], b[1]):
            return None
        sense = lexicon.shared_sense(a[1], b[1])
        shared = args[a] & args[b]
        cos = cosine(signature[a], signature[b])
        if not sense or not shared or cos < SIGNATURE_COSINE:
            return None
        return dict(wordnet_sense=sense, signature_cosine=round(cos, 3),
                    shared_arguments="; ".join(sorted({t for _, t in shared})[:5]))

    groups = []
    for k in sorted(rels, key=lambda x: (-support[x], x)):
        for g in groups:
            if all(why(k, m) for m in g):
                g.append(k)
                break
        else:
            groups.append([k])
    canon = {k: g[0] for g in groups for k in g}
    records = [dict(merged=k, canonical=g[0], support=support[k], **why(k, g[0])) for g in groups for k in g[1:]]
    return canon, records


# --------------------------------------------------
# 4. V3 inputs
# --------------------------------------------------

def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def write_csv(path, rows, fields):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def upper_lookup(concept_rows):
    """Term -> V3 upper class. Children have an empty upper_class, so climb the hierarchy."""
    parents = {r["term"]: [p.strip() for p in r["parent"].split(";") if p.strip()] for r in concept_rows}
    direct = {r["term"]: r["upper_class"] for r in concept_rows}
    cache = {}

    def upper(term):
        if term not in cache:
            seen, queue, found = {term}, [term], "Concept"
            while queue:
                t = queue.pop(0)
                if direct.get(t):
                    found = direct[t]
                    break
                for p in parents.get(t, []):
                    if p not in seen:
                        seen.add(p)
                        queue.append(p)
            cache[term] = found
        return cache[term]
    return upper


def extract(v3, args):
    """Parse every V3 evidence sentence; {key: [{s, o, evidence{id: modality}, banks}]} and participles."""
    import spacy
    from scripts import ontology_learn as ol

    from nltk.corpus import stopwords
    lexicon = VerbLexicon()
    try:
        function_words = set(stopwords.words("english"))
    except LookupError:
        raise SystemExit("Stop words missing. Run: python -m nltk.downloader stopwords")
    all_terms = {r["term"] for r in read_csv(v3 / "concepts.csv")}
    # V3 stays frozen; terms that are not things ("inter alia", "and domestic subsidiary", "range") get no relations
    unusable = {t for t in all_terms if t.split()[0] in function_words or t.split()[-1] in TRANSPARENT | QUANTITY
                or lexicon.is_adverb(t)}
    ol.CONCEPT_ALIASES = {r["alternative_label"]: r["canonical_concept"]
                          for r in read_csv(v3 / "concept_merges.csv")}
    abbreviations = defaultdict(dict)
    for r in read_csv(v3 / "abbreviations.csv"):
        if r["status"] == "accepted":
            abbreviations[r["bank"]][r["abbreviation"].lower()] = r["canonical_concept"]

    evidence = read_csv(v3 / "evidence.csv")
    n_all = len(evidence)
    if not args.keep_auditor:
        voice = {r["evidence_id"]: bool(AUDITOR_VOICE.search(r["text"])) for r in evidence}
        size, hits = Counter(), Counter()
        for r in evidence:
            if r["section"]:
                size[(r["company"], r["section"])] += 1
                hits[(r["company"], r["section"])] += voice[r["evidence_id"]]
        audit = {k for k in size if hits[k] >= 2 and hits[k] / size[k] >= AUDITOR_SECTION_SHARE}
        skipped = [r for r in evidence if voice[r["evidence_id"]] or (r["company"], r["section"]) in audit]
        write_csv(Path(args.out) / "skipped_auditor_sentences.csv", skipped, list(evidence[0]))
        drop = {r["evidence_id"] for r in skipped}
        evidence = [r for r in evidence if r["evidence_id"] not in drop]
    print(f"{n_all} evidence sentences, {n_all - len(evidence)} skipped as auditor text")
    texts = {r["evidence_id"]: r["text"] for r in evidence}
    try:
        nlp = spacy.load(args.model, disable=["ner"])
    except OSError:
        raise SystemExit(f"spaCy model missing. Run: python -m spacy download {args.model}")
    found, participles = {}, defaultdict(Counter)
    docs = []
    for n, doc in enumerate(nlp.pipe((r["normalized_text"] for r in evidence), batch_size=64), 1):
        doc.tensor = doc.tensor[:0]                              # not needed again: keeps memory low
        docs.append(doc)
        if n % 2000 == 0:
            print(f"   parsed {n} of {len(evidence)} sentences", flush=True)
    fixed = fixed_prepositions(docs)
    print("Long prepositions learned from the corpus: " + (", ".join(sorted(" ".join(f) for f in fixed)) or "none"))

    for doc, meta in zip(docs, evidence):
        bank = meta["company"]
        ol._SELF = ol.SELF_BY_COMPANY.get(bank, ol.SELF_TERMS)
        ol._ACTIVE_ABBREVIATIONS = abbreviations.get(bank, {})
        chunk_of = {t.i: ch for ch in doc.noun_chunks for t in ch}

        def concepts_of(tok):
            result = []
            tok = look_through(tok)
            for x in ([tok] + list(tok.conjuncts) if tok is not None else []):
                if x.lower_ == "we" and not args.no_we:
                    result.append(ol.SELF_NAME)                  # "We expanded ..." = the reporting bank
                    continue
                ch = chunk_of.get(x.i)
                if ch is None and x.pos_ in {"NOUN", "PROPN"}:   # spaCy makes no chunk for some objects
                    ch = doc[min([x.i] + [c.i for c in x.lefts if c.dep_ in {"amod", "compound"}]):x.i + 1]
                term = ol.norm_chunk(ch) if ch is not None and ch.root.i == x.i else None
                if term:
                    term = ol.CONCEPT_ALIASES.get(term, term)
                    mapped = ol.map_concept(term, all_terms)
                    if mapped and mapped not in unusable and mapped not in result:
                        result.append(mapped)
            return result

        for t in doc:
            if t.tag_ == "VBN" and t.is_alpha:
                participles[british(t.lemma_.lower())][british(t.lower_)] += 1
        for s, key, o, mod in raw_relations(doc, concepts_of, lexicon.is_verb, lexicon.is_transfer, fixed, lexicon.is_adverb):
            row = found.setdefault((key, s, o), {"s": s, "o": o, "evidence": {}, "banks": set()})
            if row["evidence"].get(meta["evidence_id"]) != "asserted":
                row["evidence"][meta["evidence_id"]] = mod
            row["banks"].add(bank)

    rels = defaultdict(list)
    for (key, _, _), row in sorted(found.items()):
        rels[key].append(row)
    return rels, participles, texts, lexicon, ol.SELF_NAME, len(evidence)


# --------------------------------------------------
# 5. Relation types
# --------------------------------------------------

def combine(rels, canon):
    merged = {}
    for key, rows in rels.items():
        group = merged.setdefault(canon[key], {})
        for r in rows:
            m = group.setdefault((r["s"], r["o"]), {"s": r["s"], "o": r["o"], "evidence": {}, "banks": set()})
            for e, mod in r["evidence"].items():
                if m["evidence"].get(e) != "asserted":
                    m["evidence"][e] = mod
            m["banks"] |= r["banks"]
    return {k: list(v.values()) for k, v in merged.items()}


def class_side(rows, side, upper):
    counts = Counter()
    for r in rows:
        counts[upper(r[side])] += len(r["evidence"])
    total = sum(counts.values())
    kept = [c for c, n in counts.most_common() if n / total >= CLASS_SHARE]
    return kept or [counts.most_common(1)[0][0]], counts


def build_types(merged, canon, upper, participles, texts, lexicon, args):
    members = defaultdict(list)
    for k, c in canon.items():
        if k != c:
            members[c].append(label_for(k, participles))
    types, used = [], set()
    for key, rows in merged.items():
        ids = {}
        for r in rows:
            for e, mod in r["evidence"].items():
                if ids.get(e) != "asserted":
                    ids[e] = mod
        label = label_for(key, participles)
        name = camel(label)
        while name in used:                                      # two frames with the same surface form
            name += "_"
        used.add(name)
        domain, _ = class_side(rows, "s", upper)
        range_, _ = class_side(rows, "o", upper)
        signature = Counter()
        for r in rows:
            signature[f"{upper(r['s'])} -> {upper(r['o'])}"] += len(r["evidence"])
        top = max(rows, key=lambda r: (len(r["evidence"]), r["s"], r["o"]))
        example_id = min(top["evidence"], key=lambda e: (top["evidence"][e] != "asserted", len(texts[e]), e))
        accepted = len(ids) >= args.min_support and len(rows) >= args.min_pairs
        types.append(dict(
            relation=name, label=label, neo4j_type=re.sub(r"\W+", "_", label).upper(),
            status="accepted" if accepted else "candidate",
            support=len(ids), pairs=len(rows), planned=sum(m == "planned" for m in ids.values()),
            banks=";".join(sorted({b for r in rows for b in r["banks"]})),
            domain=";".join(domain), range=";".join(range_), main_signature=signature.most_common(1)[0][0],
            aliases="; ".join(sorted(set(members[key]) - {label})),
            example_triple=f"({top['s']}) -[{name}]-> ({top['o']})",
            example=texts[example_id], example_evidence_id=example_id, _key=key))
    for t in types:                                              # for review only, never written to the .ttl
        v, verb, noun, prep = t["_key"]
        t["broader_suggestion"] = "; ".join(sorted(
            u["relation"] for u in types if (u["_key"][0], u["_key"][2], u["_key"][3]) == (v, noun, prep)
            and broader_verb(lexicon, verb, u["_key"][1])))
    types.sort(key=lambda t: (t["status"] != "accepted", -t["support"], -t["pairs"], t["relation"]))
    return types


# --------------------------------------------------
# 6. Turtle
# --------------------------------------------------

def write_turtle(path, v3, types, triples):
    from rdflib import Graph, Namespace, Literal, URIRef, RDF, RDFS, OWL, XSD
    from rdflib.namespace import SKOS
    v3_graph = Graph().parse(v3 / "bank_ontology.ttl", format="turtle")
    node = {str(label): s for s, label in v3_graph.subject_objects(SKOS.prefLabel)}
    ontology = next(v3_graph.subjects(RDF.type, OWL.Ontology))
    BK, R = Namespace(str(ontology).split("#")[0] + "#"), Namespace(REL_NS)
    SCHEMA = Namespace("https://schema.org/")
    g = Graph()
    for prefix, ns in (("bk", BK), ("rel", R), ("owl", OWL), ("skos", SKOS), ("schema", SCHEMA)):
        g.bind(prefix, ns, replace=True)
    me = URIRef(REL_NS.rstrip("#"))
    g.add((me, RDF.type, OWL.Ontology))
    g.add((me, OWL.imports, ontology))
    for p in (R.support, R.pairs, R.mainSignature, R.exampleEvidenceId, SCHEMA.domainIncludes, SCHEMA.rangeIncludes):
        g.add((p, RDF.type, OWL.AnnotationProperty))
    accepted = {t["relation"] for t in types if t["status"] == "accepted"}
    for t in types:
        if t["relation"] not in accepted:
            continue
        p = R[t["relation"]]
        g.add((p, RDF.type, OWL.ObjectProperty))
        g.add((p, RDFS.label, Literal(t["label"], lang="en")))
        g.add((p, SKOS.example, Literal(t["example"], lang="en")))
        g.add((p, R.support, Literal(t["support"], datatype=XSD.integer)))
        g.add((p, R.pairs, Literal(t["pairs"], datatype=XSD.integer)))
        g.add((p, R.mainSignature, Literal(t["main_signature"])))
        g.add((p, R.exampleEvidenceId, Literal(t["example_evidence_id"])))
        for a in filter(None, t["aliases"].split("; ")):
            g.add((p, SKOS.altLabel, Literal(a, lang="en")))
        # domainIncludes, not rdfs:domain: rdfs:domain would make a reasoner re-type every subject
        for c in t["domain"].split(";"):
            g.add((p, SCHEMA.domainIncludes, BK[c]))
        for c in t["range"].split(";"):
            g.add((p, SCHEMA.rangeIncludes, BK[c]))
    missing = set()
    for r in triples:
        if r["relation"] in accepted:
            s, o = node.get(r["subject"]), node.get(r["object"])
            if s is None or o is None:
                missing |= {t for t, x in ((r["subject"], s), (r["object"], o)) if x is None}
                continue
            g.add((s, R[r["relation"]], o))
    g.serialize(destination=str(path), format="turtle")
    if missing:
        print(f"   WARNING: {len(missing)} concepts are not in the V3 .ttl, e.g. {sorted(missing)[:5]}")
    return len(g)


# --------------------------------------------------
# 7. Evaluation
# --------------------------------------------------

def review_sample(types, triples, texts, size, seed=0):
    """Equal shares of accepted and candidate, spread over relations so frequent names do not dominate."""
    status = {t["relation"]: t["status"] for t in types}
    rng, rows = random.Random(seed), []
    for wanted in ("accepted", "candidate"):
        by_rel = defaultdict(list)
        for r in triples:
            if status[r["relation"]] == wanted:
                by_rel[r["relation"]].append(r)
        for pool in by_rel.values():
            rng.shuffle(pool)
        picked = []
        while len(picked) < size // 2 and any(by_rel.values()):
            names = sorted(n for n, pool in by_rel.items() if pool)
            rng.shuffle(names)
            picked += [by_rel[n].pop() for n in names[:size // 2 - len(picked)]]
        for r in picked:
            e = r["evidence_ids"].split(";")[0]
            rows.append(dict(status=wanted, subject=r["subject"], relation=r["relation"], object=r["object"],
                             sentence=texts[e], evidence_id=e, triple_correct="", name_correct=""))
    return rows


def score(path):
    """Precision with a 95% Wilson interval."""
    rows = read_csv(path)
    for column in ("triple_correct", "name_correct"):
        for status in ("accepted", "candidate"):
            marks = [r[column].strip() for r in rows if r["status"] == status and r[column].strip() in {"0", "1"}]
            n, k = len(marks), marks.count("1")
            if not n:
                print(f"{column:15} {status:10} not labelled yet")
                continue
            p, z = k / n, 1.96
            mid = (p + z * z / (2 * n)) / (1 + z * z / n)
            half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
            print(f"{column:15} {status:10} {k}/{n} = {p:.1%}  (95% interval {mid - half:.1%} to {mid + half:.1%})")


# --------------------------------------------------
# 8. Main
# --------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--v3", default=str(ONTOLOGY_DIR / "integration_v3"))
    ap.add_argument("--out", default=str(ONTOLOGY_DIR / "relations_v2"))
    ap.add_argument("--min-support", type=int, default=3, help="distinct sentences needed to accept a name")
    ap.add_argument("--min-pairs", type=int, default=2, help="distinct concept pairs needed to accept a name")
    ap.add_argument("--apply-merges", action="store_true",
                    help="really merge the synonym names suggested in relation_merges.csv")
    ap.add_argument("--model", default="en_core_web_lg", help="spaCy model used to parse the sentences")
    ap.add_argument("--sample", type=int, default=100, help="rows in review_sample.csv")
    ap.add_argument("--keep-auditor", action="store_true", help="do not skip auditor text")
    ap.add_argument("--no-we", action="store_true", help='do not read "we" as the reporting bank')
    ap.add_argument("--score", metavar="CSV", help="compute precision from a labelled review sample and stop")
    args = ap.parse_args()
    if args.score:
        return score(args.score)

    v3, out = Path(args.v3).resolve(), Path(args.out).resolve()
    if out == v3 or v3 in out.parents:
        raise SystemExit("--out must be outside the frozen V3 folder")
    if (out / "review_sample.csv").exists() and any(
            r["triple_correct"].strip() or r["name_correct"].strip() for r in read_csv(out / "review_sample.csv")):
        raise SystemExit(f"{out} holds a labelled review sample. Use another --out so the labels are not lost.")
    out.mkdir(parents=True, exist_ok=True)

    rels, participles, texts, lexicon, self_name, n_evidence = extract(v3, args)
    if not rels:
        raise SystemExit("No relations found.")
    upper = upper_lookup(read_csv(v3 / "concepts.csv"))
    one_off = [k for k, rows in rels.items() if k[2] and k[1] not in LIGHT_VERBS
               and len({e for x in rows for e in x["evidence"]}) < args.min_support]
    for k in one_off:                                            # "monitorsStabilityOf", seen once: not a relation type
        del rels[k]
    canon, merges = merge_synonyms(rels, upper, lexicon, self_name)
    if not args.apply_merges:                                    # suggestions stay in relation_merges.csv
        canon = {k: k for k in rels}
    merged = combine(rels, canon)
    types = build_types(merged, canon, upper, participles, texts, lexicon, args)

    triples = []
    for t in types:
        for r in merged[t["_key"]]:
            triples.append(dict(
                subject=r["s"], relation=t["relation"], object=r["o"], status=t["status"],
                support=len(r["evidence"]),
                modality="asserted" if "asserted" in r["evidence"].values() else "planned",
                banks=";".join(sorted(r["banks"])), evidence_ids=";".join(sorted(r["evidence"]))))
    triples.sort(key=lambda r: (r["status"] != "accepted", -r["support"], r["relation"], r["subject"], r["object"]))

    fields = [f for f in types[0] if f != "_key"]
    write_csv(out / "relation_types.csv", [{f: t[f] for f in fields} for t in types], fields)
    write_csv(out / "relation_triples.csv", triples, list(triples[0]))
    for m in merges:
        m["merged"], m["canonical"] = (label_for(m[x], participles) for x in ("merged", "canonical"))
    write_csv(out / "relation_merges.csv", merges,
              ["merged", "canonical", "support", "wordnet_sense", "signature_cosine", "shared_arguments"])
    write_csv(out / "review_sample.csv", review_sample(types, triples, texts, args.sample),
              ["status", "subject", "relation", "object", "sentence", "evidence_id", "triple_correct", "name_correct"])
    accepted = [t for t in types if t["status"] == "accepted"]
    (out / "relation_schema.json").write_text(json.dumps(
        [{"type": t["neo4j_type"], "name": t["relation"], "domain": t["domain"].split(";"),
          "range": t["range"].split(";"), "aliases": [a for a in t["aliases"].split("; ") if a],
          "support": t["support"]} for t in accepted], indent=2), encoding="utf-8")
    n_rdf = write_turtle(out / "relation_ontology.ttl", v3, types, triples)

    # how many of V3's unnamed co-occurrence links now have a name
    linked = {frozenset((r["subject"], r["object"])) for r in triples if r["status"] == "accepted"}
    vague = {frozenset((r["subject"], r["object"])) for r in read_csv(v3 / "relations.csv")
             if r["method"] == "association"}
    summary = dict(
        evidence_sentences=n_evidence,
        raw_relation_wordings=len(rels) + len(one_off), one_off_phrases_dropped=len(one_off), merges_suggested=len(merges), merges_applied=args.apply_merges, relation_names=len(types),
        accepted_names=len(accepted), candidate_names=len(types) - len(accepted),
        accepted_triples=sum(r["status"] == "accepted" for r in triples), all_triples=len(triples),
        v3_associatedWith_pairs=len(vague), v3_associatedWith_pairs_now_named=len(vague & linked),
        rdf_triples=n_rdf)
    (out / "run_record.json").write_text(json.dumps(dict(
        settings={k: v for k, v in vars(args).items() if k != "score"}, summary=summary,
        input_sha256={f: hashlib.sha256((v3 / f).read_bytes()).hexdigest() for f in
                      ("evidence.csv", "concepts.csv", "concept_merges.csv", "abbreviations.csv",
                       "bank_ontology.ttl", "relations.csv")}), indent=2), encoding="utf-8")

    print("\nRelation ontology")
    for k, n in summary.items():
        print(f"   {k}: {n}")
    print("\nAccepted relation names:")
    for t in accepted[:40]:
        print(f"   {t['support']:>4}  {t['relation']:<28} {t['main_signature']:<24} {t['example_triple']}")
    print(f"\nSaved: {out}")


if __name__ == "__main__":
    main()