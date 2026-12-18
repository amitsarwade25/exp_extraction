import csv
import re
from collections import Counter

from wordfreq import zipf_frequency


def assess_concepts(concepts, corpus, sentences, nlp):

    bank_sizes = Counter(
        s["company"] for s in sentences
    )

    records = []

    terms = [c["term"] for c in concepts]
    docs = nlp.pipe(terms, batch_size=128)

    for rank, (concept, doc) in enumerate(
        zip(concepts, docs), start=1
    ):
        term = concept["term"]
        score = concept["score"]
        frequency = concept["freq"]

        words = term.split()
        word_count = len(words)

        # General-language frequency
        zipf = zipf_frequency(term, "en")

        # Linguistic structure
        noun_head = bool(
            doc and doc[-1].pos_ in {"NOUN", "PROPN"}
        )

        # Detect malformed expressions
        malformed = bool(
            re.search(r"^(st|nd|rd|th)\s", term)
        )

        # Bank-specific sentence occurrence
        bank_counts = corpus.by_company.get(term, {})

        bank_rates = {
            bank: round(
                1000 * bank_counts.get(bank, 0) / size,
                3
            )
            for bank, size in bank_sizes.items()
            if size > 0
        }

        banks_present = sum(
            count > 0 for count in bank_counts.values()
        )

        # Conservative diagnostic decisions
        decision = "retain"
        reasons = []

        if term == "reporting bank":
            reasons.append("protected structural concept")

        elif malformed:
            decision = "review"
            reasons.append("possible malformed expression")

        else:
            if not noun_head:
                reasons.append("weak noun phrase structure")

            if (
                word_count == 1
                and zipf >= 4.5
                and score < 0.20
            ):
                reasons.append("common word with low concept score")

            if score < 0.05:
                reasons.append("low existing concept score")

            if reasons:
                decision = "review"

        records.append({
            "rank": rank,
            "term": term,
            "frequency": frequency,
            "existing_score": score,
            "general_zipf": round(zipf, 3),
            "word_count": word_count,
            "noun_head": noun_head,
            "banks_present": banks_present,
            "SBI_per_1000": bank_rates.get("SBI", 0),
            "ICICI_per_1000": bank_rates.get("ICICI", 0),
            "HDFC_per_1000": bank_rates.get("HDFC", 0),
            "context_size": len(corpus.ctx.get(term, set())),
            "decision": decision,
            "reason": "; ".join(reasons)
        })

    return records


def save_quality_records(records, path):

    if not records:
        return

    with open(
        path,
        "w",
        newline="",
        encoding="utf-8-sig"
    ) as f:

        writer = csv.DictWriter(
            f,
            fieldnames=list(records[0].keys())
        )

        writer.writeheader()
        writer.writerows(records)

def filter_and_rerank(concepts, quality_records):

    quality_by_term = {
        record["term"]: record
        for record in quality_records
    }

    retained = []
    decisions = []

    for concept in concepts:

        term = concept["term"]
        original_score = concept["score"]

        quality = quality_by_term[term]

        adjusted_score = original_score
        action = "retain"
        reason = ""

        if term == "reporting bank":
            reason = "protected structural concept"

        elif re.search(r"^(st|nd|rd|th)\s", term):
            action = "exclude"
            reason = "malformed ordinal fragment"

        elif (
            quality["word_count"] == 1
            and quality["general_zipf"] >= 4.5
            and original_score < 0.20
        ):
            adjusted_score *= 0.80
            action = "penalize"
            reason = "common word with low domain score"

        decisions.append({
            "term": term,
            "original_score": original_score,
            "adjusted_score": round(adjusted_score, 6),
            "action": action,
            "reason": reason
        })

        if action != "exclude":

            updated = dict(concept)
            updated["score"] = adjusted_score

            retained.append(updated)

    retained.sort(
        key=lambda c: (
            -c["score"],
            -c["freq"],
            c["term"]
        )
    )

    return retained, decisions

def low_frequency_candidates(freq, nlp, min_freq=5):

    candidates = sorted(
        term for term, count in freq.items()
        if 2 <= count < min_freq
        and 2 <= len(term.split()) <= 4
    )

    eligible = set()

    docs = nlp.pipe(candidates, batch_size=128)

    for term, doc in zip(candidates, docs):

        if not len(doc):
            continue

        if not re.fullmatch(r"[a-zA-Z][a-zA-Z ]+", term):
            continue

        if re.search(r"^(st|nd|rd|th)\s", term):
            continue

        if doc[-1].pos_ not in {"NOUN", "PROPN"}:
            continue

        if any(
            token.pos_ not in {
                "NOUN", "PROPN", "ADJ"
            }
            for token in doc
        ):
            continue

        if zipf_frequency(term, "en") > 3.5:
            continue

        if not any(
            zipf_frequency(word, "en") <= 4.0
            for word in term.split()
        ):
            continue

        eligible.add(term)

    return eligible