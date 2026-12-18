import re
from pathlib import Path

import pandas as pd

from scripts.diagnose_kpi_coverage import (
    clean_text,
    get_labels
)

ROOT = Path(__file__).resolve().parent.parent

ONTOLOGY_DIR = (
    ROOT / "extracted_data" / "ontology" / "integration_v3"
)

PARAPHRASES = {
    "roa": [
        "return on assets",
        "return on average assets",
        "returns on assets",
        "return on total assets"
    ],
    "roe": [
        "return on equity",
        "return on average equity",
        "return on shareholders equity",
        "return on net worth"
    ],
    "gross_npa_ratio": [
        "gnpa ratio",
        "gross non performing assets ratio",
        "gross non performing advances",
        "gross npa percentage"
    ],
    "operating_expenses": [
        "operating expenditure",
        "operating costs",
        "operational expenses",
        "operating cost"
    ],
    "credit_cost": [
        "cost of credit",
        "credit costs",
        "credit loss expense",
        "loan loss provisions"
    ]
}


def contains_phrase(text, phrase):
    phrase = clean_text(phrase)

    if not phrase:
        return False

    return bool(
        re.search(
            r"\b" + re.escape(phrase) + r"\b",
            text
        )
    )


def main():

    evidence = pd.read_csv(
        ONTOLOGY_DIR / "evidence.csv",
        keep_default_na=False
    )

    evidence["clean_text"] = evidence["text"].map(clean_text)

    records = []
    summary = []

    for metric, alternatives in PARAPHRASES.items():

        original_labels = get_labels(metric)

        original_count = 0
        additional_count = 0

        print(f"\n{'=' * 60}")
        print("METRIC:", metric)

        for row in evidence.to_dict("records"):

            text = row["clean_text"]

            original_match = any(
                contains_phrase(text, label)
                for label in original_labels
            )

            alternative_matches = [
                label for label in alternatives
                if contains_phrase(text, label)
            ]

            if original_match:
                original_count += 1

            if alternative_matches and not original_match:

                additional_count += 1

                records.append({
                    "metric": metric,
                    "evidence_id": row["evidence_id"],
                    "company": row["company"],
                    "matched_variant": " | ".join(
                        alternative_matches
                    ),
                    "text": row["text"],
                    "validation": "pending"
                })

                print(
                    f"\n[{row['company']}] "
                    f"{alternative_matches}"
                )
                print(row["text"])

        summary.append({
            "metric": metric,
            "original_sentence_hits": original_count,
            "additional_candidate_hits": additional_count,
            "expanded_sentence_hits": (
                original_count + additional_count
            )
        })

    summary_df = pd.DataFrame(summary)

    details_df = pd.DataFrame(
        records,
        columns=[
            "metric",
            "evidence_id",
            "company",
            "matched_variant",
            "text",
            "validation"
        ]
    )

    summary_df.to_csv(
        ONTOLOGY_DIR / "kpi_paraphrase_summary.csv",
        index=False,
        encoding="utf-8-sig"
    )

    details_df.to_csv(
        ONTOLOGY_DIR / "kpi_paraphrase_evidence.csv",
        index=False,
        encoding="utf-8-sig"
    )

    print("\nPARAPHRASE CHECK SUMMARY")
    print("=" * 60)
    print(summary_df.to_string(index=False))


if __name__ == "__main__":
    main()