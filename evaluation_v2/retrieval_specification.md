# Comparative Retrieval Specification — V1

Status: Initial development configuration.

## 1. Research Objective

Evaluate whether an automatically learned domain ontology
improves retrieval and answer quality over conventional
Vector RAG and Plain GraphRAG.

## 2. Shared Corpus

All systems receive identical evidence units:

- Qualitative evidence from frozen V3 evidence.csv.
- Quantitative observations from extracted_all.csv after
  provenance recovery and conflict resolution.

Render quantitative observations into standardized text:

Bank | Fiscal year | Basis | Metric | Value | Unit | Source

Every evidence unit must have a stable identifier.

No system receives additional source information unavailable
to the other systems.

## 3. Shared Configuration

Embedding model: all-MiniLM-L6-v2
Similarity: cosine similarity
Generation model: same model and version for all systems
Temperature: 0, where supported
Context budget: 4096 tokens
Maximum retrieved evidence units (K): 20
Initial vector candidate pool: 100
Concept matching: top 5 concepts
Minimum concept similarity: 0.45

Use identical bank, metric, fiscal year and basis detection
across all systems.

Use the same generation prompt and evidence rendering.

## 4. System A — Vector RAG

1. Embed the user question.
2. Retrieve evidence using cosine similarity.
3. Apply shared metadata constraints.
4. Include direct quantitative retrieval candidates.
5. Rank, deduplicate and select evidence within the budget.
6. Generate the answer.

No ontology or graph traversal is permitted.

## 5. System B — Plain GraphRAG

Graph components:
- Company.
- FiscalYear.
- Report.
- Metric.
- Observation.
- Evidence.
- Flat Concept nodes.

Relationships:
- Company to Observation.
- Observation to Metric.
- Observation to FiscalYear.
- Evidence to Report.
- Evidence to Concept through MENTIONS.

Retrieval:
1. Retrieve shared vector candidates.
2. Match question to flat concepts.
3. Retrieve evidence linked to matched concepts.
4. Include direct quantitative retrieval candidates.
5. Rank, deduplicate and select evidence.
6. Generate the answer.

Exclude learned hierarchy, semantic relation edges and
metric-concept mappings.

## 6. System C — Ontology-Driven GraphRAG

Use all components of System B plus:
- Frozen V3 learned hierarchy.
- Accepted metric-concept mappings.
- Learned semantic relationships.

Default retrieval:
1. Retrieve shared vector candidates.
2. Match question to concepts.
3. Expand matched concepts through learned hierarchy.
4. Retrieve evidence linked to original and expanded concepts.
5. Retrieve observations through accepted metric mappings.
6. Include direct quantitative retrieval candidates.
7. Rank, deduplicate and select evidence.
8. Generate the answer.

Initial hierarchy depth: 1
Maximum expanded concepts per seed: 5
Maximum evidence candidates per concept: 10

Do not expand through generic upper-level root concepts.
Prefer specific concepts over high-frequency hubs.

Non-hierarchical semantic relationship expansion:
Disabled in the main experiment.
Evaluate separately as an optional ablation.

Embedding-only metric suggestions are excluded.

## 7. Ranking and Context Selection

Use a shared ranking method based on cosine similarity
between the question and candidate evidence.

Graph traversal adds candidates, not an automatic score bonus.

For direct quantitative matches, prioritize exact bank,
metric, year and basis matches.

Preserve conflicting observations and disclose conflicts
where relevant.

Deduplicate by stable evidence ID.

For cross-bank questions:
- Reserve up to 4 evidence slots per requested bank,
  when relevant evidence is available.
- Fill remaining slots by relevance.
- Redistribute unused slots.

Apply the same token budget to every system.
Count tokens using the generation model's tokenizer.
Do not truncate individual evidence units.
Break ranking ties using stable evidence IDs.

## 8. Generation Prompt

Answer the financial question using only the supplied evidence.

Include relevant bank, fiscal year, unit and reporting basis.
Cite evidence IDs supporting factual claims.

If the evidence is insufficient, explicitly state this.
If sources conflict, explain the conflict.
Do not invent missing values.

Question: [QUESTION]

Evidence: [RETRIEVED_CONTEXT]

## 9. Experiment Logging

Record for every run:
- Question ID.
- System ID.
- Configuration hash.
- Retrieved evidence IDs and ranking scores.
- Matched concepts and traversal paths.
- Metric mapping usage.
- Full generation prompt.
- Generated answer.
- Model version.
- Token usage.
- Retrieval and generation latency.
- Evaluation scores.

Cache generation and judge responses using input hashes.

## 10. Development and Freeze

Tune only on development questions.
Limit tuning to three development iterations.

Freeze:
- Retrieval parameters.
- Model versions.
- Corpus and graph versions.
- Prompt templates.
- Evaluation rubric.

Record configuration hashes before the held-out run.

Do not tune using held-out results.

## 11. Comparative Analysis

System B minus System A:
Contribution of graph-based retrieval.

System C minus System B:
Contribution of ontology-driven retrieval.

System C minus System A:
Combined graph and ontology contribution.

Report results overall and descriptively by question category.

Optionally evaluate hierarchy and metric mappings separately
through controlled ablation experiments.