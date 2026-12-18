import re
import html
from pathlib import Path

import pandas as pd

from scripts.kpi_dictionary import METRICS
from knowledge_graph.metric_mapping import normalize

ROOT = Path(__file__).resolve().parent.parent

REPORT_DIR = ROOT / "parsed_reports"
ONTOLOGY_DIR = ROOT / "extracted_data" / "ontology"

INTEGRATION_DIR = ONTOLOGY_DIR / "integration_v3"
DIAGNOSTIC_DIR = INTEGRATION_DIR

TOP_K = 1000
MIN_FREQ = 5

REPORTS = {
    "SBI": "SBI_AR_25.md",
    "ICICI": "ICICI_AR_25.md",
    "HDFC": "HDFC_AR_25.md"
}


def clean_text(text):
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"[^a-zA-Z0-9]+", " ", text)
    return text.lower().strip()


def count_phrase(text, phrase):
    phrase = clean_text(phrase)

    if not phrase:
        return 0

    pattern = r"\b" + re.escape(phrase) + r"\b"

    return len(re.findall(pattern, text))


def load_reports():
    reports = {}

    for bank, filename in REPORTS.items():
        raw = (REPORT_DIR / filename).read_text(
            encoding="utf-8"
        )

        tables = re.findall(
            r"<table\b[^>]*>.*?</table>",
            raw,
            flags=re.DOTALL | re.IGNORECASE
        )

        narrative = re.sub(
            r"<table\b[^>]*>.*?</table>",
            " ",
            raw,
            flags=re.DOTALL | re.IGNORECASE
        )

        reports[bank] = {
            "raw": clean_text(raw),
            "tables": clean_text(" ".join(tables)),
            "non_table": clean_text(narrative)
        }

    return reports


def get_labels(field):
    labels = [field.replace("_", " ")]

    labels.extend(
        METRICS.get(field, {}).get("variants", [])
    )

    return sorted(set(labels))


def main():
    reports = load_reports()

    candidates = pd.read_csv(
        DIAGNOSTIC_DIR / "candidate_diagnostics.csv",
        keep_default_na=False
    )

    alignment = pd.read_csv(
        INTEGRATION_DIR / "metric_alignment_lexical.csv",
        keep_default_na=False
    )

    evidence = pd.read_csv(
        INTEGRATION_DIR / "evidence.csv",
        keep_default_na=False
    )

    evidence_text = {
        bank: [
            clean_text(text)
            for text in evidence.loc[
                evidence["company"] == bank, "text"
            ]
        ]
        for bank in REPORTS
    }

    candidate_index = {}

    for row in candidates.to_dict("records"):
        key = normalize(row["term"])
        candidate_index.setdefault(key, []).append(row)

    records = []

    for mapping in alignment.to_dict("records"):
        if mapping["status"] == "accepted":
                continue
        field = mapping["metric"]
        labels = get_labels(field)

        matches = {}

        for label in labels:
            key = normalize(label)

            for candidate in candidate_index.get(key, []):
                matches[candidate["term"]] = candidate

        raw_hits = 0
        table_hits = 0
        non_table_hits = 0
        evidence_hits = 0
        distinct_evidence_hits = 0
        evidence_bank_counts = {}

        bank_counts = {}

        for bank, report in reports.items():

            raw_count = sum(
                count_phrase(report["raw"], label)
                for label in labels
            )

            raw_hits += raw_count
            bank_counts[bank] = raw_count

            table_hits += sum(
                count_phrase(report["tables"], label)
                for label in labels
            )

            non_table_hits += sum(
                count_phrase(report["non_table"], label)
                for label in labels
            )

            evidence_hits += sum(
                count_phrase(sentence, label)
                for sentence in evidence_text[bank]
                for label in labels
            )
            bank_sentence_hits = sum(
                any(
                    count_phrase(sentence, label) > 0
                    for label in labels
                )
                for sentence in evidence_text[bank]
            )

            distinct_evidence_hits += bank_sentence_hits
            evidence_bank_counts[bank] = bank_sentence_hits

        statuses = {
            row["status"]
            for row in matches.values()
        }
        candidate_details = []
        scored_matches = []

        for term, candidate in sorted(matches.items()):

            frequency = int(candidate["frequency"])
            rank_value = candidate.get("rank", "")

            rank = (
                int(float(rank_value))
                if str(rank_value).strip()
                else None
            )

            if rank is not None:
                eligibility = (
                    "low_frequency_admitted"
                    if frequency < MIN_FREQ
                    else "standard_frequency"
                )

                scored_matches.append({
                    "term": term,
                    "rank": rank,
                    "frequency": frequency
                })

            elif frequency < 2:
                eligibility = "below_absolute_minimum"

            elif frequency < MIN_FREQ:
                eligibility = "low_frequency_not_scored"

            else:
                eligibility = "not_scored"

            candidate_details.append(
                f"{term}: freq={frequency}, "
                f"rank={rank if rank is not None else 'NA'}, "
                f"eligibility={eligibility}, "
                f"status={candidate['status']}"
            )

        best_candidate = min(
            scored_matches,
            key=lambda row: row["rank"],
            default=None
        )

        best_rank = (
            best_candidate["rank"]
            if best_candidate else None
        )

        rank_gap = (
            max(0, best_rank - TOP_K)
            if best_rank is not None else ""
        )


        if mapping["status"] == "accepted":
            cause = "aligned"

        elif mapping["status"] == "review":
            cause = "ambiguous_alignment"

        elif "retained" in statuses:
            cause = "alignment_failure"

        elif "outside_top_k" in statuses:
            cause = "top_k_filter"

        elif "below_min_freq" in statuses:
            cause = "frequency_or_eligibility_filter"

        elif "excluded_final_filter" in statuses:
            cause = "final_filter"

        elif matches:
            cause = "other_scoring_filter"

        elif evidence_hits > 0:
            cause = "candidate_extraction_or_normalization"

        elif raw_hits > 0:
            if table_hits > 0 and non_table_hits == 0:
                cause = "table_only_occurrence"
            else:
                cause = "preprocessing_or_sentence_filter"

        else:
            cause = "no_literal_occurrence"

        records.append({
            "metric": field,
            "alignment_status": mapping["status"],
            "raw_hits": raw_hits,
            "table_hits": table_hits,
            "non_table_hits": non_table_hits,
            "evidence_hits": evidence_hits,
            "distinct_evidence_sentences": distinct_evidence_hits,
            "SBI_evidence_sentences": evidence_bank_counts.get("SBI", 0),
            "ICICI_evidence_sentences": evidence_bank_counts.get("ICICI", 0),
            "HDFC_evidence_sentences": evidence_bank_counts.get("HDFC", 0),

            "searched_variants": " | ".join(labels),

            "best_scored_candidate": (
                best_candidate["term"] if best_candidate else ""
            ),

            "best_candidate_frequency": (
                best_candidate["frequency"] if best_candidate else ""
            ),

            "best_candidate_rank": (
                best_rank if best_rank is not None else ""
            ),

            "rank_gap_from_top_k": rank_gap,

            "candidate_details": " | ".join(candidate_details),
            "SBI_hits": bank_counts["SBI"],
            "ICICI_hits": bank_counts["ICICI"],
            "HDFC_hits": bank_counts["HDFC"],
            "candidate_matches": " | ".join(sorted(matches)),
            "candidate_statuses": " | ".join(sorted(statuses)),
            "probable_cause": cause
        })

    result = pd.DataFrame(records)

    output = DIAGNOSTIC_DIR / "final_kpi_diagnosis.csv"

    result.to_csv(
        output,
        index=False,
        encoding="utf-8-sig"
    )

    print("\nKPI COVERAGE DIAGNOSIS")
    print("=" * 60)

    print(
        result["probable_cause"]
        .value_counts()
        .to_string()
    )

    print("\nDETAILED RESULTS")

    print(result[[
        "metric",
        "distinct_evidence_sentences",
        "best_scored_candidate",
        "best_candidate_frequency",
        "best_candidate_rank",
        "rank_gap_from_top_k",
        "probable_cause"
    ]].to_string(index=False))

    print("\nSaved:", output)


if __name__ == "__main__":
    main()