import csv
import re

import numpy as np
from rapidfuzz import fuzz
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.decomposition import TruncatedSVD
from sklearn.preprocessing import normalize


MODEL_NAME = "all-MiniLM-L6-v2"

SEMANTIC_THRESHOLD = 0.85
COMBINED_THRESHOLD = 0.72
CONTEXT_THRESHOLD = 0.30

TOP_NEIGHBOURS = 10


def compact_form(term):
    """Remove spacing and punctuation differences."""

    return re.sub(r"[^a-z0-9]", "", term.lower())


def lexical_similarity(a, b):
    """Calculate normalized lexical similarity."""

    return fuzz.ratio(a, b) / 100.0


def context_similarity(a, b, contexts):
    """Calculate Jaccard similarity of context words."""

    ctx_a = set(contexts.get(a, []))
    ctx_b = set(contexts.get(b, []))

    union = ctx_a | ctx_b

    if not union:
        return 0.0

    return len(ctx_a & ctx_b) / len(union)


def conflicting_modifiers(a, b):
    """Identify modifiers that indicate different concepts."""

    words_a = set(a.split())
    words_b = set(b.split())

    opposites = [
        ("gross", "net"),
        ("secured", "unsecured"),
        ("performing", "non"),
        ("current", "non"),
        ("short", "long"),
        ("domestic", "foreign"),
        ("fixed", "floating"),
        ("direct", "indirect"),
        ("retail", "corporate"),
        ("income", "expense"),
        ("asset", "liability"),
        ("profit", "loss"),
        ("credit", "debit"),
    ]

    for left, right in opposites:

        if left in words_a - words_b:
            if right in words_b - words_a:
                return True

        if right in words_a - words_b:
            if left in words_b - words_a:
                return True

    # Protect against different numerical identifiers.
    nums_a = re.findall(r"\d+", a)
    nums_b = re.findall(r"\d+", b)

    if nums_a != nums_b:
        return True

    return False


def choose_canonical(a, b, frequencies):
    """Prefer the more frequently occurring concept."""

    return sorted(
        [a, b],
        key=lambda t: (
            -frequencies.get(t, 0),
            len(t),
            t
        )
    )[0]


def contextual_vectors(terms, contexts):
    """Binary context features: C.ctx stores sets, not token counts."""
    docs = [sorted(contexts.get(t, ())) for t in terms]
    if not any(docs):
        return np.zeros((len(terms), 1))
    X = TfidfVectorizer(analyzer=lambda x: x, binary=True).fit_transform(docs)
    k = min(50, X.shape[0] - 1, X.shape[1] - 1)
    V = TruncatedSVD(n_components=k, random_state=0).fit_transform(X) if k >= 2 else X.toarray()
    V = normalize(V)
    V[np.asarray(X.getnnz(axis=1)) == 0] = 0
    return V


def modifier_guard(a, b):
    """Conservative review flag, not a proof of distinct meaning."""
    x, y = a.split(), b.split()
    if x[-1] == y[-1] and x[:-1] != y[:-1]:
        return True
    if len(x) != len(y):
        short, long = sorted((x, y), key=len)
        if any(long[i:i+len(short)] == short for i in range(len(long)-len(short)+1)):
            return True
    return False


def discover_synonyms(terms, frequencies, contexts):
    from sentence_transformers import SentenceTransformer
    terms = sorted(set(terms))
    if len(terms) < 2:
        return []
    print(f"\nSynonym discovery: {len(terms)} concepts")
    model = SentenceTransformer(MODEL_NAME)
    E = model.encode(terms, batch_size=64, normalize_embeddings=True, show_progress_bar=True)
    V = contextual_vectors(terms, contexts)
    S = np.clip(E @ E.T, -1, 1)
    C = np.clip(V @ V.T, -1, 1)
    pairs = set()
    compact_groups = {}
    for i, a in enumerate(terms):
        for matrix in (S, C):
            for j in np.argsort(-matrix[i], kind="stable")[:TOP_NEIGHBOURS+1]:
                if i != j:
                    pairs.add(tuple(sorted((i, int(j)))))
        for j in compact_groups.setdefault(compact_form(a), []):
            pairs.add((j, i))
        compact_groups[compact_form(a)].append(i)
    records = []
    for i, j in sorted(pairs):
        a, b = terms[i], terms[j]
        semantic, context = float(S[i,j]), float(C[i,j])
        lexical = lexical_similarity(a,b)
        compact = compact_form(a) == compact_form(b)
        if not compact and semantic < SEMANTIC_THRESHOLD:
            continue
        if not compact and context < CONTEXT_THRESHOLD and lexical < 0.85:
            continue
        score = .50 * semantic + .35 * max(0, context) + .15 * lexical
        if conflicting_modifiers(a,b):
            status, reason = "rejected", "conflicting modifiers or numbers"
        elif compact:
            status, reason = "uncertain", "spacing variant; review required"
        elif modifier_guard(a,b):
            status, reason = "uncertain", "modifier or phrase containment difference"
        elif semantic >= SEMANTIC_THRESHOLD and context >= CONTEXT_THRESHOLD and score >= COMBINED_THRESHOLD:
            status, reason = "review", "semantic association; equivalence not established"
        else:
            status, reason = "uncertain", "insufficient equivalence evidence"
        canonical = ""  # No canonical label until equivalence is validated
        records.append(dict(concept_a=a, concept_b=b, frequency_a=frequencies.get(a,0), frequency_b=frequencies.get(b,0), semantic_similarity=round(semantic,4), lexical_similarity=round(lexical,4), context_similarity=round(context,4), combined_score=round(score,4), canonical_concept=canonical, alternative_label="", status=status, reason=reason))
    return sorted(records,key=lambda r:(-r["combined_score"],r["concept_a"],r["concept_b"]))


def save_synonym_records(records, path):
    """Save synonym discovery results for evaluation."""

    fields = [
        "concept_a",
        "concept_b",
        "frequency_a",
        "frequency_b",
        "semantic_similarity",
        "lexical_similarity",
        "context_similarity",
        "combined_score",
        "canonical_concept",
        "alternative_label",
        "status",
        "reason",
        "gold_label"
    ]

    with open(
        path,
        "w",
        newline="",
        encoding="utf-8-sig"
    ) as f:

        writer = csv.DictWriter(f, fieldnames=fields)

        writer.writeheader()
        writer.writerows(records)