"""
Build integration_v4: the cleaned, classified, evidence-linked ontology on top of the frozen V3 concepts and
Relations V2. Deterministic, no LLM. Never writes to integration_v3 or relations_v2.

Run from the project root:
    python -m scripts.integrate_v4
    python -m scripts.validate_v4

Needs what relation_ontology.py needs (spaCy en_core_web_lg, nltk wordnet + stopwords, rdflib) and wordfreq.

Reads   extracted_data/ontology/integration_v3/   concepts, relations, evidence, evidence_concepts, concept_merges,
                                                  abbreviations, metric_concept_mapping (.csv)
        extracted_data/ontology/relations_v2/     relation_types, relation_triples, relation_merges (.csv)
        scripts/kpi_dictionary.py, and extracted_data/extracted_all.csv or extracted_investor.json when present
Writes  extracted_data/ontology/integration_v4/   files are listed in REPORT.md

Stages
    1 parse       one spaCy pass over the V3 evidence; the V2 extraction is repeated and must equal the frozen triples
    2 clean       noise / merge / instance / generic decisions, each with its reason (concept_mapping.csv)
    3 hierarchy   every V3 isA and partOf edge is kept, retyped or rejected with a reason (hierarchy.csv)
    4 classify    manual upper classes only; conflicting evidence stays "uncertain" (concepts.csv)
    5 relations   modality per sentence, assertions per bank and modality (relation_evidence.csv, assertions.csv)
    6 types       observed domain/range from the new classes (relation_types.csv)
    7 properties  datatype properties, KPI definitions, quantity mentions
    8 export      ontology_v4.ttl (schema), facts_v4.ttl, statements_v4.ttl, JSON, run record
"""
import re, csv, json, time, difflib, hashlib, argparse, platform
from pathlib import Path
from collections import Counter, defaultdict

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ONTOLOGY_DIR = PROJECT_ROOT / "extracted_data" / "ontology"

# --------------------------------------------------
# 0. Settings. Everything set by hand in V4 is in this block and is copied into run_record.json.
# --------------------------------------------------

SETTINGS = dict(
    abbreviation_share=0.60,      # an ambiguous abbreviation is expanded only if one expansion has this share
    fixed_phrase_share=0.60,      # noun used mostly inside fixed phrases ("in accordance with", "in place") = noise
    per_unit_share=0.60,          # noun used mostly after "per" ("per cent", "per annum") = unit, not concept
    entity_label_share=0.60,      # share of mentions that spaCy labels as a name before a term can be an instance
    capitalised_share=0.90,       # ... and share of mentions written with capitals
    fixed_phrase_mentions=10,     # ... and only when it is mentioned at least this often
    agent_share=0.60,             # share of WordNet's sense counts that must be a person or organisation
    generic_zipf=4.5,             # very common single words without a class are flagged generic (kept, flagged)
    metric_min_sentences=3,       # new metric: at least this many sentences give the term a value with a unit ...
    metric_min_share=0.15,        # ... and at least this share of its sentences
    top_senses=3,                 # WordNet senses considered when checking "X such as Y"
    part_min_support=3,           # sentences needed to accept "X includes Y" as part-whole
    class_share=0.10,             # class listed in observed domain/range from this share of the evidence
)
# English grammar lists (not banking terms) that split V2's "planned" into finer modality
ASPECT_VERBS = {"continue", "start", "begin", "keep", "remain", "help", "serve", "manage", "proceed", "go", "come", "use",
                "cease"}
INTENT_VERBS = {"aim", "plan", "intend", "propose", "seek", "strive", "endeavour", "endeavor", "aspire", "commit", "expect",
                "target", "wish", "poise", "look", "hope", "want", "prepare", "decide", "resolve", "dedicate",
                "committed", "poised", "dedicated", "ready", "set", "position", "positioned", "try", "attempt"}
OBLIGATION_VERBS = {"require", "need", "mandate", "oblige", "entitle", "responsible", "liable", "bind", "advise", "request"}
OBLIGATION_AUX = {"must", "should", "shall"}
FUTURE_AUX = {"will"}
POSSIBLE_AUX = {"may", "might", "can", "could", "would"}
NAME_LABELS = {"PERSON", "ORG", "GPE", "LOC", "FAC", "LAW", "PRODUCT", "EVENT", "WORK_OF_ART", "NORP"}
ABSTRACT_FIELDS = {"cognition", "attribute", "relation", "Tops", "state", "act", "event", "time", "shape", "quantity",
                   "communication", "location", "group", "process", "phenomenon"}
UNIT_PATTERNS = [("percent", r"per cent|percent|%"), ("basis_points", r"basis points?|\bbps\b"),
                 ("inr", r"₹|\brs\.?\b|\binr\b|crore|lakh"), ("usd", r"us\$|\$|\busd\b"),
                 ("scale", r"\bmillion\b|\bbillion\b|\btrillion\b"), ("times", r"\btimes\b")]
UNIT_HEADS = r"cent|percent|%|crores?|lakhs?|millions?|billions?|trillions?|points?|bps|times|₹|rs\.?|inr"
PLACES = {"GPE", "LOC", "FAC"}
BANK_CODES = {"state bank of india": "SBI", "icici bank": "ICICI", "hdfc bank": "HDFC"}
BANK_NAMES = {"SBI": "State Bank of India", "ICICI": "ICICI Bank", "HDFC": "HDFC Bank"}

BK_NS = "http://bankkg.local/onto#"
REL_NS = "http://bankkg.local/relation#"
KPI_NS = "http://bankkg.local/metric#"
FACT_NS = "http://bankkg.local/fact#"
EV_NS = "http://bankkg.local/evidence#"
V4_IRI = "http://bankkg.local/onto/v4"


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def write_csv(path, rows, fields=None):
    fields = fields or (list(rows[0]) if rows else [])
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def short_id(*parts):
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:20]


# --------------------------------------------------
# 1. Parse once, repeat the V2 extraction, recover modality
# --------------------------------------------------

class ParsedOnce:
    """Stands in for the spaCy model inside relation_ontology.extract(), so the text is parsed only once."""
    def __init__(self, docs):
        self.docs = docs

    def pipe(self, texts, batch_size=64):
        for t in texts:
            yield self.docs[t]


def fine_modality(v):
    """asserted / planned / possible / obligation / uncertain, for one verb. V2 only had asserted / planned."""
    x = v
    for _ in range(6):
        for c in x.children:
            if c.dep_ == "aux":
                w = c.lower_
                if w in OBLIGATION_AUX:
                    return "obligation"
                if w in FUTURE_AUX:
                    return "planned"
                if w in POSSIBLE_AUX:
                    return "possible"
        if x.dep_ == "xcomp":
            governor = x.head.lemma_.lower()
            if governor in INTENT_VERBS:
                return "planned"
            if governor in OBLIGATION_VERBS:
                return "obligation"
            if governor not in ASPECT_VERBS:
                return "uncertain"
            x = x.head                                   # "continues to invest": look at "continues"
        elif x.dep_ == "conj" and x.head.pos_ in {"VERB", "AUX"}:
            x = x.head
        else:
            return "asserted"
    return "asserted"


def parse(evidence, model):
    import spacy
    try:
        nlp = spacy.load(model)
    except OSError:
        raise SystemExit(f"spaCy model missing. Run: python -m spacy download {model}")
    texts = list(dict.fromkeys(r["normalized_text"] for r in evidence))
    docs = {}
    for text, doc in zip(texts, nlp.pipe(texts, batch_size=64)):
        doc.tensor = doc.tensor[:0]
        docs[text] = doc
        if len(docs) % 2000 == 0:
            print(f"   parsed {len(docs)} of {len(texts)} sentences", flush=True)
    return docs


def rerun_v2(ro, v3, out, docs, model):
    """V2's own extraction code, run twice on the same parse: V2 modality, then finer modality."""
    import spacy
    args = argparse.Namespace(model=model, no_we=False, keep_auditor=False, out=str(out), min_support=3)
    original_load, original_modality = spacy.load, ro.modality
    spacy.load = lambda *a, **k: ParsedOnce(docs)
    try:
        coarse, participles, _, lexicon, self_name, _ = ro.extract(v3, args)
        ro.modality = fine_modality
        fine = ro.extract(v3, args)[0]
    finally:
        spacy.load, ro.modality = original_load, original_modality

    def flat(rels):
        out_ = {}
        for key, rows in rels.items():
            if key[2] and key[1] not in ro.LIGHT_VERBS and len({e for r in rows for e in r["evidence"]}) < 3:
                continue
            name = ro.camel(ro.label_for(key, participles))
            for r in rows:
                out_[(r["s"], name, r["o"])] = dict(r["evidence"])
        return out_
    return flat(coarse), flat(fine), lexicon, self_name


def check_v2(coarse, triples):
    """Stop if the repeated extraction is not the frozen V2: modality could then belong to other sentences."""
    differences = []
    for r in triples:
        got = coarse.get((r["subject"], r["relation"], r["object"]))
        if got is None or set(got) != set(r["evidence_ids"].split(";")) \
                or ("asserted" if "asserted" in got.values() else "planned") != r["modality"]:
            differences.append((r["subject"], r["relation"], r["object"]))
    if differences or len(coarse) != len(triples):
        raise SystemExit(f"The V2 extraction could not be reproduced ({len(differences)} of {len(triples)} triples "
                         f"differ, {len(coarse)} found). Use the same spaCy version, model and scripts as for "
                         f"relations_v2. First differences: {differences[:5]}")


# --------------------------------------------------
# 2. What the text says about each concept
# --------------------------------------------------

def quantity_in(tok):
    """'₹ 1,234 crore', '14.6 per cent' below this token -> (text, unit) or None."""
    if not (tok.like_num or tok.pos_ in {"NUM", "SYM"} or re.fullmatch(UNIT_HEADS, tok.lower_)):
        return None                                      # "in the nature of debentures of ₹ 5 crore" gives nature no value
    span = [t for t in tok.subtree if abs(t.i - tok.i) <= 6]
    if not any(t.like_num for t in span):
        return None
    text = " ".join(t.text for t in span)
    for unit, pattern in UNIT_PATTERNS:
        if re.search(pattern, text, re.I):
            return text, unit
    return None


def value_of(root):
    """A value the sentence gives to this noun: 'ROE of 14.6 per cent', 'deposits grew by 12 per cent'."""
    for c in root.children:
        if c.dep_ == "prep" and c.lower_ in {"of", "at"}:
            for p in c.children:
                if p.dep_ == "pobj" and quantity_in(p):
                    return quantity_in(p)
    v = root.head
    if root.dep_ in {"nsubj", "nsubjpass"}:
        for c in v.children:
            if c.i > v.i and c.dep_ in {"attr", "dobj", "npadvmod", "acomp"} and quantity_in(c):
                return quantity_in(c)
            if c.dep_ == "prep" and c.lower_ in {"at", "to", "by"}:
                for p in c.children:
                    if p.dep_ == "pobj" and quantity_in(p):
                        return quantity_in(p)
    return None


def observe(evidence, docs, ol, ro, v3, terms, fixed, lexicon):
    """Mentions of every V3 concept: names, capitals, plurals, fixed phrases, possessives and values."""
    aliases = {r["alternative_label"]: r["canonical_concept"] for r in read_csv(v3 / "concept_merges.csv")}
    abbreviations = defaultdict(dict)
    for r in read_csv(v3 / "abbreviations.csv"):
        if r["status"] == "accepted":
            abbreviations[r["bank"]][r["abbreviation"].lower()] = r["canonical_concept"]
    seen = defaultdict(lambda: dict(n=0, labels=Counter(), capital=0, plural=0, indefinite=0, fixed=0, per=0,
                                    possessive=0, verb_surface=0, sentences=set(), valued=set()))
    quantities = []
    idioms = {(a, n) for a, n, _ in fixed}
    for meta in evidence:
        doc = docs[meta["normalized_text"]]
        ol._SELF = ol.SELF_BY_COMPANY.get(meta["company"], ol.SELF_TERMS)
        ol._ACTIVE_ABBREVIATIONS = abbreviations.get(meta["company"], {})
        for ch in doc.noun_chunks:
            term = ol.norm_chunk(ch)
            term = aliases.get(term, term) if term else None
            if term not in terms:
                continue
            s, root = seen[term], ch.root
            s["n"] += 1
            s["sentences"].add(meta["evidence_id"])
            if root.ent_type_:
                s["labels"][root.ent_type_] += 1
            words = [t for t in ch if t.is_alpha and not t.is_stop]
            s["capital"] += bool(words) and all(t.text[0].isupper() for t in words)
            s["plural"] += root.tag_ in {"NNS", "NNPS"}
            s["indefinite"] += any(t.lower_ in {"a", "an", "each", "every", "any", "no"} for t in ch)
            s["possessive"] += any(t.dep_ == "case" for t in ch) and any(t.lower_ == "bank" for t in ch)
            before = doc[root.left_edge.i - 1].lower_ if root.left_edge.i else ""
            as_per = root.left_edge.i > 1 and doc[root.left_edge.i - 2].lower_ == "as"
            s["per"] += before == "per" and not as_per and ro.bare(root)
            if root.dep_ == "pobj" and ro.bare(root):
                prep = root.head.lower_
                s["fixed"] += (prep, root.lemma_.lower()) in idioms or lexicon.is_adverb(f"{prep} {root.lower_}")
            s["verb_surface"] += not root.lower_.endswith("ing") and bool(lexicon.wn.morphy(root.lower_, "v")) and not lexicon.wn.synsets(root.lower_, "n")
            value = value_of(root)
            if value:
                s["valued"].add(meta["evidence_id"])
                quantities.append(dict(concept=term, value_text=value[0], unit=value[1], bank=meta["company"],
                                       fiscal_year=meta["report_year"], evidence_id=meta["evidence_id"],
                                       sentence=meta["text"]))
    return seen, quantities


# --------------------------------------------------
# 3. Lexical helpers
# --------------------------------------------------

PREPOSITIONS = {"of", "for", "to", "in", "with", "by"}


PROTECTED = set()                 # terms of art: V3 found a defined abbreviation for them (AFS = available for sale)


def head_of(term):
    """Head noun: last word, or the last word before a preposition ('market value of equity' -> value)."""
    for t in PROTECTED:
        if term.startswith(t + " ") and any(w in PREPOSITIONS for w in t.split()):
            return term.split()[-1]                      # "available for sale reserve" -> reserve
    words = term.split()
    for i, w in enumerate(words):
        if w in PREPOSITIONS and i:
            return words[i - 1]
    return words[-1]


class Lexicon:
    def __init__(self, wn):
        self.wn, self.expansions, self.gathering = wn, {}, wn.synset("gathering.n.01")
        self.agents = {wn.synset(s) for s in ("person.n.01", "organization.n.01", "social_group.n.01")}

    def senses(self, term):
        """Senses of the whole term if WordNet has it, otherwise of its head."""
        whole = self.wn.synsets(term.replace(" ", "_"), pos="n")
        return whole or self.wn.synsets(head_of(term), pos="n")

    def closure(self, sense):
        return {sense} | set(sense.closure(lambda s: s.hypernyms() + s.instance_hypernyms()))

    def is_agent(self, term):
        """Mostly a person or organisation: weighted by how often WordNet's corpus uses each sense."""
        words = term.split()
        if words[-1] in self.expansions:                 # NPA is not the National People's Army
            term = self.expansions[words[-1]]
        if not self.compositional(term):
            return False
        whole = self.wn.synsets(term.replace(" ", "_"), pos="n")
        head = head_of(term) if not whole else term.replace(" ", "_")
        total = agent = 0.0
        for sense in whole or self.wn.synsets(head, pos="n"):
            weight = 0.5 + sum(l.count() for l in sense.lemmas() if l.name().lower() == head)
            total += weight
            up = self.closure(sense)
            agent += weight * (bool(up & self.agents) and self.gathering not in up)
        return total > 0 and agent / total >= SETTINGS["agent_share"]

    def compositional(self, term):
        """False for set phrases such as 'know your customer', whose last word does not say what they are."""
        return not any(w in {"your", "our", "my", "their"} for w in term.split())

    def field(self, term):
        s = self.senses(term)
        return s[0].lexname().split(".")[1] if s else ""

    def kind_of(self, child, parent, top):
        """WordNet lists some common sense of child below some common sense of parent."""
        targets = set(self.senses(parent)[:top])
        return any(self.closure(s) & targets for s in self.senses(child)[:top])


# --------------------------------------------------
# 4. Concept cleaning
# --------------------------------------------------

def singular(expansion, wn):
    words = expansion.split()
    base = wn.morphy(words[-1], "n")
    return " ".join(words[:-1] + [base or words[-1]])


def is_subsequence(short, long):
    letters = iter(long.replace(" ", ""))
    return all(c in letters for c in short)


def abbreviation_expansions(rows, wn):
    """token -> (expansion, share). Uses V3's records, including those rejected only for their initials (ALCO)."""
    votes = defaultdict(Counter)
    for r in rows:
        short = r["abbreviation"].lower()
        if r["status"] != "rejected":
            votes[short][singular(r["canonical_concept"], wn)] += int(r["support"])
        elif r["reason"] == "initial alignment mismatch":
            text = " ".join(re.findall(r"[a-z]+", r["original_expansion"].lower()))
            if text and text[0] == short[0] and is_subsequence(short, text):
                votes[short][singular(text, wn)] += int(r["support"])
    out = {}
    for short, c in votes.items():
        best, n = c.most_common(1)[0]
        if sum(c.values()) >= 2:
            out[short] = (best, n / sum(c.values()), dict(c))
    return out


def clean_concepts(rows, seen, abbreviation_rows, lex, lexicon, ro, function_words, self_name, regulator_words):
    """term -> dict(action, target, reason). Actions: keep, merge, instance, noise. Nothing is deleted silently."""
    wn, terms = lex.wn, {r["term"]: r for r in rows}
    freq = {t: int(r["freq"]) for t, r in terms.items()}
    partitive = ro.TRANSPARENT | ro.QUANTITY
    decision = {}

    def decide(term, action, reason, target=""):
        decision.setdefault(term, dict(action=action, target=target, reason=reason))

    decide(self_name, "keep", "the reporting bank; replaced by SBI, ICICI or HDFC in every assertion")

    # --- noise: strings that are not things
    for t in terms:
        s, n, head = seen[t], max(seen[t]["n"], 1), head_of(t)
        if t in PROTECTED or any(t.startswith(p + " ") for p in PROTECTED):
            continue                                       # terms of art such as "available for sale" are never noise
        if t.split()[0] in function_words:
            decide(t, "noise", "starts with a function word")
        elif s["plural"] == 0 and (lexicon.is_adverb(t) or lexicon.is_adverb(t.split()[-1])
                                   and not wn.synsets(t.split()[-1], "n")):
            decide(t, "noise", "adverbial expression")
        elif t.split()[-1] in partitive:
            decide(t, "noise", "measure or partitive noun")
        elif s["per"] / n >= SETTINGS["per_unit_share"]:
            decide(t, "noise", "unit used after 'per'")
        elif s["n"] and s["verb_surface"] / n >= 0.5:
            decide(t, "noise", "a verb parsed as a noun")
        elif s["plural"] == 0 and not head.endswith("ing") and wn.synsets(head) \
                and not wn.synsets(head, "n"):
            decide(t, "noise", "head word is not a noun")
        elif len(t.split()) == 1 and n >= SETTINGS["fixed_phrase_mentions"] and s["fixed"] / n >= SETTINGS["fixed_phrase_share"]:
            decide(t, "noise", "used mainly inside fixed phrases")

    # --- instances: names of one particular thing
    expansions = abbreviation_expansions(abbreviation_rows, wn)

    def proper(word):
        """A word that names something: 'india' in WordNet's instances, or unknown to WordNet and not an acronym."""
        senses = wn.synsets(word, "n")
        if senses:
            return all(x.instance_hypernyms() for x in senses)
        return not wn.synsets(word) and word not in expansions and word not in function_words and len(word) > 3

    for t in terms:
        if t in decision:
            continue
        s, n = seen[t], max(seen[t]["n"], 1)
        named = sum(s["labels"][x] for x in NAME_LABELS)
        if not named or named / n < SETTINGS["entity_label_share"] or s["capital"] / n < SETTINGS["capitalised_share"]:
            continue
        label = s["labels"].most_common(1)[0][0]
        if s["indefinite"] or s["plural"] / n > 0.2:
            continue
        has_name = any(proper(w) for w in t.split()) or \
            t in expansions and any(proper(w) for w in expansions[t][0].split())
        if label == "PERSON" and not wn.synsets(t.split()[-1], "n") or label == "LAW" or has_name \
                or head_of(t) in regulator_words and len(t.split()) > 1:
            if label in PLACES and not wn.synsets(t.replace(" ", "_"), "n"):
                label = "name of unclear type"
            decide(t, "instance", f"proper name ({label}, {named} of {s['n']} mentions)", label)

    # --- duplicates
    alive = [t for t in terms if t not in decision]
    known = set(alive) | {t for t, d in decision.items() if d["action"] == "instance"}

    def merge(term, target, reason):
        if target != term and target in terms and decision.get(target, {}).get("action") != "noise":
            decide(term, "merge", reason, target)
            return True
        return False

    for t in sorted(known, key=lambda x: (freq[x], x)):
        if t in decision and decision[t]["action"] != "instance":
            continue
        words = t.split()
        for i, w in enumerate(words):
            if w in expansions and expansions[w][1] >= SETTINGS["abbreviation_share"]:
                full = " ".join(words[:i] + [expansions[w][0]] + words[i + 1:])
                if full in terms and full != t:
                    if t in decision:
                        del decision[t]
                    if merge(t, full, f"abbreviation: {w.upper()} = {expansions[w][0]} "
                                      f"({expansions[w][1]:.0%} of definitions)"):
                        break
        if t in decision:
            continue
        base = wn.morphy(words[-1], "n")
        if base and base != words[-1] and " ".join(words[:-1] + [base]) in terms:
            merge(t, " ".join(words[:-1] + [base]), "plural of an existing concept")
            continue
        if words[0] == "bank" and len(words) > 1 and seen[t]["possessive"] / max(seen[t]["n"], 1) >= 0.5 \
                and not wn.synsets("_".join(words), "n"):
            merge(t, " ".join(words[1:]), "'the Bank's X' is X")

    # spelling and synonym variants: exactly one word differs, and WordNet gives both words the same senses
    by_shape = defaultdict(list)
    for t in terms:
        if t not in decision:
            words = t.split()
            for i in range(len(words)):
                by_shape[(tuple(words[:i]), tuple(words[i + 1:]))].append((words[i], t))
    for shape, group in sorted(by_shape.items()):
        for x in range(len(group)):
            for y in range(x + 1, len(group)):
                (a, ta), (b, tb) = group[x], group[y]
                if ta in decision or tb in decision or ta == tb:
                    continue
                sa, sb = set(wn.synsets(a, "n")), set(wn.synsets(b, "n"))
                close = difflib.SequenceMatcher(None, a, b).ratio() >= 0.8
                same = bool(sa) and bool(sb) and (sa == sb or close and (sa <= sb or sb <= sa))
                related = len(shape[0]) + len(shape[1]) >= 2 and any(
                    l2.name() == b or l3.name() == b
                    for s1 in wn.synsets(a) for l1 in s1.lemmas() if l1.name() == a
                    for l2 in l1.derivationally_related_forms() + l1.pertainyms()
                    for l3 in l2.derivationally_related_forms() + l2.pertainyms() + [l2])
                if same or related:
                    keep, drop = sorted((ta, tb), key=lambda t: (-freq[t], len(t), t))
                    merge(drop, keep, "spelling variant or exact WordNet synonym" if same
                          else "same phrase with a derived word form")
    for t in terms:
        decide(t, "keep", "")
    # follow chains: a -> b -> c
    for t, d in decision.items():
        hops = 0
        while d["action"] == "merge" and decision[d["target"]]["action"] == "merge" and hops < 10:
            d["target"] = decision[d["target"]]["target"]
            hops += 1
    return decision, expansions


# --------------------------------------------------
# 5. Classification under the manual upper classes
# --------------------------------------------------

def kpi_labels():
    try:
        from scripts.kpi_dictionary import METRICS, DERIVED
    except ModuleNotFoundError:
        from kpi_dictionary import METRICS, DERIVED
    return METRICS, DERIVED


def own_class(term, s, lex, ol, kpi_terms, individual_label=""):
    """(class, confidence, evidence) from the concept's own signals, or ('', reason) when there is none."""
    head, n = head_of(term), max(s["n"], 1)
    names = sum(s["labels"][x] for x in ("ORG", "PERSON", "NORP")) / n
    agent = lex.is_agent(term)
    valued, share = len(s["valued"]), len(s["valued"]) / max(len(s["sentences"]), 1)
    votes = {}

    if term in {"regulator", "scheme", "entity", "metric", "report"}:
        return term.capitalize(), "high", "the learned concept is the manual class itself"
    if term in BANK_CODES:
        return "Company", "high", "one of the reporting banks"
    if individual_label in PLACES:
        return "", "", "a place: no manual upper class for places"
    if individual_label == "PERSON":
        return "Entity", "high", "person name"
    if head in ol.REGULATOR_WORDS or term in {"reserve bank of india"}:
        if names >= 0.5 or agent and names >= 0.2:
            votes["Regulator"] = "V3 regulator word as head, and " + ("WordNet: organisation" if agent else "named as an organisation")
        else:
            votes["?Regulator"] = "V3 regulator word, but nothing shows an organisation"
    if head in ol.SCHEME_WORDS:
        votes["Scheme"] = "V3 scheme word as head"
    if head in ol.ORG_WORDS:
        if agent or names >= 0.2:
            votes["Entity"] = "V3 organisation word as head, confirmed by " + ("WordNet" if agent else "name labels")
        else:
            votes["?Entity"] = "V3 organisation word, but nothing shows an organisation"
    elif agent and "Regulator" not in votes:
        votes["Entity"] = "WordNet: person, organisation or social group"
    if head == "report":
        votes["Report"] = "head word 'report'"
    if term in kpi_terms:
        votes["Metric"] = "label in the KPI dictionary"
    elif head in ol.METRIC_WORDS:
        votes["Metric"] = "V3 metric word as head" + (f", given a value in {valued} sentences" if valued
                                                      else " only: no sentence gives it a value")
    elif valued >= SETTINGS["metric_min_sentences"] and share >= SETTINGS["metric_min_share"] and not agent:
        votes["Metric"] = f"given a value with a unit in {valued} of {len(s['sentences'])} sentences"

    firm = [v for v in votes if not v.startswith("?")]
    if len(firm) > 1:
        return "", "uncertain", "conflict: " + "; ".join(f"{k} ({v})" for k, v in votes.items())
    if firm:
        c = firm[0]
        strong = c in {"Scheme", "Report"} or "confirmed" in votes[c] or "KPI" in votes[c] or "and WordNet" in votes[c] \
            or "and named" in votes[c] or valued >= 3 or names >= 0.5
        return c, "high" if strong else "low" if "only: no sentence" in votes[c] else "medium", votes[c]
    if votes:
        k, v = next(iter(votes.items()))
        return "", "uncertain", f"possible {k[1:]}: {v}"
    return "", "", ""


ANCESTORS = {"Regulator": {"Entity"}, "Scheme": {"Entity"}, "Metric": set(), "Entity": set(), "Report": set(), "Company": set()}


def compatible(a, b):
    return not a or not b or a == b or b in ANCESTORS[a] or a in ANCESTORS[b]


# --------------------------------------------------
# 6. Hierarchy
# --------------------------------------------------

def refine_hierarchy(relation_rows, decision, own, seen, lex, head_block, generic):
    """Every V3 isA / partOf row -> one row with a relation type, a status and a reason."""
    def final(t):
        return decision[t]["target"] if decision[t]["action"] == "merge" else t

    rows, patterns = [], defaultdict(set)
    for r in relation_rows:
        if r["method"] in {"hearst", "partof"}:
            patterns[(final(r["subject"]), final(r["object"]))].add(r["method"])
    both_patterns = {k for k, v in patterns.items() if len(v) == 2}
    for r in relation_rows:
        if r["predicate"] not in {"isA", "partOf"}:
            continue
        c0, p0 = r["subject"], r["object"]
        c, p, method, support = final(c0), final(p0), r["method"], int(r["support"])
        row = dict(child=c, parent=p, relation="", status="", reason="", method=method, support=support,
                   v3_child=c0, v3_parent=p0, example=r["example"])
        rows.append(row)

        def say(relation, status, reason):
            row.update(relation=relation, status=status, reason=reason)

        if c == p:
            say("", "rejected", "both sides are now one concept")
            continue
        if "noise" in (decision[c]["action"], decision[p]["action"]):
            say("", "rejected", "an endpoint is noise")
            continue
        if decision[p]["action"] == "instance":
            say("", "rejected", "the parent is a single named thing")
            continue
        is_instance = decision[c]["action"] == "instance"
        up, down = own[p], own[c]
        words, suffix = c.split(), p.split()
        if method == "subsumption":
            if not lex.compositional(c):
                say("subclass", "rejected", "a set phrase: its last word does not say what it is")
            elif p in head_block:
                say("subclass", "rejected", f"V3 rule: '{p}' is never a parent")
            elif words[0] == "non" and " ".join(words[1:]) == p:
                say("subclass", "rejected", "'non X' is not a kind of X")
            elif any(w in PREPOSITIONS for w in words) and head_of(c) != head_of(p):
                say("subclass", "rejected", f"the parent is not the head of '{c}'")
            elif not compatible(down[0], up[0]):
                say("subclass", "rejected", f"class conflict: {down[0]} under {up[0]}")
            else:
                say("instanceOf" if is_instance else "subclass", "accepted", "same head word")
        elif method == "hearst":
            wordnet = lex.kind_of(c, p, SETTINGS["top_senses"])
            if not compatible(down[0], up[0]):
                say("subclass", "rejected", f"class conflict: {down[0]} under {up[0]}")
            elif c.endswith(" " + p) and lex.compositional(c) and p not in head_block:
                say("instanceOf" if is_instance else "subclass", "accepted", "same head word, and 'such as/including'")
            elif wordnet and lex.kind_of(p, c, SETTINGS["top_senses"]):
                say("subclass", "uncertain", "WordNet allows both directions")
            elif wordnet:
                say("instanceOf" if is_instance else "subclass", "accepted", "'such as/including' and WordNet agree")
            elif p in generic:
                say("", "rejected", "'including' after a generic word")
            elif down[0] == "Entity" and up[0] == "Entity" and (c, p) in both_patterns:
                say("subclass", "accepted", "agents: both 'such as/including' and 'X includes Y' in the text")
            elif down[0] == "Entity" and up[0] == "Entity":
                say("memberOf", "uncertain", "'including' between agents: member or kind")
            else:
                say("related", "uncertain", "only 'such as/including', not confirmed as a kind")
        else:                                             # "X includes Y" -> Y partOf X
            if lex.kind_of(c, p, SETTINGS["top_senses"]):
                say("subclass", "uncertain", "'X includes Y', but WordNet has Y as a kind of X")
            elif down[0] in {"Entity", "Regulator"} and up[0] in {"Entity", "Regulator"} and (c, p) in both_patterns:
                say("subclass", "accepted", "agents: both 'such as/including' and 'X includes Y' in the text")
            elif down[0] in {"Entity", "Regulator"} and up[0] in {"Entity", "Regulator"}:
                say("memberOf", "accepted" if support >= SETTINGS["part_min_support"] else "uncertain", f"'X includes Y' between agents, {support} sentence(s)")
            elif p in generic or c in generic:
                say("partOf", "uncertain", "a generic word on one side")
            else:
                say("partOf", "accepted" if support >= SETTINGS["part_min_support"] else "uncertain", f"'X includes Y' in {support} sentence(s)")

    # one row per (child, parent, relation): the best-supported one wins, the others stay listed as duplicates
    order = {"subsumption": 0, "hearst": 1, "partof": 2}
    chosen = {}
    for row in sorted((r for r in rows if r["status"] == "accepted"),
                      key=lambda r: (order[r["method"]], -r["support"], r["child"], r["parent"])):
        key = (row["child"], row["parent"])
        if key in chosen:
            row.update(status="duplicate", reason=f"already accepted as {chosen[key]['relation']}")
        else:
            chosen[key] = row

    # cycles, strongest edge first
    parents, cycles = defaultdict(set), 0

    def above(x):
        found, todo = set(), [x]
        while todo:
            for q in parents[todo.pop()]:
                if q not in found:
                    found.add(q)
                    todo.append(q)
        return found

    for row in chosen.values():
        if row["relation"] not in {"subclass", "instanceOf"}:
            continue
        if row["child"] == row["parent"] or row["child"] in above(row["parent"]):
            row.update(status="rejected", reason="would close a circle")
            cycles += 1
        else:
            parents[row["child"]].add(row["parent"])
    # redundant edges: another parent already leads there
    redundant = 0
    for row in chosen.values():
        c, p = row["child"], row["parent"]
        if row["status"] == "accepted" and row["relation"] in {"subclass", "instanceOf"} \
                and any(p in above(q) for q in parents[c] - {p}):
            parents[c].discard(p)
            row.update(status="redundant", reason="implied by another parent")
            redundant += 1
    return rows, {c: sorted(ps) for c, ps in parents.items() if ps}, dict(cycles_resolved=cycles, redundant_removed=redundant)


def restore_parent(term, kept, parents, decision, head_block):
    """A concept that lost its parent gets the next head-word parent that is still in the ontology."""
    words = term.split()
    if term in parents or head_of(term) != words[-1] or term in PROTECTED \
            or any(w in {"your", "our"} for w in words):
        return None
    for i in range(2 if words[0] == "non" else 1, len(words)):
        cand = " ".join(words[i:])
        cand = decision[cand]["target"] if cand in decision and decision[cand]["action"] == "merge" else cand
        if cand in kept and cand != term and cand not in head_block:
            return cand
    return None


# --------------------------------------------------
# 7. Datatype properties
# --------------------------------------------------

OBSERVATION_FIELDS = {             # field names written by extract.py / extract_investor.py; used if no data file is found
    "value": "decimal", "value_crore": "decimal", "unit": "string", "basis": "string", "matched_label": "string",
    "table_index": "integer", "method": "string", "auto_detected": "boolean", "statement_score": "decimal",
    "needs_review": "boolean"}
STRUCTURAL = {"company", "fiscal_year", "field", "source_file", "kind", ""}      # kg_loader.py turns these into nodes
KIND_UNITS = {"amount": "INR crore", "ratio": "percent", "per_share": "INR per share"}


def infer_datatype(values):
    values = [v for v in values if v not in ("", None) and str(v).lower() not in {"nan", "none"}]
    if not values:
        return None
    if all(isinstance(v, bool) or str(v).lower() in {"true", "false"} for v in values):
        return "boolean"
    try:
        numbers = [float(v) for v in values]
    except (TypeError, ValueError):
        return "string"
    return "integer" if all(x.is_integer() for x in numbers) and not any("." in str(v) for v in values) else "decimal"


def datatype_properties():
    data = PROJECT_ROOT / "extracted_data"
    records, source = [], "field names in extract.py / extract_investor.py (no data file found)"
    if (data / "extracted_all.csv").exists():
        records, source = read_csv(data / "extracted_all.csv"), "extracted_all.csv"
    elif (data / "extracted_investor.json").exists():
        records, source = json.loads((data / "extracted_investor.json").read_text(encoding="utf-8")), "extracted_investor.json"
    rows = []
    fields = list(dict.fromkeys(k for r in records for k in r)) or list(OBSERVATION_FIELDS)
    for f in fields:
        if f in STRUCTURAL:
            continue
        values = [r.get(f) for r in records]
        found = infer_datatype(values) if records else OBSERVATION_FIELDS[f]
        if found is None:
            continue
        filled = sum(v not in ("", None) and str(v).lower() != "nan" for v in values)
        rows.append(dict(property=re.sub(r"_(\w)", lambda m: m.group(1).upper(), f), source_field=f, on_class="Observation",
                         datatype=f"xsd:{found}", source=source, filled=filled, records=len(records)))
    return rows, records, source


def kpi_definitions(mapping, final, kept, observations):
    metrics, derived = kpi_labels()
    linked = defaultdict(list)
    for m in mapping:
        linked[m["metric"]].append(m)
    rows = []
    core = PROJECT_ROOT / "scripts" / "extract.py"           # names of the statement fields, read without running the script
    fields = []
    if core.exists():
        import ast
        for node in ast.parse(core.read_text(encoding="utf-8-sig")).body:
            if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "FIELDS" for t in node.targets):
                fields = [ast.literal_eval(k) for k in node.value.keys]
    for name in list(dict.fromkeys([*metrics, *derived, *linked, *fields, *(o.get("field") for o in observations if o.get("field"))])):
        m, d = metrics.get(name), derived.get(name)
        concepts = [final(x["concept"]) for x in linked.get(name, []) if final(x["concept"]) in kept]
        unit = KIND_UNITS[m["kind"]] if m else ("percent" if d and d[1] == "percent" else "INR crore" if d else "")
        rows.append(dict(
            metric=name, kind=m["kind"] if m else "derived" if d else "core field (extract.py)", unit=unit,
            formula=d[0] if d else "", labels="; ".join(m["variants"]) if m else "",
            plausible_low=m["range"][0] if m and "range" in m else "", plausible_high=m["range"][1] if m and "range" in m else "",
            concept="; ".join(concepts), v3_concept="; ".join(x["concept"] for x in linked.get(name, [])),
            mapping_status="mapped (V3)" if concepts else "no concept"))
    return rows


def suggest_kpi_links(kpis, concepts, wn):
    """Exact label matches that V3 missed (plural, merged or alternative labels). Suggestions only."""
    for k in kpis:
        k["suggested_concept"] = ""
        if k["concept"]:
            continue
        labels = {singular(x, wn) for x in filter(None, k["labels"].split("; "))} | {singular(k["metric"].replace("_", " "), wn)}
        hits = sorted({concepts[x] for x in labels if x in concepts})
        if hits:
            k["suggested_concept"] = "; ".join(hits)


# --------------------------------------------------
# 8. RDF
# --------------------------------------------------

def v3_ids(rows, upper_classes):
    """The IRIs ontology_learn.build_graph() gave to the V3 concepts."""
    ids, used = {}, set()
    for r in rows:
        cid = "".join(w.capitalize() if not w.isupper() else w for w in r["term"].split())
        while cid in used or cid in upper_classes:
            cid += "_"
        used.add(cid)
        ids[r["term"]] = cid
    return ids


def export_rdf(out, data):
    from rdflib import Graph, Namespace, Literal, URIRef, RDF, RDFS, OWL, XSD
    from rdflib.namespace import SKOS, DCTERMS
    BK, R, K, F, EV = (Namespace(x) for x in (BK_NS, REL_NS, KPI_NS, FACT_NS, EV_NS))
    SCHEMA, PROV = Namespace("https://schema.org/"), Namespace("http://www.w3.org/ns/prov#")
    ids, concepts, decision = data["ids"], data["concepts"], data["decision"]

    def graph():
        g = Graph()
        for p, n in (("bk", BK), ("rel", R), ("kpi", K), ("fact", F), ("ev", EV), ("schema", SCHEMA), ("prov", PROV),
                     ("skos", SKOS), ("dcterms", DCTERMS), ("owl", OWL)):
            g.bind(p, n, replace=True)
        return g

    # ---------- schema ----------
    g, onto = graph(), URIRef(V4_IRI)
    g.add((onto, RDF.type, OWL.Ontology))
    g.add((onto, OWL.versionInfo, Literal("integration_v4")))
    g.add((onto, RDFS.comment, Literal("Semi-automatic bank ontology. Upper classes are manual; concepts, hierarchy and "
                                       "relation names are learned from annual reports. Facts are in facts_v4.ttl.")))
    for name, parent in data["upper"].items():
        g.add((BK[name], RDF.type, OWL.Class))
        g.add((BK[name], RDFS.label, Literal(name, lang="en")))
        g.add((BK[name], BK.origin, Literal("manual")))
        if parent:
            g.add((BK[name], RDFS.subClassOf, BK[parent]))
    for name, comment in (("Evidence", "A report sentence."), ("RelationStatement", "One relation read from one bank's report."),
                          ("FactualStatement", "Stated as a fact."),
                          ("NonFactualStatement", "Planned, possible, required or uncertain. Never a fact.")):
        g.add((BK[name], RDF.type, OWL.Class))
        g.add((BK[name], RDFS.comment, Literal(comment, lang="en")))
        g.add((BK[name], BK.origin, Literal("manual: provenance layer")))
    g.add((BK.FactualStatement, RDFS.subClassOf, BK.RelationStatement))
    g.add((BK.NonFactualStatement, RDFS.subClassOf, BK.RelationStatement))
    g.add((BK.FactualStatement, OWL.disjointWith, BK.NonFactualStatement))
    for p in ("origin", "classConfidence", "classEvidence", "semanticField", "generic", "frequency", "v3Term", "observedSupport",
              "observedSignature", "v2Relation", "measuresConcept", "expectedUnit", "formula", "plausibleLow", "plausibleHigh", "metricKind"):
        g.add((BK[p], RDF.type, OWL.AnnotationProperty))
    for p in (SCHEMA.domainIncludes, SCHEMA.rangeIncludes):
        g.add((p, RDF.type, OWL.AnnotationProperty))
    g.add((BK.partOf, RDF.type, OWL.ObjectProperty))
    g.add((BK.memberOf, RDF.type, OWL.ObjectProperty))
    g.add((BK.partOf, RDFS.comment, Literal("Part-whole, observed in text. Not a subclass link.", lang="en")))
    g.add((BK.memberOf, RDFS.comment, Literal("Membership, observed in text. Not a subclass link.", lang="en")))

    merged = defaultdict(list)
    for t, d in decision.items():
        if d["action"] == "merge":
            merged[d["target"]].append(t)
    for c in concepts:
        t, node = c["concept"], BK[ids[c["concept"]]]
        instance = c["kind"] == "instance"
        g.add((node, RDF.type, OWL.NamedIndividual if instance else OWL.Class))
        g.add((node, SKOS.prefLabel, Literal(t, lang="en")))
        g.add((node, RDFS.label, Literal(t, lang="en")))
        for alt in filter(None, c["alt_labels"].split("; ")):
            g.add((node, SKOS.altLabel, Literal(alt, lang="en")))
        for old in [t, *merged[t]]:
            g.add((node, BK.v3Term, Literal(old)))
        g.add((node, BK.origin, Literal("learned (V3)")))
        g.add((node, BK.frequency, Literal(int(c["freq"]), datatype=XSD.integer)))
        if c["class_confidence"]:
            g.add((node, BK.classConfidence, Literal(c["class_confidence"])))
            g.add((node, BK.classEvidence, Literal(c["class_evidence"])))
        if c["semantic_field"]:
            g.add((node, BK.semanticField, Literal(c["semantic_field"])))
        if c["generic"] == "1":
            g.add((node, BK.generic, Literal(True)))
        link = RDF.type if instance else RDFS.subClassOf
        ps = [p for p in c["parents"].split("; ") if p]
        for p in ps:
            g.add((node, link, BK[ids[p]]))
        if c["needs_class_link"]:
            g.add((node, link, BK[c["upper_class"]]))
    for code, name in BANK_NAMES.items():
        g.add((BK[code], RDF.type, OWL.NamedIndividual))
        g.add((BK[code], RDF.type, BK.Company))
        g.add((BK[code], RDFS.label, Literal(name, lang="en")))
        g.add((BK[code], SKOS.notation, Literal(code)))

    for t in data["types"]:
        if t["status"] != "accepted":
            continue
        p = R[t["relation"]]
        g.add((p, RDF.type, OWL.ObjectProperty))
        g.add((p, RDFS.label, Literal(t["label"], lang="en")))
        g.add((p, BK.v2Relation, Literal(t["relation"])))
        g.add((p, BK.origin, Literal("learned (Relations V2)")))
        g.add((p, BK.observedSupport, Literal(int(t["factual_sentences"]), datatype=XSD.integer)))
        g.add((p, BK.observedSignature, Literal(t["main_signature"])))
        for c in filter(None, t["observed_domain"].split(";")):
            g.add((p, SCHEMA.domainIncludes, BK[c]))
        for c in filter(None, t["observed_range"].split(";")):
            g.add((p, SCHEMA.rangeIncludes, BK[c]))
    # fixed structure written by kg_loader.py: these domains are true by construction
    for name, dom, ran in (("hasObservation", "Company", "Observation"), ("ofMetric", "Observation", "Metric"),
                           ("forPeriod", "", "FiscalYear"), ("extractedFrom", "", "Report"), ("hasFinding", "Company", "Finding"),
                           ("inCategory", "Finding", "Category"), ("evidence", "RelationStatement", "Evidence"),
                           ("reportedBy", "", "Company")):
        g.add((BK[name], RDF.type, OWL.ObjectProperty))
        g.add((BK[name], BK.origin, Literal("manual: kg_loader.py structure" if name not in {"evidence", "reportedBy"}
                                            else "manual: provenance layer")))
        if dom:
            g.add((BK[name], RDFS.domain, BK[dom]))
        g.add((BK[name], RDFS.range, BK[ran]))
    for name in ("subjectTerm", "objectTerm", "relationTerm"):
        g.add((BK[name], RDF.type, OWL.AnnotationProperty))        # they point at classes and properties, not individuals
    for name, rng in (("modality", XSD.string), ("sentenceText", XSD.string), ("section", XSD.string),
                      ("sentenceSupport", XSD.integer), ("reviewFlag", XSD.string)):
        g.add((BK[name], RDF.type, OWL.DatatypeProperty))
        g.add((BK[name], RDFS.range, rng))
        g.add((BK[name], BK.origin, Literal("manual: provenance layer")))
    for d in data["datatypes"]:
        p = BK[d["property"]]
        g.add((p, RDF.type, OWL.DatatypeProperty))
        g.add((p, RDFS.label, Literal(d["source_field"].replace("_", " "), lang="en")))
        g.add((p, SCHEMA.domainIncludes, BK[d["on_class"]]))
        g.add((p, RDFS.range, XSD[d["datatype"].split(":")[1]]))
        g.add((p, BK.origin, Literal(d["source"])))
    for k in data["kpis"]:
        n = K[k["metric"]]
        g.add((n, RDF.type, OWL.NamedIndividual))
        g.add((n, RDF.type, BK.Metric))
        g.add((n, RDFS.label, Literal(k["metric"].replace("_", " "), lang="en")))
        for prop, field in ((BK.expectedUnit, "unit"), (BK.formula, "formula"), (BK.metricKind, "kind")):
            if k[field]:
                g.add((n, prop, Literal(k[field])))
        for prop, field in ((BK.plausibleLow, "plausible_low"), (BK.plausibleHigh, "plausible_high")):
            if k[field] != "":
                g.add((n, prop, Literal(str(k[field]), datatype=XSD.decimal)))
        for c in filter(None, k["concept"].split("; ")):
            g.add((n, BK.measuresConcept, BK[ids[c]]))
    g.serialize(str(out / "ontology_v4.ttl"), format="turtle")

    # ---------- statements ----------
    def term_node(t):
        return BK[t] if t in BANK_NAMES else BK[ids[t]]

    counts = {"ontology_v4.ttl": len(g)}
    sentences = data["evidence"]
    for filename, factual in (("facts_v4.ttl", True), ("statements_v4.ttl", False)):
        h, me, used = graph(), URIRef(f"{V4_IRI}/{filename.split('_')[0]}"), set()
        h.add((me, RDF.type, OWL.Ontology))
        h.add((me, OWL.imports, onto))
        for a in data["assertions"]:
            if a["status"] != "accepted" or (a["modality"] == "asserted") != factual:
                continue
            n = F[a["assertion_id"]]
            h.add((n, RDF.type, OWL.NamedIndividual))
            h.add((n, RDF.type, BK.FactualStatement if factual else BK.NonFactualStatement))
            h.add((n, BK.subjectTerm, term_node(a["subject"])))
            h.add((n, BK.relationTerm, R[a["relation"]]))
            h.add((n, BK.objectTerm, term_node(a["object"])))
            h.add((n, BK.reportedBy, BK[a["bank"]]))
            h.add((n, BK.modality, Literal(a["modality"])))
            h.add((n, BK.sentenceSupport, Literal(int(a["support"]), datatype=XSD.integer)))
            for flag in filter(None, a["flags"].split("; ")):
                h.add((n, BK.reviewFlag, Literal(flag)))
            for e in a["evidence_ids"].split(";"):
                h.add((n, BK.evidence, EV[e]))
                used.add(e)
        for part, parent, relation in data["parts"] if factual else []:
            h.add((term_node(part), BK[relation], term_node(parent)))
        for e in sorted(used):
            r = sentences[e]
            h.add((EV[e], RDF.type, OWL.NamedIndividual))
            h.add((EV[e], RDF.type, BK.Evidence))
            h.add((EV[e], BK.sentenceText, Literal(r["text"])))
            if r["section"]:
                h.add((EV[e], BK.section, Literal(r["section"])))
            h.add((EV[e], BK.reportedBy, BK[r["company"]]))
            h.add((EV[e], DCTERMS.source, Literal(r["source_file"])))
            h.add((EV[e], DCTERMS.temporal, Literal(r["report_year"])))
        h.serialize(str(out / filename), format="turtle")
        counts[filename] = len(h)
    return counts


# --------------------------------------------------
# 9. Main
# --------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--v3", default=str(ONTOLOGY_DIR / "integration_v3"))
    ap.add_argument("--v2", default=str(ONTOLOGY_DIR / "relations_v2"))
    ap.add_argument("--out", default=str(ONTOLOGY_DIR / "integration_v4"))
    ap.add_argument("--model", default="en_core_web_lg", help="must be the model used for relations_v2")
    args = ap.parse_args()
    v3, v2, out = (Path(p).resolve() for p in (args.v3, args.v2, args.out))
    if out in (v3, v2) or v3 in out.parents or v2 in out.parents:
        raise SystemExit("--out must be outside the frozen V3 and V2 folders")
    inputs = {f"{d.name}/{f}": d / f for d, names in (
        (v3, ("concepts.csv", "relations.csv", "evidence.csv", "evidence_concepts.csv", "concept_merges.csv",
              "abbreviations.csv", "metric_concept_mapping.csv")),
        (v2, ("relation_types.csv", "relation_triples.csv", "relation_merges.csv"))) for f in names}
    missing = [k for k, p in inputs.items() if not p.exists()]
    if missing:
        raise SystemExit("Missing input files: " + ", ".join(missing))
    out.mkdir(parents=True, exist_ok=True)
    before = {k: sha(p) for k, p in inputs.items()}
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
    coarse, fine, lexicon, self_name = rerun_v2(ro, v3, out, docs, args.model)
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
    kept = {t for t, d in decision.items() if d["action"] in {"keep", "instance"}}

    print("3 hierarchy")
    metrics, derived = kpi_labels()
    kpi_terms = {final(singular(v, lex.wn)) if singular(v, lex.wn) in terms else singular(v, lex.wn)
                 for m in metrics.values() for v in m["variants"]}
    kpi_terms |= {singular(name.replace("_", " "), lex.wn) for name in derived}
    kpi_terms |= {final(m["concept"]) for m in read_csv(inputs["integration_v3/metric_concept_mapping.csv"])}
    own = {t: own_class(t, seen[t], lex, ol, kpi_terms, d["target"] if d["action"] == "instance" else "")
           for t, d in decision.items()}
    own[self_name] = ("Company", "high", "the reporting bank")
    head_block = set(getattr(ol, "HEAD_BLOCK", {"share"}))
    seeds = ol.METRIC_WORDS | ol.ORG_WORDS | ol.REGULATOR_WORDS | ol.SCHEME_WORDS | set(getattr(ol, "BASE_SEEDS", ()))
    generic = {t for t in kept if len(t.split()) == 1 and not own[t][0] and own[t][1] != "uncertain" and t not in seeds
               and zipf_frequency(t, "en") >= SETTINGS["generic_zipf"] and lex.field(t) in ABSTRACT_FIELDS}
    hierarchy, parents, hierarchy_stats = refine_hierarchy(relation_rows, decision, own, seen, lex, head_block, generic)
    restored = 0
    lost = {r["child"]: r for r in hierarchy if r["method"] == "subsumption" and r["status"] in {"rejected", "uncertain"}}
    for t in sorted(kept):
        if t in lost and "'non X'" not in lost[t]["reason"] and "endpoint is noise" not in lost[t]["reason"] and "parent is a single" not in lost[t]["reason"]:
            continue                                       # rejected for its meaning: do not put it back
        p = restore_parent(t, kept, parents, decision, head_block)
        if p and decision[p]["action"] == "keep" and compatible(own[t][0], own[p][0]) and t != self_name:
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
            if p in kept and p != t and compatible(own[t][0], own[p][0]):
                parents[t] = [p]
                restored += 1
                hierarchy.append(dict(child=t, parent=p, relation="subclass", status="accepted", method="restored", support=1,
                                      reason="head phrase before the preposition", v3_child=t, v3_parent="", example=""))

    print("4 classify")

    def classify(t, path=()):
        c, conf, why = own[t]
        if c:
            return c, conf, why
        found = [(classify(p, path + (t,)), p) for p in parents.get(t, []) if p not in path]
        classes = {f[0][0] for f in found if f[0][0] != "Concept"}
        if len(classes) == 1 and conf != "uncertain":
            (pc, pconf, pwhy), p = next(f for f in found if f[0][0] != "Concept")
            if pc == "Metric" and "given a value with a unit" in pwhy and not seen[t]["valued"]:
                return "Concept", "unclassified", f"parent '{p}' is a metric only through its own values"
            return pc, "medium" if pconf == "high" else pconf, f"inherited from '{p}'"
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

    mapping = [dict(v3_concept=t, action=d["action"], v4_concept="" if d["action"] == "noise" else final(t),
                    reason=d["reason"], v3_freq=terms[t]["freq"], v3_banks=terms[t]["banks"])
               for t, d in sorted(decision.items())]

    print("5 relations")
    rel_evidence, grouped = [], defaultdict(list)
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
            row = dict(assertion_id=short_id(s or r["subject"], r["relation"], o or r["object"], bank, mod) , status=status,
                       reason=reason, subject=s, relation=r["relation"], object=o, bank=bank, modality=mod,
                       v2_modality=coarse[(r["subject"], r["relation"], r["object"])][e], v2_subject=r["subject"],
                       v2_object=r["object"], evidence_id=e, fiscal_year=meta["report_year"], source_file=meta["source_file"],
                       section=meta["section"], sentence=meta["text"])
            rel_evidence.append(row)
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

    print("6 domain and range")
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

    print("7 datatype properties")
    datatypes, observations, data_source = datatype_properties()
    kpis = kpi_definitions(read_csv(inputs["integration_v3/metric_concept_mapping.csv"]), final, kept, observations)
    suggest_kpi_links(kpis, {x: c["concept"] for c in concepts for x in [c["concept"], *c["alt_labels"].split("; ")] if x}, lex.wn)
    quantity_rows = [dict(q, concept=final(q["concept"]), v3_concept=q["concept"], upper_class=class_of[final(q["concept"])]["upper_class"])
                     for q in quantities if decision[q["concept"]]["action"] != "noise"]

    print("8 export")
    ids = v3_ids(concept_rows, ol.UPPER_CLASSES)
    parts = sorted({(r["child"], r["parent"], r["relation"]) for r in hierarchy
                    if r["status"] == "accepted" and r["relation"] in {"partOf", "memberOf"}})
    rdf = export_rdf(out, dict(ids=ids, concepts=concepts, decision=decision, upper=ol.UPPER_CLASSES, types=types, kpis=kpis,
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

    after = {k: sha(p) for k, p in inputs.items()}
    if after != before:
        raise SystemExit("A frozen input file changed during the run")
    factual = [a for a in assertions if a["status"] == "accepted" and a["modality"] == "asserted"]
    subclass = [r for r in hierarchy if r["status"] == "accepted" and r["relation"] == "subclass"]
    summary = dict(
        v3_concepts=len(concept_rows), v4_concepts=len(concepts), classes=sum(c["kind"] == "class" for c in concepts),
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
        kpis_mapped=sum(bool(k["concept"]) for k in kpis), observations_file=data_source, rdf_triples=rdf)
    timing["total"] = time.time() - started
    versions = {}
    for package in ("spacy", "en-core-web-lg", "nltk", "rdflib", "wordfreq"):
        from importlib.metadata import version, PackageNotFoundError
        try:
            versions[package] = version(package)
        except PackageNotFoundError:
            versions[package] = "not found"
    record = dict(version="integration_v4", settings=SETTINGS, manual_lists=dict(
        aspect_verbs=sorted(ASPECT_VERBS), intent_verbs=sorted(INTENT_VERBS), obligation_verbs=sorted(OBLIGATION_VERBS),
        name_labels=sorted(NAME_LABELS), abstract_fields=sorted(ABSTRACT_FIELDS), bank_codes=BANK_CODES,
        partitives=sorted(ro.TRANSPARENT | ro.QUANTITY)), summary=summary,
        seconds={k: round(v, 1) for k, v in timing.items()}, python=platform.python_version(), packages=versions,
        input_sha256=before, output_sha256={p.name: sha(p) for p in sorted(out.iterdir())
                                            if p.suffix in {".csv", ".ttl"}})
    (out / "run_record.json").write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    (out / "ontology_v4.json").write_text(json.dumps(dict(
        concepts=[{k: v for k, v in c.items() if k != "needs_class_link"} for c in concepts],
        relations=[t for t in types if t["status"] == "accepted"], datatype_properties=datatypes, kpis=kpis),
        indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"\n{timing['total']:.0f}s. Saved: {out}")


if __name__ == "__main__":
    main()
