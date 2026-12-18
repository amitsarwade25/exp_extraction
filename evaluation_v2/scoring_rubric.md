# Evaluation Scoring Rubric — V1

Status: Proposed protocol, pending validation.

## 1. Evaluation Dataset

- Development: 25 questions.
- Held-out: 35 questions.
- Unanswerable diagnostics: 3 questions.
- Tune systems using development questions only.
- Report unanswerable diagnostics separately.

## 2. Retrieval Evaluation

Evaluate retrieved evidence against independently validated
gold evidence.

Metrics:
- Recall@K: retrieved gold evidence / total gold evidence.
- Precision@K: relevant retrieved evidence / retrieved evidence.
- Hit Rate@K: whether at least one gold evidence item is retrieved.
- Evidence coverage: whether all required facts are supported.

Report corpus coverage separately.

If gold evidence is absent from the indexed corpus, record
an extraction or preprocessing failure.

Do not remove such questions from end-to-end evaluation.

## 3. Answer Correctness

### Numeric Questions

Use deterministic checks for:
- Numeric value.
- Unit and scale.
- Fiscal year.
- Bank.
- Standalone or consolidated basis.

Normalize equivalent units before comparison.

Use question-specific, independently approved tolerances.
Do not apply arbitrary percentage tolerances.

### Narrative Questions

Evaluate each required fact independently:

- 0: Incorrect or missing.
- 1: Partially correct.
- 2: Fully correct.

Normalized correctness =
sum of component scores / maximum possible score.

### Mixed and Cross-Bank Questions

Score numeric and narrative components separately.
Combine their normalized scores with equal component weights.

Do not award full credit when a required bank,
comparison or reasoning component is missing.

## 4. Faithfulness

Break the generated answer into verifiable factual claims.

For each claim:
- Supported by retrieved evidence.
- Unsupported by retrieved evidence.
- Contradicted by retrieved evidence.

Faithfulness =
supported claims / total factual claims.

Report abstentions separately.
Do not assign perfect faithfulness to empty answers.

## 5. Unanswerable Questions

Correct: explicitly acknowledges insufficient information.
Incorrect: invents an answer or unsupported numeric value.

Validate unanswerability against the original reports.

Report abstention accuracy and hallucination rate separately.

## 6. LLM Judge Prompt

You are an independent financial question-answer evaluator.

Inputs:
- Question.
- Validated reference answer.
- Required answer components.
- Generated answer.
- Retrieved evidence.

Evaluate correctness against the reference answer.
Evaluate faithfulness against retrieved evidence only.

Do not reward verbosity or writing style.
Do not assume unsupported facts are correct.
Accept equivalent wording and valid unit conversions.
Do not infer missing answer components.

Return JSON containing:
- component_scores
- normalized_correctness
- supported_claims
- unsupported_claims
- contradicted_claims
- faithfulness_score
- explanation

Use deterministic numeric checks instead of subjective
LLM judgments wherever possible.

## 7. Human Validation

- Independently validate all held-out questions.
- Use a judge model different from the generation model
  where feasible.
- Hide system identities from the judge.
- Human-check approximately 20% of judged responses,
  stratified by system and question category.
- Report human-judge agreement.

## 8. Statistical Reporting

- Report pooled mean correctness.
- Report retrieval and faithfulness separately.
- Report descriptive results by question category.
- Compare systems using paired question-level differences.
- Use 10,000 paired bootstrap resamples with seed 42.
- Report 95% bootstrap confidence intervals.
- Avoid strong significance claims with the small test set.

## 9. Failure Analysis

Classify failures as:
- Source or extraction gap.
- Retrieval miss.
- Missing concept or metric mapping.
- Incorrect metric, unit, year or basis.
- Incorrect reasoning.
- Unsupported generation.

## 10. Reproducibility

Freeze the rubric, judge prompt, reference answers,
gold evidence and model configuration before final testing.
Record SHA-256 hashes and freeze dates.