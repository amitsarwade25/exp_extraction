
import re
from pathlib import Path
from collections import defaultdict
from functools import lru_cache

import pandas as pd
import spacy

from rapidfuzz import fuzz
from sentence_transformers import SentenceTransformer

from scripts.kpi_dictionary import METRICS
from scripts.ontology_learn import normalize_expansion


ROOT = Path(__file__).resolve().parent.parent

ONTOLOGY_DIR = ROOT / "extracted_data" / "ontology" / "integration_v3"

QUANT_FILE = ROOT / "extracted_data" / "extracted_all.csv"

FUZZY_THRESHOLD = 95
FUZZY_MARGIN = 5
EMBEDDING_THRESHOLD = 0.65
TOP_K = 3

nlp = spacy.load("en_core_web_sm", disable=["ner"])


def load_abbreviations():

    df = pd.read_csv(
        ONTOLOGY_DIR / "abbreviations.csv"
    ).fillna("")

    definitions = defaultdict(set)
    ambiguous = set()

    for row in df.itertuples(index=False):

        short = row.abbreviation.lower().strip()

        if row.status == "ambiguous":
            ambiguous.add(short)

        elif row.status == "accepted":
            definitions[short].add(
                row.canonical_concept
            )

    return {
        short: next(iter(expansions))
        for short, expansions in definitions.items()
        if len(expansions) == 1
        and short not in ambiguous
    }


ABBREVIATIONS = load_abbreviations()


@lru_cache(maxsize=None)
def normalize(text):

    text = str(text).lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)

    words = [
        ABBREVIATIONS.get(word, word)
        for word in text.split()
    ]

    text = " ".join(words)

    return normalize_expansion(text, nlp)

def build_concept_index():

    concepts = pd.read_csv(
        ONTOLOGY_DIR / "concepts.csv"
    )

    concept_set = set(concepts["term"])

    index = defaultdict(set)

    # Canonical concept labels
    for concept in concept_set:
        index[normalize(concept)].add(concept)

    # Alternative labels from concept consolidation
    merges = pd.read_csv(
        ONTOLOGY_DIR / "concept_merges.csv"
    )

    for row in merges.itertuples(index=False):

        if row.canonical_concept in concept_set:

            label = normalize(row.alternative_label)

            index[label].add(
                row.canonical_concept
            )

    # Discovered abbreviation labels
    for short, expansion in ABBREVIATIONS.items():

        if expansion in concept_set:
            index[normalize(short)].add(expansion)

    return dict(index)

def get_metric_labels(field):

    labels = [{
        "label": field,
        "normalized": normalize(field),
        "match_type": "exact_name"
    }]

    variants = METRICS.get(
        field, {}
    ).get("variants", [])

    for variant in variants:

        labels.append({
            "label": variant,
            "normalized": normalize(variant),
            "match_type": "kpi_variant"
        })

    return labels

MODIFIER_GROUPS = [
    {"gross", "net"},
    {"standalone", "consolidated"},
    {"secured", "unsecured"},
    {"short", "long"},
    {"domestic", "international"},
    {"operating", "non operating"},
    {"amount", "ratio", "percentage"},
    {"tier 1", "tier 2"}
]


def modifier_conflict(a, b):

    def contains(text, phrase):
        return f" {phrase} " in f" {text} "

    for group in MODIFIER_GROUPS:

        left = {
            m for m in group if contains(a, m)
        }

        right = {
            m for m in group if contains(b, m)
        }

        if left and right and left != right:
            return True

    return False


def fuzzy_compatible(a, b):

    if modifier_conflict(a, b):
        return False

    # Preserve numeric distinctions.
    if re.findall(r"\d+", a) != re.findall(r"\d+", b):
        return False

    # Prevent broader/narrower concepts from being
    # automatically treated as equivalent.
    if len(a.split()) != len(b.split()):
        return False

    # Reject differing modifiers on a shared head.
    aw = a.split()
    bw = b.split()

    if len(aw) > 1 and aw[-1] == bw[-1]:

        for x, y in zip(aw[:-1], bw[:-1]):
            if x != y and fuzz.ratio(x, y) < 90:
                return False

    return True

def lexical_alignment(field, index):

    labels = get_metric_labels(field)

    exact_matches = defaultdict(list)

    # Stage 1: normalized exact matching
    for record in labels:

        normalized = record["normalized"]

        for concept in index.get(normalized, set()):

            exact_matches[concept].append(record)

    if len(exact_matches) == 1:

        concept, matches = next(
            iter(exact_matches.items())
        )

        best = matches[0]

        return {
            "metric": field,
            "concept": concept,
            "match_type": best["match_type"],
            "matched_label": best["label"],
            "score": 100.0,
            "status": "accepted"
        }

    if len(exact_matches) > 1:

        return {
            "metric": field,
            "concept": "",
            "match_type": "ambiguous_exact",
            "matched_label": "",
            "score": 100.0,
            "status": "review",
            "alternatives": " | ".join(
                sorted(exact_matches)
            )
        }

    # Stage 2: guarded fuzzy matching
    candidates = {}

    for record in labels:

        query = record["normalized"]

        for indexed_label, concepts in index.items():

            if not fuzzy_compatible(
                query, indexed_label
            ):
                continue

            score = fuzz.ratio(
                query, indexed_label
            )

            if score < FUZZY_THRESHOLD:
                continue

            for concept in concepts:

                previous = candidates.get(concept)

                if previous is None or score > previous["score"]:

                    candidates[concept] = {
                        "metric": field,
                        "concept": concept,
                        "match_type": "fuzzy",
                        "matched_label": record["label"],
                        "score": round(score, 2),
                        "status": "accepted"
                    }

    ranked = sorted(
        candidates.values(),
        key=lambda x: (-x["score"], x["concept"])
    )

    if ranked:

        best = ranked[0]

        if len(ranked) > 1:

            margin = (
                best["score"] - ranked[1]["score"]
            )

            if margin < FUZZY_MARGIN:
                best["status"] = "review"

        return best

    return {
        "metric": field,
        "concept": "",
        "match_type": "",
        "matched_label": "",
        "score": 0.0,
        "status": "unmapped"
    }

def embedding_suggestions(records, index):

    concepts = sorted({
        concept
        for values in index.values()
        for concept in values
    })

    model = SentenceTransformer(
        "all-MiniLM-L6-v2"
    )

    concept_embeddings = model.encode(
        concepts,
        normalize_embeddings=True,
        show_progress_bar=False
    )

    suggestions = []

    for record in records:

        if record["status"] == "accepted":
            continue

        field = record["metric"]
        labels = get_metric_labels(field)

        queries = sorted({
            r["normalized"]
            for r in labels
            if r["normalized"]
        })

        if not queries:
            continue

        query_embeddings = model.encode(
            queries,
            normalize_embeddings=True,
            show_progress_bar=False
        )

        similarities = (
            query_embeddings @ concept_embeddings.T
        )

        candidates = []

        for j, concept in enumerate(concepts):

            compatible = [
                i for i, query in enumerate(queries)
                if not modifier_conflict(
                    query, normalize(concept)
                )
            ]

            if not compatible:
                continue

            best_i = max(
                compatible,
                key=lambda i: similarities[i, j]
            )

            score = float(
                similarities[best_i, j]
            )

            if score < EMBEDDING_THRESHOLD:
                continue

            candidates.append({
                "metric": field,
                "concept": concept,
                "matched_label": queries[best_i],
                "match_type": "embedding",
                "mapping_type": "related_candidate",
                "score": round(score, 4),
                "status": "review"
            })

        candidates.sort(
            key=lambda x: (
                -x["score"], x["concept"]
            )
        )

        for rank, candidate in enumerate(
            candidates[:TOP_K], start=1
        ):

            candidate["rank"] = rank
            suggestions.append(candidate)

    return suggestions

def finalize_mappings(records, index):

    fields = {r["metric"] for r in records}

    concepts = {
        concept
        for values in index.values()
        for concept in values
    }

    final = {}

    # Automatically accepted mappings
    for record in records:

        if record["status"] != "accepted":
            continue

        final[record["metric"]] = {
            **record,
            "mapping_type": "lexical_match",
            "reason": "Automatic lexical alignment"
        }

    # Optional manual overrides
    override_path = (
        ROOT / "knowledge_graph"
        / "metric_mapping_overrides.csv"
    )

    if override_path.exists():

        overrides = pd.read_csv(
            override_path
        ).fillna("")

        if overrides["metric"].duplicated().any():
            raise ValueError("Duplicate manual overrides")

        for row in overrides.itertuples(index=False):

            if row.metric not in fields:
                raise ValueError(
                    f"Unknown metric: {row.metric}"
                )

            if row.concept not in concepts:
                raise ValueError(
                    f"Unknown concept: {row.concept}"
                )

            if row.mapping_type not in {
                "equivalent", "related"
            }:
                raise ValueError(
                    "Invalid mapping type"
                )

            if not row.reason.strip():
                raise ValueError(
                    "Manual override requires a reason"
                )

            final[row.metric] = {
                "metric": row.metric,
                "concept": row.concept,
                "mapping_type": row.mapping_type,
                "match_type": "manual",
                "matched_label": "",
                "score": None,
                "status": "accepted",
                "reason": row.reason
            }

    return [
        final[field]
        for field in sorted(final)
    ]

if __name__ == "__main__":

    quantitative = pd.read_csv(QUANT_FILE)

    fields = sorted(
        quantitative["field"].unique()
    )

    index = build_concept_index()

    records = [
        lexical_alignment(field, index)
        for field in fields
    ]

    df = pd.DataFrame(records)

    df.to_csv(
        ONTOLOGY_DIR / "metric_alignment_lexical.csv",
        index=False,
        encoding="utf-8-sig"
    )

    print("\nAlignment results:")
    print(df["status"].value_counts())

    print("\nMatch types:")
    print(df["match_type"].value_counts())

    print("\nAll metric mappings:")

    print(
        df[
            [
                "metric",
                "concept",
                "match_type",
                "score",
                "status"
            ]
        ].to_string(index=False)
    )

    accepted = (df["status"] == "accepted").sum()

    print(
        f"\nAutomatic alignment coverage: "
        f"{accepted}/{len(df)} "
        f"({accepted / len(df):.2%})"
    )
    suggestions = embedding_suggestions(
        records, index
    )

    suggestion_df = pd.DataFrame(
        suggestions,
        columns=[
            "metric",
            "concept",
            "matched_label",
            "match_type",
            "mapping_type",
            "score",
            "status",
            "rank"
        ]
    )

    suggestion_df.to_csv(
        ONTOLOGY_DIR / "metric_alignment_suggestions.csv",
        index=False,
        encoding="utf-8-sig"
    )

    print("\nEmbedding alignment suggestions:")

    print(
        suggestion_df[
            ["metric", "concept", "score", "rank"]
        ].to_string(index=False)
    )

    print(
        "\nUnresolved metrics with suggestions:",
        suggestion_df["metric"].nunique()
    )

    print(
        "Total suggestions:",
        len(suggestion_df)
    )

    print("\nAmbiguous lexical matches:")

    for record in records:
        if record["status"] == "review":
            print(
                record["metric"],
                record.get("alternatives", "")
            )

    final_records = finalize_mappings(
        records, index
    )

    final_df = pd.DataFrame(final_records)

    final_df.to_csv(
        ONTOLOGY_DIR / "metric_concept_mapping.csv",
        index=False,
        encoding="utf-8-sig"
    )

    print("\nFinal metric-concept mappings:")
    print(final_df["match_type"].value_counts())

    print(
        f"Final mapping coverage: "
        f"{len(final_df)}/{len(fields)} "
        f"({len(final_df) / len(fields):.2%})"
    )