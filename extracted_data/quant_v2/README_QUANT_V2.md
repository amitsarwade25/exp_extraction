# Quantitative extraction V2 (any bank, any year)

    python -m scripts.extract_quant_v2                          every report in parsed_reports
    python -m scripts.extract_quant_v2 --only AXIS SBI          only these banks
    python -m scripts.extract_quant_v2 --years 1                only the newest year of each report (default 2)
    python -m scripts.extract_quant_v2 --reports folder --out folder

Standard library only, no LLM. V1 files and Neo4j are not touched.

## Adding a bank or a year
1. Parse the PDF to Markdown the same way as the first three reports.
2. Save it as `parsed_reports/NAME_AR_YY.md`, for example `AXIS_AR_24.md`.
3. Run the first command. No code change.

- The bank's short name comes from the file name. Fiscal year, year-end month, unit and currency are read from the report.
- If the year in the file name differs from the report, a NOTE is printed and the year of the report is used.
- To set name or year by hand: `parsed_reports/reports.csv` with the columns `file,company,fiscal_year`.
- Several years of one bank are put together. For a year that is in two reports, the report of that year is used; differences with the later report are in `restatements.csv`.
- After a run, read the `NOT FOUND` part of the printed line of a new report first, then `checks.csv`, then records with `needs_review`.

| File | Content |
|---|---|
| `quantitative_v2.json` / `.csv` | the records: group, metric, value, basis, year, report line, the text it was read from, inputs of calculated values |
| `quantitative_v2_grouped.csv` | the same values as a table, banks and years side by side |
| `changes_from_v1.csv` | every V1 value against V2 |
| `checks.csv` | do statements add up, do calculated figures match printed ones |
| `conflicts.csv` | places in the report that disagree with a chosen value |
| `restatements.csv` | figures of a year that a later report prints differently |
| `rejected_sentences.csv` | sentences not used, with the reason |
| `pdf_check_list.csv` | values worth comparing with the PDF by eye; fill in `same_as_pdf_y_n`; a new run keeps your answers |

## Rules (all in `scripts/quant_rules_v2.py`)
- Row labels, plausible ranges and formulas are written by hand. No values and no per-bank results are stored.
- No bank name, year or year-end is written in the rules. Labels follow the RBI formats (present, and the notes format before 2021) and the usual words of international statements.
- The year comes from the heading of the number's own column. Columns for a quarter or half year are ignored, except for LCR and NSFR.
- `value_crore` is crore of the report's own currency. `$` alone is kept as `$`, because the report does not say which dollar. If no unit is printed and none can be worked out, the record gets `needs_review`.
- Source order: primary statement, note to the accounts, multi-year highlights, sentence.
- Fields are organised as group > metric > field (`GROUPS`). Related fields share a metric but keep their own name, because they measure different things.
- Counts in sentences (branches, ATMs, staff): the number must stand next to the word, occur at least twice in the report and not be round or approximate. A sentence that gives the count of the whole bank at the year end goes first. If the report also has a larger count, the value is marked `needs_review`.
- One year before the output years is read only as an input for growth and averages.
- Tables under a heading that names a subsidiary are skipped. A heading "Consolidated Financial Statements" in the directors' report does not make the following pages consolidated.
- Statements repeated in US dollars are skipped when the report is in rupees.
- A value that fails a check is marked `needs_review`.
- `read_note` says when a repair rule or a sentence was used, and when a merger makes a growth figure not like for like (HDFC FY2024).

## Figures the banks define differently
| Printed by the banks | Use this to compare banks |
|---|---|
| slippage ratio (SBI only) | `npa_addition_rate` |
| credit cost (SBI only) | `provisions_to_average_advances` |
| cost of deposits (SBI: domestic only) | `cost_of_deposits_calculated` |
| CASA ratio (year end or average) | `casa_ratio` |
| book value per share | `book_value_per_share_calculated` (includes revaluation reserves) |
| business per employee (ICICI: averages) | `business_per_employee_calculated` |
| cost to income (SBI leaves out exceptional items) | `cost_to_income_before_exceptional` where it exists, else `cost_to_income` |
| complaints received | `ombudsman_complaints` |

## Tests on full reports of other banks
All three were parsed by the user and read first by rules that had not been changed for them.

| | Axis FY2026 and Kotak FY2023, first run | IndusInd FY2025, first run |
|---|---|---|
| version of the rules | made on three banks, tested on tables of others | after the fixes from Axis and Kotak |
| values read from the reports | 401 | 204 |
| wrong | 37 (9%) | 0 |
| printed figures from notes, deposit schedule, ratios and counts that were missed | 82 of 216 (38%) | 10 of 92 (11%) |
| values read from the report and marked `needs_review` without need | not counted | 27 |

- **IndusInd is the result to quote for a new report.** Its rules were frozen before the run, and no IndusInd table had been used before.
- It is one report of one Indian private bank. It does not prove the same result for every bank.
- "Missed" is counted on a list of figures read by hand. The first count for IndusInd was 4 of 86, because the list left out the deposit schedule; its standalone split was missing (6 figures) and was found later. "Wrong": every table value was looked up again by a second reader (same number, label and year), the note values also by hand; the balance sheet and profit and loss account add up to their printed totals.
- After the runs the causes were fixed with general rules. On these three reports nothing wrong is known now; one figure is missing (PCR of Axis for FY2025 without write-offs, printed only in a chart). This is no result for a new report, because the rules have seen them.
- Errors on Axis and Kotak: 24 figures of the bank alone labelled consolidated, 3 of a subsidiary or a part of the bank, 6 from tables with the same words, 1 domestic ratio, 1 ATM count, 2 with the wrong sign.
- Missed on IndusInd: PCR, return on equity, and the standalone demand and savings deposits, both years. Its needless marks came from a second copy of the statements in US dollars and from a branch count of a subsidiary.

## Tests on statement tables
| Report | Items checked | Right before any change for it | Right now |
|---|---|---|---|
| Bank of Baroda FY2023 (main statements) | 36 | 0 | 36 |
| Axis FY2024 (main statements) | 47 | 45 | 47 |
| DBS FY2023, Singapore (main statements) | 23 | 0 | 23 |
| Kotak FY2024, consolidated (main statements) | 30 | 30 | 30 |
| UOB FY2023, Singapore (main statements) | 16 | 16 | 16 |
| Bank of Baroda FY2020 (main statements, key figures) | 37 | 35 | 37 |

- The column "before any change" is the honest one for a new report. The first two rows show the version made for three banks; DBS and Kotak the first general version; the last two the present version before a few more labels for counts and ratios were added.
- These six are tables copied from the public reports through a web reader, not full parsed reports. The expected values come from the same copies, so this tests the reading of the tables, not the copies. 
- The full reports were also run with changed years, year-end, units, rupee sign and missing schedule headings: all values stayed the same.
- The first three reports with tables as `| a | b |` lines instead of HTML also gave the same values.
- The notes format before 2021 was tested on a made-up report in RBI wording only (28 of 28).

## Limits
- The labels are a fixed list. An unknown wording gives a missing value, and the program cannot know that it is missing. Compare a new bank with `quantitative_v2_grouped.csv`: an empty cell where the other banks have a value should be looked up.
- Figures printed only in a chart or picture, and most figures in plain sentences, are not read.
- Consolidated output is smaller (59 fields in all six banks against 103 standalone), because banks print most ratios and NPA notes for the bank alone. About half of the consolidated checks are skipped for the same reason.
- Not in the three parsed reports: NSFR of ICICI; standalone NSFR of HDFC (119.80% is consolidated); SBI NSFR at March 2024; year-end share price of ICICI; SBI's printed book value per share for FY2024; branches of ICICI and HDFC and ATMs of all banks for FY2024.
- Notes and ratios (NPA movement, PCR, LCR, sector exposure) follow Indian disclosure. For a foreign bank expect the main statements only.
- Small finance banks, cooperative banks and NBFCs have not been tested.
- A bank may use a label the rules do not know. The value is then missing, and has to be added as a label in `quant_rules_v2.py`.
- The result depends on the parser: the tables must be in the Markdown as HTML or pipe tables.
- Values are checked against the parsed Markdown. `pdf_check_list.csv` is for the comparison with the PDF, which a person has to do.
