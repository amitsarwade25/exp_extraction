import ast
import hashlib
import json
import platform
import subprocess

from pathlib import Path
from collections import Counter
from datetime import datetime, timezone
from importlib.metadata import version, PackageNotFoundError

import pandas as pd
from rdflib import Graph


ROOT = Path(__file__).resolve().parent.parent

ONTOLOGY_DIR = ROOT / "extracted_data" / "ontology"

V2 = ONTOLOGY_DIR / "integration_v2"
V3 = ONTOLOGY_DIR / "integration_v3"

OUTPUT = V3 / "freeze_record.json"


def sha256(path):

    digest = hashlib.sha256()

    with path.open("rb") as f:
        for block in iter(lambda: f.read(65536), b""):
            digest.update(block)

    return digest.hexdigest()


def read_csv(path):

    return pd.read_csv(
        path,
        keep_default_na=False
    )


def file_record(path):

    return {
        "path": path.relative_to(ROOT).as_posix(),
        "size_bytes": path.stat().st_size,
        "sha256": sha256(path)
    }


def read_constants(path, names):

    tree = ast.parse(
        path.read_text(encoding="utf-8-sig")
    )

    constants = {}

    for node in tree.body:

        if isinstance(node, ast.Assign):

            for target in node.targets:

                if (
                    isinstance(target, ast.Name)
                    and target.id in names
                ):
                    constants[target.id] = ast.literal_eval(
                        node.value
                    )

    missing = set(names) - set(constants)

    if missing:
        raise ValueError(
            f"Missing constants in {path.name}: {missing}"
        )

    return constants


def git_command(*args):

    try:
        return subprocess.check_output(
            ["git", *args],
            cwd=ROOT,
            text=True,
            stderr=subprocess.DEVNULL
        ).strip()

    except (subprocess.CalledProcessError, OSError):
        return None


def software_versions():

    packages = [
        "spacy",
        "en-core-web-sm",
        "numpy",
        "pandas",
        "scikit-learn",
        "rdflib",
        "wordfreq",
        "rapidfuzz",
        "sentence-transformers",
        "transformers",
        "torch",
        "abbreviations"
    ]

    result = {
        "python": platform.python_version(),
        "platform": platform.platform()
    }

    for package in packages:

        try:
            result[package] = version(package)

        except PackageNotFoundError:
            result[package] = "not_detected"

    return result


def main():

    if OUTPUT.exists():
        raise FileExistsError(
            f"Freeze record already exists: {OUTPUT}"
        )

    # --------------------------------------------------
    # 1. Read actual configuration constants
    # --------------------------------------------------

    learner = read_constants(
        ROOT / "scripts" / "ontology_learn.py",
        [
            "WEIGHTS",
            "MAX_KEEP",
            "MIN_SUPPORT",
            "UPPER_CLASSES",
            "MD_PATHS",
            "BK_NS"
        ]
    )

    mapping_config = read_constants(
        ROOT / "knowledge_graph" / "metric_mapping.py",
        [
            "FUZZY_THRESHOLD",
            "FUZZY_MARGIN",
            "EMBEDDING_THRESHOLD",
            "TOP_K"
        ]
    )

    # --------------------------------------------------
    # 2. Load frozen artifacts
    # --------------------------------------------------

    concepts_v2 = read_csv(V2 / "concepts.csv")
    concepts_v3 = read_csv(V3 / "concepts.csv")

    evidence = read_csv(V3 / "evidence.csv")
    links = read_csv(V3 / "evidence_concepts.csv")

    candidates = read_csv(
        V3 / "candidate_diagnostics.csv"
    )

    lexical = read_csv(
        V3 / "metric_alignment_lexical.csv"
    )

    mappings = read_csv(
        V3 / "metric_concept_mapping.csv"
    )

    diagnosis = read_csv(
        V3 / "final_kpi_diagnosis.csv"
    )

    paraphrase_summary = read_csv(
        V3 / "kpi_paraphrase_summary.csv"
    )

    paraphrase_evidence = read_csv(
        V3 / "kpi_paraphrase_evidence.csv"
    )

    merges = read_csv(V3 / "concept_merges.csv")

    graph = Graph()

    graph.parse(
        V3 / "bank_ontology.ttl",
        format="turtle"
    )

    # --------------------------------------------------
    # 3. Verify concept membership
    # --------------------------------------------------

    terms_v2 = set(concepts_v2["term"])
    terms_v3 = set(concepts_v3["term"])

    added = sorted(terms_v3 - terms_v2)
    removed = sorted(terms_v2 - terms_v3)
    retained = sorted(terms_v2 & terms_v3)

    assert len(terms_v3) == len(concepts_v3)

    assert set(links["concept"]) <= terms_v3

    assert set(links["evidence_id"]) <= set(
        evidence["evidence_id"]
    )

    assert set(mappings["concept"]) <= terms_v3

    assert not evidence["evidence_id"].duplicated().any()

    assert not links[
        ["evidence_id", "concept"]
    ].duplicated().any()

    # --------------------------------------------------
    # 4. Verify KPI diagnosis
    # --------------------------------------------------

    all_metrics = set(lexical["metric"])

    accepted_metrics = set(mappings["metric"])

    unmapped_metrics = all_metrics - accepted_metrics

    assert set(diagnosis["metric"]) == unmapped_metrics

    assert len(diagnosis) == len(unmapped_metrics)

    assert not mappings["metric"].duplicated().any()

    cause_counts = Counter(
        diagnosis["probable_cause"]
    )

    low_evidence_count = int(
        (
            diagnosis["distinct_evidence_sentences"] <= 2
        ).sum()
    )

    # --------------------------------------------------
    # 5. Record reviewed paraphrase matches
    # --------------------------------------------------

    reviewed_matches = []

    for row in paraphrase_evidence.to_dict("records"):

        if (
            row["metric"] == "operating_expenses"
            and row["company"] == "HDFC"
            and "operating cost" in row["matched_variant"]
            and "post-merger" in row["text"].lower()
        ):
            row["validation"] = "accepted"
            row["reason"] = (
                "Operating cost is relevant to "
                "operating expenses in this context."
            )

        elif (
            row["metric"] == "credit_cost"
            and "loan loss provisions"
            in row["matched_variant"]
            and (
                "advances are net of" in row["text"].lower()
                or "net non" in row["text"].lower()
            )
        ):
            row["validation"] = "rejected"
            row["reason"] = (
                "Loan loss provisions are related to, "
                "but not equivalent to, credit cost."
            )

        else:
            raise ValueError(
                "Unexpected paraphrase match. "
                "Manual review required."
            )

        reviewed_matches.append(row)

    validation_counts = Counter(
        row["validation"]
        for row in reviewed_matches
    )

    assert validation_counts["accepted"] == 1
    assert validation_counts["rejected"] == 2

    spot_check = []

    for row in paraphrase_summary.to_dict("records"):

        accepted = sum(
            r["metric"] == row["metric"]
            and r["validation"] == "accepted"
            for r in reviewed_matches
        )

        row["additional_valid_hits"] = accepted

        row["validated_sentence_hits"] = (
            row["original_sentence_hits"] + accepted
        )

        spot_check.append(row)

    # --------------------------------------------------
    # 6. Calculate final statistics
    # --------------------------------------------------

    low_frequency_retained = concepts_v3[
        concepts_v3["freq"].between(2, 4)
        & (concepts_v3["term"] != "reporting bank")
    ]

    low_frequency_scored = candidates[
        candidates["frequency"].between(2, 4)
        & (candidates["rank"] != "")
    ]

    hierarchy_edges = sum(
        len([
            p for p in str(parent).split(";")
            if p.strip()
        ])
        for parent in concepts_v3["parent"]
    )

    statistics = {
        "concepts": len(concepts_v3),
        "domain_concepts_excluding_reporting_bank": (
            len(terms_v3 - {"reporting bank"})
        ),
        "rdf_triples": len(graph),
        "hierarchy_edges": hierarchy_edges,
        "evidence_sentences": len(evidence),
        "linked_evidence_sentences": (
            links["evidence_id"].nunique()
        ),
        "evidence_concept_links": len(links),
        "low_frequency_candidates_scored": (
            len(low_frequency_scored)
        ),
        "low_frequency_concepts_retained": (
            len(low_frequency_retained)
        ),
        "total_metrics": len(all_metrics),
        "mapped_metrics": len(accepted_metrics),
        "unmapped_metrics": len(unmapped_metrics),
        "mapping_coverage_percent": round(
            100 * len(accepted_metrics) / len(all_metrics),
            2
        )
    }

    # --------------------------------------------------
    # 7. Hash source files and ontology artifacts
    # --------------------------------------------------

    source_files = [
        ROOT / path
        for path in learner["MD_PATHS"].values()
    ]

    code_files = [
        ROOT / "scripts" / filename
        for filename in [
            "ontology_learn.py",
            "concept_filtering.py",
            "concept_consolidation.py",
            "synonym_resolution.py",
            "kpi_dictionary.py",
            "diagnose_kpi_coverage.py",
            "check_kpi_paraphrases.py",
            "freeze_ontology.py"
        ]
    ]

    code_files.append(
        ROOT / "knowledge_graph" / "metric_mapping.py"
    )

    override_path = (
        ROOT / "knowledge_graph"
        / "metric_mapping_overrides.csv"
    )

    if override_path.exists():
        code_files.append(override_path)

    required_files = [
        *source_files,
        *code_files,
        V2 / "concepts.csv",
        ROOT / "extracted_data" / "extracted_all.csv"
    ]

    missing = [
        str(path) for path in required_files
        if not path.is_file()
    ]

    if missing:
        raise FileNotFoundError(
            "Missing reproducibility inputs:\n"
            + "\n".join(missing)
        )

    artifact_files = sorted(
        path for path in V3.iterdir()
        if path.is_file() and path != OUTPUT
    )

    # --------------------------------------------------
    # 8. Verify manual intervention
    # --------------------------------------------------

    manual_nsfr = merges[
        (merges["alternative_label"] == "nsfr")
        & (
            merges["canonical_concept"]
            == "net stable funding ratio"
        )
        & (
            merges["reason"]
            == "manual_abbreviation_resolution"
        )
    ]

    assert len(manual_nsfr) == 1

    # --------------------------------------------------
    # 9. Assemble freeze record
    # --------------------------------------------------

    n = len(evidence)

    record = {
        "version": "integration_v3",

        "status": "frozen",

        "frozen_at_utc": datetime.now(
            timezone.utc
        ).isoformat(),

        "run_command": (
            "python -m scripts.ontology_learn "
            "--source md "
            "--out extracted_data/ontology/integration_v3"
        ),

        "configuration": {
            "source": "md",
            "companies": ["SBI", "ICICI", "HDFC"],
            "min_freq": 5,
            "top_k": 1000,
            "require_seed": False,
            "max_sentences": None,
            "n_process": 1,
            "max_scoring_candidates": learner["MAX_KEEP"],
            "weights": learner["WEIGHTS"],
            "namespace": learner["BK_NS"],
            "upper_classes": learner["UPPER_CLASSES"],

            "nlp": {
                "model": "en_core_web_sm",
                "disabled": ["ner"],
                "batch_size": 64
            },

            "preprocessing": {
                "sentence_min_characters": 40,
                "sentence_max_characters": 400,
                "sentence_min_words": 6,
                "sentence_max_words": 60,
                "minimum_section_keyword_hits": 3,
                "remove_tables": True
            },

            "low_frequency_rule": {
                "minimum_frequency": 2,
                "maximum_frequency": 4,
                "minimum_words": 2,
                "maximum_words": 4,
                "alphabetic_only": True,
                "allowed_pos": [
                    "NOUN", "PROPN", "ADJ"
                ],
                "allowed_head_pos": [
                    "NOUN", "PROPN"
                ],
                "maximum_phrase_zipf": 3.5,
                "at_least_one_word_zipf_at_most": 4.0
            },

            "final_filtering": {
                "exclude_ordinal_fragments": True,
                "generic_single_word_zipf": 4.5,
                "generic_single_word_score_below": 0.20,
                "penalty_multiplier": 0.80
            },

            "lsa": {
                "maximum_components": 50,
                "random_state": 0
            },

            "relations": {
                "hearst_support": 1,
                "subsumption_support": 1,
                "dependency_support": max(
                    2, round(n / 8000)
                ),
                "partof_support": max(
                    2, round(n / 8000)
                ),
                "association_candidate_support": max(
                    3, n // 1500
                ),
                "association_export_support": (
                    learner["MIN_SUPPORT"]["association"]
                ),
                "association_confidence": 0.30,
                "prevent_hierarchy_cycles": True
            },

            "metric_alignment": {
                **mapping_config,
                "embedding_model": "all-MiniLM-L6-v2",
                "embedding_suggestions_review_only": True
            }
        },

        "statistics": statistics,

        "concept_membership_changes": {
            "v2_count": len(terms_v2),
            "v3_count": len(terms_v3),
            "added_count": len(added),
            "removed_count": len(removed),
            "retained_count": len(retained),
            "added": added,
            "removed": removed,
            "retained": retained
        },

        "kpi_diagnosis": {
            "cause_counts": dict(cause_counts),
            "two_or_fewer_sentence_hits": (
                low_evidence_count
            ),
            "unmapped_kpis": diagnosis.to_dict("records")
        },

        "paraphrase_spot_check": {
            "sample_size": len(spot_check),
            "summary": spot_check,
            "reviewed_matches": reviewed_matches,
            "validation_counts": dict(validation_counts),
            "interpretation": (
                "Supports limited narrative coverage "
                "for the five sampled KPIs, but does "
                "not establish table-only occurrence "
                "for all unmapped KPIs."
            )
        },

        "manual_interventions": [
            "NSFR was manually consolidated into "
            "net stable funding ratio."
        ],

        "methodological_disclosures": [
            "The upper ontology is manually defined.",
            "The KPI dictionary contributes seed words "
            "and metric label variants.",
            "The low-frequency rule was introduced "
            "after observing KPI alignment coverage.",
            "KPI alignment coverage is a development "
            "metric, not independent completeness.",
            "Synonym and embedding suggestions are "
            "not automatically merged into the ontology.",
            "Metric-concept alignment does not "
            "necessarily establish semantic equivalence."
        ],

        "known_limitations": [
            "Limited narrative coverage for several KPIs.",
            "Candidate extraction and normalization "
            "failures, e.g. profit before tax.",
            "Preprocessing losses, e.g. dividend per share.",
            "Literal diagnostic matching misses some "
            "alternative expressions, e.g. operating cost.",
            "Unguarded expansion can confuse related "
            "metrics, e.g. credit cost and provisions.",
            "Rare irrelevant concepts remain.",
            "Independent concept and relation precision "
            "and completeness evaluation remain pending."
        ],

        "git": {
            "commit": git_command("rev-parse", "HEAD"),
            "branch": git_command(
                "rev-parse", "--abbrev-ref", "HEAD"
            ),
            "working_tree_status": git_command(
                "status", "--porcelain"
            )
        },

        "software_versions_at_freeze": software_versions(),

        "file_hashes": {
            "algorithm": "SHA-256",
            "inputs_and_code": [
                file_record(path)
                for path in required_files
            ],
            "ontology_artifacts": [
                file_record(path)
                for path in artifact_files
            ]
        }
    }

    # --------------------------------------------------
    # 10. Save once, without overwriting
    # --------------------------------------------------

    with OUTPUT.open("x", encoding="utf-8") as f:

        json.dump(
            record,
            f,
            indent=2,
            ensure_ascii=False,
            allow_nan=False
        )

    print("\nONTOLOGY FREEZE COMPLETE")
    print("=" * 60)

    for key, value in statistics.items():
        print(f"{key}: {value}")

    print("\nConcept membership changes:")
    print("Added:", len(added))
    print("Removed:", len(removed))
    print("Retained:", len(retained))

    print("\nKPI diagnosis:")
    print(dict(cause_counts))

    print("\nParaphrase validation:")
    print(dict(validation_counts))

    print("\nSaved:", OUTPUT)


if __name__ == "__main__":
    main()