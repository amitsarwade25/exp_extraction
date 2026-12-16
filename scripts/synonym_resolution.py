import csv
import re

import numpy as np
from rapidfuzz import fuzz
from sentence_transformers import SentenceTransformer


MODEL_NAME = "all-MiniLM-L6-v2"

SEMANTIC_THRESHOLD = 0.85
LEXICAL_THRESHOLD = 0.75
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


def discover_synonyms(terms, frequencies, contexts):
    """Discover potential equivalent concept pairs."""

    terms = sorted(set(terms))

    if len(terms) < 2:
        return []

    print(f"\nSynonym discovery: {len(terms)} concepts")

    model = SentenceTransformer(MODEL_NAME)

    embeddings = model.encode(
        terms,
        batch_size=64,
        normalize_embeddings=True,
        show_progress_bar=True
    )

    similarities = embeddings @ embeddings.T

    records = []
    seen = set()

    for i, a in enumerate(terms):

        neighbours = np.argsort(
            similarities[i]
        )[::-1][:TOP_NEIGHBOURS + 1]

        for j in neighbours:

            j = int(j)

            if i == j:
                continue

            b = terms[j]

            pair = tuple(sorted((a, b)))

            if pair in seen:
                continue

            seen.add(pair)

            semantic = float(similarities[i, j])

            lexical = lexical_similarity(a, b)

            context = context_similarity(
                a, b, contexts
            )

            same_compact = (
                compact_form(a) == compact_form(b)
            )

            if not same_compact:
                if semantic < SEMANTIC_THRESHOLD:
                    continue

            score = (
                0.50 * semantic
                + 0.30 * lexical
                + 0.20 * context
            )

            if conflicting_modifiers(a, b):

                status = "rejected"
                reason = "conflicting modifiers"

            elif same_compact:

                status = "accepted"
                reason = "orthographic variant"

            elif (
                semantic >= SEMANTIC_THRESHOLD
                and lexical >= LEXICAL_THRESHOLD
                and context >= CONTEXT_THRESHOLD
            ):

                status = "candidate"
                reason = "combined similarity evidence"

            else:

                status = "uncertain"
                reason = "insufficient equivalence evidence"

            canonical = choose_canonical(
                a, b, frequencies
            )

            alternative = b if canonical == a else a

            records.append({
                "concept_a": a,
                "concept_b": b,
                "frequency_a": frequencies.get(a, 0),
                "frequency_b": frequencies.get(b, 0),
                "semantic_similarity": round(semantic, 4),
                "lexical_similarity": round(lexical, 4),
                "context_similarity": round(context, 4),
                "combined_score": round(score, 4),
                "canonical_concept": canonical,
                "alternative_label": alternative,
                "status": status,
                "reason": reason
            })

    records.sort(
        key=lambda r: r["combined_score"],
        reverse=True
    )

    return records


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
        "reason"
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