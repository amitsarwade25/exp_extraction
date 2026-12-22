# Evaluation samples

Labels were given by Claude (LLM judgments). No person has validated them. Fill `human_label` to turn these files into ground truth.

Samples were drawn at random (seed 2026) from the V3 concepts, the V3 isA edges, and the accepted part of the V2 review sample. Each item has one label, used to score both versions. The V4 rules had already been tuned on this same corpus, and the labels were not blind to that work, so the V4 scores are likely optimistic. There is no held-out bank report.

| Sample | Measure | V3 / V2 | V4 |
|---|---|---:|---:|
| 120 concepts | correct upper class (noise removed counts as correct) | 87 (73%) | 106 (88%) |
| 40 of these that should not be plain `Concept` | correct | 9 | 28 |
| 110 isA edges | correct among those kept | 89 of 110 (81%) | 79 of 79 |
| 110 isA edges | correct subclass edges not kept as accepted | - | 11 of 89 |
| 50 accepted V2 triples | stated as a fact, among those marked asserted | 35 of 42 | 36 of 43 |

One of the 79 V4 edges is kept as an instance link (companies act), the others as subclass links.
The last row shows no measurable change. V4 keeps the V2 relations, so extraction errors carry over.
The 50 triples come from the review sample file, whose run may differ from the triples in relation_triples.csv; modality is taken from the latter.
