"""
Negation, uncertainty, actual / expected / target / commitment, cause and effect, and context. Called by extract_qual_v2_1.py. No LLM.

A sentence is cut into clauses. Each clause gets one reading:
    actual       it happened or is so
    expected     a forecast, a plan or an effect that is still to come
    target       a goal with a figure or a year
    commitment   a promise or an intention without a figure or year
    intended     the purpose of something ("to reduce ..."), not a result
    possible     may, might, could
    negated      it did not happen or does not exist
A clause without a verb of its own ("..., reducing cost") takes the reading of the clause before it.
"""
import re

from scripts import qual_rules_v2 as R
from scripts import qual_semantics_rules_v2_1 as S

I = re.I
NEGATION, NO_NEGATION, POSSIBLE, EXPECTED, RULE_WILL, TARGET, COMMITMENT, PURPOSE, SPLIT, FINITE, SUBORDINATE, CHANGE, NO_CAUSE, CAUSE_END, OFFSET = (re.compile(p, I) for p in (
    S.NEGATION, S.NO_NEGATION, S.POSSIBLE, S.EXPECTED, S.RULE_WILL, S.TARGET, S.COMMITMENT, S.PURPOSE, S.CLAUSE_START, S.FINITE, S.SUBORDINATE, S.CHANGE_WORDS, S.NO_CAUSE, S.CAUSE_END, S.OFFSET))
AIM, ACTOR, REACHED = (re.compile(p, I) for p in (S.AIM, S.ACTOR, S.REACHED))
KEEPS_TO, CONDITION, LOCAL_NOT, PENDING, CAUSE_VERB, NO_CONTENT = (re.compile(p, I) for p in (S.KEEPS_TO, S.CONDITION, S.LOCAL_NOT, S.PENDING, S.CAUSE_VERB, S.NO_CONTENT))
PERIOD = re.compile(r"\b(?:fy|fiscal|financial year) ?['’]?\d{2,4}(?:[-–/]\d{2,4})?|\b20\d\d(?:[-–/]\d{2,4})?", I)
STRONG, WEAK, FORWARD = re.compile(S.CAUSE_AFTER, I), re.compile(S.CAUSE_AFTER_WEAK, I), re.compile(S.EFFECT_AFTER, I)
REFERS_BACK, BARE = re.compile(S.REFERS_BACK), re.compile(S.BARE, I)
NUMBER, PAST = re.compile(R.NUMBER, I), re.compile(R.PAST_VERBS, I)
YEAR = re.compile(r"\bby (?:the |end |year |march |december |of |31(?:st)? )*(?:fy|fiscal|financial year|20\d\d)", I)
NOT_ACTUAL = ("expected", "target", "commitment", "intended", "possible")


def negation_in(c):
    """the first real negation of a clause"""
    spared = [m.span() for m in NO_NEGATION.finditer(c)]
    c = re.sub(r"\([^()]*\)|\[[^\[\]]*\]", lambda m: " " * len(m.group(0)), c)      # "(previous year: Nil)" denies nothing
    if len(c.strip()) < 4:
        return None
    return next((m for m in NEGATION.finditer(c) if not (m.group(0).lower() == "nil" and NUMBER.search(PERIOD.sub(" ", c))) and not any(a <= m.start() < b for a, b in spared)), None)


def own_reading(c, year):
    """(reading, cue) of a clause from its own words, or None"""
    n = negation_in(c)
    if n and not (LOCAL_NOT.search(c[:n.start()]) and re.match(r"\W*(?:\w+ly |being )?\w+ing\b", c[n.end():])):
        return "negated", n.group(0)
    if CONDITION.match(c):
        return "possible", CONDITION.match(c).group(0)
    m = POSSIBLE.search(c)
    if m:
        return "possible", m.group(0)
    goal, promise, will = TARGET.search(c), COMMITMENT.search(c), EXPECTED.search(c)
    if goal and REACHED.search(c[:goal.end()]):
        goal = None                                             # a target that was met is a result
    if promise and AIM.match(promise.group(0)) and not ACTOR.search(c[:promise.start()]):
        return "intended", promise.group(0)
    if (goal or promise or will) and (year or YEAR.search(c)) and (goal or promise or YEAR.search(c)) or goal and NUMBER.search(PERIOD.sub(" ", c)):
        return "target", (goal or promise or will).group(0)
    p = PURPOSE.match(c.lstrip(" ,"))
    if p:
        return "intended", p.group(0)
    if promise or goal:
        return "commitment", (promise or goal).group(0)
    if will and not RULE_WILL.search(c):
        return "expected", will.group(0)
    return None


def clauses(s, year=None, before="actual"):
    """[(start, end, reading, cue)]; before: the reading of the line that introduces a list"""
    opening = None
    cuts = {0, *(m.end() for m in SPLIT.finditer(s) if m.end() < len(s))}
    if SUBORDINATE.match(s):                                    # "To serve merchants, the bank launched ...": the opening is a clause of its own
        m = re.search(r",\s+(?!\d)", s)
        if m and m.end() < len(s):
            cuts.add(m.end())
            opening = m.end()
    cuts = sorted(x for x in cuts if not (re.match(r"to\b", s[x:], I) and KEEPS_TO.search(s[:x])))
    out, last = [], before
    for a, b in zip(cuts, cuts[1:] + [len(s)]):
        c = s[a:b]
        got = own_reading(c, year)
        if got and got[0] == "intended" and last in ("expected", "target", "commitment", "possible") and re.match(r"\W*(?:further |better )?to\b", c, I):
            got = (last, "")                                    # "is expected to reduce": one statement
        elif got and got[0] == "intended" and out and FINITE.search(c) and not re.search(r",", c) and not (FINITE.search(s[:a]) or PAST.search(s[:a])):
            got = None                                          # "the commitment to enhance ... is reflected in"
        if got:
            reading, cue = got
        elif a == opening:
            reading, cue = "actual", ""
        elif FINITE.search(c) or PAST.search(c) and not re.match(r"\W*\w+ing\b", c):
            reading, cue = ("actual", "") if out or before in ("actual", "negated") or FINITE.search(c) or PAST.match(c.lstrip()) else (before, "")
        elif last == "intended" and re.match(r"\W*(?:thereby|while|thus|hence)\b", c, I):
            reading, cue = next((x[2] for x in reversed(out) if x[2] != "intended"), "actual"), ""      # "to provide details, thereby reducing effort": an effect
        else:
            reading, cue = last, ""
        out.append((a, b, reading, cue))
        # "without ..." says nothing about what follows
        last = reading if not (reading == "negated" and re.match(r"\W*without\b", c, I)) else (out[-2][2] if len(out) > 1 else before)
    return out


def reading_at(cl, at):
    return next(((r, cue) for a, b, r, cue in cl if a <= at < b), (cl[-1][2], cl[-1][3]))


def main_clause(s, cl):
    """the clause that carries the statement: the first with a verb that is not introduced by if, while, to, with ..."""
    for c in cl:
        text = s[c[0]:c[1]]
        if not SUBORDINATE.match(text) and (FINITE.search(text) or PAST.search(text)):
            return c
    if SUBORDINATE.match(s) and len(cl) > 1:
        m = re.search(r",\s+(?!\d)", s)
        after = next((c for c in cl if m and c[0] == m.end()), None)
        if after:
            return after
    for c in cl:                                                # "During the year, no penalty was imposed": the verb stands after the comma
        text = s[c[0]:c[1]]
        if FINITE.search(text) and "," in text:
            return c
    return cl[0]


def semantics(r, year):
    """adds polarity, negation, certainty, uncertainty, assertion to a finding"""
    s = r["source_text"]
    lead = r["statement"][:-len(s)].rstrip(": ") if r["statement"] != s else ""
    before = "actual"
    if lead and r["kind"] == "bullet":
        lead = re.split(r"(?<=[.!?])\s+(?=[A-Z])", lead)[-1]    # only the sentence that introduces the list
        lc = clauses(lead, year)
        before = main_clause(lead, lc)[2]
        before = "actual" if before == "negated" else before
    cl = clauses(s, year, before)
    main = main_clause(s, cl)
    negated = [s[a:b].strip(" ,;") for a, b, x, _ in cl if x == "negated"]
    pending = PENDING.search(s)
    unsure = [cue for _, _, x, cue in cl if x == "possible" and cue and not CONDITION.fullmatch(cue)]
    if pending:
        unsure.append(pending.group(0))
    local = negation_in(s)
    if not negated and local:
        negated = [s[local.start():local.start() + 120]]
    r["assertion"] = main[2]
    r["polarity"] = "negated" if main[2] == "negated" else "partly negated" if negated else "affirmed"
    r["negated_part"] = " | ".join(negated)[:400]
    r["certainty"] = "uncertain" if main[2] == "possible" else "partly uncertain" if unsure else "certain"
    r["uncertainty_cue"] = "; ".join(dict.fromkeys(x.strip() for x in unsure))
    return cl


# ------------------------------------------------------------------------------------------------ cause and effect
def words(x):
    return [w for w in re.findall(r"[A-Za-z][\w'’-]+", x) if len(w) > 2 or w.isupper()]


def tidy(x):
    x = re.sub(r"^(?:\W|\b(?:that said|however|further|also|and|but|moreover|additionally|consequently|which|that|while|whereas|although)\b)+", "", x, flags=I)
    x = re.sub(r"(?:[\s,;:–—(-]|\.(?!\w)|\b(?:which|that|and|has|have|had|is|are|was|were|also|primarily|mainly|largely|in turn|will|may|could|can|this|partly|inter alia|in part|then|either)\b)+$", "", x + " ", flags=I)
    return re.sub(r"\s+", " ", x).strip()


def causes(s, cl):
    """explicit causes only: [{cause, effect, marker, assertion, ...}]"""
    out = []
    if re.match(S.HEADING_NUMBER, s):
        return out
    spared = [m.span() for m in NO_CAUSE.finditer(s)]
    taken = []
    marks = sorted(m.end() for p in (STRONG, WEAK) for m in p.finditer(s) if not any(a <= m.start("m") < b for a, b in spared))
    marks += [m.end() for m in FORWARD.finditer(s)]
    for kind, p in (("strong", STRONG), ("weak", WEAK), ("forward", FORWARD)):
        for m in p.finditer(s):
            at = m.start("m")
            if any(a <= at < b for a, b in spared) or any(a <= at < b for a, b in taken):
                continue
            end = CAUSE_END.search(s, m.end())
            after = s[m.end():end.start() if end else len(s)]
            verb = CAUSE_VERB.search(after) if kind != "forward" else None
            if verb and len(words(s[:m.start()])) >= 2:
                after = after[:verb.start()]
                comma = [x.start() for x in re.finditer(r",\s+(?=(?:the|an?|our|its|your|this|these|we|it)\b|[A-Z][a-z])", after)]
                after = after[:comma[-1]] if comma else after   # "due to the pandemic, the construction was completed"
            front = s[:m.start()]
            offset = ""
            if kind != "forward" and len(words(front)) < 2:     # "Due to X, Y happened"
                comma = re.search(r",\s+(?!\d)", s[m.end():])
                if not comma:
                    continue
                cause, effect = s[m.end():m.end() + comma.start()], s[m.end() + comma.end():]
                stop = re.search(r";|\.\s", effect)
                effect = effect[:stop.start()] if stop else effect
            else:
                cut = [x.end() for x in re.finditer(r"[;]\s+|\.\s+(?=[A-Z])|,\s+(?:while|whereas|but|although|however)\s+", front)]
                if kind != "forward":
                    cut = sorted(cut + [x for x in marks if x < m.start() - 8])      # "A due to B, led by C": C is the cause of B
                near = front[cut[-1]:] if cut else front
                near = near if len(words(near)) >= S.MIN_EFFECT_WORDS else front
                if kind == "forward":
                    cause, effect = near, after
                else:
                    cause, effect = after, near
                    o = OFFSET.match(s, end.start()) if end else None
                    offset = tidy(o.group("o")) if o else ""
            if BARE.fullmatch(cause) or BARE.fullmatch(effect) or NO_CONTENT.fullmatch(cause):
                continue
            cause, effect = tidy(cause), tidy(effect)
            if len(words(cause)) < S.MIN_CAUSE_WORDS or len(words(effect)) < S.MIN_EFFECT_WORDS - 1 or max(len(cause), len(effect)) > S.MAX_SPAN:
                continue
            if kind == "weak" and not CHANGE.search(effect):
                continue
            if kind == "forward" and reading_at(cl, s.find(cause[:25]) if cause[:25] in s else 0)[0] == "negated" and re.match(r"(?:which|that)\b", m.group("m"), I):
                continue                                        # "has not entered into transactions which could lead to ...": the cause did not take place
            taken.append((at, m.end()))
            reading = reading_at(cl, s.find(effect[:25]) if effect[:25] in s else at)[0]
            if re.search(r"\b(?:will|may|might|could|can)\b", m.group("m"), I):
                reading = "expected" if "will" in m.group("m").lower() else "possible"
            told = reading == "actual" and bool(NUMBER.search(effect) or PAST.search(effect) or re.search(r"\b(?:has|have|had|was|were)\b", effect + " " + m.group("m"), I))
            out.append({"cause": cause, "effect": effect, "marker": re.sub(r"\s+", " ", m.group("m")).strip().lower(), "degree": (m.groupdict().get("how") or "").lower(),
                        "offset_by": offset, "assertion": reading, "scope": "reported" if told else "general",
                        "refers_back": bool(re.match(r"(?:this|these|such|it|its|their)\b", cause if kind == "forward" else effect, I))})
    return out


# ------------------------------------------------------------------------------------------------ context
def add_context(seq):
    """previous_sentence of each finding: same paragraph, or the paragraph just before if the sentence refers back; never another section or company"""
    def whom(x):
        return (x["row"]["about"], x["row"]["about_name"]) if x["row"] else None

    for i, x in enumerate(seq):
        r = x["row"]
        if not r:
            continue
        r["previous_sentence"], r["context"], r["refers_back"] = "", "", bool(REFERS_BACK.match(x["text"]))
        p = seq[i - 1] if i else None
        if not p or p["kind"] == "heading" or p["section"] != x["section"] or p["why"] in S.NO_CONTEXT or (p["why"] or "").startswith("part of the report"):
            continue
        if whom(p) and whom(p) != whom(x) or not whom(p) and p["firm"] != (r["about_name"] if r["about"] == "other company" else ""):
            continue                                            # another company, or the economy before the bank
        if p["block"] == x["block"]:
            r["previous_sentence"], r["context"] = p["text"], "same paragraph"
        elif r["refers_back"] and x["block"] - p["block"] == 1 and x["line"] - p["line"] <= S.MAX_CONTEXT_GAP and x["kind"] in ("text", "bullet") and p["kind"] in ("text", "bullet") and x["lead"] == p["lead"]:
            r["previous_sentence"], r["context"] = p["text"], "paragraph before"