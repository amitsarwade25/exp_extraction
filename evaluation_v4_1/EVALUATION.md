# Evaluation: V4 and V4.1 on the same samples

**Three kinds of evidence, kept apart**

- **Automated checks** (structure, traceability): see `integration_v4_1/REPORT.md`.
- **LLM judgments**: the labels below were given by Claude, the same model that wrote the rules.
- **Human-validated labels**: 0 of 487 rows so far.

Percentages in brackets: share and 95% interval.

## 1. Same samples for both versions

| Sample | V4 | V4.1 |
|---|---:|---:|
| 120 concepts, V4's classes (new classes count as `Concept`) | 106 of 120 (88%, 81%–93%) | 106 of 120 (88%, 81%–93%) |
| 120 concepts, all classes including the five new ones | 82 of 120 (68%, 60%–76%) | 97 of 120 (81%, 73%–87%) |
| 110 hierarchy edges: correct among accepted | 79 of 79 (100%, 95%–100%) | 79 of 79 (100%, 95%–100%) |
| 50 relations: stated as a fact, among those stored as facts | 36 of 43 (84%, 70%–92%) | 36 of 43 (84%, 70%–92%) |

The second row cannot favour V4: it has no place for the new classes. The first row is the fair test of whether V4.1 broke anything.
The facts row does not change because none of the filtered sentences is in that sample.

## 2. New sample for the five classes

Half of all concepts were set aside before the rules were written. The rules were tuned on the other half and then locked; this sample comes from the half set aside. Labels were written before looking at the predictions. Two limits: Claude had seen many of these concept names in earlier work on V4, and one consistency rule (a weak class that contradicts its parent becomes uncertain) was added after the sample was drawn; it changed no result in the sample.

| Class | Correct among those given the class | Found among those labelled with it |
|---|---:|---:|
| Policy | 15 of 15 (100%, 80%–100%) | 15 of 16 |
| Process | 14 of 16 (88%, 64%–97%) | 14 of 16 |
| Risk | 9 of 9 (100%, 70%–100%) | 9 of 9 |
| Product | 11 of 11 (100%, 74%–100%) | 10 of 13 |
| Event | 4 of 4 (100%, 51%–100%) | 4 of 4 |
| **All five** | 53 of 55 (96%, 88%–99%) | |

Of 60 sampled concepts left as plain `Concept`, 6 should have had a new class: `trade finance`, `framework`, `credit appraisal`, `card`, `alternative investment fund`, `digital onboarding`. The "found" column looks better than the ontology as a whole, because the sample was drawn class by class.

| Confidence | Correct |
|---|---:|
| high | 28 of 28 (100%, 88%–100%) |
| medium | 3 of 4 (75%, 30%–95%) |
| low | 22 of 23 (96%, 79%–99%) |

## 3. Filter decisions

Every sentence the filters matched, except auditor sentences that Relations V2 had already skipped.

| Rule | Decision | Correct | Of these, sentences that gave relations |
|---|---|---:|---:|
| auditor speaking | 'we' is not the bank | 17 of 17 | 12 of 12 |
| form prompt | states nothing | 72 of 73 | 18 of 18 |
| form prompt | kept | 0 of 2 | 0 of 0 |

The rules were written after seeing errors in this corpus, so this table shows that they do what was intended here. It does not measure how they do elsewhere.

## 4. What this does and does not show

| Question | Status |
|---|---|
| Improvement on the three FY2025 reports | measured above, with Claude's labels |
| Behaviour on sentences that are not in the reports | `test_rules_v4_1.py`: invented sentences, not an accuracy measurement |
| Accuracy on an unseen report (another bank or year) | **not measured**; use `check_unseen_v4_1.py` |
| Effect on GraphRAG answers | **not measured** |
| Fit with the 25 development questions | **not checked**: the questions were not available. The 35 held-out questions were not used |
