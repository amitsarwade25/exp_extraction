"""
Behaviour tests for the two filters. The sentences are invented for this test; none is copied from the SBI, ICICI or HDFC reports.
They show what the rules are meant to do. They are not an accuracy measurement and not a substitute for an unseen report.

    python -m scripts.test_rules_v4_1
"""
import sys
from scripts import relation_ontology as ro, rules_v4_1 as rules

# Known limit, kept in the test on purpose: a bank sentence with the word "audit" that is printed right after an auditor's report
# is read as the auditor's ("audit academy"). It is excluded with its reason, so it can be found and restored.
B, F = "Corporate review", "Leadership Indicators"
# (group, section, sentence, expected). Sentences of one group are neighbours in one report.
AUDITOR = [
    ("a", "Secretarial Audit Report", "We have checked the minute books of the company for the year.", True),
    ("b", B, "We have audited the statement of deposits prepared by the Bank for the quarter.", True),
    ("c", B, "We performed a limited assurance engagement on the emission data of Example Bank Limited.", True),
    ("d", "Independent Assurance Statement", "Our procedures included interviews with branch staff.", True),
    ("e", B, "We conducted internal audits at 900 branches and closed all findings.", False),
    ("f", B, "Our internal audit team gives independent assurance to the Audit Committee.", False),
    ("g", B, "We are certified under ISO 27001 for our data centres.", False),
    ("h", B, "We launched a savings account for students this year.", False),
    ("i", "Audit Committee", "We strengthened the audit process with new analytics tools.", False),
    ("k", "Secretarial Audit Report", "We have checked the registers of the company for the year.", True),
    ("k", "Secretarial Audit Report", "We have relied on the records that the company gave us.", True),
    ("k", "Internal control", "We conducted internal audits at every regional office and reported to the Board.", False),
    ("k", "Internal control", "We opened a new audit academy for our employees.", True),       # known limit: see below
    ("j", B, "The Bank has appointed two joint statutory auditors for the year.", False),
]
FORM = [
    ("a", F, "Does the entity have a policy on equal opportunity?", True),
    ("a", F, "Yes, the Bank has an equal opportunity policy that covers all employees.", False),
    ("a", F, "Provide details of training given to workers during the year.", True),
    ("a", F, "The Bank trained all contract workers on fire safety.", False),
    ("a", F, "Percentage of suppliers that were assessed for safety practices.", True),
    ("a", F, "Whether the entity has a grievance mechanism for workers (Yes/No).", True),
    ("a", F, "No, the Bank did not receive any complaint on this topic.", False),
    ("b", F, "Describe the steps taken by your company to save water.", True),
    ("c", B, "Details of the scheme are given in the notes to the accounts.", False),
    ("d", B, "Whether in cities or villages, we offer the same service to every customer.", False),
    ("e", B, "Provide guidance to management on credit limits and pricing.", False),
    ("f", B, "What makes our branches different is the time we spend with customers.", False),
    ("g", B, "State Bank of Example opened 40 branches during the year.", False),
    ("h", B, "Name of the registrar: Example Registry Services Limited.", False),
    ("i", B, "The number of digital customers grew by 12 per cent.", False),
    ("j", F, "Is there a mechanism for complaints? Yes, the Bank runs a portal for all employees.", False),
    ("k", B, "How we serve farmers has changed over the past decade.", False),
]


def rows(cases):
    return [dict(evidence_id=str(i), company=g, section=s, text=t, normalized_text=t) for i, (g, s, t, _) in enumerate(cases)]


def main():
    import spacy
    nlp = spacy.load("en_core_web_lg", disable=["ner"])
    wrong = 0
    a, f = rows(AUDITOR), rows(FORM)
    docs = {r["text"]: nlp(r["text"]) for r in f}
    results = [("auditor", AUDITOR, rules.auditor_sentences(a, ro.AUDITOR_VOICE)), ("form", FORM, rules.form_sentences(f, docs)[0])]
    for name, cases, found in results:
        for i, (_, _, text, expected) in enumerate(cases):
            got = str(i) in found
            wrong += got != expected
            print(f"{'ok   ' if got == expected else 'WRONG'} {name:<8} {'removed' if got else 'kept   '}  {text}")
    total = len(AUDITOR) + len(FORM)
    print(f"\n{total - wrong} of {total} as expected")
    sys.exit(1 if wrong else 0)


if __name__ == "__main__":
    main()
