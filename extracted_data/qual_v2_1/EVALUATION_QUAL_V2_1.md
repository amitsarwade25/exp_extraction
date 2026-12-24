# Evaluation of qualitative extraction V2.1

## Read this first

- **Judged by Claude, not by a person.** Claude also wrote the rules, so the figures may be too friendly. A human check is still open (`human_check.csv`).
- **Not unseen data.** All six reports were read while version 2 or 2.1 was being built. The figures say how well the rules work on these reports, not on a new bank.
- Claude judged from the sentence and what was extracted from it, not from the PDF page.
- The samples are small. A result of 47 of 60 can mean anything from about 66% to 87%.

Every judged row is in `claude_evaluation.csv` (1,302 rows).

## How it was done

1. Rules fixed, sample 1 drawn at random (662 rows) and judged.
2. The general faults found were corrected.
3. Sample 2 drawn (640 rows, none of them from sample 1) and judged.
4. Three last corrections: "has not exceeded" is a negation; "if any" is no condition; "all set to", "poised to" and "can benefit" are expectations. They changed 14 findings and 2 initiatives. All of these were read one by one and are now right.

**Sample 2 is the result to quote.** It was judged before step 4; the figures were not raised afterwards.

## Results

| Area | Question | Sample 1 | Sample 2 | Range for sample 2 (95%) |
|---|---|---|---|---|
| ESG | pillar and theme right | 37 of 40 | **36 of 40 (90%)** | 77-96% |
| ESG | no ESG tag, rightly | 27 of 30 | **28 of 30 (93%)** | 79-98% |
| ESG | type right | 49 of 60 | **47 of 60 (78%)** | 66-87% |
| Initiatives | named: is one, and the name is right | 32 of 35 | **31 of 35 (89%)** | 74-95% |
| Initiatives | without a name: is one | 18 of 25 | **20 of 25 (80%)** | 61-91% |
| Initiatives | sentence belongs to this initiative | 59 of 60 | **59 of 60 (98%)** | 91-100% |
| Digitization | digital or not, rightly | 35 of 40 | **35 of 40 (88%)** | 74-95% |
| Negation | `negated`, rightly | 36 of 40 | **35 of 40 (88%)** | 74-95% |
| Negation | `partly negated`, rightly | 15 of 15 | **15 of 15 (100%)** | 80-100% |
| Negation | has a word like "not", read as affirmed, rightly | 24 of 25 | **24 of 25 (96%)** | 80-99% |
| Reading | actual / expected / target / ... right | 77 of 90 | **75 of 90 (83%)** | 74-90% |
| Attributes | reached value of an initiative right | 48 of 55 | **48 of 55 (87%)** | 76-94% |
| Attributes | expected value of an initiative right | 17 of 22 | all were in sample 1 | |
| Cause and effect | cause, effect and link right | 42 of 55 | **45 of 55 (82%)** | 70-90% |
| Cause and effect | causal word, but nothing stored, rightly | 28 of 30 | **22 of 30 (73%)** | 56-86% |
| Context | previous sentence fits | 40 of 40 | **40 of 40 (100%)** | 91-100% |

The corrections after sample 1 did not raise most figures in a way that small samples can show. No improvement is claimed from comparing the two columns.
The rare readings and ESG types were drawn more often than they occur, so 83% and 78% are not the share of all findings.

Readings in sample 2: actual 34 of 34, commitment 10 of 12, intended 10 of 12, expected 9 of 12, target 6 of 8, possible 6 of 12.
ESG types in sample 2: target 10 of 10, commitment 8 of 8, action 6 of 6, outcome 11 of 14, absence 6 of 8, expected 4 of 8, figure 2 of 6.

## The three checks you asked for

**Wrong grouping of initiatives: rare.** 2 of 120 sentences in both samples: a place name taken as an initiative (Virudhunagar, IndusInd) and an audit sentence that only mentions the core banking system (SBI).
Wrong names are more common than wrong grouping: 7 of 70, for example "Low Cost", or "ROC" (Registrar of Companies) read as SBI's Resiliency Operation Centre. These are still in the output; they were not removed by hand.

**Negation: a real negation is seldom missed (1 of 25 in sample 2, corrected), but the scope can be too wide.** In 5 of 40 the whole sentence was wrongly called negated, mostly because only a part of it is, for example "was appointed ... and is not liable to retire by rotation".

**Actual and expected: what is called actual is nearly always actual (67 of 68 in both samples).** The mistakes are on the other side: things that are so, but are called expected or possible. Most are rules in pay policies written with "will".
For the values of initiatives, 3 of 55 in sample 2 were not reached yet but listed as reached. Two are corrected; one is left ("committing ₹10 crore ... to 9,000 beneficiaries").

## Coverage

| | AXIS | HDFC | ICICI | INDUSIND | KOTAK | SBI | All |
|---|---|---|---|---|---|---|---|
| Findings | 3461 | 4134 | 1962 | 2670 | 3392 | 2128 | 17747 |
| with an ESG tag | 1514 | 2118 | 923 | 1347 | 1783 | 699 | 8384 |
| Initiatives | 205 | 214 | 48 | 181 | 243 | 150 | 1041 |
| with a name | 39 | 62 | 17 | 44 | 47 | 44 | 253 |
| digital | 99 | 95 | 20 | 55 | 99 | 52 | 420 |
| expected | 45 | 91 | 16 | 54 | 48 | 26 | 280 |
| target | 5 | 9 | 4 | 3 | 2 | 4 | 27 |
| commitment | 30 | 70 | 28 | 43 | 46 | 15 | 232 |
| intended | 15 | 29 | 13 | 15 | 31 | 9 | 112 |
| possible | 5 | 13 | 6 | 4 | 14 | 5 | 47 |
| negated | 65 | 93 | 52 | 67 | 83 | 55 | 415 |
| partly negated | 51 | 52 | 29 | 39 | 26 | 34 | 231 |
| Causes and effects | 125 | 172 | 110 | 91 | 166 | 43 | 707 |
| Previous sentence | 1422 | 1904 | 869 | 1146 | 1565 | 759 | 7665 |

Of 1,041 initiatives, these have the attribute: objective 437, adoption 86, outcome 98, business impact 30, beneficiaries 42, partners 67, expected impact 19. The others have none because the rules found none in their sentences.

About 275 sentences have a causal word but no stored cause. In sample 2 about a quarter of such sentences did state a cause. That gives a rough guess of 9 in 10 explicit causes found; causes written without these words are not counted.

17,478 findings are word for word in the PDF, 192 in part, 77 were not found there.

## Compared with version 2

| | V2 | V2.1 |
|---|---|---|
| Findings / not used | 17747 / 24992 | 17747 / 24992 |
| ESG outcomes | 649 | 535 |
| ESG commitments | 321 | 126 |
| ESG targets | 38 | 44 |
| Initiatives | 1047 | 1041 |
| with an outcome | 111 | 98 |
| with adoption | 97 | 86 |
| with beneficiaries | 48 | 42 |

The numbers go down because purposes, expectations and denials are no longer counted as results. 721 fields are read differently (`changes_from_v2.csv`).
The output files of version 2 are unchanged (checksums compared).

## Other tests

- **Same result every time:** Python 3.10 and 3.13 give identical files.
- **Other names and years:** HDFC, IndusInd and SBI with invented bank names and years moved by 6 to 8 years. All findings could be paired except 7 of HDFC (this run was made without PDFs, so a few unconfirmed number boxes come in addition); the readings, negation and causes of all pairs are the same, the topic of at least 99.7%. This shows that nothing depends on these names or years. It does not show how the rules work on the wording of another bank.
- **Runtime:** 3 min 39 s for six reports with Python 3.10, 2 min 48 s with Python 3.13, on one processor, no GPU, no internet.

## Limits

1. `possible`, and `expected` in pay policies, are the weakest readings.
2. The ESG type `figure` is weak: a date or a period is sometimes taken as a figure.
3. A cause or an effect can be cut too short or carry extra words. About 1 in 5 is not fully right.
4. "This was due to ..." is not stored, because the effect stands in the sentence before.
5. "supported by" is never read as a cause, so some causes are missed.
6. One sentence has one main reading. If it states two things, only the first gives the `assertion`; `negated_part` shows a denied part.
7. Initiatives without a name are less reliable (80%) than those with one (89%).
8. The words are English, and the list of regulators is Indian.

## What would make the figures independent

1. A person fills in `human_check.csv`.
2. The unchanged rules run on a report that nobody has looked at, and a person judges that sample.
