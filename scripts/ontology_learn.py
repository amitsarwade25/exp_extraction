"""
Automatic ontology learning from the qualitative findings (deterministic, no LLM, no web calls).

Based on the interns' paper (multi-criteria concept scoring + hybrid relation extraction), adapted to the
bank knowledge graph: the input is extracted_data/qualitative_all.json, the seed words come from
kpi_dictionary.py, and learned classes are placed under a small fixed upper layer.

Run from the project root:
    python -m scripts.ontology_learn                          # all companies in qualitative_all.json
    python -m scripts.ontology_learn --company SBI            # one company
    python -m scripts.ontology_learn --text-field both        # use the verbatim quotes too
    python -m scripts.ontology_learn --min-freq 3 --top-k 300

Needs: pip install spacy rdflib scikit-learn pandas && python -m spacy download en_core_web_sm

Writes to extracted_data/ontology/
    bank_ontology.ttl   learned ontology (Turtle)
    concepts.csv        every kept concept with its scores, frequency, parent, banks
    relations.csv       every relation found, with support and an example sentence.
                        Fill the empty `correct` column (1/0) for ~100 rows to measure precision.

Pipeline (numbers follow the paper):
    1 preprocess     spaCy: sentences, POS, lemmas, dependencies
    2 concepts       noun phrases -> C/NC-value, seed relevance, co-occurrence, LSA -> weighted score (eq. 7)
    3 relations      dependency SVO, Hearst patterns, head-word subsumption, association rules; weak verbs removed
    4 ontology       classes under the upper layer, object properties, cycle-free hierarchy
    5 output         Turtle + CSV for review

Differences from the paper, all deliberate:
    - C-value uses log2(|t|+1) so single-word terms do not score zero.
    - Seed relevance = share of the term's words that are seed words (the paper's |W∩S|/|S| is always tiny).
    - Every score is divided by its maximum before weighting, otherwise C-value (unbounded) swamps the rest.
    - Seed words and the keyword filter come from your KPI dictionary instead of a short generic finance list.
    - Head-word containment ("retail loan" -> "loan") is written as subClassOf, not partOf.
"""
import re, csv, json, math, argparse
from pathlib import Path
from collections import Counter, defaultdict
from itertools import combinations

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BK_NS = "http://bankkg.local/onto#"

# --------------------------------------------------
# 0. Settings you will want to edit
# --------------------------------------------------

WEIGHTS = {"nc": 0.35, "seed": 0.30, "cooc": 0.20, "lsa": 0.15}      # paper eq. 7

BASE_SEEDS = {
    "bank", "banking", "loan", "advance", "deposit", "credit", "lending", "borrowing", "asset", "liability",
    "capital", "equity", "reserve", "liquidity", "risk", "npa", "provision", "interest", "margin", "income",
    "profit", "revenue", "expense", "cost", "dividend", "share", "shareholder", "investor", "investment",
    "portfolio", "security", "bond", "market", "fund", "regulator", "regulatory", "compliance", "governance",
    "board", "committee", "audit", "penalty", "digital", "technology", "cyber", "customer", "retail",
    "corporate", "branch", "sustainability", "climate", "esg", "csr", "inclusion", "merger", "acquisition",
    "subsidiary", "capital", "basel", "rbi", "sebi", "growth", "strategy", "outlook",
}
ORG_WORDS = {"committee", "board", "limited", "ltd", "trust", "subsidiary", "council"}   # -> Entity
HEAD_BLOCK = {"share"}            # "market share" is not a kind of "share": never use these words as a parent
PLURAL_KEEP = {"news", "series", "species", "means", "status", "analysis", "basis", "bonus", "gas"}
SELF_NAME = "reporting bank"      # every mention of the bank itself is mapped to this one class (under Company)
SELF_TERMS = {"bank", "sbi", "icici", "hdfc", "icici bank", "hdfc bank", "state bank"}
ALIASES = [                        # long names split by "of" are collapsed before parsing
    (r"state bank of india", "SBI"), (r"reserve bank of india", "RBI"),
    (r"securities and exchange board of india", "SEBI"), (r"government of india", "Government"),
    (r"insurance regulatory and development authority of india", "IRDAI"),
]
GENERIC_SINGLE = {"difference", "comfort", "amount", "extent", "majority", "portion", "percentage", "india", "indian", "january", "february", "march", "april", "may", "june", "july", "august",
                  "september", "october", "november", "december", "fy", "quarter", "half", "year", "time", "number", "basis", "case", "fact", "way", "part", "area", "line", "level",
                  "one", "lot", "kind", "type", "set", "use", "order", "respect", "regard", "term", "thing",
                  "people", "world", "day", "month", "crore", "lakh", "million", "billion", "percent",
                  "rupee", "rs", "end", "number", "total", "other", "example", "addition"}
NOISE_WORDS = {"page", "section", "table", "figure", "paragraph", "annexure", "chapter", "schedule"}
LEADING_NOISE = {"various", "several", "other", "such", "certain", "more", "most", "many", "some", "any",
                 "all", "each", "every", "same", "further", "own"}
NUMBER_HEADS = {"tier", "level", "stage", "phase", "basel", "category", "class", "stream", "grade"}
KEEP_SURFACE = {"including", "especially", "namely", "such", "as", "and", "or", "other", "like", "except"}
BAD_VERBS = {"be", "have", "do", "make", "see", "know", "use", "play", "obtain", "get", "take", "give", "say",
             "seem", "become", "remain", "need", "want", "go", "come"}
PART_OF_VERBS = {"include", "comprise", "encompass", "consist"}
PREP_OK = {"with", "through", "to", "in", "on", "by", "from", "under", "into", "across", "via", "against"}
REJECT_WORDS = {"crore", "lakh", "rupee", "million", "billion", "percent", "year", "fy"}   # a term containing any of these is not a concept
METRIC_WORDS = {"npa", "casa", "nim", "crar", "roa", "roe", "lcr", "nsfr", "cet1", "pcr", "deposit", "advance",
                "profit", "income", "asset", "investment", "borrowing", "provision", "dividend", "return",
                "capital", "reserve", "liability", "revenue", "expense", "slippage"}

# minimum number of supporting sentences before a relation is written to the .ttl (the CSV keeps everything)
MIN_SUPPORT = {"hearst": 1, "subsumption": 1, "dependency": 2, "partof": 2, "association": 3}

# keyword rules for placing a learned concept under the upper layer; edit freely
REGULATOR_WORDS = {"rbi", "sebi", "irdai", "npci", "nabard", "regulator", "authority", "ministry", "government",
                   "commission", "exchange", "sidbi", "ombudsman"}
SCHEME_WORDS = {"scheme", "yojana", "mission"}

UPPER_CLASSES = {          # keep in sync with the node labels used by kg_loader.py
    "Concept": None, "Metric": "Concept", "Entity": "Concept", "Regulator": "Entity", "Scheme": "Entity",
    "Company": None, "FiscalYear": None, "Report": None, "Finding": None, "Category": None, "Observation": None,
}


# --------------------------------------------------
# 1. Load findings and run spaCy
# --------------------------------------------------

def load_findings(path, company=None):
    records = json.loads(Path(path).read_text(encoding="utf-8"))
    if company:
        records = [r for r in records if r.get("company") == company]
    if not records:
        raise SystemExit(f"No findings in {path}" + (f" for {company}" if company else ""))
    return records


def build_sentences(records, text_field):
    """Unique sentences with the company and category of the finding they came from."""
    fields = ["statement", "source_text"] if text_field == "both" else [text_field]
    seen, out = set(), []
    for r in records:
        for f in fields:
            text = re.sub(r"\s+", " ", str(r.get(f, ""))).strip()
            for pat, rep in ALIASES:
                text = re.sub(pat, rep, text, flags=re.I)
            key = text.lower()
            if len(text) < 20 or key in seen:
                continue
            seen.add(key)
            out.append({"text": text, "company": r.get("company", "?"), "category": r.get("category", "?"),
                        "entities": r.get("entities", [])})
    return out


def load_nlp():
    import spacy
    try:
        return spacy.load("en_core_web_sm", disable=["ner"])
    except OSError:
        raise SystemExit("spaCy model missing. Run: python -m spacy download en_core_web_sm")


def tok_norm(t):
    """Normalised form of one token (lemma), or None for tokens we drop (punctuation, possessive 's)."""
    if t.dep_ == "case" and t.lower_ in ("'s", "\u2019s", "'", "\u2019"):
        return None
    if t.is_punct or t.is_space:
        return None
    w = t.lemma_.lower()
    if t.tag_ in ("VBG", "VBN") and t.dep_ in ("amod", "compound"):
        w = t.lower_                                       # "non-performing", "restructured"
    elif (w == t.lower_ and len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is"))
          and w not in PLURAL_KEEP and t.pos_ in ("NOUN", "PROPN")):
        w = w[:-1]                                         # "npas" -> "npa", "assets" -> "asset"
    return w if re.fullmatch(r"[a-z0-9]+", w) else None


def norm_chunk(span):
    """Noun-chunk -> normalised concept string (lemmatised words) or None if it is not a usable term."""
    toks = list(span)
    while toks and (toks[0].is_stop or toks[0].pos_ in {"DET", "PRON", "NUM", "PUNCT", "SYM", "ADV"}
                    or toks[0].lower_ in LEADING_NOISE):
        toks.pop(0)
    if toks and toks[-1].like_num and len(toks) >= 2 and toks[-2].lower_ in NUMBER_HEADS:
        pass                                              # keep "tier 1", "basel 3"
    else:
        while toks and toks[-1].pos_ not in {"NOUN", "PROPN"}:
            toks.pop()
    if not toks:
        return None
    words = []
    for t in toks:
        if t.is_punct and t.text not in {"-"}:
            return None
        w = tok_norm(t)
        if w is None:
            continue
        words.append(w)
    while len(words) >= 3 and words[0] in {"bank", "sbi"}:
        words.pop(0)                                       # "bank total fund asset" -> "total fund asset"
    if not words or len(words) > 4:
        return None
    if any(re.fullmatch(r"\d{3,}", w) or re.fullmatch(r"(fy|q|h)\d{1,4}", w) for w in words) \
            or all(w.isdigit() for w in words):
        return None
    if " ".join(words) in SELF_TERMS:
        return SELF_NAME
    if any(w in NOISE_WORDS or w in REJECT_WORDS for w in words):
        return None
    if len(words) == 1 and (words[0] in GENERIC_SINGLE or len(words[0]) < 3):
        return None
    if words[0] in LEADING_NOISE:
        return None
    return " ".join(words)


def to_concept(span, term_set):
    """Longest word-suffix of the chunk that is a kept concept ('retail loan portfolio' -> 'loan portfolio')."""
    s = norm_chunk(span)
    if not s:
        return None
    words = s.split()
    for i in range(len(words)):
        cand = " ".join(words[i:])
        if cand in term_set:
            return cand
    return None


def norm_text(doc):
    """Sentence as lemma tokens, so Hearst patterns and term mentions are matched on the same forms as concepts.
    Markers such as 'including' or 'and' stay as written; commas and semicolons are kept as separate tokens."""
    out = []
    for t in doc:
        if t.lower_ in KEEP_SURFACE:
            out.append(t.lower_)
        elif t.text in {",", ";"}:
            out.append(t.text)
        else:
            w = tok_norm(t)
            if w:
                out.append(w)
    return " " + " ".join(out) + " "


# --------------------------------------------------
# 2. Concept extraction and scoring
# --------------------------------------------------

def build_seeds(stop_words):
    seeds = set(BASE_SEEDS)
    kpi_phrases = []
    try:
        try:
            from scripts.kpi_dictionary import METRICS
        except ModuleNotFoundError:
            from kpi_dictionary import METRICS
        for m in METRICS.values():
            for v in m["variants"]:
                kpi_phrases.append(v)
                seeds.update(w for w in v.split() if len(w) > 2 and w not in stop_words)
    except Exception as e:                                 # the learner still works without the dictionary
        print(f"   (kpi_dictionary not used: {e})")
    return seeds - stop_words, kpi_phrases


def collect_candidates(docs, sentences):
    """freq, per-sentence term sets, context words, and which company/category each term appears in."""
    freq, ctx = Counter(), defaultdict(set)
    sent_terms = []
    by_company, by_category = defaultdict(Counter), defaultdict(Counter)
    for doc, meta in zip(docs, sentences):
        terms_here = set()
        for chunk in doc.noun_chunks:
            term = norm_chunk(chunk)
            if not term:
                continue
            freq[term] += 1
            terms_here.add(term)
            lo, hi = max(chunk.start - 3, 0), min(chunk.end + 3, len(doc))
            for t in list(doc[lo:chunk.start]) + list(doc[chunk.end:hi]):
                if not (t.is_stop or t.is_punct):
                    w = tok_norm(t)
                    if w:
                        ctx[term].add(w)
        for term in terms_here:
            by_company[term][meta["company"]] += 1
            by_category[term][meta["category"]] += 1
        sent_terms.append(terms_here)
    return freq, ctx, sent_terms, by_company, by_category


def c_values(freq):
    """Paper eq. 1 (with log2(|t|+1))."""
    containers = defaultdict(list)
    for s in freq:
        words = s.split()
        seen = set()
        for i in range(len(words)):
            for j in range(i + 1, len(words) + 1):
                if j - i == len(words):
                    continue
                sub = " ".join(words[i:j])
                if sub in freq and sub not in seen:
                    seen.add(sub)
                    containers[sub].append(s)
    out = {}
    for t, f in freq.items():
        n = len(t.split())
        base = math.log2(n + 1)
        if containers[t]:
            f = f - sum(freq[s] for s in containers[t]) / len(containers[t])
        out[t] = base * max(f, 0.0)
    return out


def scale(d):
    m = max(d.values()) if d else 0
    return {k: (v / m if m else 0.0) for k, v in d.items()}


def cooccurrence_scores(sent_terms, keep):
    pair = Counter()
    for terms in sent_terms:
        ts = sorted(t for t in terms if t in keep)
        for a, b in combinations(ts, 2):
            pair[(a, b)] += 1
    tot = Counter()
    for (a, b), c in pair.items():
        tot[a] += c
        tot[b] += c
    return scale({t: float(tot.get(t, 0)) for t in keep})


def lsa_scores(sent_terms, keep, n_components=50):
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.decomposition import TruncatedSVD
    docs = [[t for t in terms if t in keep] for terms in sent_terms]
    docs = [d for d in docs if d]
    vocab = sorted(keep)
    if len(docs) < 5 or len(vocab) < 5:
        return {t: 0.0 for t in keep}
    vec = TfidfVectorizer(analyzer=lambda x: x, vocabulary=vocab)
    X = vec.fit_transform(docs)
    k = max(1, min(n_components, X.shape[0] - 1, X.shape[1] - 1))
    svd = TruncatedSVD(n_components=k, random_state=0).fit(X)
    vecs = svd.components_.T * svd.singular_values_
    return scale({t: float(np.linalg.norm(vecs[i])) for i, t in enumerate(vocab)})


def score_terms(freq, ctx, sent_terms, seeds, min_freq, top_k, require_seed):
    freq = Counter(freq)
    self_n = freq.pop(SELF_NAME, 0)            # the bank itself is not a learned concept; it is added at the end
    cv = c_values(freq)
    keep = {t for t, f in freq.items() if f >= min_freq}
    if require_seed:
        keep = {t for t in keep if any(w in seeds for w in t.split())}
    max_ctx = max((len(ctx[t]) for t in keep), default=1) or 1
    nc = {t: cv[t] * (1 + 0.5 * len(ctx[t]) / max_ctx) for t in keep}          # paper eq. 2
    seed = {t: sum(w in seeds for w in t.split()) / len(t.split()) for t in keep}   # eq. 3
    cooc = cooccurrence_scores(sent_terms, keep)                                    # eq. 4
    lsa = lsa_scores(sent_terms, keep)                                              # eqs. 5-6
    nc_s = scale(nc)
    rows = []
    for t in keep:
        score = (WEIGHTS["nc"] * nc_s[t] + WEIGHTS["seed"] * seed[t]
                 + WEIGHTS["cooc"] * cooc.get(t, 0) + WEIGHTS["lsa"] * lsa.get(t, 0))
        rows.append({"term": t, "score": round(score, 4), "freq": freq[t], "nc": round(nc_s[t], 3),
                     "seed": round(seed[t], 3), "cooc": round(cooc.get(t, 0), 3), "lsa": round(lsa.get(t, 0), 3)})
    rows.sort(key=lambda r: (-r["score"], -r["freq"], r["term"]))
    rows = rows[:top_k]
    if self_n:
        rows.append({"term": SELF_NAME, "score": 1.0, "freq": self_n, "nc": 0, "seed": 0, "cooc": 0, "lsa": 0})
    return rows


# --------------------------------------------------
# 3. Relation extraction
# --------------------------------------------------

class Relations:
    """Collects (subject, predicate, object, method) with support count and an example sentence."""
    def __init__(self):
        self.data = {}

    def add(self, s, p, o, method, meta, sent_text):
        if not s or not o or s == o:
            return
        key = (s, p, o, method)
        e = self.data.setdefault(key, {"support": 0, "banks": set(), "example": sent_text[:200]})
        e["support"] += 1
        e["banks"].add(meta["company"])


def mention_regex(term_set):
    alts = "|".join(re.escape(t) for t in sorted(term_set, key=lambda x: (-len(x), x)))
    return re.compile(r"(?<![a-z0-9])(" + alts + r")(?![a-z0-9])")


def find_mentions(rx, text):
    return [(m.start(), m.end(), m.group(1)) for m in rx.finditer(text)]


HEARST_FIRST = re.compile(r"^(?P<left>.+?) ?,? (?:such as|including|especially|namely) (?P<right>.+)$")
HEARST_LAST = re.compile(r"^(?P<right>.+?) ?,? and other (?P<left>.+)$")


def split_enumeration(right):
    return [s.strip() for s in re.split(r" , | ; |,|;| and | or ", right) if s.strip()]


def hearst_relations(rx, ntext, rels, meta, orig):
    body = ntext.strip()
    for pattern, hyper_side in ((HEARST_FIRST, "left"), (HEARST_LAST, "left")):
        m = pattern.match(body)
        if not m:
            continue
        left_m = find_mentions(rx, " " + m.group("left") + " ")
        if not left_m:
            continue
        hyper = left_m[-1][2]                              # concept nearest the marker
        for seg in split_enumeration(m.group("right"))[:8]:
            padded = " " + seg + " "
            ms = find_mentions(rx, padded)
            if not ms or len(seg.split()) > 5:
                break
            start, end, term = max(ms, key=lambda x: x[1] - x[0])
            if (end - start) / max(len(padded) - 2, 1) < 0.6:
                break
            rels.add(term, "isA", hyper, "hearst", meta, orig)


def subsumption_relations(term_set, rels):
    meta = {"company": "-"}
    for t in term_set:
        words = t.split()
        for i in range(1, len(words)):
            head = " ".join(words[i:])
            if head in term_set and head not in HEAD_BLOCK:
                rels.add(t, "isA", head, "subsumption", meta, f"head word of '{t}' is '{head}'")
                break


def dependency_relations(doc, term_set, rels, meta, orig):
    chunk_of = {}
    for ch in doc.noun_chunks:
        for t in ch:
            chunk_of[t.i] = ch

    def concepts_for(tok):
        out = []
        for x in [tok] + list(tok.conjuncts):
            ch = chunk_of.get(x.i)
            c = to_concept(ch, term_set) if ch is not None else None
            if c:
                out.append(c)
        return out

    for v in doc:
        if v.pos_ != "VERB":
            continue
        lemma = v.lemma_.lower()
        if lemma in BAD_VERBS:
            continue
        subs, objs = [], []
        for c in v.children:
            if c.dep_ in {"nsubj", "nsubjpass"}:
                subs += concepts_for(c)
            elif c.dep_ in {"dobj", "attr", "dative"}:
                objs.append((lemma, concepts_for(c)))
            elif c.dep_ == "prep" and c.lower_ in PREP_OK:
                for p in c.children:
                    if p.dep_ == "pobj":
                        objs.append((f"{lemma}_{c.lower_}", concepts_for(p)))
        for pred, targets in objs:
            for s in subs:
                for o in targets:
                    if lemma in PART_OF_VERBS and pred == lemma:
                        rels.add(o, "partOf", s, "partof", meta, orig)       # "X includes Y" -> Y partOf X
                    else:
                        rels.add(s, pred, o, "dependency", meta, orig)


def association_relations(sent_terms, term_set, rels, min_support=3, min_conf=0.3):
    single, pair = Counter(), Counter()
    for terms in sent_terms:
        ts = sorted(t for t in terms if t in term_set and t != SELF_NAME)
        single.update(ts)
        pair.update(combinations(ts, 2))
    meta = {"company": "-"}
    for (a, b), c in pair.items():
        if c < min_support:
            continue
        conf = max(c / single[a], c / single[b])
        if conf < min_conf:
            continue
        e = rels.data.setdefault((a, "associatedWith", b, "association"),
                                 {"support": 0, "banks": set(), "example": f"co-occur in {c} sentences"})
        e["support"] = c


def extract_relations(docs, sentences, sent_terms, term_set):
    rx = mention_regex(term_set)
    rels = Relations()
    for doc, meta in zip(docs, sentences):
        orig = meta["text"]
        hearst_relations(rx, norm_text(doc), rels, meta, orig)
        dependency_relations(doc, term_set, rels, meta, orig)
    subsumption_relations(term_set, rels)
    association_relations(sent_terms, term_set, rels)
    return rels


# --------------------------------------------------
# 4. Build the ontology
# --------------------------------------------------

def camel(term):
    return "".join(w.capitalize() if not w.isupper() else w for w in term.split())


def prop_name(pred):
    parts = pred.split("_")
    return parts[0] + "".join(p.capitalize() for p in parts[1:])


def upper_class_for(term, kpi_phrases, entity_names):
    if term == SELF_NAME:
        return "Company"
    words = term.split()
    padded = f" {term} "
    for v in kpi_phrases:
        if f" {v} " in padded or (len(words) >= 2 and padded.strip() in f" {v} ".strip()):
            return "Metric"
    if term in METRIC_WORDS:
        return "Metric"
    if any(w in ORG_WORDS for w in words):
        return "Entity"
    is_entity = term in entity_names
    if is_entity or any(w in REGULATOR_WORDS for w in words) or "reserve bank" in term:
        if any(w in REGULATOR_WORDS for w in words) or "reserve bank" in term:
            return "Regulator"
        if any(w in SCHEME_WORDS for w in words):
            return "Scheme"
        return "Entity"
    if any(w in SCHEME_WORDS for w in words):
        return "Scheme"
    return "Concept"


def build_hierarchy(rels, term_set):
    """isA / subsumption edges, strongest first, skipping any edge that would create a cycle."""
    edges = sorted(((v["support"], s, o) for (s, p, o, m), v in rels.data.items()
                    if p == "isA" and s in term_set and o in term_set), key=lambda x: (-x[0], x[1], x[2]))
    parents = defaultdict(set)

    def ancestors(x):
        seen, stack = set(), [x]
        while stack:
            for p in parents[stack.pop()]:
                if p not in seen:
                    seen.add(p)
                    stack.append(p)
        return seen

    dropped = 0
    for _, child, parent in edges:
        if child == parent or child in ancestors(parent):
            dropped += 1
            continue
        parents[child].add(parent)
    return parents, dropped


def build_graph(concepts, rels, parents, kpi_phrases, entity_names, by_company, by_category, args):
    from rdflib import Graph, Namespace, Literal, RDF, RDFS, OWL, XSD
    from rdflib.namespace import SKOS
    BK = Namespace(BK_NS)
    g = Graph()
    g.bind("bk", BK); g.bind("owl", OWL); g.bind("skos", SKOS)
    g.add((BK.BankOntology, RDF.type, OWL.Ontology))
    g.add((BK.BankOntology, RDFS.comment, Literal(
        f"Learned from {args.input} (companies: {args.company or 'all'}) with ontology_learn.py")))

    for name, parent in UPPER_CLASSES.items():
        g.add((BK[name], RDF.type, OWL.Class))
        g.add((BK[name], RDFS.label, Literal(name)))
        if parent:
            g.add((BK[name], RDFS.subClassOf, BK[parent]))

    ids, used = {}, set()
    for c in concepts:
        cid = camel(c["term"])
        while cid in used or cid in UPPER_CLASSES:
            cid += "_"
        used.add(cid)
        ids[c["term"]] = cid

    for c in concepts:
        t, cid = c["term"], ids[c["term"]]
        node = BK[cid]
        g.add((node, RDF.type, OWL.Class))
        g.add((node, RDFS.label, Literal(t)))
        g.add((node, SKOS.prefLabel, Literal(t)))
        g.add((node, BK.frequency, Literal(c["freq"], datatype=XSD.integer)))
        g.add((node, BK.score, Literal(c["score"], datatype=XSD.decimal)))
        if by_category[t]:
            g.add((node, BK.mainCategory, Literal(by_category[t].most_common(1)[0][0])))
        if by_company[t]:
            g.add((node, BK.reportedBy, Literal(";".join(sorted(by_company[t])))))
        if parents.get(t):
            for p in sorted(parents[t]):
                g.add((node, RDFS.subClassOf, BK[ids[p]]))
        else:
            g.add((node, RDFS.subClassOf, BK[upper_class_for(t, kpi_phrases, entity_names)]))

    written = Counter()
    for (s, p, o, method), v in sorted(rels.data.items(), key=lambda kv: (-kv[1]["support"], kv[0])):
        if s not in ids or o not in ids or p == "isA":
            continue
        if v["support"] < MIN_SUPPORT[method]:
            continue
        prop = BK[prop_name(p)]
        if (prop, RDF.type, OWL.ObjectProperty) not in g:
            g.add((prop, RDF.type, OWL.ObjectProperty))
            g.add((prop, RDFS.label, Literal(p.replace("_", " "))))
        g.add((BK[ids[s]], prop, BK[ids[o]]))
        written[method] += 1
    return g, ids, written


# --------------------------------------------------
# 5. Main
# --------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default=str(PROJECT_ROOT / "extracted_data" / "qualitative_all.json"))
    ap.add_argument("--out", default=str(PROJECT_ROOT / "extracted_data" / "ontology"))
    ap.add_argument("--company", help="SBI, ICICI or HDFC; default = all in the file")
    ap.add_argument("--text-field", choices=["statement", "source_text", "both"], default="statement")
    ap.add_argument("--min-freq", type=int, default=2, help="a term must occur in at least this many noun phrases")
    ap.add_argument("--top-k", type=int, default=400, help="keep this many best-scoring concepts")
    ap.add_argument("--require-seed", action="store_true", help="drop terms with no seed word (paper's strict filter)")
    ap.add_argument("--limit", type=int, help="use only the first N findings (quick trial)")
    args = ap.parse_args()

    records = load_findings(args.input, args.company)
    if args.limit:
        records = records[:args.limit]
    sentences = build_sentences(records, args.text_field)
    print(f"{len(records)} findings -> {len(sentences)} unique sentences "
          f"({', '.join(sorted({r.get('company', '?') for r in records}))})")

    nlp = load_nlp()
    docs = list(nlp.pipe([s["text"] for s in sentences], batch_size=64))
    seeds, kpi_phrases = build_seeds(nlp.Defaults.stop_words)
    print(f"{len(seeds)} seed words, {len(kpi_phrases)} KPI phrases")

    freq, ctx, sent_terms, by_company, by_category = collect_candidates(docs, sentences)
    concepts = score_terms(freq, ctx, sent_terms, seeds, args.min_freq, args.top_k, args.require_seed)
    term_set = {c["term"] for c in concepts}
    print(f"{len(freq)} candidate terms -> {len(concepts)} kept (min-freq {args.min_freq}, top-k {args.top_k})")
    if not concepts:
        raise SystemExit("No concepts kept. Lower --min-freq or run on more findings.")

    rels = extract_relations(docs, sentences, sent_terms, term_set)
    parents, dropped = build_hierarchy(rels, term_set)

    entity_names = {re.sub(r"[^a-z0-9 ]", " ", e.lower()).strip() for s in sentences for e in s["entities"]}
    entity_names = {re.sub(r"\s+", " ", e) for e in entity_names if e}
    g, ids, written = build_graph(concepts, rels, parents, kpi_phrases, entity_names, by_company, by_category, args)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    g.serialize(destination=str(out / "bank_ontology.ttl"), format="turtle")

    with open(out / "concepts.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["term", "score", "freq", "nc", "seed", "cooc", "lsa", "parent", "upper_class", "main_category", "banks"])
        for c in concepts:
            t = c["term"]
            parent = "; ".join(sorted(parents.get(t, [])))
            w.writerow([t, c["score"], c["freq"], c["nc"], c["seed"], c["cooc"], c["lsa"], parent,
                        "" if parent else upper_class_for(t, kpi_phrases, entity_names),
                        by_category[t].most_common(1)[0][0] if by_category[t] else "",
                        ";".join(sorted(by_company[t]))])

    with open(out / "relations.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["subject", "predicate", "object", "method", "support", "banks", "in_ttl", "example", "correct"])
        for (s, p, o, m), v in sorted(rels.data.items(), key=lambda kv: (-kv[1]["support"], kv[0])):
            in_ttl = s in ids and o in ids and (p == "isA" or v["support"] >= MIN_SUPPORT[m])
            w.writerow([s, p, o, m, v["support"], ";".join(sorted(v["banks"])), int(in_ttl), v["example"], ""])

    methods = Counter(m for (_, _, _, m) in rels.data)
    print(f"\nRelations found: {dict(methods)} | hierarchy edges: {sum(len(v) for v in parents.values())} "
          f"({dropped} dropped to avoid cycles) | object-property triples in .ttl: {dict(written)}")
    print(f"Ontology: {len(g)} triples, {len(concepts)} learned classes -> {out / 'bank_ontology.ttl'}")
    print("\nTop concepts:")
    for c in concepts[:15]:
        print(f"  {c['score']:.3f}  freq={c['freq']:<4} {c['term']}")
    top_rel = [(k, v) for k, v in sorted(rels.data.items(), key=lambda kv: -kv[1]["support"])
               if k[3] in ("hearst", "dependency", "partof")][:10]
    print("\nTop relations:")
    for (s, p, o, m), v in top_rel:
        print(f"  ({s}) -[{p}]-> ({o})  [{m}, support {v['support']}]")


if __name__ == "__main__":
    main()