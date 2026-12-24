# Qualitative extraction V2.1

Version 2 plus: negation, uncertainty, actual / expected / target / commitment, explicit causes and effects, and the previous sentence as context.
Rules only, no LLM. The same reports always give the same output. Findings, topics and `finding_id` are those of version 2.
The results of the check are in `EVALUATION_QUAL_V2_1.md`.

## Files

Save in `scripts\`:

| File | What it is |
|---|---|
| `extract_qual_v2_1.py` | the program you start |
| `qual_enrich_v2_1.py` | ESG tags and initiatives |
| `qual_semantics_v2_1.py` | negation, readings, causes, context |
| `qual_semantics_rules_v2_1.py` | all new rules and thresholds |

These must already be in `scripts\` (from version 2, not changed): `extract_quant_v2.py`, `quant_rules_v2.py`, `qual_rules_v2.py`, `qual_enrich_rules_v2.py`.
Save this file, `EVALUATION_QUAL_V2_1.md` and `claude_evaluation.csv` in `extracted_data\qual_v2_1\`.

## Run

    python -m scripts.extract_qual_v2_1

Page numbers need PyMuPDF and the PDFs, as in version 2. `--only SBI AXIS` reads only some banks, `--no-pdf` leaves out the page numbers.
A new report: put the `.md` in `parsed_reports\` and run again. No rule has to be changed for a new bank or year.

The output of version 2 in `extracted_data\qual_v2\` is only read for the comparison, never changed.

## Output (extracted_data/qual_v2_1)

| File | Content |
|---|---|
| `qualitative_v2_1.json` / `.csv` | all findings |
| `esg_v2_1.csv`, `esg_summary.csv` | ESG findings, and a count per theme |
| `initiatives_v2_1.json` / `.csv` | one record per initiative |
| `cause_effect_v2_1.csv` | one row per cause and effect |
| `changes_from_v2.csv` | what is read differently than in version 2 |
| `rejected_sentences.csv`, `summary.csv` | as in version 2 |
| `human_check.csv` | 120 questions for a person to answer |

New fields of a finding:

| Field | Values |
|---|---|
| `assertion` | `actual`, `expected`, `target`, `commitment`, `intended`, `possible`, `negated`: the reading of the main statement |
| `polarity` | `affirmed`, `negated`, `partly negated` |
| `negated_part` | the words that are denied |
| `certainty` | `certain`, `partly uncertain`, `uncertain` |
| `uncertainty_cue` | the words that show it, e.g. "may", "subject to approval" |
| `cause_effect` | list of `cause`, `effect`, `marker` ("due to"), `degree` ("primarily"), `offset_by`, `assertion`, `scope`, `refers_back` |
| `previous_sentence` | the sentence before, if it belongs to the same passage |
| `context` | `same paragraph` or `paragraph before` |
| `refers_back` | true if the sentence begins with "This", "It", "However" ... |

`scope` is `reported` if the effect happened (a figure or a past verb) and `general` if it is a definition or a policy ("credit risk arises due to ...").

ESG: `esg_type` has two new values, `expected` and `absence` ("no penalty was imposed").

Initiatives: every value has its own `assertion`. `outcome`, `adoption`, `business_impact` and `beneficiaries` hold only what is read as reached.
What is expected, intended, targeted or possible is in `expected_impact`, where `of` names the kind of value. Denied statements give no value.

## How it works

1. A sentence is cut into clauses.
2. Each clause gets one reading from its own words. A clause without a verb of its own ("..., reducing cost") takes the reading of the clause before it.
3. The first clause with a verb that is not a side clause gives the `assertion` of the finding.
4. Each value of an initiative takes the reading of the clause it stands in.
5. A cause is stored only if the sentence has a causal word ("due to", "led to", "resulted in" ...). Nothing is inferred.
6. The previous sentence is stored only if it is in the same section and about the same company.

## Manual rules and thresholds

The full patterns are in `qual_semantics_rules_v2_1.py`. No bank, product, year or page is named there. The rules of version 2 (topics, ESG themes, filters, names) still apply; see `README_QUAL_V2.md`.

| Threshold | Value | Why |
|---|---|---|
| `MAX_CONTEXT_GAP` | 4 lines | how far the paragraph before may be, if a sentence refers back |
| `MIN_EFFECT_WORDS` | 3 | shorter effects are fragments; when a sentence has several parts, 2 are accepted |
| `MIN_CAUSE_WORDS` | 1 | "due to attrition" is enough |
| `MAX_SPAN` | 320 characters | longer causes or effects are not split reliably and are left out |
| `ORDINARY_WORD` | 5 | a name that also occurs 5 times as a normal word ("Open") needs quotation marks or a word such as "app" next to it |
| values per attribute | 8 | at most this many for each initiative |
| `SAMPLE` | 15 | rows per area in `human_check.csv` |

They were set by hand on SBI, ICICI and HDFC and not tuned by a search.

| Rule | Meaning |
|---|---|
| `NEGATION` | not, no, never, none, neither, nor, cannot, nil, without |
| `NO_NEGATION` | looks like a negation and is none: "not only", "not less than", "no later than", "Yes/No", "no-frills" |
| `LOCAL_NOT` | "warned for not updating ...": the act is denied, not the statement |
| `POSSIBLE`, `EFFECT_VERBS` | may / might / could with a verb of effect; "customers may approach the Ombudsman" is a permission and not meant |
| `CONDITION` | if, unless, in case, provided that, subject to; not "if any" and not "subject to RBI guidelines" |
| `PENDING` | "subject to approval": the step was taken, but the finding is marked uncertain |
| `EXPECTED` | expected to, likely to, will, plans to, poised to, going forward, being implemented |
| `RULE_WILL` | "will be deferred", "will be capped": a rule, no expectation |
| `TARGET` | target of, goal of, or any goal or promise with a year ("by FY2032") |
| `REACHED` | a target that was met is actual |
| `COMMITMENT` | committed to, aims to, strives to, seeks to, pledged to |
| `AIM`, `ACTOR` | "the Bank aims to" is a commitment, "the scheme aims to" is a purpose |
| `PURPOSE`, `PURPOSE_VERBS` | designed to, aimed at, "to reduce ...": intended, not reached |
| `EXISTING` | "to serve customers through 5,000 branches": the branches exist |
| `CLAUSE_START`, `KEEPS_TO`, `SUBORDINATE`, `FINITE` | where a clause begins and which one is the main one |
| `CAUSE_AFTER` | due to, owing to, because of, on account of, as a result of, attributable to, caused by |
| `CAUSE_AFTER_WEAK`, `CHANGE_WORDS` | driven by, led by, aided by: only if the effect names a change (increased, growth, lower) |
| `EFFECT_AFTER` | led to, resulted in, contributed to, thereby |
| `NO_CAUSE` | "amounts due to banks", "due to retire", "led by the Chairman" |
| `BARE`, `NO_CONTENT`, `HEADING_NUMBER` | "This was due to ...", "due to the following", index rows: no cause or effect in the sentence itself |
| `CAUSE_END`, `CAUSE_VERB`, `OFFSET` | where a cause ends; "partly offset by" goes to its own field |
| `REFERS_BACK`, `NO_CONTEXT` | words that point to the sentence before; kinds of text that are never context |
| `OTHER_ACTOR` | sentences that begin with RBI, SEBI, IRDAI, NPCI, the Government ...: not an initiative of the bank |
| `NOT_STARTED` | "If ...", "Established in ...": not an initiative |
| `DIGITAL_AREAS` | seven digital areas, stricter than in version 2 |

"supported by" and "underpinned by" are left out on purpose. In these reports they mostly name a feature, not a cause.

Assumptions: the report is in English; the regulators in `OTHER_ACTOR` are Indian (for another country, add its regulators there); "will" in a report is an expectation unless it is a rule.

## Expected output (six reports, about 3 to 4 minutes)

    AXIS      FY2026: 3461 findings (3334 bank, 44 other companies, 83 economy), 4025 sentences not used; in the PDF: 3417 word for word, 38 in part, 6 not found
    HDFC      FY2025: 4134 findings (3765 bank, 206 other companies, 163 economy), 5419 sentences not used; in the PDF: 4042 word for word, 82 in part, 10 not found
    ICICI     FY2025: 1962 findings (1855 bank, 67 other companies, 40 economy), 4195 sentences not used; in the PDF: 1945 word for word, 16 in part, 1 not found
    INDUSIND  FY2025: 2670 findings (2503 bank, 47 other companies, 120 economy), 4132 sentences not used; in the PDF: 2654 word for word, 15 in part, 1 not found
    KOTAK     FY2023: 3392 findings (3064 bank, 232 other companies, 96 economy), 3943 sentences not used; in the PDF: 3357 word for word, 18 in part, 17 not found
    SBI       FY2025: 2128 findings (1895 bank, 175 other companies, 58 economy), 3278 sentences not used; in the PDF: 2063 word for word, 23 in part, 42 not found
    ESG: E 1408, S 3100, G 4017; targets 44, commitments 126, outcomes 535
    Initiatives: 253 with a name, 788 without; 420 digital
    Reading of the findings: actual 16634, expected 280, target 27, commitment 232, intended 112, possible 47, negated 415; with a negated part 231
    Cause and effect: 707, of these reported 330; previous sentence stored for 7665 findings
    Against version 2: 0 findings new, 0 gone, 721 fields read differently -> changes_from_v2.csv
    17747 findings, 24992 sentences not used -> extracted_data/qual_v2_1/

## Check by a person

`human_check.csv` has 120 rows, 15 for each of 8 areas. Read the question, look at the page if needed, write `y` or `n` in `right_y_n`, save, then:

    python -m scripts.extract_qual_v2_1 --score

A file with answers is not overwritten by a new run.

## For the knowledge graph

Metric links, ontology mapping and relations are not in this step.
Load only `actual` statements as facts. Keep `expected`, `target`, `commitment`, `intended` and `possible` as a property or as nodes of their own. For cause and effect start with `scope = reported`.
