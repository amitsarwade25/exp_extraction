"""
Automatic ontology learning from the qualitative findings (deterministic, no LLM, no web calls).

Based on the interns' paper (multi-criteria concept scoring + hybrid relation extraction), adapted to the
bank knowledge graph: the input is extracted_data/qualitative_all.json, the seed words come from
kpi_dictionary.py, and learned classes are placed under a small fixed upper layer.

Run from the project root:
    python -m scripts.ontology_learn                          # all companies in qualitative_all.json
    python -m scripts.ontology_learn --company SBI            # one company
    python -m scripts.ontology_learn --source md              # learn from the parsed report markdown, all banks
    python -m scripts.ontology_learn --source md --company SBI --max-sentences 3000   # quick trial
    python -m scripts.ontology_learn --source both            # reports + qualitative findings
    python -m scripts.ontology_learn --text-field both        # findings: use the verbatim quotes too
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
import re, csv, json, math, time, argparse
import hashlib
from scripts.concept_filtering import low_frequency_candidates
from pathlib import Path
from collections import Counter, defaultdict
from itertools import combinations
from abbreviations import schwartz_hearst
from scripts.synonym_resolution import (
    discover_synonyms,
    save_synonym_records
)
from scripts.concept_filtering import (
    assess_concepts,
    save_quality_records
)
from scripts.concept_filtering import (
    assess_concepts,
    save_quality_records,
    filter_and_rerank
)

from scripts.concept_consolidation import discover_merges, consolidate, save_merges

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
SELF_BY_COMPANY = {"SBI": {"bank", "sbi", "state bank"}, "ICICI": {"bank", "icici", "icici bank"},
                   "HDFC": {"bank", "hdfc", "hdfc bank"}}      # another bank's name stays an ordinary term
MD_PATHS = {"SBI": "parsed_reports/SBI_AR_25.md", "ICICI": "parsed_reports/ICICI_AR_25.md",
            "HDFC": "parsed_reports/HDFC_AR_25.md"}
MAX_KEEP = 6000                   # co-occurrence and LSA only look at this many most frequent candidates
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

_SELF = SELF_TERMS                 # set per sentence while parsing

CONCEPT_ALIASES = {}
ABBREVIATION_MAP = {}
ABBREVIATIONS_BY_BANK = {}
ABBREVIATION_RECORDS = []
_ACTIVE_ABBREVIATIONS = {}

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


# --------------------------------------------------
# 1b. Sentences from the parsed annual-report markdown
# --------------------------------------------------

SKIP_HEADINGS = [
    r"independent auditor", r"auditors?'? report", r"significant accounting polic",
    r"notes? (forming part|to (the )?(standalone|consolidated|financial))", r"schedules? forming part",
    r"^notice", r"^n\s?o\s?t\s?i\s?c\s?e", r"attendance slip", r"proxy form", r"route map", r"form no",
    r"resolution no", r"e-?voting", r"explanatory statement", r"ordinary business", r"special business",
    r"profile of", r"supplementary allowance", r"brief details of the businesses", r"^item nos?\.?",
    r"annexure .*(notice|item)", r"general instructions", r"^notes?$", r"non-resident shareholders",
    r"nomination facility", r"updation of details", r"dispute resolution", r"availability of notice",
]
NOTICE_PHRASES = ["e-voting", "cut-off date", "record date", "ordinary resolution", "special resolution",
                  "resolved that", "proxy", "explanatory statement", "scrutini", "venue of the", "book closure",
                  "item no", "nomination facility", "depository participant", "registrar and transfer agent",
                  "members who", "shareholders who", "dispute resolution mechanism", "updation of"]
KEYWORDS = ["strategy", "growth", "risk", "governance", "board", "npa", "asset quality", "digital", "technology",
            "cyber", "customer", "employee", "sustainab", "esg", "csr", "climate", "outlook", "regulat",
            "compliance", "capital", "liquidity", "credit", "deposit", "branch", "initiative", "priorit",
            "challenge", "opportunit", "penalt"]
ABBREV_END = {"rs", "no", "ltd", "dr", "mr", "mrs", "ms", "vs", "etc", "e.g", "i.e", "fig", "st", "sr", "jr",
              "co", "pvt", "inc", "approx", "viz", "cf", "ca", "sh", "smt"}
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'(])")


def clean_markdown(text):
    """Drop tables, images and leftover HTML (the numbers come from the quantitative pipeline)."""
    text = re.sub(r"<table.*?</table>", " ", text, flags=re.S | re.I)
    text = "\n".join(l for l in text.splitlines() if not l.strip().startswith("|"))
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def split_sections(text):
    """[(heading, body)] using markdown headings."""
    sections, heading, buf = [], "", []
    for line in text.splitlines():
        m = re.match(r"^#{1,6}\s+(.*)", line)
        if m:
            if "".join(buf).strip():
                sections.append((heading, "\n".join(buf).strip()))
            heading, buf = re.sub(r"\s+", " ", re.sub(r"[*_#`]+", "", m.group(1))).strip(), []
        else:
            buf.append(line)
    if "".join(buf).strip():
        sections.append((heading, "\n".join(buf).strip()))
    return sections


def split_md_sentences(par):
    out = []
    for piece in _SENT_SPLIT.split(par):
        if out and out[-1].endswith("."):
            words = out[-1].split()
            if words and words[-1].lower().rstrip(".") in ABBREV_END:
                out[-1] += " " + piece
                continue
        out.append(piece)
    return out


def good_sentence(s):
    n = len(s)
    if not (40 <= n <= 400) or not s[0].isupper() or s.rstrip()[-1] not in '.!?"\u201d)':
        return False
    if not (6 <= len(s.split()) <= 60) or any(x in s for x in ("|", "http", "www.", "@")):
        return False
    letters = sum(c.isalpha() for c in s)
    digits = sum(c.isdigit() for c in s)
    upper = sum(c.isupper() for c in s)
    return (letters / n >= 0.70 and digits / n <= 0.15 and upper / max(letters, 1) <= 0.30
            and bool(re.search(r"[a-z]{4,}", s)))


def load_md_sentences(company, path, max_sentences=None):
    """Clean report sentences: tables, notices, auditor/legal sections and short fragments removed."""
    text = clean_markdown(Path(path).read_text(encoding="utf-8"))
    seen, out, skipped_sections = set(), [], 0
    for heading, body in split_sections(text):
        low = body.lower()
        if (any(re.search(p, heading.lower()) for p in SKIP_HEADINGS)
                or sum(low.count(k) for k in KEYWORDS) < 3):
            skipped_sections += 1
            continue
        for par in re.split(r"\n\s*\n", body):
            plow = par.lower()
            if sum(p in plow for p in NOTICE_PHRASES) >= 3:
                continue
            par = re.sub(r"^[\s*\-\u2022\d.)]+(?=[A-Z])", "", " ".join(par.split()))
            par = re.sub(r"[*_`#>]+", "", par)
            for sent in split_md_sentences(par):
                sent = sent.strip()
                if not good_sentence(sent):
                    continue
                source_text = sent
                for pat, rep in ALIASES:
                    sent = re.sub(pat, rep, sent, flags=re.I)
                key = sent.lower()
                if key in seen:
                    continue
                seen.add(key)
                out.append({"text": sent, "source_text": source_text, "company": company, "category": "", "entities": [], "section": heading, "source_file": Path(path).name, "report_year": "FY2025"})
                if max_sentences and len(out) >= max_sentences:
                    return out
    print(f"   {company}: {len(out)} sentences from {path} ({skipped_sections} sections skipped as notice/auditor/boilerplate)")
    return out


def load_nlp():
    import spacy
    try:
        return spacy.load("en_core_web_sm", disable=["ner"])
    except OSError:
        raise SystemExit("spaCy model missing. Run: python -m spacy download en_core_web_sm")



def tok_norm(t):
    """Normalize a token while preserving financial terminology."""

    if t.dep_ == "case" and t.lower_ in ("'s", "\u2019s", "'", "\u2019"):
        return None

    if t.is_punct or t.is_space:
        return None

    surface = t.lower_

    # Correct known domain-specific normalization errors.
    corrections = {
        "taxes": "tax",
        "securities": "security",
        "npas": "npa",
        "kpis": "kpi",
    }

    if surface in corrections:
        return corrections[surface]

    # Preserve proper names.
    if t.pos_ == "PROPN":
        w = surface

    # Preserve meaningful participial modifiers.
    elif t.tag_ in ("VBG", "VBN") and t.dep_ in ("amod", "compound"):
        w = surface

    # Rely on spaCy lemmatization for other tokens.
    else:
        w = t.lemma_.lower()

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

        expansion = resolve_abbreviation(t)

        if expansion:
            words.extend(expansion.split())
            continue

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
    if " ".join(words) in _SELF:
        return SELF_NAME
    if any(w in NOISE_WORDS or w in REJECT_WORDS for w in words):
        return None
    if len(words) == 1 and (words[0] in GENERIC_SINGLE or len(words[0]) < 3):
        return None
    if words[0] in LEADING_NOISE:
        return None
    return " ".join(words)


def map_concept(raw, term_set):
    """Longest word-suffix of a normalised phrase that is a kept concept ('retail loan portfolio' -> 'loan portfolio')."""
    words = raw.split()
    for i in range(len(words)):
        cand = " ".join(words[i:])
        if cand in term_set:
            return cand
    return None


def norm_text(doc):
    """Normalize text consistently for relation matching."""

    out = []

    for t in doc:

        expansion = resolve_abbreviation(t)

        if expansion:
            out.extend(expansion.split())

        elif t.lower_ in KEEP_SURFACE:
            out.append(t.lower_)

        elif t.text in {",", ";"}:
            out.append(t.text)

        else:
            w = tok_norm(t)

            if w:
                out.append(w)

    return " " + " ".join(out) + " "



# --------------------------------------------------
# 1c. Automatic abbreviation discovery and validation
# --------------------------------------------------

def normalize_abbreviation(text):
    text = text.strip()

    # NPAs -> NPA, but preserve uppercase forms such as SAS.
    if re.fullmatch(r"[A-Z][A-Z0-9]+s", text):
        text = text[:-1]

    return re.sub(r"[^A-Z0-9]", "", text.upper())


def validate_expansion(short, long):
    """Conservative validation using word initials."""

    words = re.findall(r"[A-Za-z0-9]+", long)

    if not 2 <= len(words) <= 10:
        return False, "invalid expansion length"

    if words[0].lower() in {
        "and", "or", "of", "the", "for", "in", "to"
    }:
        return False, "incomplete expansion"

    # Initials including connecting words.
    initials = "".join(w[0].upper() for w in words)

    # Initials excluding connecting words.
    content_initials = "".join(
        w[0].upper()
        for w in words
        if w.lower() not in {
            "and", "of", "the", "for", "in",
            "to", "on", "a", "an", "with", "by"
        }
    )

    if short not in {initials, content_initials}:
        return False, "initial alignment mismatch"

    return True, ""

def resolve_abbreviation(token):
    """Resolve only uppercase abbreviation mentions."""

    surface = token.text.strip()

    if not re.fullmatch(r"[A-Z][A-Z0-9]{1,9}s?", surface):
        return None

    key = normalize_abbreviation(surface).lower()

    return _ACTIVE_ABBREVIATIONS.get(key)


def normalize_expansion(text, nlp):
    """Normalize an expansion without destroying its phrase meaning."""

    doc = nlp(text)
    words = []

    for t in doc:
        if t.is_punct or t.is_space:
            continue

        surface = t.lower_

        # Preserve participles such as "given" and "performing".
        if t.tag_ in {"VBG", "VBN"}:
            word = surface

        # Normalize common nouns.
        elif t.pos_ == "NOUN":
            word = tok_norm(t)

        # Preserve other words and proper names.
        else:
            word = surface

        if word and re.fullmatch(r"[a-z0-9]+", word):
            words.append(word)

    return " ".join(words)


def discover_abbreviations(sentences, nlp, args):
    """Discover and validate definitions separately for each bank."""

    candidates = defaultdict(Counter)
    evidence = {}
    records = []

    sources = []

    # Discover from complete Markdown before section filtering.
    if args.source in {"md", "both"}:
        for company, relative_path in MD_PATHS.items():

            if args.company and company != args.company:
                continue

            path = PROJECT_ROOT / relative_path

            if not path.exists():
                continue

            text = path.read_text(encoding="utf-8")

            # Preserve definitions inside tables and headings.
            text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
            text = re.sub(r"<[^>]+>", " ", text)
            text = re.sub(r"[*_`#]+", "", text)

            # Process local text blocks rather than the entire
            # report as one sentence.
            for block in re.split(r"\n\s*\n", text):
                block = " ".join(block.split())

                if block:
                    sources.append((company, block))

    else:
        for meta in sentences:
            sources.append(
                (meta["company"], meta["text"])
            )

    for company, text in sources:

        # Avoid parsing blocks without possible definitions.
        if "(" not in text or ")" not in text:
            continue

        for sentence in split_md_sentences(text):

            pairs = (
                schwartz_hearst
                .extract_abbreviation_definition_pairs(
                    doc_text=sentence
                )
            )

            for raw_short, raw_long in pairs.items():

                raw_short = str(raw_short).strip()
                raw_long = str(raw_long).strip()

                if not re.fullmatch(
                    r"[A-Z][A-Z0-9]{1,9}s?",
                    raw_short
                ):
                    continue

                short = normalize_abbreviation(raw_short)

                valid, reason = validate_expansion(
                    short, raw_long
                )

                if not valid:
                    records.append({
                        "abbreviation": short,
                        "original_expansion": raw_long,
                        "canonical_concept": "",
                        "bank": company,
                        "support": 1,
                        "status": "rejected",
                        "reason": reason,
                        "evidence": sentence[:500]
                    })
                    continue

                canonical = normalize_expansion(
                    raw_long, nlp
                )

                if not canonical:
                    continue

                key = (company, short)

                candidates[key][canonical] += 1

                evidence.setdefault(
                    (company, short, canonical),
                    (raw_long, sentence[:500])
                )

    mappings = defaultdict(dict)

    for (company, short), definitions in sorted(
        candidates.items()
    ):

        ambiguous = len(definitions) > 1

        for canonical, support in definitions.items():

            raw_long, source_text = evidence[
                (company, short, canonical)
            ]

            status = (
                "ambiguous" if ambiguous else "accepted"
            )

            if not ambiguous:
                mappings[company][short.lower()] = canonical

            records.append({
                "abbreviation": short,
                "original_expansion": raw_long,
                "canonical_concept": canonical,
                "bank": company,
                "support": support,
                "status": status,
                "reason": (
                    "multiple definitions in document"
                    if ambiguous else ""
                ),
                "evidence": source_text
            })

    print("\nAbbreviation discovery results:")

    for company, mapping in sorted(mappings.items()):
        print(f"   {company}: {len(mapping)} accepted mappings")

    print(f"   Status counts: {dict(Counter(
        r['status'] for r in records
    ))}")

    return dict(mappings), records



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


class Corpus:
    """Everything kept from the single spaCy pass (no Doc objects, so three full reports fit in memory)."""
    def __init__(self):
        self.freq, self.ctx, self.sent_terms = Counter(), defaultdict(set), []
        self.by_company, self.by_category = defaultdict(Counter), defaultdict(Counter)
        self.ntexts, self.dep_raw = [], []


def raw_dependency_triples(doc):
    """(subject, predicate, object, kind) as normalised noun phrases; mapped to concepts after scoring."""
    chunk_of = {}
    for ch in doc.noun_chunks:
        for t in ch:
            chunk_of[t.i] = ch

    def norms(tok):
        out = []
        for x in [tok] + list(tok.conjuncts):
            ch = chunk_of.get(x.i)
            n = norm_chunk(ch) if ch is not None else None
            if n:
                out.append(n)
        return out

    triples = []
    for v in doc:
        if v.pos_ != "VERB":
            continue
        lemma = v.lemma_.lower()
        if lemma in BAD_VERBS:
            continue
        subs, objs = [], []
        for c in v.children:
            if c.dep_ in {"nsubj", "nsubjpass"}:
                subs += norms(c)
            elif c.dep_ in {"dobj", "attr", "dative"}:
                objs.append((lemma, norms(c)))
            elif c.dep_ == "prep" and c.lower_ in PREP_OK:
                for p in c.children:
                    if p.dep_ == "pobj":
                        objs.append((f"{lemma}_{c.lower_}", norms(p)))
        for pred, targets in objs:
            for sub in subs:
                for o in targets:
                    kind = "partof" if (lemma in PART_OF_VERBS and pred == lemma) else "dependency"
                    triples.append((sub, pred, o, kind))
    return triples


def collect_candidates(docs, sentences, progress=5000):
    """One streaming pass over the parsed sentences."""

    global _SELF, _ACTIVE_ABBREVIATIONS

    C = Corpus()

    for n, (doc, meta) in enumerate(zip(docs, sentences), 1):

        _SELF = SELF_BY_COMPANY.get(
            meta["company"], SELF_TERMS
        )

        _ACTIVE_ABBREVIATIONS = ABBREVIATIONS_BY_BANK.get(
            meta["company"], {}
        )

        terms_here = set()

        for chunk in doc.noun_chunks:
            term = norm_chunk(chunk)

            if not term:
                continue

            C.freq[term] += 1
            terms_here.add(term)

            lo = max(chunk.start - 3, 0)
            hi = min(chunk.end + 3, len(doc))

            for t in (
                list(doc[lo:chunk.start])
                + list(doc[chunk.end:hi])
            ):
                if not (t.is_stop or t.is_punct):
                    w = tok_norm(t)

                    if w:
                        C.ctx[term].add(w)

        for term in terms_here:
            C.by_company[term][meta["company"]] += 1

            if meta["category"] not in ("", "?"):
                C.by_category[term][meta["category"]] += 1

        C.sent_terms.append(terms_here)
        C.ntexts.append(norm_text(doc))
        C.dep_raw.append(raw_dependency_triples(doc))

        if progress and n % progress == 0:
            print(f"   parsed {n} sentences", flush=True)

    _SELF = SELF_TERMS
    _ACTIVE_ABBREVIATIONS = {}

    return C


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


def score_terms(freq, ctx, sent_terms, seeds, min_freq, top_k, require_seed, nlp):
    freq = Counter(freq)
    self_n = freq.pop(SELF_NAME, 0)            # the bank itself is not a learned concept; it is added at the end
    cv = c_values(freq)
    keep = {t for t, f in freq.items() if f >= min_freq}

# Domain-aware low-frequency eligibility
    low_freq_keep = low_frequency_candidates(
        freq, nlp, min_freq
    )

    keep.update(low_freq_keep)

    print("\nDomain-aware frequency filtering:")
    print(f"   Standard candidates: {len(keep - low_freq_keep)}")
    print(f"   Low-frequency candidates admitted: {len(low_freq_keep)}")
    print(f"   Total eligible candidates: {len(keep)}")

    for term in sorted(low_freq_keep)[:20]:
        print(f"   {term} | frequency={freq[term]}")
    if len(keep) > MAX_KEEP:
        keep = set(sorted(keep, key=lambda t: (-freq[t], t))[:MAX_KEEP])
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
    global SCORED_CANDIDATES

    SCORED_CANDIDATES = [
        {**row, "rank": rank}
        for rank, row in enumerate(rows, start=1)
    ]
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
    return [(m.start(), m.end(), CONCEPT_ALIASES.get(m.group(1), m.group(1))) for m in rx.finditer(text)]


HEARST_FIRST = re.compile(r"^(?P<left>.+?) ?,? (?:such as|including|especially|namely) (?P<right>.+)$")
HEARST_LAST = re.compile(r"^(?P<right>.+?) ?,? and other (?P<left>.+)$")


def split_enumeration(right):
    return [s.strip() for s in re.split(r" , | ; |,|;| and | or ", right) if s.strip()]


def hearst_relations(rx, ntext, rels, meta, orig):
    body = ntext.strip()
    if not re.search(r" (such as|including|especially|namely|and other) ", f" {body} "):
        return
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





def association_relations(sent_terms, term_set, rels, min_support=3, min_conf=0.3):
    single, pair = Counter(), Counter()
    for terms in sent_terms:
        ts = sorted(t for t in terms if t in term_set and t != SELF_NAME)
        single.update(ts)
        pair.update(combinations(ts, 2))
    for (a, b), c in pair.items():
        if c < min_support:
            continue
        if max(c / single[a], c / single[b]) < min_conf:
            continue
        e = rels.data.setdefault((a, "associatedWith", b, "association"),
                                 {"support": 0, "banks": set(), "example": f"co-occur in {c} sentences"})
        e["support"] = c


def extract_relations(C, sentences, term_set):
    rx = mention_regex(term_set | {a for a, c in CONCEPT_ALIASES.items() if c in term_set})
    rels = Relations()
    for ntext, triples, meta in zip(C.ntexts, C.dep_raw, sentences):
        orig = meta["text"]
        hearst_relations(rx, ntext, rels, meta, orig)
        for sub, pred, obj, kind in triples:
            s2, o2 = map_concept(sub, term_set), map_concept(obj, term_set)
            if not s2 or not o2:
                continue
            if kind == "partof":
                rels.add(o2, "partOf", s2, "partof", meta, orig)           # "X includes Y" -> Y partOf X
            else:
                rels.add(s2, pred, o2, "dependency", meta, orig)
    subsumption_relations(term_set, rels)
    association_relations(C.sent_terms, term_set, rels, min_support=max(3, len(sentences) // 1500))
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
        for alias, canonical in CONCEPT_ALIASES.items():
            if canonical == t:
                g.add((node, SKOS.altLabel, Literal(alias)))
        for short, canonical in ABBREVIATION_MAP.items():
            if CONCEPT_ALIASES.get(canonical, canonical) == t:
                g.add((node, SKOS.altLabel, Literal(short.upper())))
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

def export_evidence(C, sentences, term_set, out):
    """Export source sentences and their learned concept mappings."""

    evidence_records = []
    mention_records = []

    if len(sentences) != len(C.sent_terms):
        raise ValueError("Sentence and concept mappings are misaligned")

    for meta, terms in zip(sentences, C.sent_terms):

        source_text = meta.get("source_text", meta["text"])
        company = meta["company"]
        source_file = meta.get("source_file", "")
        section = meta.get("section", "")

        key = f"{company}|{source_file}|{section}|{source_text}"

        evidence_id = hashlib.sha256(
            key.encode("utf-8")
        ).hexdigest()[:24]

        matched_concepts = sorted(
            terms.intersection(term_set)
        )

        evidence_records.append({
            "evidence_id": evidence_id,
            "company": company,
            "report_year": meta.get("report_year", ""),
            "source_file": source_file,
            "section": section,
            "text": source_text,
            "normalized_text": meta["text"],
            "concept_count": len(matched_concepts)
        })

        for concept in matched_concepts:
            mention_records.append({
                "evidence_id": evidence_id,
                "concept": concept
            })

    save_quality_records(
        evidence_records,
        out / "evidence.csv"
    )

    save_quality_records(
        mention_records,
        out / "evidence_concepts.csv"
    )

    linked_evidence = sum(
        r["concept_count"] > 0
        for r in evidence_records
    )

    print("\nEvidence export:")
    print(f"   Evidence sentences: {len(evidence_records)}")
    print(f"   Sentences linked to concepts: {linked_evidence}")
    print(f"   Evidence-concept links: {len(mention_records)}")
    print(f"   Unique linked concepts: "
          f"{len({r['concept'] for r in mention_records})}")


# --------------------------------------------------
# 5. Main
# --------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["findings", "md", "both"], default="findings",
                    help="findings = qualitative_all.json; md = the parsed annual-report markdown; both")
    ap.add_argument("--input", default=str(PROJECT_ROOT / "extracted_data" / "qualitative_all.json"),
                    help="findings file (used when --source is findings or both)")
    ap.add_argument("--out", help="default: extracted_data/ontology/<source>_<company or all>")
    ap.add_argument("--company", choices=list(MD_PATHS), help="default = all banks available")
    ap.add_argument("--text-field", choices=["statement", "source_text", "both"], default="statement")
    ap.add_argument("--min-freq", type=int, help="default 2 for findings, 5 for md/both")
    ap.add_argument("--top-k", type=int, help="default 400 for findings, 1000 for md/both")
    ap.add_argument("--require-seed", action="store_true", help="drop terms with no seed word (paper's strict filter)")
    ap.add_argument("--limit", type=int, help="findings: use only the first N findings (quick trial)")
    ap.add_argument("--max-sentences", type=int, help="md: cap sentences per company (quick trial)")
    ap.add_argument("--n-process", type=int, default=1, help="spaCy worker processes (try 2-4 on a big machine)")
    args = ap.parse_args()

    big = args.source != "findings"
    args.min_freq = args.min_freq or (5 if big else 2)
    args.top_k = args.top_k or (1000 if big else 400)
    t0 = time.time()

    sentences, seen = [], set()

    def add(batch):
        for sent in batch:
            key = (sent["company"], sent["text"].lower())
            if key not in seen:
                seen.add(key)
                sentences.append(sent)

    if args.source in ("findings", "both"):
        records = load_findings(args.input, args.company)
        if args.limit:
            records = records[:args.limit]
        add(build_sentences(records, args.text_field))
        print(f"findings: {len(records)} -> {len(sentences)} unique sentences")
    if args.source in ("md", "both"):
        for company, rel in MD_PATHS.items():
            if args.company and company != args.company:
                continue
            path = PROJECT_ROOT / rel
            if not path.exists():
                print(f"SKIPPED {company}: {path} not found")
                continue
            add(load_md_sentences(company, path, args.max_sentences))
    if not sentences:
        raise SystemExit("No sentences to learn from.")
    by_bank = Counter(s["company"] for s in sentences)
    print(f"{len(sentences)} unique sentences: {dict(by_bank)}")

    
    nlp = load_nlp()

    global ABBREVIATION_MAP
    global ABBREVIATIONS_BY_BANK
    global ABBREVIATION_RECORDS

    ABBREVIATIONS_BY_BANK, ABBREVIATION_RECORDS = (
        discover_abbreviations(sentences, nlp, args)
    )

    # Consolidate definitions for ontology alternative labels.
    definitions = defaultdict(set)

    for record in ABBREVIATION_RECORDS:
        if record["status"] in {"accepted", "ambiguous"}:
            definitions[
                record["abbreviation"].lower()
            ].add(record["canonical_concept"])

    # Only globally consistent abbreviations become
    # unqualified alternative labels.
    ABBREVIATION_MAP = {
        short: next(iter(expansions))
        for short, expansions in definitions.items()
        if len(expansions) == 1
    }

    print(
        f"Globally consistent abbreviation mappings: "
        f"{len(ABBREVIATION_MAP)}"
    )

    for short, long in sorted(
        ABBREVIATION_MAP.items()
    )[:20]:
        print(f"   {short.upper()} -> {long}")

    docs = nlp.pipe(
        [s["text"] for s in sentences],
        batch_size=64,
        n_process=args.n_process
    )

    seeds, kpi_phrases = build_seeds(nlp.Defaults.stop_words)
    print(f"{len(seeds)} seed words, {len(kpi_phrases)} KPI phrases | parsing...")

    C = collect_candidates(docs, sentences)
    global CONCEPT_ALIASES
    before = len(C.freq)
    CONCEPT_ALIASES, merge_records = discover_merges(C.freq, nlp)

# Targeted NSFR abbreviation consolidation
    if "nsfr" in C.freq and "net stable funding ratio" in C.freq:
        CONCEPT_ALIASES["nsfr"] = "net stable funding ratio"

        merge_records.append({
            "alternative_label": "nsfr",
            "canonical_concept": "net stable funding ratio",
            "frequency_before": C.freq["nsfr"],
            "reason": "manual_abbreviation_resolution"
        })

        print("NSFR consolidated into net stable funding ratio")

    consolidate(C, sentences, CONCEPT_ALIASES)
    print(f"Concept consolidation: {before} -> {len(C.freq)} candidates; {len(merge_records)} aliases")
    synonym_terms = [
        term
        for term, freq in C.freq.items()
        if freq >= args.min_freq
        and term != "reporting bank"
    ]

    # Limit the first experiment to frequent concepts.
    synonym_terms = sorted(
        synonym_terms,
        key=lambda t: (-C.freq[t], t)
    )[:2000]

    synonym_records = discover_synonyms(
        terms=synonym_terms,
        frequencies=C.freq,
        contexts=C.ctx
    )

    synonym_status = Counter(
        r["status"] for r in synonym_records
    )

    print("\nSynonym discovery results:")
    print(f"   {dict(synonym_status)}")

    print("\nTop synonym candidates:")

    for record in synonym_records[:20]:

        print(
            f"   {record['concept_a']} <-> "
            f"{record['concept_b']} | "
            f"score={record['combined_score']} | "
            f"{record['status']}"
        )
    print(f"parsed in {time.time() - t0:.0f}s")
    concepts = score_terms(C.freq, C.ctx, C.sent_terms, seeds, args.min_freq, args.top_k, args.require_seed, nlp)
        # V5: Concept quality assessment
    quality_records = assess_concepts(
        concepts,
        C,
        sentences,
        nlp
    )

    quality_counts = Counter(
        record["decision"]
        for record in quality_records
    )

    print("\nConcept quality assessment:")

    for decision, count in quality_counts.items():
        print(f"  {decision}: {count}")

    print("\nSample concepts requiring review:")

    review_records = [
        record for record in quality_records
        if record["decision"] == "review"
    ]

    for record in review_records[:20]:
        print(
            f"  {record['term']} | "
            f"score={record['existing_score']} | "
            f"zipf={record['general_zipf']} | "
            f"{record['reason']}"
        )
    term_set = {c["term"] for c in concepts}
    print(f"{len(C.freq)} candidate terms -> {len(concepts)} kept (min-freq {args.min_freq}, top-k {args.top_k})")
    if not concepts:
        raise SystemExit("No concepts kept. Lower --min-freq or use more text.")

        # Preserve baseline ranking for evaluation
    baseline_concepts = [
        dict(concept) for concept in concepts
    ]

    # Apply final conservative filtering
    concepts, filtering_records = filter_and_rerank(
        concepts,
        quality_records
    )

    filtering_counts = Counter(
        record["action"]
        for record in filtering_records
    )

    print("\nFinal concept filtering:")

    for action, count in filtering_counts.items():
        print(f"  {action}: {count}")

    print(
        f"  Concepts before filtering: "
        f"{len(baseline_concepts)}"
    )

    print(
        f"  Concepts after filtering: "
        f"{len(concepts)}"
    )
    term_set = {c["term"] for c in concepts}

    # relations seen in only a few sentences are chance at report scale, so the threshold grows with the corpus
    MIN_SUPPORT["dependency"] = MIN_SUPPORT["partof"] = max(2, round(len(sentences) / 8000))
    rels = extract_relations(C, sentences, term_set)
    parents, dropped = build_hierarchy(rels, term_set)

    entity_names = {re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", e.lower())).strip()
                    for s in sentences for e in s["entities"]}
    entity_names = {e for e in entity_names if e}
    if args.company is None:
        args.company = "all"
    g, ids, written = build_graph(concepts, rels, parents, kpi_phrases, entity_names,
                                  C.by_company, C.by_category, args)

    out = Path(args.out) if args.out else PROJECT_ROOT / "extracted_data" / "ontology" / f"{args.source}_{args.company}"
    out.mkdir(parents=True, exist_ok=True)
    scored_lookup = {
        row["term"]: row
        for row in SCORED_CANDIDATES
    }

    candidate_records = []

    for term, freq in C.freq.most_common():

        scored = scored_lookup.get(term, {})

        if term in term_set:
            status = "retained"
        elif scored.get("rank", 0) > args.top_k:
            status = "outside_top_k"
        elif term in scored_lookup:
            status = "excluded_final_filter"
        elif freq < args.min_freq:
            status = "below_min_freq"
        else:
            status = "not_scored"

        candidate_records.append({
            "term": term,
            "frequency": freq,
            "score": scored.get("score", ""),
            "rank": scored.get("rank", ""),
            "status": status
        })

    save_quality_records(
        candidate_records,
        out / "candidate_diagnostics.csv"
    )

    print(
        "\nCandidate diagnostic records:",
        len(candidate_records)
    )

    print(dict(Counter(
        r["status"] for r in candidate_records
    )))
    export_evidence(
        C,
        sentences,
        term_set,
        out
    )
    save_quality_records(
        quality_records,
        out / "concept_quality.csv"
    )
    save_quality_records(
        filtering_records,
        out / "concept_filtering.csv"
    )

    save_quality_records(
        [
            {
                "rank": rank,
                "term": concept["term"],
                "score": concept["score"]
            }
            for rank, concept in enumerate(
                baseline_concepts, start=1
            )
        ],
        out / "baseline_ranking.csv"
    )

    save_quality_records(
        [
            {
                "rank": rank,
                "term": concept["term"],
                "score": concept["score"]
            }
            for rank, concept in enumerate(
                concepts, start=1
            )
        ],
        out / "filtered_ranking.csv"
    )

    save_merges(merge_records, out / "concept_merges.csv")

    save_synonym_records(
        synonym_records,
        out / "synonyms.csv"
    )

    with open(
        out / "abbreviations.csv",
        "w",
        newline="",
        encoding="utf-8-sig"
    ) as f:

        fields = [
            "abbreviation",
            "original_expansion",
            "canonical_concept",
            "bank",
            "support",
            "status",
            "reason",
            "evidence"
        ]

        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(ABBREVIATION_RECORDS)

    g.serialize(destination=str(out / "bank_ontology.ttl"), format="turtle")

    by_company, by_category = C.by_company, C.by_category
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
        for (s_, p_, o_, m_), v in sorted(rels.data.items(), key=lambda kv: (-kv[1]["support"], kv[0]))[:20000]:
            in_ttl = s_ in ids and o_ in ids and (p_ == "isA" or v["support"] >= MIN_SUPPORT[m_])
            w.writerow([s_, p_, o_, m_, v["support"], ";".join(sorted(v["banks"])), int(in_ttl), v["example"], ""])

    methods = Counter(m for (_, _, _, m) in rels.data)
    print(f"\nRelations found: {dict(methods)} | hierarchy edges: {sum(len(v) for v in parents.values())} "
          f"({dropped} dropped to avoid cycles) | object-property triples in .ttl: {dict(written)}")
    shared = sum(1 for c in concepts if len(by_company[c['term']]) == len(by_bank) > 1)
    if len(by_bank) > 1:
        print(f"Concepts seen in every bank: {shared} of {len(concepts)}")
    print(f"Ontology: {len(g)} triples, {len(concepts)} learned classes -> {out / 'bank_ontology.ttl'} "
          f"({time.time() - t0:.0f}s total)")
    print("\nTop concepts:")
    for c in concepts[:15]:
        print(f"  {c['score']:.3f}  freq={c['freq']:<5} {c['term']}")
    top_rel = [(k, v) for k, v in sorted(rels.data.items(), key=lambda kv: -kv[1]["support"])
               if k[3] in ("hearst", "dependency", "partof")][:10]
    print("\nTop relations:")
    for (s_, p_, o_, m_), v in top_rel:
        print(f"  ({s_}) -[{p_}]-> ({o_})  [{m_}, support {v['support']}]")


if __name__ == "__main__":
    main()