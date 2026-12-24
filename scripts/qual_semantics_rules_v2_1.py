"""
Rules for negation, uncertainty, actual / expected / target / commitment, cause and effect, and context (used by qual_semantics_v2_1.py).
All manual choices are here. No bank, product, year or page is named. No LLM.
"""

# ------------------------------------------------------------------ thresholds
MAX_CONTEXT_GAP = 4         # lines between a sentence and the paragraph before it, if the sentence refers back ("This ...")
MIN_EFFECT_WORDS = 3        # words an effect needs
MIN_CAUSE_WORDS = 1         # words with a meaning a cause needs
MAX_SPAN = 320              # characters of a cause or an effect; longer ones are not split reliably and are left out

# ------------------------------------------------------------------ negation
NEGATION = r"(?<![/\w-])(?:not|never|none|neither|nor|cannot|can't|nil|nobody|nowhere|no longer|no(?!\.)(?!\s?\d)(?!-))\b(?!/)|\bwithout\b"
# these look like a negation and are none
NO_NEGATION = r"\bnot (?:only|just|merely|limited to|withstanding|less than|more than|later than|exceed(?:ing)?|necessarily limited|applicable)\b|\bno (?:later|less|more|fewer) than\b|\bnot be (?:less|more|lower|higher) than\b|\bwhether or not\b|\bif not\b|\bif any or nil\b|\bnone other than\b|\byes ?/ ?no\b|\bgo ?/ ?no[- ]go\b|\bno dues\b|\bno[- ]frills\b|\bno[- ]code\b|\bno[- ]cost\b|\bwithout prejudice\b|\bcannot be overstated\b|\bhave[- ]nots\b|\bdo not disturb\b|\bno-one left\b|\bnot[- ]for[- ]profit\b"

# ------------------------------------------------------------------ uncertainty and expectation
# "may", "could" as a possibility; "customers may approach the Ombudsman" is a permission and not meant
EFFECT_VERBS = r"(?:affect|impact|increase|decrease|reduce|decline|rise|fall|lead|result|cause|differ|vary|change|weigh|pose|disrupt|impair|erode|improve|support|boost|delay|expose|trigger|occur|arise|emerge|suffer|lose|incur|face|require|become|remain|be (?:affected|impacted|exposed|material|adverse\w*|required|subject|higher|lower|delayed|significant|volatile)|have (?:an? )?(?:adverse|material|significant|negative|positive|impact|effect|bearing|influence)|not be (?:able|recover\w*))"
POSSIBLE = rf"(?-i:\bmay\b|\bmight\b|\bcould\b)\s+(?:also |further |still |potentially |adversely |significantly |directly |in turn |thus )*{EFFECT_VERBS}\b|\b(?:can|could) potentially\b|\b(?:it is )?(?:possible|probable) (?:that|loss\w*)\b|\bpossibly\b|\bperhaps\b|\bcontingent upon\b|\b(?:remains?|are|is) uncertain\b|\bdownside risks?\b"
# still open, although the step itself was taken: "recommended a dividend, subject to approval of the members"
PENDING = r"\bsubject to (?:\w+ ){0,3}(?:market conditions|approvals?)\b"
EXPECTED = r"\b(?:(?:is|are|was|were|be|being) (?:\w+ly |also |further )?(?:expected|projected|anticipated|estimated|forecast|likely|poised|slated|scheduled|proposed|planned|set|positioned) to|(?:we|bank|management|company|group|board|rbi|imf|government) (?:\w+ly |also )?(?:expects?|anticipates?|projects?|forecasts?|envisages?|foresees?|proposes?|plans?)\b|(?:expected|anticipated|projected) (?:to|recovery|revival|growth|increase|improvement|benefits?|impact|savings|completion|normal)\b|upcoming\b|(?:all set|poised) to\b|can benefit\b|(?:would|should) (?:help|improve|enable|lead|result|support|reduce|increase|further)\b|will\b|likely to|going forward|in the pipeline|to be (?:launched|rolled out|implemented|completed|introduced|opened|commissioned)|(?:is|are) (?:under implementation|being (?:implemented|rolled out|developed|piloted|explored)|in the process of))"
# "will" in the text of a rule is no expectation
RULE_WILL = r"\bwill (?:be (?:in the form|in cash|deferred|capped|limited|based on|made in|paid|applicable|subject|treated|considered|deemed|governed|reviewed|determined|decided|payable|entitled|eligible|forfeited|frozen|mean)|mean|include|constitute|vest|apply|expire|lapse)\b"
TARGET = r"\b(?:targets? (?:of|to|is|was|for|by|a|an|\d)|(?:set|sets|setting|has|have|assigned|interim|ambitious|specific|clear|strategic) (?:\w+ ){0,2}(?:targets?|goals?|ambitions?)\b(?! (?:market|segment|customer|audience))|targeted (?:to|for)\b|goals? (?:of|is|to|for)|ambition (?:of|to|is)|milestone of achieving|aim(?:s|ed|ing)? to (?:achieve|reach|become|attain) )"
COMMITMENT = r"\b(?:(?:is|are|remains?|remain|stands?|been) (?:\w+ly |also |fully )?committed to|commit(?:s|ted|ting)? (?:to|itself|ourselves)|commitment (?:to|of|towards)|pledg(?:es|ed|ing)? to|aspir(?:es?|ing|ation) to|aims? to(?! provide the| help the)|aiming to|intends? to|strives? to|endeavou?rs? to|seeks? to|looking to|resolved to)\b"
# a purpose: what something is meant to do, not what it did
PURPOSE_VERBS = r"(?:help|enable|provide|offer|improve|enhance|strengthen|support|simplify|streamline|reduce|promote|empower|ensure|deliver|facilitate|cater|address|make|increase|boost|drive|foster|encourage|accelerate|create|build|expand|deepen|protect|prevent|detect|optimi[sz]e|bring|give|allow|meet|serve|educate|train|equip|raise|transform|automate|digiti[sz]e|achieve|reach|cover|benefit|attract|minimi[sz]e|maximi[sz]e|mitigate|sustain|maintain|monitor|manage|align|leverage|establish|develop|grow|double|triple|uplift|save|cut|lower|eliminate|speed|widen|broaden)"
PURPOSE = rf"\b(?:designed (?:to|for|specifically)|aimed at|meant (?:to|for)|intended (?:to|for)|(?:with|having) (?:the|an) (?:aim|objective|goal|intent|intention|vision|view|focus) (?:of|to|on)|(?:the )?(?:objective|aim|purpose) (?:of|is|was)|in order to|so as to|(?<!led )(?<!due )to (?:further |better |also |significantly )?{PURPOSE_VERBS}\b)"

# "the scheme aims to reward ...": the purpose of a thing; "the Bank aims to ...": a commitment
AIM = r"\b(?:aim|seek|strive|intend|look)"
ACTOR = r"\b(?:we|our|us|bank|group|company|board|management|committee|sbu|team|department)\b"
REACHED = r"\b(?:achieved|exceeded|surpassed|met|against (?:a |the )?(?:assigned )?|crossed|overshot|fulfilled|complied with)\b"
EXISTING = r"\b(?:through|across|via|in|over|from|with|for|its|our|their)\s+(?:over |more than |nearly |around |about )?$"      # "to serve pensioners through 5,000 branches": the branches exist

# ------------------------------------------------------------------ clauses
# a new clause begins before these
CLAUSE_START = r"[;:]\s+|(?:(?<=ensure)|(?<=ensures)|(?<=ensuring)|(?<=observed)|(?<=noted)|(?<=stated)|(?<=found)|(?<=mentioned))\s+(?=that\b)|,\s+(?=\w+ing\b)|,\s+(?=(?:not|no|none|neither|nor)\b)|\s[–—-]\s|,\s+(?=(?:and\s+|but\s+|or\s+)?(?:which|who|while|whereas|although|though|however|thereby|thus|hence|but|because|resulting|leading|enabling|allowing|helping|providing|offering|ensuring|reducing|improving|enhancing|increasing|creating|making|driving|facilitating|empowering|delivering|achieving|saving|supporting|strengthening|benefit\w*ing|reaching|covering|impacting|with|without|we|it|this|these|the (?:bank|company|group|platform|initiative|programme|program)|your bank|is|are|was|were|has|have|had|will|would|may|could|expected|aimed|designed|launched|the)\b)|\s+(?=(?:which|while|whereas|although|unless|wherever|whenever|when|in case|if|because|since|until|where|wherein|including|that (?:may|might|could|will|would)|who (?:may|will|would)|so that|without|in order to|so as to|designed to|aimed at|with (?:the|an) (?:aim|objective|goal|intent|vision|view) (?:of|to))\b)" \
    rf"|\s+(?=to (?:further |better |also |significantly )?{PURPOSE_VERBS}\b)|\s+(?=and (?:is|are|was|were|has|have|had|will|would|may|could|we|it|this|the bank|your bank|the company)\b)"
# no new clause between these and "to ...": "aims to build", "continues to maintain", "is expected to reduce"
KEEPS_TO = r"\b(?:aim(?:s|ed|ing)?|seek(?:s|ing)?|sought|strives?|striving|endeavou?rs?|intends?|plans?|planning|proposes?|aspires?|pledge[sd]?|committed|commitment|targets?|targeted|targeting|goal(?: is)?|ambition(?: is)?|expected|expects?|anticipated|projected|estimated|likely|poised|set|proposed|planned|slated|scheduled|positioned|continu(?:e|es|ed|ing)|able|unable|began|begun|started|starts?|required|needs?|used|ha[sd]|have|looking|ready|failed|chose|chosen|opted|tends?)\s+$"
# a condition: nothing is said to have happened
CONDITION = r"\W*(?:if(?! (?:any|applicable|required)\b)|unless|in case|provided that|subject to(?! (?:[\w-]+ ){0,3}(?:guidelines?|regulations?|laws?|provisions?|norms|limits?)\b))\b"
# "warned for not updating ...": the act is denied, not the statement
LOCAL_NOT = r"\b(?:for|of|by|from|in|with|and|or|\)|;)\s+(?:\(\w+\)\s+)?$"
FINITE = r"\b(?:is|are|was|were|am|has|have|had|does|do|did|will|would|shall|should|can|could|may|might|must)\b"
# a clause that begins with one of these is not the main statement
SUBORDINATE = r"\W*(?:if|while|whilst|although|though|despite|when|whenever|where|wherever|unless|until|since|as (?:a|an|part|of|on|at|per|the)|with|without|to|in order|due to|owing to|because|given|in (?:line|terms|accordance|case|the event|addition|view)|during|driven|led|supported|backed|based|following|pursuant|under|through|by|for|on|at|from|after|before|over|which|who|that|thereby|thus|aimed|designed|built|guided|anchored|powered|leveraging|building|recogni[sz]ing|enabling|resulting|leading|including)\b"

# ------------------------------------------------------------------ cause and effect: only if one of these markers is in the sentence
# effect MARKER cause
CAUSE_AFTER = r"(?P<how>primarily|mainly|largely|partly|partially|mostly|principally|in part|inter alia|also)?,?\s*\b(?P<m>due to|owing to|because of|because|on account of|as a result of|as a consequence of|attributable to|attributed to|caused by|resulting from|stemming from|on the back of)\b"
# weaker markers: they count only if the effect names a change
CAUSE_AFTER_WEAK = r"(?P<how>primarily|mainly|largely|partly|partially|mostly|principally|in part|also)?,?\s*\b(?P<m>driven by|led by|aided by|helped by|fuel+ed by|propelled by)\b"
# cause MARKER effect
EFFECT_AFTER = r"\b(?P<m>(?:has |have |had |which |that |also |in turn |will |may |could |can )*(?:led to|leads? to|leading to|resulted in|results in|resulting in|gave rise to|giving rise to|contributed to|contributing to|translated into|translating into|culminated in)|thereby)\b"
CHANGE_WORDS = r"\b(?:increas\w*|decreas\w*|grew|grow(?:n|th|ing)?|declin\w*|ris(?:e|en|ing)|rose|fell|fall(?:en|ing)?|improv\w*|reduc\w*|higher|lower|expan\w+|contract\w+|(?:ac|de)celerat\w*|slow\w*|moderat\w+|strengthen\w*|weaken\w*|widen\w*|narrow\w*|gain\w*|up|down|outperform\w*|surge\w*|momentum|performance|recover\w*|demand|scal\w+|success\w*)\b"
# "amounts due to banks", "is due to retire", "led by the Chairman": no cause
NO_CAUSE = r"\b(?:amounts?|payables?|balances?|sums?|dues|money|monies|receivables?|instal?lments?|interest|principal|fees?|liabilit\w+)\b[^,.;]{0,30}\bdue to (?:the |other |our |from )?(?:bank\w*|holding|subsidiar\w*|related|customers?|employees?|government|credit|others?|members?|shareholders?|depositors?|micro|small|suppliers?)|\bdue to (?:retire|expire|mature|be|commence|start|complete)\b|\battributable to (?:the |any |equity |its |particular )*(?:bank|parent|group|business segment|(?:equity )?shareholders?|owners?|minority)|\bled by (?:(?:the|a|an|our|its) )?(?:[\w-]+ ){0,4}(?:chair\w*|director\w*|officer|committee|team|heads?|md|ceo|president|executive|leaders?|board|department|mr|ms|dr|shri|smt|women|ministry|independent|senior|dedicated|experienced|experts?|professionals?)\b|\bled by (?-i:[A-Z])"
# a cause or an effect that is only a pronoun is not supported by the sentence itself
BARE = r"\W*(?:this|these|that|those|it|they|which|such|the same|all (?:of )?(?:this|these)|he|she)?\W*(?:has|have|had|is|are|was|were|also|in turn|will|may|could|can)?\W*"
CAUSE_END = r";|\.\s|,\s+(?=(?:which|while|whereas|and (?:the|we|it|this|is|was|has|have|its|our|also)|but|although|though|however|resulting|leading|thereby|with|as (?:well|against|compared)|the bank|we|this|it|compared|partly offset|partially offset|offset|despite|even)\b)|\s+(?=(?:which|while|whereas|although|resulting in|leading to|thereby)\b)|\s\((?=previous|year ended|at march)"
# the cause ends where the verb of the main sentence follows: "outflows on account of such transactions have been considered"
CAUSE_VERB = r"\s+(?=(?:is|are|was|were|has been|have been|will be|had been)\b)"
NO_CONTENT = r"\W*(?:the )?(?:following|same|above|below|aforesaid|reasons?|factors?|\s)+\W*"
HEADING_NUMBER = r"\W*\d{3}-\d"                            # rows of an index such as "201-2 Financial implications ..."
OFFSET = r",?\s*(?:which (?:was|were) )?(?:partly |partially |largely )?offset,?\s*(?:in part,?\s*)?by\s+(?P<o>[^;.]+)"

# ------------------------------------------------------------------ context
REFERS_BACK = r"\W*(?:This|These|That|Those|It|Its|They|Their|Such|Both|He|She|His|Her|The same|The said|The (?:initiative|programme|program|project|scheme|platform|app|application|policy|framework|committee|increase|decrease|growth|decline|company|bank['’]s approach|approach|partnership|collaboration|campaign|solution|tool|system|move|transaction|penalty|amount|appointment)|However|Further|Furthermore|Moreover|Additionally|In addition|Also|Similarly|Consequently|Accordingly|Therefore|Hence|Thus|As a result|Subsequently|Thereafter|In this|For this|To this|Through this|With this|Of these|Of this|By doing|Besides|Together|Overall|Here|There)\b"
NO_CONTEXT = ("form text", "question", "no sentence", "introduces a table", "contact, address or link", "greeting or thanks", "meeting or voting procedure", "too long")

# ------------------------------------------------------------------ initiatives
# a name that is an ordinary word of the report ("Open") counts only in quotation marks, before or after a kind of thing, or inside a sentence
ORDINARY_WORD = 5           # times the word occurs in small letters
OTHER_ACTOR = r"\W*(?:In [A-Z]\w+,? (?:\d{4})?,? ?|During \w+ \d{4},? |Recently,? )?(?:[Tt]he )?(?:Reserve Bank|RBI|SEBI|IRDAI?|NPCI|Government|Ministry|GoI|Finance Minister)\b"
NOT_STARTED = r"\W*(?:In case|If|Established in|Incorporated|Founded|Formed in|Set up in|As we)\b"
# digital areas, stricter than in version 2: "online", "architecture" and "digital" need their object
DIGITAL_AREAS = {
    "digital banking": r"(?i:mobile (?:app|banking)|internet banking|net ?banking|digital[- ](?:[\w-]+ ){0,3}(?:bank\w*|onboarding|journeys?|platforms?|channels?|lending|loans?|accounts?|sourc\w*|adoption|solutions?|tools?|process\w*|services?|products?|enablement|initiatives?|transformation|dashboards?|workflows?)|\bapps?\b|online (?:platform|portal|onboarding|account|application|banking|remittance|process|collection|facility|system|journey)\w*|whatsapp|digitally|digit(?:al)?i[sz](?:ed|ing|ation)\b|portal|e-?kyc|video kyc|paperless|\btab(?:let)?-based|end[- ]to[- ]end digital)",
    "payments": r"\bUPI\b|(?i:digital payments?|payment (?:gateway|platform|solution|app|system|stack|acceptance|infrastructure)s?|online payments?|\bqr\b|wallet|fastag|point of sale|\bpos\b|digital rupee|\bcbdc\b|soundbox|facilitate payment)",
    "AI and analytics": r"\bAI\b|\bAI[/-]\w+|\bML\b|(?i:artificial intelligence|machine learning|generative|analytics|chat ?bot|voice ?bot|virtual assistant|data (?:lake|lakehouse|science|warehouse|platform))|Gen ?AI",
    "cloud and core systems": r"(?i:\bcloud\b|core banking|data cent(?:re|er)|micro-?services|infrastructure moderni|legacy (?:system|application|platform)|(?:enterprise|technology|it|system|data|open|zero trust|cloud|digital) architecture|disaster recovery|general ledger|loan origination system|(?:it|system|technology|digital) resilien\w+)",
    "automation": r"(?i:\bautomat(?:ed|ion|ing|es?)\b(?! (?:teller|deposit|cash|bill))|robotic|\brpa\b|straight[- ]through|workflow|bots?\b)",
    "APIs and ecosystems": r"\bAPIs?\b|(?i:embedded|account aggregator|open banking|banking[- ]as[- ]a|fintechs?)",
    "cyber security": r"(?i:cyber|zero[- ]trust|security operations|phishing|malware|encryption|multi-?factor|authenticat\w+|fraud (?:detect|monitor|prevent)\w*)",
}