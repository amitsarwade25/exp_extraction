"""
Everything that is set by hand in integration_v4_1, on top of what V4 already uses, plus the code that applies it.

    1 UPPER_CLASSES_NEW   five manual upper classes with definitions
    2 classification      which of the five classes a learned concept belongs to, or none
    3 auditor filter      "we" in an external auditor's report is not the bank
    4 form filter         questions and instructions of a reporting form state nothing

No rule names a concept, a bank, a sentence id or a relation. The word lists are general type nouns and general English verbs.
Nothing here uses an LLM.
"""
import re
from collections import Counter, defaultdict

# --------------------------------------------------
# 1. The five new manual upper classes
# --------------------------------------------------

UPPER_CLASSES_NEW = {
    "Policy": "A rule, law, standard, framework, code or formal requirement that says how something must be done. "
              "Not an amount set aside (Metric) and not a named government or employee scheme (Scheme).",
    "Process": "An activity, procedure, function or programme that is carried out over time. "
               "Not the committee or department that carries it out (Entity).",
    "Risk": "A possible loss, threat or harmful exposure. Not the work of managing it (Process) or the rule about it (Policy).",
    "Product": "A product, service or financial instrument that is offered, issued, bought or held. "
               "Not an amount or ratio (Metric) and not a delivery channel or internal system.",
    "Event": "Something that happens at a point in time, such as a merger, a meeting, an appointment or a penalty.",
}

# --------------------------------------------------
# 2. Classification
# --------------------------------------------------

CLASS_SETTINGS = dict(
    wordnet_share=0.50,       # share of WordNet's sense counts of the head noun that must fall under the class
    context_hits=2.0,         # weighted number of mentions in a typical context of the class ...
    context_share=0.10,       # ... and their share of all mentions with a readable context
    context_only_hits=4.0,    # stricter when neither the head noun nor a list pattern points to the class
    context_only_share=0.25,
    conflict_ratio=2.0,       # another class with this many times more context hits makes the concept uncertain
)
# (a) General type nouns. A concept whose HEAD noun is one of these is a candidate, not yet a member.
#     Left out on purpose because the word has two common meanings in bank reports: security (bond / protection),
#     provision (amount / clause), account, plan, system, facility.
HEAD_WORDS = {
    "Policy": {"policy", "law", "act", "regulation", "rule", "guideline", "norm", "standard", "framework", "code", "principle",
               "requirement", "directive", "legislation"},
    "Process": {"process", "procedure", "activity", "operation", "management", "monitoring", "assessment", "evaluation", "audit",
                "review", "reporting", "programme", "project", "initiative", "training", "governance", "control", "valuation"},
    "Risk": {"risk", "threat", "vulnerability", "hazard", "fraud"},
    "Product": {"product", "service", "loan", "insurance", "instrument", "bond", "derivative", "card", "debenture"},
    "Event": {"event", "merger", "acquisition", "amalgamation", "meeting", "appointment", "penalty", "incident"},
}
# (b) WordNet senses: the head noun counts when most of its use falls below one of these.
ANCHORS = {
    "Policy": ("policy.n.01", "policy.n.02", "law.n.01", "law.n.02", "rule.n.01", "regulation.n.01", "guideline.n.01", "standard.n.01",
               "principle.n.01", "legal_document.n.01", "requirement.n.01"),
    "Process": ("activity.n.01", "procedure.n.01", "management.n.01", "investigation.n.02", "undertaking.n.01"),
    "Risk": ("hazard.n.01", "risk.n.02", "danger.n.01", "threat.n.01", "fraud.n.01", "vulnerability.n.01"),
    "Product": ("merchandise.n.01", "loan.n.01", "insurance.n.01", "security.n.04", "service.n.02", "derivative_instrument.n.01",
                "bond.n.02", "credit_card.n.01"),
    "Event": ("meeting.n.01", "consolidation.n.02", "acquisition.n.01", "appointment.n.01", "penalty.n.02", "incident.n.01"),
}
# (c) How the sentence uses the concept. General English, weight 1 = typical for the class, 0.5 = weaker hint.
#     obj = object of the verb (or subject of its passive), subj = subject, prep = "governor preposition"; "*" = any governor.
CONTEXT = {
    "Policy": dict(
        obj={"amend": 1, "formulate": 1, "violate": 1, "breach": 1, "frame": 1, "notify": .5, "adopt": .5, "revise": .5},
        subj={"prescribe": 1, "stipulate": 1, "require": 1, "mandate": 1, "govern": 1, "permit": .5, "outline": 1, "lay": 1, "apply": .5},
        prep={"comply with": 1, "compliance with": 1, "accordance with": 1, "adhere to": 1, "adherence to": 1, "conform to": 1,
              "conformity with": 1, "* per": 1, "pursuant to": 1, "breach of": 1, "violation of": 1, "amendment to": 1, "amendment in": 1,
              "section of": 1, "govern by": 1, "guide by": 1, "require under": 1, "prescribe under": 1, "prescribe by": .5,
              "specify in": .5, "define in": .5, "require by": 1, "line with": .5, "accord to": .5, "* under": .5}),
    "Process": dict(
        obj={"conduct": 1, "perform": 1, "undertake": 1, "carry": 1, "execute": 1, "streamline": 1, "automate": 1, "digitise": 1,
             "implement": .5, "oversee": .5, "strengthen": .5, "complete": .5, "commence": 1, "initiate": .5, "run": .5},
        subj={"involve": 1, "undergo": 1, "operate": .5, "aim": .5, "cover": .5, "help": .5},
        prep={"effectiveness of": .5, "adequacy of": .5, "conduct of": 1, "course of": 1, "* during": 1, "engage in": 1, "involve in": 1,
              "participate in": 1, "automation of": 1, "digitisation of": 1, "outcome of": 1, "responsible for": .5, "* through": .5}),
    "Risk": dict(
        obj={"mitigate": 1, "hedge": 1, "minimise": 1, "minimize": 1, "pose": 1, "face": 1, "prevent": 1, "combat": 1, "detect": 1,
             "manage": .5, "assess": .5, "identify": .5, "monitor": .5, "measure": .5, "reduce": .5, "address": .5, "avoid": .5},
        subj={"arise": 1, "emanate": 1, "materialise": 1, "threaten": 1},
        prep={"expose to": 1, "exposure to": 1, "mitigation of": 1, "protect against": 1, "protect from": 1, "* against": .5,
              "prevention of": 1, "susceptible to": 1, "vulnerable to": 1, "identification of": .5, "assessment of": .5,
              "management of": .5, "monitoring of": .5, "likelihood of": 1}),
    "Product": dict(
        obj={"offer": 1, "avail": 1, "sell": 1, "distribute": 1, "launch": .5, "market": 1, "buy": 1, "purchase": 1, "disburse": 1,
             "render": 1, "issue": .5, "grant": .5, "trade": 1, "subscribe": 1, "provide": .5, "extend": .5, "deliver": .5},
        subj={"mature": 1, "cater": .5},
        prep={"range of": 1, "suite of": 1, "bouquet of": 1, "gamut of": 1, "spectrum of": .5, "invest in": 1, "investment in": 1,
              "sale of": 1, "purchase of": 1, "issue of": .5, "issuance of": 1, "holder of": 1, "avail of": 1, "access to": .5,
              "delivery of": .5, "deal in": 1, "trade in": 1}),
    "Event": dict(
        obj={"hold": 1, "post": 1, "convene": 1, "attend": 1, "announce": 1, "impose": 1, "levy": 1, "schedule": 1, "approve": .5},
        subj={"occur": 1, "happen": 1, "take": .5, "complete": .5},
        prep={"* after": 1, "* following": 1, "* since": 1, "prior to": 1, "time of": .5, "* upon": 1, "subsequent to": 1, "consequent to": 1,
              "* post": 1, "* at": .5, "date of": .5, "* before": 1}),
}


def governor(root):
    """What the concept depends on: ('obj', 'mitigate'), ('subj', 'arise'), ('prep', 'comply with') or None."""
    x = root
    while x.dep_ == "conj" and x.head.pos_ in {"NOUN", "PROPN", "PRON"}:
        x = x.head
    h = x.head
    if x.dep_ in {"dobj", "nsubjpass"}:
        return "obj", h.lemma_.lower()
    if x.dep_ == "nsubj" and h.pos_ != "AUX":
        return "subj", h.lemma_.lower()
    if x.dep_ == "pobj" and h.head is not h:
        return "prep", f"{h.head.lemma_.lower()} {h.lower_}"
    return None


def context_scores(governors):
    """Counter of governors -> (number of readable mentions, {class: weighted hits})."""
    hits = dict.fromkeys(CONTEXT, 0.0)
    for (kind, word), n in governors.items():
        for name, cues in CONTEXT.items():
            table = cues[kind]
            hits[name] += n * max(table.get(word, 0), table.get("* " + word.split()[-1], 0) if kind == "prep" else 0)
    return sum(governors.values()), hits


class NewClasses:
    """Decides between the five classes and 'none'. The head noun alone is never enough for more than confidence 'low'."""
    def __init__(self, wn, head_of, expansions):
        self.wn, self.head_of, self.expansions = wn, head_of, expansions
        self.anchors = {k: {wn.synset(s) for s in v} for k, v in ANCHORS.items()}

    def wordnet(self, term):
        """{class: share}. The whole term if WordNet has it, otherwise the head noun."""
        words = term.split()
        if words[-1] in self.expansions:
            term = self.expansions[words[-1]]
        senses = self.wn.synsets(term.replace(" ", "_"), "n")
        name = term.replace(" ", "_") if senses else self.head_of(term)
        senses = senses or self.wn.synsets(name, "n")
        total, share = 0.0, dict.fromkeys(ANCHORS, 0.0)
        for s in senses:
            w = 0.5 + sum(l.count() for l in s.lemmas() if l.name().lower() == name)
            up = {s} | set(s.closure(lambda x: x.hypernyms() + x.instance_hypernyms()))
            total += w
            for k, a in self.anchors.items():
                share[k] += w * bool(up & a)
        return {k: v / total for k, v in share.items()} if total else share

    def decide(self, term, governors, listed_under):
        """
        governors      Counter of governor() over all mentions
        listed_under   heads of the concepts it is listed under in the text ("risks such as X" -> risk)
        returns (class or "", confidence, evidence)
        """
        S = CLASS_SETTINGS
        head = self.head_of(term)
        head = self.wn.morphy(head, "n") or head         # "frauds" -> fraud
        by_head = next((k for k, w in HEAD_WORDS.items() if head in w), "")
        wordnet = {k for k, v in self.wordnet(term).items() if v >= S["wordnet_share"]}
        listed = {k for k, w in HEAD_WORDS.items() if any(p in w for p in listed_under)}
        n, hits = context_scores(governors)
        used = {k for k, h in hits.items() if n and h >= S["context_hits"] and h / n >= S["context_share"]}
        best = max(hits, key=lambda k: hits[k])
        strong = best if n and hits[best] >= S["context_only_hits"] and hits[best] / n >= S["context_only_share"] else ""

        def evidence(k):
            e = []
            if by_head == k:
                e.append(f"head noun '{head}'")
            if k in wordnet:
                e.append("WordNet")
            if k in listed:
                e.append("listed as an example ('such as')")
            if hits[k]:
                e.append(f"context {hits[k]:g} of {n} mentions")
            return "; ".join(e)

        def rival(k):
            """Another class that the sentences support clearly better."""
            return next((j for j in used if j != k and hits[j] >= S["conflict_ratio"] * max(hits[k], 1)), "")

        # WordNet without a head noun from the list needs support from the text; alone it is no reason to flag anything
        backed = {k for k in wordnet if k in used or k in listed}
        candidates = {by_head} - {""} or (backed if len(backed) == 1 else set())
        for k in candidates:
            independent = k in used or k in listed
            lexical = (by_head == k) + (k in wordnet)
            if rival(k) and not (lexical == 2 and len(term.split()) > 1):
                return "", "uncertain", f"conflict: {k} ({evidence(k)}) or {rival(k)} ({evidence(rival(k))})"
            if independent:
                return k, "high" if lexical == 2 or by_head == k and hits[k] >= S["context_only_hits"] else "medium", evidence(k)
            if lexical == 2:
                return k, "low", evidence(k) + "; not confirmed by the sentences"
            return "", "uncertain", f"possible {k}: {evidence(k)} only"
        if strong and strong in listed and not rival(strong):         # no word points to the class: both text signals must be strong
            return strong, "medium", evidence(strong)
        if strong and not rival(strong):
            return "", "uncertain", f"possible {strong}: {evidence(strong)} only"
        return "", "", ""


# --------------------------------------------------
# 3. Auditor filter: whose "we" is it?
# --------------------------------------------------
# V2 reads "we" as the bank and skips sentences with a clear auditor phrase (ro.AUDITOR_VOICE). Annual reports also reprint
# reports by outside auditors, company secretaries and assurance firms whose "we" V2 did not recognise.

FILTER_SETTINGS = dict(
    zone_window=4,            # sentences before and after, same bank, in report order
    zone_hits=2,              # how many of them must be auditor text
    form_window=6,            # sentences before and after that may show that this is a questionnaire
    form_hits=1,              # how many of them must themselves have the shape of a question or instruction
)
ASSURANCE = re.compile(r"\b(audit|audits|audited|auditing|assurance|attestation|books of accounts?|certif(?:y|ied|icate))\b", re.I)
INTERNAL_AUDIT = re.compile(r"\binternal audit(?:s|ors?|ing)?\b", re.I)      # the bank's own function, not an outside auditor
ENGAGEMENT = re.compile(r"\bwe\b(?:\W+\w+){0,4}?\W+(conducted|carried out|performed|undertaken|audited|examined|verified|engaged|appointed|"
                        r"certify|inspected|reviewed)\b", re.I)
THIRD_PERSON = re.compile(r"\b(the|said) [\u201c\u2018\"']?(bank|company|entity|management)\b|\bbank (limited|ltd)\b|\bhereinafter\b", re.I)
OUTSIDE_HEADING = re.compile(r"\bauditors?\W{0,2}s?\W{0,2} (report|certificate|responsib|opinion)|\bsecretarial audit(or)?s?\W* (report|certificate)|"
                             r"\bpractitioner|\bassurance (report|statement)|\bindependent (auditor|assurance)", re.I)
FIRST_PERSON = re.compile(r"\b(we|us|our)\b", re.I)


def auditor_sentences(evidence, auditor_voice):
    """{evidence_id: why} for first-person sentences that an outside auditor or assurance firm wrote."""
    outside = [bool(auditor_voice.search(r["text"])) or bool(OUTSIDE_HEADING.search(r["section"])) for r in evidence]
    found = {}
    for i, r in enumerate(evidence):
        text = r["text"]
        if not FIRST_PERSON.search(text):
            continue
        w = FILTER_SETTINGS["zone_window"]
        zone = sum(outside[j] for j in range(max(0, i - w), min(len(evidence), i + w + 1))
                   if j != i and evidence[j]["company"] == r["company"])
        if OUTSIDE_HEADING.search(r["section"]):
            found[r["evidence_id"]] = f"first person under the heading '{r['section'][:60]}'"
        elif not ASSURANCE.search(INTERNAL_AUDIT.sub(" ", text)):
            continue
        elif ENGAGEMENT.search(text) and THIRD_PERSON.search(text):
            found[r["evidence_id"]] = "'we' did the audit or assurance work and names the bank in the third person"
        elif zone >= FILTER_SETTINGS["zone_hits"]:
            found[r["evidence_id"]] = f"assurance wording, and {zone} neighbouring sentences are auditor text"
    return found


# --------------------------------------------------
# 4. Form filter: questions and instructions state nothing
# --------------------------------------------------

REQUEST_VERBS = {"describe", "provide", "specify", "mention", "list", "explain", "indicate", "disclose", "furnish", "give", "state"}
FORM_LABELS = {"detail", "percentage", "number", "name", "nature", "type"}
LEAD_IN = re.compile(r"^\W*(?:\(?(?:\d{1,2}|[a-z]|[ivx]{1,4})[.)]\s*)?(?:note\s*:\s*)?(?:if (?:yes|no|so|not)\b\W*)?(?:(?:please|kindly|briefly)\s+)*", re.I)
ANSWER_BOX = re.compile(r"\((?:y\s*/\s*n|yes\s*/\s*no)\)\W*$", re.I)
RESPONDENT = re.compile(r"\b(the|listed|your) entity\b|\byour (company|business|organi[sz]ation|establishments?|products?)\b|"
                        r"\bfollowing format\b", re.I)          # not "your Bank": that is how SBI and HDFC address shareholders
SENTENCE_END = re.compile(r"(?<=[.?!])\s+(?=[A-Z])")


def is_question(text):
    return bool(re.search(r"\?\W*$", text) or ANSWER_BOX.search(text))


def form_shape(text, doc):
    """'question', 'instruction', 'label', 'indirect question' or ''. Shape only; the surroundings are checked separately."""
    if is_question(text):
        return "question"
    start = LEAD_IN.match(text).end()
    tokens = [t for t in doc if t.idx >= start and not t.is_punct and not t.is_space] if text == doc.text else \
        [t for t in doc if not t.is_punct and not t.is_space][len(re.findall(r"\w+", text[:start])):]
    if not tokens:
        return ""
    first, root = tokens[0], next((t for t in doc if t.dep_ == "ROOT"), None)
    subject_before = any(t.dep_ in {"nsubj", "nsubjpass"} and t.i < root.i for t in root.children) if root is not None else False
    if first.lower_ in REQUEST_VERBS and first.pos_ != "PROPN" and not any(c.dep_ in {"nsubj", "nsubjpass"} and c.i < first.i for c in first.children) \
            and not (root is not None and root.i != first.i and subject_before):
        return "instruction"
    main_verb = any(t.tag_ in {"VBZ", "VBP", "VBD", "MD"} and not ({"relcl", "advcl", "ccomp", "acl"} & {a.dep_ for a in [t, *t.ancestors]})
                    for t in doc)
    filled_in = re.search(r":\s*\S", text)                 # "Name of assurance provider: Grant Thornton" is an answer
    if first.lemma_.lower() in FORM_LABELS and len(tokens) > 1 and tokens[1].lower_ in {"of", "on"} and not main_verb and not filled_in:
        return "label"
    if first.lower_ == "whether" and root is not None and (first.head == root and first.dep_ == "mark" and subject_before
                                                            and not any(t.lower_ == "," and t.head == root and t.i < root.i for t in doc)):
        return "indirect question"
    if first.tag_ in {"WP", "WDT", "WRB"} and root is not None:
        aux = [c for c in root.children if c.dep_ in {"aux", "auxpass"}]
        subj = [c for c in root.children if c.dep_ in {"nsubj", "nsubjpass"}]
        if first.lower_ in {"what", "which", "how"} and aux and subj and (aux[0].i < subj[0].i or first in list(subj[0].subtree)) \
                and not any(c.dep_ in {"ccomp", "csubj"} for c in root.children):
            return "indirect question"
    return ""


def form_sentences(evidence, docs):
    """
    {evidence_id: why} for sentences that are questions or instructions of a reporting form, and
    {evidence_id: why} for near misses that are kept: mixed text, or the shape without a questionnaire around it.
    """
    shapes = [form_shape(r["text"], docs[r["normalized_text"]]) for r in evidence]
    found, kept = {}, {}
    for i, r in enumerate(evidence):
        pieces = SENTENCE_END.split(r["text"].strip())
        shape = shapes[i]
        if not shape:
            if len(pieces) > 1 and any(is_question(p) for p in pieces):
                kept[r["evidence_id"]] = "a question followed by its answer"
            continue
        if len(pieces) > 1 and any(not is_question(p) and not form_shape_plain(p) for p in pieces):
            kept[r["evidence_id"]] = f"{shape}, but the text also contains a statement"
            continue
        if shape == "question":
            found[r["evidence_id"]] = "question"
            continue
        w = FILTER_SETTINGS["form_window"]
        near = sum(bool(shapes[j]) for j in range(max(0, i - w), min(len(evidence), i + w + 1))
                   if j != i and evidence[j]["company"] == r["company"])
        if near >= FILTER_SETTINGS["form_hits"] or RESPONDENT.search(r["text"]):
            found[r["evidence_id"]] = f"{shape} of a form ({near} form sentences nearby" + \
                ("; addresses the reporting entity)" if RESPONDENT.search(r["text"]) else ")")
        else:
            kept[r["evidence_id"]] = f"{shape}, but no questionnaire around it"
    return found, kept


def form_shape_plain(piece):
    """Shape of one piece of a longer text, judged by its first word only."""
    rest = piece[LEAD_IN.match(piece).end():].split()
    return bool(rest) and rest[0].lower() in REQUEST_VERBS | {"whether"}
