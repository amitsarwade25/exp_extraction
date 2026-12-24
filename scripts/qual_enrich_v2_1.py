"""
ESG tags and initiatives, version 2.1. Called by extract_qual_v2_1.py, not started by itself. No LLM.
New against version 2: every attribute of an initiative has a reading (actual, expected, target, commitment, intended, possible); what is not
actual is kept apart in "expected_impact"; negated statements give no attribute and no initiative; names that are ordinary words are matched strictly.

esg_tags()      adds to a finding: pillar (E, S, G), theme, type (target, commitment, outcome, action, practice, risk), target year, beneficiaries
initiatives()   one record per initiative of a report: name, type, objective, adoption, outcomes, business impact, beneficiaries, partners, technologies.
                The names are learned from the report. Every value is copied from a sentence, and the sentence with its line is kept as evidence.
"""
import hashlib
import re
from collections import Counter, defaultdict

from scripts import qual_enrich_rules_v2 as E
from scripts import qual_rules_v2 as R
from scripts import qual_semantics_rules_v2_1 as SR
from scripts import qual_semantics_v2_1 as sem

I = re.I
THEMES = [(p, t, re.compile(x, I)) for p, t, x in E.ESG_THEMES]
COMMITMENT, RESULT, ACTION, LAUNCH, GOVERNMENT, FOLLOWS = (re.compile(x, I) for x in (E.COMMITMENT, E.RESULT, E.ACTION, E.LAUNCH, E.GOVERNMENT, E.FOLLOWS))
NUMBER, RISK = re.compile(R.NUMBER, I), re.compile(R.RISK_WORDS, I)
BENEFICIARIES = re.compile(rf"(?<![\w.,₹$–-])(?<![₹$] )(?=~?\d){E.QUANTITY} ?(?:(?!to\b|of\b|in\b|by\b|and\b|for\b|from\b|with\b)[a-z][a-z-]+ ){{0,3}}?{E.PEOPLE}\b", I)
OBJECTIVE, OUTCOME = re.compile(E.OBJECTIVE, I), re.compile(E.OUTCOME, I)
ADOPTION = re.compile(rf"(?<![\w.,–-])(?:over |more than |nearly |around |about |crossed )?{E.QUANTITY} ?(?:%|per cent)? ?(?:(?!and\b|to\b|by\b|with\b)[a-z][\w-]* ){{0,3}}?{E.ADOPTION_NOUN}\b", I)
MONEY = r"(?:₹|rs\.?|inr|us ?\$|usd|\$) ?\d[\d,]*(?:\.\d+)?\+? ?(?:(?:lakh|thousand) crores?|lakhs?|crores?|cr\b|million|billion|trillion|mn\b|bn\b)?\+?"
IMPACT = re.compile(rf"\b{E.IMPACT_WORDS}\b[^.;,₹$\d]{{0,60}}{MONEY}|{MONEY}[^.;,\d]{{0,60}}\b{E.IMPACT_WORDS}\b|\d[\d.]* ?(?:%|per cent)[^.;,\d]{{0,50}}\b{E.IMPACT_WORDS}\b|\b(?:market share|productivity|cost (?:saving|reduction)|share of)\b[^.;,\d]{{0,50}}\d[\d.]* ?(?:%|per cent)", I)
FUTURE_YEAR = re.compile(r"\b(20\d\d)(?:[-–/](\d{2,4}))?(?![\d%,])\b|\b(?:fy|f\.y\.|fiscal|financial year) ?['’]?(\d\d)(?:[-–/](\d{2,4}))?(?! ?%)\b", I)
CAP = r"(?:[A-Z][a-z]+\d{2,4}|[A-Z][\w&’'+-]*|[a-z]{1,3}[A-Z]\w+|\d\.\d)"
NAME = rf"{CAP}(?:[ -](?:(?:of|for|on|and|&|the|to|at|in|ke|ka|ki|se) )?{CAP}){{0,6}}"
QUOTED = r"[‘“\"'](?=[A-Z0-9a-z])([^‘’“”\"']{2,50}?)[,.]?[’”\"']"
TYPE = rf"(?:{E.KIND})"
FILLER = r"(?:(?!in\b|at\b|with\b|by\b|from\b|to\b|for\b|under\b|across\b|during\b|on\b|through\b|as\b|of\b|and\b)[a-z0-9₹%/,’'-]+ ){0,7}?"
HOW = [                                                          # (what it proves, expression with the name as a group)
    ("quoted", re.compile(rf"(?i:{E.LAUNCH}) {FILLER}(?:{CAP} )?{QUOTED}")),
    ("quoted", re.compile(rf"{QUOTED},? (?:{FILLER})(?i:{TYPE})\b")),
    ("quoted", re.compile(rf"(?i:{TYPE}|{E.NAMED_AS}),?(?: –| -|:)? ?{QUOTED}")),
    ("launched", re.compile(rf"(?i:{E.LAUNCH}) (?:its |the |our |a |an )?{FILLER}({NAME})")),
    ("described", re.compile(rf"(?:^|[ (])({NAME})(?: \([\w\s&-]{{2,12}}\))?(?P<link>,? is|,? was|,? are|,| –| -| —|:) (?:an? |the |our |its |India[’']s |industry[- ]first ){{1,2}}(?:[\w’'/&-]+ ){{0,7}}?(?i:{TYPE})\b")),
    ("called", re.compile(rf"(?i:{E.NAMED_AS}) (?:the |its |our )?({NAME})")),
    ("called", re.compile(rf"(?i:\b(?:app|application|platform|portal|solution|system|tool|programme|program|initiative|campaign|chatbot|scheme|product|project))s?(?:(?:,| –| -| —|:)+ ({NAME})(?=,| –| -| —| \(| that| which| is|$))")),
    ("called", re.compile(rf"(?:[Oo]ur|[Tt]he|[Ii]ts|[Yy]our|Bank['’]s) ({NAME}) (?:mobile |digital |online )?(?:app|platform|portal|programme|program|initiative|campaign|chatbot)\b")),
    ("quoted", re.compile(rf"{QUOTED},? (?:the|our|your) Bank['’]s (?:[\w’'-]+ ){{0,5}}?(?i:{TYPE})\b")),
    ("called", re.compile(rf"(?:^|[ (])({NAME}),? (?:is )?(?:the|our|your) Bank['’]s (?:[\w’'-]+ ){{0,5}}?(?i:{TYPE})\b")),
    ("typed", re.compile(rf"\b({NAME}[ -](?:App|Application|Platform|Portal|Solution|Card|Account|Scheme|Programme|Program|Project|Initiative|Campaign|Mission|Chatbot|Assistant|System|Module|Suite|Gateway|Wallet|Loan|Fund|Hub|Lab|Academy|Drive|Yojana|Marketplace|Stack|Bot|Tool|Engine|Fellowship|Scholarship|Grants?)s?)\b")),
    ("typed", re.compile(rf"\b((?:Project|Mission|Programme|Campaign|Operation|Abhiyan) {NAME})")),
]
TITLE = re.compile(r"^\W*([^:–—]{3,60}?)(?: \(([A-Za-z][\w&-]{1,14})\))?\s*(?::|\s[–—-]\s)\s*(?=\S)")
NOT_NAME_END = re.compile(r"\b(?:policy|policies|committee|act|regulations?|guidelines?|directions?|report|awards?|framework|department|circular|code|standards?|principles?|limited|ltd|bank|university|institute|college|hospital|trust|society|board|directors?|officer|ministry|agency|corporation|association|council|section|schedule|annexure|index|ratio|company|teams?|group|division|vertical|cell|statements?|sheet|record|partners?|corp|corp\.|inc|foundation|capital|ventures|consulting|securities|assets|liabilities|goals?|survey|meeting|day|week|india)\W*$", I)
CAMEL = re.compile(r"[a-z][A-Z]|\b[A-Z][a-z]+\d{2,4}\b")


# ------------------------------------------------------------------------------------------------ ESG
def target_year(s, fy):
    """a year after the year of the report"""
    for m in FUTURE_YEAR.finditer(s):
        a, b = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        y = int(b or a)
        y = y + 2000 if y < 100 else y
        if fy < y <= fy + 50:
            return y
    return None


def phrases(p, s, limit=4):
    return list(dict.fromkeys(re.sub(r"\s+", " ", m.group(0)).strip(" ,–-") for m in p.finditer(s)))[:limit]


def esg_tags(r, fy, cl):
    """cl: the clauses of the sentence with their readings"""
    s = r["statement"]
    found = []
    if r["about"] != "economy or banking sector" and r["category"] != "economy_and_market":
        for pillar, theme, p in THEMES:
            if (pillar != "G" or r["category"] in E.G_ONLY_IN) and p.search(s):
                found.append((pillar, theme))
        if not found and E.ESG_BY_TOPIC.get(r["topic"]):
            found = [E.ESG_BY_TOPIC[r["topic"]]]
        if len(found) > 1:                                      # "ESG" in general only if nothing special is said
            found = [x for x in found if x[0] != "ESG"] or found
    r["esg"] = [x for x in ("E", "S", "G", "ESG") if any(p == x for p, _ in found)]
    r["esg_themes"] = [t for _, t in found]
    r["esg_type"], r["target_year"], r["beneficiaries"] = "", None, []
    if not found:
        return
    year = target_year(s, fy) if not re.search(E.NO_TARGET, s, I) else None
    promise = not re.search(E.NO_COMMITMENT, s, I)
    r["beneficiaries"] = [v for v in phrases(BENEFICIARIES, s) if not cut_short(v, s)] if "S" in r["esg"] else []
    read = r["assertion"]
    # a figure is an outcome only if the clause that holds the result says that it happened
    text = r["source_text"]
    done = any(x == "actual" and re.search(r"\d", sem.PERIOD.sub(" ", text[a:b])) and RESULT.search(text[a:b]) for a, b, x, _ in cl)
    if r["polarity"] == "negated":
        r["esg_type"], r["beneficiaries"] = "absence", []
    elif year and (COMMITMENT.search(s) or re.search(r"\bby (?:the |end |year |march |december |of |31(?:st)? )*(?:fy|fiscal|financial year|20\d\d)", s, I)):
        r["esg_type"], r["target_year"] = "target", year
    elif read == "target" and promise and r["esg"] != ["G"]:
        r["esg_type"] = "target"
    elif done and read in ("actual", "intended") and r["esg"] != ["G"]:
        r["esg_type"] = "outcome"
    elif read == "commitment" and promise:
        r["esg_type"] = "commitment"
    elif read == "expected" and promise:
        r["esg_type"] = "expected"
    elif read == "possible" or r["status"] == "risk":
        r["esg_type"] = "risk"
    elif r["beneficiaries"] and read == "actual" and RESULT.search(text):
        r["esg_type"] = "outcome"
    elif r["detail"] == "figure":
        r["esg_type"] = "figure"
    else:
        r["esg_type"] = "action" if r["detail"] == "event" else "practice"


# ------------------------------------------------------------------------------------------------ names of initiatives
class Names:
    """names of products, platforms, programmes and projects, learned from the sentences of one report"""

    def __init__(self, seq, text, own, firms, entities_of):
        self.text, self.own, self.firms = text, own, firms
        self.institutions = [re.compile(p) for p in R.INSTITUTIONS.values()]
        self.lower = text
        self.partners = {n for x in seq for n in partners_of(x["text"], own, firms)}
        self.common = Counter(re.findall(r"\b[a-z]{3,}\b", text))
        got = defaultdict(set)
        forms = defaultdict(set)
        self.short_of = {}                                      # abbreviation -> its long form
        for m in re.finditer(r"((?:[A-Za-z&/-]+ ){1,7})\(\s*[‘“\"']?([A-Za-z][\w&-]{1,12})[’”\"']?\s*\)", text):
            first, words = m.group(2)[0].lower(), m.group(1).split()
            k = next((k for k in range(len(words) - 1, -1, -1) if words[k][0].lower() == first and len(words) - k >= min(len(re.findall("[A-Z]", m.group(2))), 6) - 1), None)
            if k is not None:
                self.short_of.setdefault(m.group(2), " ".join(words[k:]))
                forms[m.group(2)].add(re.sub(r"[^a-z]", "", " ".join(words[k:]).lower()).replace("center", "centre").rstrip("s"))
        # an abbreviation with two meanings ("ROC": a registrar and a centre) does not stand for a name
        self.unclear = {a for a, f in forms.items() if len(f) > 1 and not any(x in y or y in x for x in f for y in f if x != y)}
        for x in seq:
            s = x["text"]
            if x["kind"] == "heading":
                m = TITLE.match(s + " x" if s.endswith(":") else s)
                if m and CAMEL.search(m.group(1)):
                    self.add(got, m.group(1), "heading")
                continue
            for how, p in HOW:
                for m in p.finditer(s):
                    if how == "described" and m.group("link") == "," and " " not in m.group(1) and not CAMEL.search(m.group(1)) and not m.group(1).isupper():
                        continue                                # "Similarly, the platform ..."
                    self.add(got, m.group(1), how)
            m = TITLE.match(s)
            if m and x["kind"] in ("bullet", "text", "cell", "card") and (CAMEL.search(m.group(1)) or LAUNCH.search(x["lead"]) and re.search(r"initiativ|launch|introduc|product|programme|project|solution|platform|feature", x["lead"], I)):
                self.add(got, m.group(1), "title")
        self.how = got
        for n in [n for n in got if " and " in n or " & " in n]:     # "X and Y" beside X: two initiatives
            if any(x in got for x in re.split(r" and | & ", n)):
                del got[n]
        # "PayX", "PayX 2.0" and "PayX App", "Retail Loan System" and "RLS", "Start-up Grants" and "Start-Up Grants" are one
        self.main, same = {}, {}
        for n in sorted(got, key=len):
            base = re.sub(r"\s*(?:\d\.\d|App|Application|Platform|Portal|Program|Programme|Initiative|Mission|Campaign)$", "", n)
            key = re.sub(r"[^a-z0-9]", "", n.lower()).rstrip("s")
            long = self.short_of.get(n)
            self.main[n] = self.main.get(base, base) if base != n and base in got else same.setdefault(key, n)
            if long and self.good(long, "called"):
                self.main[n] = self.main[long] = long
                same[re.sub(r"[^a-z0-9]", "", long.lower()).rstrip("s")] = long
        for a, long in self.short_of.items():
            if long in self.main and a.lower() not in E.GENERAL_WORDS and len(a) > 2 and a not in self.unclear:
                self.main[a] = self.main[long]
        for a in self.main:                                     # "Rule Engine X" -> its main name, also over two steps
            self.main[a] = self.main.get(self.main[a], self.main[a])
            got[self.main[a]] |= got[a] if a in got else set()
        self.pattern = re.compile(r"(?<![\w-])(?:" + "|".join(sorted(map(re.escape, self.main), key=len, reverse=True)) + r")(?![\w-])") if self.main else None

    def add(self, got, name, how):
        name = re.sub(r"\s+", " ", name).strip(" ,.:;–-’‘'\"“”*")
        name = re.split(r"\s+(?:in|at|by|with|from)\s+", name)[0] if how != "quoted" else name
        old = ""
        while old != name:                                      # "HDFC Bank's Xpress Car Loan" -> "Xpress Car Loan"
            old = name
            name = re.sub(r"^(?:The|Our|Its|Your|A|An|New|This|Bank['’]s|Under|In|For|With|Through|Launched|Introduced|Introducing|(?:Launch|Introduction|Implementation|Rollout) of)\s+", "", name, flags=I)
            name = re.sub(rf"^(?:{E.ACTION}|Provided|Designed|Offers?|Offering|Onboards|Started)\s+", "", name, flags=I)
            for o in sorted(self.own, key=len, reverse=True):
                if len(name.split()) > len(o.split()) + 1:
                    name = re.sub(rf"^{re.escape(o)}(?:['’]s)?\s+", "", name)
        name = re.sub(r"['’]s$", "", name)
        if " and " in name or " & " in name:                    # "X 2.0 and Y Card" are two names
            parts = re.split(r" and | & ", name)
            if any(CAMEL.search(x) for x in parts) and how != "quoted":
                for x in parts:
                    self.add(got, x, how)
                return
        if self.good(name, how):
            got[name].add(how)

    def good(self, n, how):
        words = re.findall(r"[\w&’']+", n)
        low = [w.lower() for w in words]
        if not 2 < len(n) <= 60 or not words or len(words) > 8 or not re.search(r"[A-Z]", n) or NOT_NAME_END.search(n) or n in self.own:
            return False
        if any(p.search(n) for p in self.institutions) or self.firms.named(n) or n in self.firms.short or re.search(r"(?:Mr|Mrs|Ms|Dr|Shri|Smt|Prof)\b\.?", n):
            return False
        if re.search(r"(?<![a-z\d])\d{3,}|[₹%$]|^\d", n) or low[0] in ("and", "of", "to", "during", "as", "by") or low[-1] in ("and", "of", "the", "to", "for", "in", "on"):
            return False
        if re.search(r"[‘’“”\"](?!s\b)|\(|\)", n) or re.match(r"(?:ministry|department|office|institute|task force|directorate|national|indian|international|global)\b", n, I) or re.search(E.NOT_INITIATIVE, n, I):
            return False
        if n in self.partners or any(f.lower().startswith(n.lower()) for f in self.firms.full) or re.fullmatch(r"[A-Z][a-z]+ly", n) or low[0].endswith("ly") and self.common[low[0]]:
            return False
        long = self.short_of.get(n)
        if long and (NOT_NAME_END.search(long) or all(self.common[w.lower()] > 1 or w.lower() in E.GENERAL_WORDS for w in re.findall(r"[A-Za-z]{3,}", long))):
            return False
        telling = [w for w in low if w not in E.GENERAL_WORDS and w not in R.NO_NAME and not re.fullmatch(r"\d+(\.\d)?", w) and not re.fullmatch(E.KIND, w, I)]
        if re.search(r"['’]s ", n) and how != "quoted" or re.fullmatch(rf"(?:{E.ACTION}|offers?|offering|provided|designed|onboards|started)", low[0], I):
            return False
        if how == "quoted":
            return bool(telling) or len(words) > 1
        if CAMEL.search(n) and telling and all(w[0].isupper() or CAMEL.search(w) or w in ("of", "for", "and", "on", "the", "to", "&") for w in n.split()):
            return n not in ("YoY", "GoI", "RuPay", "MoU", "LinkedIn", "YouTube", "FinTech", "WhatsApp")
        if not telling:
            return False
        if len(words) == 1:                                     # one ordinary word at the beginning of a sentence or list is no name
            if self.common[low[0]] or n.isupper() and self.expanded(n):
                return False
            near = len(re.findall(rf"\b{re.escape(n)}['’]?,? (?:\w+ )?{E.KIND}\b|\b{E.KIND},? {re.escape(n)}\b", self.text))
            return how == "called" or how in ("launched", "described") and near > 0
        defined = any(v == n for v in self.short_of.values())     # "Holistic Rural Development Programme (HRDP)": a proper name
        if n.lower() in self.lower or re.sub(r"s$", "", n.lower()) in self.lower:       # the same words in small letters: a general term
            return False
        if how == "title":
            return all(w[0].isupper() or w in ("of", "for", "and", "on", "the", "to", "in", "&") for w in n.split()) and sum(self.common[w] > 3 for w in telling) < len(telling) \
                and (defined or re.search(rf"\b{E.KIND}\b", n, I) or any(w.isupper() and len(w) > 2 and w.lower() not in E.GENERAL_WORDS for w in n.split()) or len(re.findall(re.escape(n), self.text)) > 2)
        often = [w for w in telling if self.common[w] > 1 or self.common[w.rstrip("s")] > 1]
        if not defined and len(often) == len(telling) and not re.fullmatch(E.PROJECT_NAME, n):
            if how != "launched" or len(words) < 3 or not re.search(rf"\b{E.KIND}$", n, I):
                return False                                    # "Consumer Loans": ordinary words in capitals
        if how in ("launched", "described") and not re.search(rf"\b{E.KIND}\b", n, I):
            return any(self.common[w] <= 1 for w in telling)
        return True

    def expanded(self, a):
        """an abbreviation whose long form is a general term: "loan origination system (LOS)" """
        m = re.search(rf"((?:[A-Za-z&-]+ ){{2,6}})\(\W*{re.escape(a)}\W*\)", self.text)
        return bool(m) and m.group(1).split()[-1].islower()

    def find(self, s):
        return list(dict.fromkeys(self.main[m.group(0)] for m in self.pattern.finditer(s) if self.is_name(m, s))) if self.pattern else []

    def is_name(self, m, s):
        """a name that is an ordinary word ("Open") needs a sign that the name is meant, not the word"""
        n = m.group(0)
        if " " in n or CAMEL.search(n) or self.common[n.lower()] < SR.ORDINARY_WORD:
            return True
        a, b = s[max(0, m.start() - 25):m.start()], s[m.end():m.end() + 25]
        if a[-1:] in "‘“'\"" and a and b[:1] in "’”'\",":
            return True
        return bool(re.match(rf"\W{{0,2}}(?:mobile |digital |our |the )?{E.KIND}\b|[’']s\b| by (?:{'|'.join(map(re.escape, self.own)) or '-'})", b, I) or re.search(rf"\b{E.KIND}\W{{1,3}}$", a, I))


# ------------------------------------------------------------------------------------------------ one initiative
def cut_short(v, s):
    """the value ends inside a name: "1,125 State" of "1,125 State Nodal Agency accounts" """
    end = s.find(v) + len(v)
    return bool(re.search(r"\b[A-Z][a-z]+$", v) and re.match(r"\s+[A-Z][a-z]", s[end:end + 4])) or bool(re.search(r"%\s*off\b|\bup to\b", v, I))


def clause(p, s, limit=220):
    m = p.search(s)
    if not m:
        return ""
    c = m.group(0).strip(" ,")
    if m.start() < 3 and re.match(r"to\b", c, I) and "," in c:   # "To serve merchants, the bank launched ..."
        c = c[:c.index(",")]
    if len(c) > limit:
        cut = c.rfind(",", 40, limit)
        c = c[:cut if cut > 0 else c.rfind(" ", 0, limit)]
    return c if len(c.split()) > 2 else ""


def partners_of(s, own, firms):
    out = []
    for m in re.finditer(rf"(?i:partner(?:ed|ing|ship)s? with|in partnership with|tied up with|tie-?ups? with|collaborat(?:ed|ing|ion)s? with|in association with|jointly with|mou with|implemented by|co-?branded (?:with|card with)|alliance with|together with|powered by) (?:the |M/s\.? )?((?:{NAME})(?:(?:, | and |, and |/)(?:{NAME}))*)", s):
        for n in re.split(r", and |, | and |/(?=[A-Z])", m.group(1)):
            n = re.split(r" (?:in|during|for|on|at) (?=FY|20\d\d|fiscal)", n)[0].strip()
            if len(n) > 2 and n not in own and n.lower() not in E.GENERAL_WORDS - {"microsoft", "google", "amazon", "apple", "oracle", "swift", "linkedin", "npci", "nabard", "sidbi", "ifc", "un", "whatsapp"}:
                out.append(n)
    return list(dict.fromkeys(out))[:8]


def type_of(s, name, topic, digital):
    if GOVERNMENT.search(name or "") or not name and GOVERNMENT.search(s):
        return "government scheme"
    if topic == "environment and green finance" or topic == "climate and environmental risk":
        return "environmental initiative"
    if topic in ("corporate social responsibility", "financial inclusion") or topic not in E.DIGITAL_TOPICS and re.search(r"\bcsr\b|\bfoundation\b|underprivileged|philanthrop", s, I):
        return "social initiative"
    if topic == "employees":
        return "employee initiative"
    for t, p in E.INITIATIVE_TYPES:
        if re.search(p, s) and not (t == "expansion" and name):
            return t
    if digital:
        return "digital or technology"
    return "product or service" if re.search(E.PRODUCT, s) else "business or process"


def start_of(s):
    """the sentence starts or changes something: an action and an object of a fitting kind"""
    if re.match(r"\W*(?:This|These|Overall|Together|Concurrently)\b", s) or re.match(SR.NOT_STARTED, s) or re.match(SR.OTHER_ACTOR, s):
        return False
    m = ACTION.search(s)
    if re.search(rf"\b{E.KIND}\b[^.]{{0,120}}\b(?:was|were|has been|have been|is being|are being) (?:\w+ )?{E.LAUNCH[2:]}", s, I):
        return True                                             # "a helpline ... was launched"
    return bool(m) and re.search(rf"\b{E.KIND}\b|\bpartner|\bcollaborat|\btie", s[m.start():], I) is not None


def initiatives(seq, names, company, fy, own, firms):
    """seq: the sentences of the report in order, with their finding if they are one"""
    found, single = {}, []
    last = None                                                 # (names, position, section) of the last sentence with a name
    for at, x in enumerate(seq):
        if x["kind"] == "heading":
            here = [n for n in names.find(x["text"])]
            last = (here[:1], at, x["section"], True) if here else None
            continue
        full = f"{x['lead'].rstrip(':')}: {x['text']}" if x["lead"] else x["text"]
        here = names.find(x["text"]) or names.find(x["lead"])[:1]
        follow = False
        if not here and last and at - last[1] == 1 and (last[2] == x["section"] or last[3]) and FOLLOWS.match(x["text"]) and not x["lead"]:
            here, follow = last[0], True                        # "The app ...", directly after the sentence about it
        if here:
            pos = x["text"].find(here[0])
            last = (here[:1], at, x["section"], False) if follow or 0 <= pos < 60 or len(here) == 1 and LAUNCH.search(x["text"]) else None
            for n in here[:3]:
                found.setdefault(n, []).append((x, full, follow))
        elif x["row"] and x["row"]["topic"] not in E.NOT_FOR_INITIATIVES and x["row"]["about"] != "economy or banking sector" and x["row"]["polarity"] != "negated" and x["row"]["assertion"] != "possible" and x["row"]["status"] in ("completed", "planned", "ongoing", "not_stated") and start_of(x["text"]) and x["row"]["detail"] != "practice":
            single.append((x, full))
    out = []
    for n, ev in found.items():
        proof = names.how.get(n, set())
        rows = [x["row"] for x, _, _ in ev if x["row"]]
        started = [f for x, f, follow in ev if not follow and re.search(rf"{E.LAUNCH}[^.]{{0,80}}{re.escape(n)}|{re.escape(n)}[^.]{{0,60}}{E.LAUNCH}", f, I)]
        if rows and sum(r["topic"] in E.NOT_FOR_INITIATIVES for r in rows) > len(rows) / 2 and not (CAMEL.search(n) or "called" in proof):
            continue                                            # an account, a committee, an award
        if not rows or len(ev) < 2 and not started and not proof & {"quoted", "called", "described", "title"} or proof <= {"typed"} and not started and not re.fullmatch(E.PROJECT_NAME, n):
            continue
        out.append(record(n, ev, rows, company, fy, own, firms, names))
    for x, full in single:
        out.append(record("", [(x, full, False)], [x["row"]], company, fy, own, firms, names))
    out.sort(key=lambda r: (r["name"] == "", -len(r["evidence"]), r["name"] or str(r["evidence"][0]["line"]).zfill(6)))
    return out


def record(name, ev, rows, company, fy, own, firms, names):
    single = [not name or len(names.find(x["text"])) < 2 for x, _, _ in ev]      # two names in a sentence: whose partner is it?
    def tells(e):
        """how well a sentence introduces the initiative"""
        x, f, follow = e
        at = x["text"].find(name)
        return (3 * bool(re.search(rf"{re.escape(name)}(?: \([^)]*\))?(?:,| is| –| -|:|—) ?(?:an?|the|our|its|India)\b", x["text"]))
                + 2 * bool(re.search(rf"(?i:{E.LAUNCH})[^.]{{0,40}}{re.escape(name)}", f)) + (0 <= at < 60) + (60 < len(x["text"]) < 350) - 3 * follow - (x["row"] is None))

    best = max(ev, key=tells) if name else ev[0]
    main, first = best[0]["row"] or rows[0], best[1]
    topic = Counter(r["topic"] for r in rows if r["topic"] not in ("products and partnerships", "outlook and guidance")).most_common(1)
    topic = topic[0][0] if topic else main["topic"]
    every = " ".join(f for _, f, _ in ev)
    digital = topic in E.DIGITAL_TOPICS or any(re.search(SR.DIGITAL_AREAS[k], first) for k in ("digital banking", "AI and analytics", "automation", "APIs and ecosystems", "cloud and core systems"))
    got = defaultdict(list)

    def put(key, value, k, reading):
        """actual results stay in their field, everything still to come goes to expected_impact, what is denied is left out"""
        if not value or reading == "negated":
            return
        if key in ("outcome", "adoption", "business_impact", "beneficiaries") and reading != "actual":
            key, of = "expected_impact", key
        else:
            of = None
        if not any(value.lower() in v["text"].lower() for v in got[key]):
            got[key].append({"text": value, "evidence": k, "assertion": reading, **({"of": of} if of else {})})

    for k_, (x, f, _) in enumerate(ev):
        s = x["text"]
        cl = x.get("clauses") or sem.clauses(s)

        def read(v):
            at = s.find(v)
            got_, cue = sem.reading_at(cl, at)
            if got_ in ("expected", "possible") and cue and s.find(cue) > at and re.search(r"\b(?:has|have|had|was|were)\b", s[:at]):
                got_ = "actual"                                 # "has onboarded 1,600 merchants with a projected volume of ..."
            # "focus on improving", "for reducing": the purpose, not the result
            if got_ == "actual" and re.search(r"\b(?:to|for|towards|of|at|(?:focus\w*|working|helps?|aid\w*) (?:on|in|towards)|by)\s+(?:further |significantly )?$", s[:at], I) and re.match(r"\w+ing\b", v):
                return "intended"
            if got_ == "intended" and re.match(r"\W*(?:over |more than |nearly |around |about |crossed |~)?[₹\d]", v) and re.search(SR.EXISTING, s[:at], I):
                return "actual"
            return got_

        o = clause(OBJECTIVE, s)
        put("objective", o, k_, "intended")
        impact = [v for v in phrases(IMPACT, s) if not re.search(E.LIMIT_WORDS, s[max(0, s.find(v) - 25):s.find(v) + len(v)], I)]
        for v in phrases(ADOPTION, s):
            if not any(v in k for k in impact) and not cut_short(v, s):
                put("adoption", v, k_, read(v))
        for v in impact:
            put("business_impact", v, k_, read(v))
        o = clause(OUTCOME, s)
        o = o[:o.index(")")] if ")" in o and "(" not in o[:o.index(")")] else o
        if o and not re.match(r"(?:enhanced|improved|increased) (?:its|our|their|to)\b", o, I) and not LAUNCH.search(o) and (NUMBER.search(o) or re.search(r"\b(tat|time|cost|efficien\w+|error|effort|experience|productivity|paper|risk)", o, I)):
            put("outcome", o, k_, read(o))
        for v in [v for v in phrases(BENEFICIARIES, s) if not cut_short(v, s)]:
            put("beneficiaries", v, k_, read(v))
        for v in partners_of(s, own, firms) if single[k_] else []:
            if v != name and not any(v.startswith(o) and len(v) - len(o) < 4 for o in own):
                put("partners", v, k_, read(v))
    status = Counter(r["status"] for r in rows if r["status"] in ("planned", "ongoing", "completed")).most_common(1)
    when = re.search(r"\b(?:in|on|during|since|from) ((?:\d{1,2}(?:st|nd|rd|th)? )?(?:January|February|March|April|May|June|July|August|September|October|November|December) (?:\d{1,2}, )?20\d\d|(?:FY|fiscal|financial year) ?[\d-]{2,9}|20\d\d)\b", first, I)
    return {
        "initiative_id": hashlib.sha1(f"{company}|FY{fy}|{name or first}".encode()).hexdigest()[:12],
        "company": company, "fiscal_year": f"FY{fy}", "source_file": rows[0]["source_file"], "name": name, "description": first,
        "type": type_of(first, name, topic, digital), "topic": topic, "digital": digital,
        "digital_areas": [k for k, p in SR.DIGITAL_AREAS.items() if re.search(p, every)] if digital else [],
        "technologies": [k for k, p in E.TECHNOLOGIES.items() if re.search(p, every)],
        "status": "completed" if re.match(r"\W*(?:launched|introduced|rolled out|implemented|opened|established|set up|partnered|developed)\b", first.split(": ")[-1], I) else status[0][0] if status else main["status"], "date": when.group(1) if when else "",
        "about": main["about"], "about_name": main["about_name"], "esg": sorted({p for r in rows for p in r.get("esg", []) if p in "ES"}),
        **{k: got[k][:8] for k in ATTRIBUTES},
        "evidence": [{"finding_id": None, "line": x["line"], "page": None, "source_text": x["text"], "lead": x["lead"], "_row": x["row"]} for x, _, _ in ev]}


ATTRIBUTES = ("objective", "adoption", "outcome", "business_impact", "expected_impact", "beneficiaries", "partners")


def flat(r):
    """an initiative as one line of a table"""
    out = {k: "; ".join(v) if isinstance(v, list) and k not in ATTRIBUTES + ("evidence",) else v for k, v in r.items() if k not in ATTRIBUTES + ("evidence",)}
    out["digital"] = "yes" if r["digital"] else "no"
    out.update({k: " | ".join(v["text"] + (f" [{v['of'].replace('_', ' ')}: {v['assertion']}]" if k == "expected_impact" else "") for v in r[k]) for k in ATTRIBUTES})
    out["mentions"] = len(r["evidence"])
    out["pages"] = "; ".join(map(str, sorted({e["page"] for e in r["evidence"] if e["page"]})))
    first = ["company", "fiscal_year", "name", "type", "digital", "status", "date", "description", *ATTRIBUTES, "technologies", "digital_areas", "mentions", "pages"]
    return {**{k: out[k] for k in first}, **out}