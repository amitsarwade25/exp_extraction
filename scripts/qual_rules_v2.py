"""
Rules of the qualitative extraction. All manual choices are in this file; extract_qual_v2.py has no word lists of its own.
No bank name, year or page is written here: the same rules are used for every report.

PARTS       which part of a report a heading opens, and whether sentences are taken from it
TOPICS      what a sentence is about. 3 points for a telling expression in the sentence, 1 for a weak one, 2 for a telling
            expression in the heading. A topic needs MIN_TOPIC points
FILTERS     sentences that are no information about the bank (procedures, accounting wording, promotion)
STATUS      planned / ongoing / completed / risk / opportunity, from the verb forms
"""

MIN_TOPIC = 3           # points a topic needs
FROM_HEADING = 3        # points of a topic that only the heading names, if the sentence has a figure, a date or a change
MIN_LENGTH = 40         # characters of a sentence
MIN_WITH_FIGURE = 20    # the same, if it has a figure and names a topic
MAX_LENGTH = 900
NEAR_DUPLICATE = 0.85   # share of common words from which two sentences with the same numbers are one finding

# ------------------------------------------------------------------ parts of a report
# (name, sentences are used, pattern on the heading in lower case). The first match counts.
PARTS = [
    ("governance", True, r"^\W*(\w\W+)?credit ratings?\W*$|^\W*(\w\W+)?secretarial audit(ors?)?\W*$|attendance at"),
    ("notice", False, r"^n ?o ?t ?i ?c ?e\b(?! board)|e-? ?voting|^ordinary business|^special business|^item nos?\b|explanatory statement|resolution no|^proxy|attendance slip"
                      r"|instructions? (for|to) (the )?(members|shareholders)|general (instructions|guidelines|information).{0,25}(members|shareholders)|^general instructions|voting rights"
                      r"|updation of|choice of nomin|nomination facility|route map|(non-?)?resident shareholders|rate of tds|receipt of dividends|unclaimed|guidelines to file|investor education"
                      r"|contact us|urgent attention|green initiative in corporate governance"),
    ("auditor", False, r"independent auditor|auditors?['’]? ?s?['’]? report|secretarial audit(ors?)?.{0,3} report|auditors?['’]?s? responsib|responsibilities of (the )?management|other legal and regulatory|practitioner"
                       r"|assurance (report|statement|provider)|certificate (on|of|under)|non-disqualification|c e r t i f|^opinion|basis for opinion|other matters?$|information other than|we further report"),
    ("key audit matters", True, r"key audit matters?|emphasis of matter|qualified opinion"),
    ("notes to accounts", True, r"changes? in accounting polic|accounting changes"),
    ("accounting policies", False, r"accounting polic|basis of (preparation|consolidation|accounting)|principles of consolidation|revenue recognition|use of estimates|depreciation|foreign (currency|exchange) (items|transactions|operations)"
                                   r"|translation of foreign|taxes on income|income tax$|^\W*\d*\.? ?employees? (stock|share).{0,20}(scheme|compensation|accounting)|^\W*\d*\.? ?(provident fund|gratuity|pension|stock options?)( plans?| scheme| ?\(\w+\))?\W*$|accounting for|lease accounting"
                                   r"|transfer and servicing|actuarial|claims (incurred|paid|and benefits)|^classification:?$|^valuation:?$|^provisioning:?$|subsequent measurement|basis of classification|fixed assets|cash and cash equivalents|segment identification"),
    ("profiles", False, r"(?<!maturity )profiles? of (?!present|maturit|risk|customer|assets|the bank)|brief (profile|resume)|directors['’] profile|^(our )?senior management( team| personnel)?$|key personnel|particulars of senior|directorships? in|skills ?/|^(shri|smt|mr|mrs|ms|dr|ca|prof)\b\.?(?!.*\b(ceased|appointed|resigned|was|is|has|had|attended|became)\b)"),
    ("notes to accounts", True, r"^\W*[\d.]+\W*(contingent liabilities|provisions and contingenc|litigation)|notes? (to|on|forming part of) (the )?(accounts|financial|standalone|consolidated)|^schedules?\b|schedules (to|forming)|additional disclosures|disclosures? (of|as) (penalt|required)"),
    ("risk disclosures", True, r"pillar ?(3|iii)|basel ?(3|iii)|qualitative disclosures?|risk exposure"),
    ("sustainability questionnaire", True, r"business responsibility|essential indicators|leadership indicators|^principle \d|details of the listed entity"),
    ("governance", True, r"corporate governance|committees?\b|board meetings|terms of reference|whistle|code of (conduct|ethics|governance)|board of directors|remuneration|related part|evaluation of|familiari[sz]ation|insider trading|means of communication|independent directors"),
    ("economy", True, r"econom(y|ic)|macro-?economic|industry (overview|developments|structure)|banking (sector|industry|environment)|operating environment|external environment"),
    ("management report", True, r"management['’]?s? discussion|directors['’]? ?s?['’]? report|board['’]?s report|financial performance|performance|segment|outlook|way forward|future"),
    ("leadership message", True, r"message from|chairman|chairperson|(ceo|md|managing director)['’]?s|letter to|dear shareholders"),
    ("strategy and business", True, r"strateg|business|digital|technolog|customer|product|branch|network|retail|corporate|msme|agri|treasury|international|wealth|payments?|deposits?|loans?|lending|subsidiar|partnership"),
    ("risk management", True, r"risk|cyber|information security|fraud|business continuity|internal (audit|control)|compliance|asset quality|stressed"),
    ("people and sustainability", True, r"human (capital|resource)|people|employee|talent|csr|social|community|sustainab|esg|environment|climate|green|carbon|financial inclusion|health|education"),
]

# Long accounting policies and the auditor's report have headings such as "Investments", "Advances" or "Risk": after a heading of
# STICKY such a part is left only by a heading that opens another part for certain, not by one of the WEAK parts
STICKY = {"accounting policies": r"significant accounting polic|principal accounting polic|material accounting polic", "auditor": r"independent auditor"}
WEAK = ("economy", "management report", "strategy and business", "risk management", "people and sustainability")
# the auditor's report itself, not a paragraph about it in the directors' report: one of these follows within a few lines
AUDIT_REPORT = r"we have audited|report on the audit|key audit matters|\bopinion\b"
CERTAIN = r"management['’]?s? discussion|directors['’]? ?s?['’]? report|board['’]?s report|corporate governance|business responsibility"
AFTER_POLICIES = r"schedule\W*(18|xviii)\b|^\W*18\W+[a-z1]|notes? (to|on|forming part of) (the )?(accounts|financial|standalone|consolidated)|notes to accounts"

# ------------------------------------------------------------------ topics
def t(category, strong, weak="", heading=None):
    return {"category": category, "strong": strong, "weak": weak, "heading": heading}


TOPICS = {
    # ---- business and strategy
    "loan growth and mix": t("business_strategy",
        r"(loans?|advances|credit|portfolio|loan book|assets under management|aum)\b.{0,60}\b(grew|grow|growth|increas|expan|decreas|declin|crossed|stood at|contribut)|\b(grew|growth|increas\w+|decreas\w+|declin\w+)\b.{0,50}\b(loans?|advances|credit portfolio|loan book|loan portfolio)|disburse(d|ment)|loan mix|credit growth of the bank|sanctioned",
        r"advances|loans?|credit|portfolio|lending", r"advances|loan (growth|portfolio)|credit portfolio|assets business"),
    "deposits and funding": t("business_strategy",
        r"\bcasa\b|(deposits?|current account|savings? account)\b.{0,60}\b(grew|growth|increas|expan|decreas|declin|crossed|stood at|market share|mobili[sz])|\b(growth|increase|mobili[sz]\w+|decrease)\b.{0,40}\bdeposits|deposit (base|franchise|accretion|growth)|cost of (deposits|funds)|retail deposits|term deposits",
        r"deposits?|funding|accounts", r"deposits?|liabilit(y|ies) (franchise|product|business)|\bcasa\b"),
    "retail and personal lending": t("business_strategy",
        r"home loans?|housing loans?|mortgages?|(personal|auto|vehicle|car|gold|education|two[- ]wheeler|consumer) loans?|(vehicle|tractor|two[- ]wheeler|consumer|auto|car|home|gold) financ(e|ing)|credit cards?|retail (loan|asset|lending|advances|credit|banking)|unsecured (loan|retail|portfolio)|loans? against (property|securities|shares|mutual)",
        r"retail|cards?|borrowers", r"retail|mortgage|home loan|personal (loan|banking)|cards"),
    "corporate and institutional banking": t("business_strategy",
        r"corporate (loan|banking|credit|lending|clients?|customers|portfolio|book|advances)|wholesale (banking|loan|advances|credit)|project finance|structured finance|transaction banking|supply chain financ\w+|trade finance|working capital (finance|loan|facilit)|syndicat\w+|institutional (clients?|banking)|cash management",
        r"corporates?|wholesale|infrastructure|trade", r"corporate (banking|account|cluster)|wholesale|project finance|trade finance|transaction banking"),
    "MSME banking": t("business_strategy", r"\bmsmes?\b|\bsmes?\b|small (and|&) medium|micro,? small|small businesses|business banking|\btreds\b|mudra|cgtmse", r"entrepreneurs?|small", r"\bs?m?sme|small|business banking"),
    "agriculture and rural banking": t("business_strategy", r"\bagri(culture|cultural|business)?\b.{0,40}(loan|credit|advances|lending|portfolio|financ|customers|segment)|kisan|farm(er)?s?\b.{0,40}(loan|credit|financ)|rural (banking|business|portfolio|loans?|markets?|branches|customers)|self[- ]help groups?|\bshgs?\b|microfinance|micro ?loans|joint liability",
        r"rural|agri\w*|farmers?|semi-urban", r"agri|rural|farm|microfinance"),
    "digital banking": t("business_strategy",
        r"digital (platform|banking|channel|transaction|onboarding|lending|loan|journey|product|solution|payment|initiative|adoption|sourc|bank)\w*|mobile (app|banking)|internet banking|\bupi\b|\bapp\b|super ?app|video kyc|e-?kyc|end[- ]to[- ]end digital|digitally|online platform|net ?banking|whatsapp|digit(al)?i[sz](ed|ation|ing)|chatbot|digital rupee|\bcbdc\b|fastag",
        r"digital|online|platform|app", r"digital|payments?|mobile|\bupi\b|platform"),
    "technology and data": t("business_strategy",
        r"artificial intelligence|\bai\b|machine learning|data (analytics|cent(re|er)s?|lake|science)|cloud|core banking|\bapis?\b|automation|robotic|technology (platform|infrastructure|architecture|investment|resilience|transformation|stack)|it (infrastructure|systems)|generative|system (uptime|availability)|uptime",
        r"technology|system|software|architecture|analytics", r"technolog|\bit\b|data|architecture|innovation"),
    "branches and distribution": t("business_strategy",
        r"\b(opened|added|network of|total of|new)\b.{0,40}\b(branches|outlets|business cent(re|er)s|atms?|business correspondents)|\b[\d,]+\+? (new )?(branches|outlets|business cent(re|er)s|atms?\b|banking outlets|business correspondents|csps?\b)|branch (network|expansion|footprint)|distribution (network|footprint|channel|reach)|doorstep banking",
        r"branch(es)?|network|atms?|outlets|reach", r"branch|distribution|network|reach|channel"),
    "products and partnerships": t("business_strategy",
        r"(launched|introduced|rolled out|unveiled|tied up|tie-?up|partnered|partnership|collaborat\w+|co-?brand\w*|signed (an? )?(mou|memorandum|agreement))",
        r"product|scheme|solution|offering|variant|alliance|partner", r"product|partnership|collaboration|alliance|new initiative|launch"),
    "wealth, insurance and other fees": t("business_strategy",
        r"wealth management|private banking|third[- ]party (product|distribution)|bancassurance|mutual funds?|\bfee (income|based)|distribution of (insurance|mutual|third)|cross[- ]?sell\w*|demat|custod(y|ian)|investment banking|merchant banking",
        r"insurance|fees?|commission|wealth", r"wealth|bancassurance|insurance|fee|third part"),
    "international business": t("business_strategy", r"overseas (branches|offices|operations|business|book|portfolio|subsidiar)|foreign (offices|branches|subsidiar)|international (banking|business|operations|book)|gift city|\bifsc\b|\bnris?\b|non-?resident|cross-?border|remittances?|\bfcnr", r"overseas|international|global|foreign", r"international|overseas|\bnri|global presence|foreign offices"),
    "treasury and investments": t("business_strategy", r"treasury|(investment|\bslr\b|bond|securities|g-?sec) (portfolio|book|yield)|trading (income|gains|book)|(profit|gains?|loss) on (sale of )?investments|foreign exchange (income|business|trading)|yield on investments", r"investments?|securities|bonds|forex", r"treasury|investment|markets"),
    "profitability and drivers": t("business_strategy",
        r"net interest (income|margins?)|\bn(ii|im)s?\b|(net|operating|standalone|consolidated|core) profits?|profit (after|before) tax|\bpat\b|return on (average )?(assets?|equity|net ?worth)|\bro[ae]\b|cost[- ]to[- ]income|(operating|interest|staff|employee|total|non-?interest|other|fee) (expenses?|expenditure|income)|earnings per share|(revenues?|total income)\b.{0,40}\b(increased|decreased|grew|declined|rose|fell|stood)|yield on (advances|average|interest)|credit cost",
        r"profit|income|margin|expenses?|yield|cost|earnings", r"financial (performance|highlights|results)|profit|net interest|income|expens|spread|yield|earnings"),
    "capital and shareholder returns": t("business_strategy",
        r"capital (adequacy|ratio|raising|raised|infusion|position|buffer|base|conservation)|\bcrar\b|\bcet[- ]?(1|i)\b|tier[- ]?(1|2|i{1,2})\b|risk[- ]weighted assets|\bqip\b|(equity|bonus|rights) (shares? )?(issue|issuance)|(raised|issued|issuance|allot\w+)\b.{0,60}(bonds?|equity|capital|notes|debentures|shares)|dividend (of|payout|per|policy|distribution)|(final|interim) dividend|recommended.{0,30}dividend|buy-?back|infrastructure bonds|additional tier|redemption of.{0,120}(bonds?|debentures|notes)",
        r"capital|dividend|bonds?|equity|shares", r"capital (adequacy|structure|raising|management|infusion)|dividend|share capital|issue of"),
    "credit rating": t("business_strategy", r"(credit |long[- ]term |issuer |debt )ratings?\b.{0,80}(crisil|icra|care|moody|fitch|s&p|standard|india ratings|affirm|upgrad|downgrad|assign|stable|positive)|(crisil|icra|care ratings|moody['’]?s|fitch|s&p|standard & poor)", r"rating|outlook", r"ratings?$|credit rating|\bratings?\b"),
    "subsidiaries and group": t("business_strategy",
        r"subsidiar(y|ies)|joint venture|associate compan|group compan(y|ies)|holds? \d[\d.]* ?(%|per cent).{0,80}\b(share|stake|equity|capital|company)|(stake|shareholding|equity) (in|of)\b.{0,60}(limited|ltd|company|bank|subsidiar)|\b(ipo|listing|listed|divest\w*|disinvest\w*|stake sale)\b",
        r"group|stake|holding", r"subsidiar|associate|joint venture|group"),
    "mergers and restructuring": t("business_strategy", r"amalgamat\w+|merge[rd]\b|\bacqui(red|sition|re)\b.{0,60}(stake|compan|bank|limited|business|portfolio|shares|%|per cent)|scheme of arrangement|slump sale|delisting|de-?merge\w*|integration of the", r"scheme|transfer|appointed date", r"amalgamation|merger|acquisition|scheme of arrangement"),
    # ---- risk
    "asset quality and provisions": t("risk_management",
        r"\b[gn]?npas?\b|non[- ]performing|slippages?|fresh (additions|slippage)|provision(ing|s)? coverage|\bpcr\b|write[- ]?offs?|written[- ]off|credit costs?|(contingency|floating|standard asset|additional|aggregate|prudent) provisions?|restructur(ed|ing)|special mention|\bsma\b|delinquen\w+|(asset|portfolio|credit) quality|recovery (efforts?|rate)|recover(y|ies) (from|of|in|and upgrad)|stressed (assets?|loans?)|\bnclt\b|\bibc\b|insolvency|sarfaesi|asset reconstruction|\barcs?\b|overdue",
        r"provisions?|recover\w+|default|stress", r"asset quality|non-?performing|\bnpas?\b|provision|stressed|recover|restructur"),
    "credit risk management": t("risk_management",
        r"credit risk|pre-?sanction|post-?sanction|credit (process|policy|policies|appraisal|underwriting|monitoring|approval|filter|assessment|decision|bureau|exposure)|underwriting|concentration risk|(single|group) borrower|exposure (limit|norm|ceiling|to)|(internal|borrower) rating|early warning|collateral|counterpart(y|ies)|risk appetite|country risk|sector\w* (limit|exposure|concentration)",
        r"exposures?|borrowers?|rating|limits?", r"credit risk|exposure|concentration|underwriting"),
    "market and interest rate risk": t("risk_management", r"market risk|interest rate risk|\birrbb\b|value[- ]at[- ]risk|\bvar\b|(duration|repricing|earnings at risk)|economic value of equity|(repo|external benchmark|floating|policy|mclr)[- ](linked|rate)|\beblr\b|\bmclr\b|foreign (exchange|currency) (risk|exposure)|stress test\w*|hedg(e|ing)", r"interest rates?|volatility|derivatives?|sensitivity", r"market risk|interest rate risk|irrbb|derivative|hedging|foreign exchange risk"),
    "liquidity risk": t("risk_management", r"liquidity|\blcr\b|\bnsfr\b|asset[- ]liability|\balco\b|\balm\b|contingency funding|\bhqla\b|maturity (mismatch|profile)", r"maturit\w+|funding|outflows?", r"liquidity|asset.{0,3}liability|\balm\b|lcr|nsfr"),
    "operational risk and fraud": t("risk_management", r"operational risk|\bfrauds?\b|fraudulent|(anti[- ])?money laundering|\baml\b|\bkyc\b|\bcft\b|business continuity|disaster recovery|operational resilience|outsourc\w+|third[- ]party risk|vendor risk|\brcsa\b|key risk indicators|mule accounts?|loss events?|transaction monitoring|conduct risk", r"incidents?|controls?|resilience", r"operational risk|fraud|business continuity|money laundering|kyc|outsourcing"),
    "cyber security and data privacy": t("risk_management", r"cyber[- ]?\w*|information security|data (privacy|protection|breach|leak|loss)|security operations cent|\bsoc\b|phishing|spoofing|malware|vulnerabilit\w+|penetration test|ransomware|iso ?(/iec )?27001|zero[- ]trust|multi-?factor|red team", r"security|threats?|privacy|attacks?", r"cyber|information security|data (privacy|protection|security)"),
    "climate and environmental risk": t("risk_management", r"climate[- ](risk|related|change|scenario|stress)|physical risk|transition risk|environmental (and|&) social (risk|due|manag)|\besms\b|esg risk|\btcfd\b", r"climate|environmental", r"climate risk|environmental risk"),
    "risk governance": t("risk_management", r"risk management (committee|framework|policy|function|department|structure|architecture|practices)|enterprise[- ]wide risk|chief risk officer|\bicaap\b|risk (culture|governance|appetite|tolerance)|three lines|integrated risk|model risk|reputation(al)? risk|risk[- ]based supervision|internal capital adequacy|group risk", r"risks?|oversight|framework", r"risk (management|governance|framework|overview)|icaap|group risk"),
    # ---- governance and regulation
    "irregularities and investigations": t("governance_regulatory",
        r"discrepanc(y|ies)\b(?!.{0,30}(note|remit|currency chest))|\birregularit(y|ies)|forensic|\blapses\b|root causes?|mis-?classif\w+|misstate(d|ment)|mis-?reporting|override of (key |internal )*controls|(management|control)s? override|prior[- ]period (error|item|adjust)|restate(d|ment)|fix(ing)? accountability|(internal|independent|external|comprehensive|regulatory|police) (investigation|probe)s?|investigation (report|by|into|indicated|revealed)|misappropriat\w+|material weakness|control (gaps?|weakness|failure|deficienc)\w*|misconduct",
        r"investigations?|errors?|accountability|remedia\w+", r"irregularit|investigation|discrepanc|emphasis of matter|lapses"),
    "penalties and enforcement": t("governance_regulatory", r"penalt(y|ies)|(monetary|fine of|fines? (imposed|levied))|strictures?|show[- ]cause|supervisory (action|order)|adjudicat\w+|cautionary|(warning|administrative) letter|enforcement (action|directorate)|settlement (order|application)|contravention|non-?compliance with", r"imposed|violation|order", r"penalt|strictures|enforcement|regulatory action"),
    "regulatory change and compliance": t("governance_regulatory",
        r"(rbi|reserve bank|sebi|irdai?|regulator\w*|government)\b.{0,80}(circular|guidelines?|directions?|framework|norms?|approv\w+|permitted|mandat\w+|issued|notified|revised|inspection)|(circular|guidelines?|directions?|norms|approval) (of|from|by|issued by|dated)\b.{0,30}(rbi|reserve bank|sebi|government)|(expected credit loss|\becl\b|ind[- ]?as\b)|compliance (function|risk|policy|department|culture|programme|framework)|priority sector (lending )?(target|norm|requirement|shortfall|certificates)|\bpslcs?\b|regulatory (change|requirement|approval|framework|development|inspection)|domestic systemically important",
        r"regulat\w+|compliance|guidelines|circular", r"regulat|compliance|priority sector|ind[- ]?as|statutory"),
    "board and leadership": t("governance_regulatory", r"(appoint\w*|re-?appoint\w*|resign\w*|retire[ds]?|cease[ds]? to be|superannuat\w*|nominat\w+|elevated|demise)\b.{0,90}\b(directors?|chairman|chairperson|managing director|\bceo\b|chief \w+ officer|company secretary|key managerial)|\b(directors?|chairman|managing director|chief \w+ officer|key managerial)\b.{0,90}\b(appoint|re-?appoint|resign|retire|ceased|superannuat|tenure|term of office)|board (comprises|consists|of directors (comprises|consists))|succession planning|composition of the board|board (evaluation|diversity)|women directors?|independent directors",
        r"board|directors?|tenure", r"board|directors|key managerial|leadership|succession"),
    "board committees and controls": t("governance_regulatory", r"audit committee|(committee|board)\b(?![- ]?approved).{0,50}\b(reviews?|reviewed|oversees?|constituted|approved|monitors?|met)\b|internal (audit|financial controls?|controls?)|concurrent audit|code of conduct|whistle ?-?blower|vigil mechanism|insider trading|price[- ]sensitive|code of (practices|fair disclosure)|related party transactions?|conflicts? of interest",
        r"committee|audit|policy|controls?", r"committee|internal (audit|control)|whistle|vigil|related party|code of conduct"),
    "audit matters and litigation": t("governance_regulatory", r"key audit matter|emphasis of matter|(qualified|modified|unmodified|unqualified) opinion|qualification|(statutory )?auditors?\b.{0,60}\b(reported|report(s)? (any|no)|appoint|observation|adverse)|litigation|legal proceedings|contingent liabilit(y|ies)|class action|suits? filed|disputed|tax demands?|high court|supreme court|divergence", r"auditors?|court|tribunal|claims", r"key audit|auditor|litigation|legal|contingent|divergence"),
    "remuneration": t("governance_regulatory", r"remuneration (policy|structure|paid|of)|variable pay|claw-?back|malus|(stock|share)[- ]?(linked|based|options?)|\besops?\b|compensation (policy|structure|practices)|pay revision|wage (settlement|revision)|performance (linked|bonus)", r"remuneration|compensation|pay", r"remuneration|compensation|esop|stock option"),
    # ---- people, customers, environment
    "customers and service": t("esg_people", r"complaints?|grievance\w*|ombudsman|customer (service|experience|satisfaction|centric\w*|base|acquisition|engagement|support|protection)|net promoter|call cent(re|er)|contact cent(re|er)|turnaround time|\d[\d,.]* ?(million|lakh|crore|mn|cr)?\+?\b.{0,30}\bcustomers|salary accounts?|service quality|customer awareness", r"customers?|service|feedback", r"customer|grievance|complaint|service quality"),
    "employees": t("esg_people", r"\bemployees?\b.{0,60}\b(train|attrition|hired|recruit|total|strength|women|engag|benefit|well-?being|learning|diversity|across)|attrition|recruit(ed|ment|ing)|talent|workforce|training (programme|program|hours|man-?days)|e-?learning|diversity|women (employees|in|represent)|gender|human rights|employee (engagement|wellness|well-?being|benefits|strength|count)|human (resources?|capital)|upskill\w*|sexual harassment|\bposh\b|industrial relations",
        r"employees?|staff|training|learning", r"human|people|employee|talent|training|learning|diversity|recruitment"),
    "corporate social responsibility": t("esg_people", r"\bcsr\b|corporate social responsibility|(contributed|donat(ed|ion)).{0,60}\b(fund|foundation|relief|hospital|school|villages?)|(foundation|beneficiar(y|ies)|villages?|scholarships?|livelihoods?|skill (development|training)|health ?care|hospitals?|schools?|water conservation|education)\b.{0,100}(crore|lakh|million|support|benefit|project|program|contribut|rural|initiative)", r"community|social|project|beneficiaries|support(ed|ing)", r"csr|corporate social|community|foundation|philanthrop|rural development|education|health ?care|livelihood"),
    "environment and green finance": t("esg_people", r"\bghg\b|greenhouse|emissions?\b|carbon|net[- ]zero|renewable|solar|green (finance|financing|bonds?|deposits?|loans?|building|energy|power|portfolio|car)|sustainab(le|ility)[- ](financ\w+|bonds?|linked|loans?)|energy (consumption|efficien\w+|conservation|intensity)|waste|electric vehicles?|\bevs?\b|water (consumption|usage|recycl)|scope [123]|plant(ed|ing|ation).{0,30}(trees|saplings)|paperless|\besg\b", r"environment\w*|sustainab\w+|energy|green", r"environment|sustainab|green|carbon|emission|energy|waste|water|\besg\b"),
    "financial inclusion": t("esg_people", r"financial (inclusion|literacy)|jan dhan|\bpmjdy\b|\bapy\b|atal pension|pmjjby|pmsby|pm svanidhi|svanidhi|unbanked|under-?(banked|served)|basic savings|social security scheme|lead bank|direct benefit|\brsetis?\b|financial awareness", r"inclusion|literacy|inclusive|schemes?", r"financial (inclusion|literacy)|government (business|schemes)|social security"),
    "awards and recognition": t("esg_people", r"\bawards?\b|awarded|recogni[sz]ed as (the|an?|one|(?-i:[A-Z]))|accolades?|adjudged|ranked|\bwinner\b|conferred", r"recognition|best", r"award|recognition|accolade"),
    # ---- future
    "outlook and guidance": t("future_outlook", r"\b(outlook|guidance|going forward|way forward|looking ahead|road ?ahead|in the (coming|years ahead)|over the next|in the near (term|future)|medium[- ]term|long[- ]term (strategy|goal|target|growth)|vision (20\d\d|for)|aspir\w+)\b|\b(we|bank|management)\b.{0,30}\b(expects?|anticipates?|targets?|aims?|plans?|intends?|envisages?|proposes?|will (continue|focus|strive|remain|leverage|invest|expand|launch|open))\b|\bby (fy ?|fiscal )?20[2-9]\d\b",
        r"future|expects?|target|opportunit\w+|priorit\w+", r"outlook|way forward|looking ahead|future|road ahead|guidance|priorities"),
    # ---- economy: not about the bank, kept apart
    "economy and banking sector": t("economy_and_market", r"\bgdp\b|\bcpi\b|inflation|monetary policy|\bmpc\b|fiscal deficit|current account deficit|(global|indian|world|domestic|india['’]s) (economy|economic|growth|trade)|(economic|industrial|manufacturing|agricultural) (growth|activity|output|production)|geopolitical|tariffs?|\bimf\b|(banking|financial) (sector|system|industry)\b|\bscbs?\b|scheduled commercial banks|repo rate|crude|monsoon|rupee (depreciat|appreciat|stab)|foreign exchange reserves|private consumption|capital expenditure by|union budget|system (credit|deposit|liquidity)",
        r"economy|economic|global|sector|demand", r"econom|macro|industry|global|banking (sector|industry|environment)"),
}

# ------------------------------------------------------------------ whom a sentence is about
ABOUT_BANK = r"\b(the|your|our|this) (bank|group|company|board|management|entity)\b(?!['’]?s? (of (india|england|japan)))|(?-i:\b(?:[Ww]e|[Oo]ur|us|Us)\b)|\bbank['’]s\b|\b(the )?central board\b"
# a sentence about a person (used only under the profiles of directors)
PERSON = r"\b(?:Mr|Mrs|Ms|Dr|Shri|Smt|CA|Prof|He|She|he|she|his|her)\b"
# economy: one of these words, and none of the words above
ABOUT_ECONOMY = r"\bgdp\b|\bcpi\b|inflation|monetary policy|\bmpc\b|(global|indian|world|domestic|india['’]s|advanced|emerging) (econom|growth|trade|markets?)|\bimf\b|world bank|geopolitic|\bscbs?\b|scheduled commercial banks|(banking|financial) (sector|system|industry)|repo rate|crude|monsoon|fiscal deficit|tariff|union budget|central banks?|rupee|\bus (fed|treasury)|\bdxy\b|dollar index|federal reserve|(industrial|manufacturing|services|agricultur\w+) (sector|growth|activity|output|production)|system liquidity|indian (banking|financial)"
# names of other companies: "X Limited", "X Ltd", "X Private Limited"; a bank or an agency for ratings is not the subject because of its name alone
COMPANY = r"\b(?:[A-Z][\w&.’'-]*|of|and|&)(?: (?:[A-Z(][\w&.’')-]*|of|and|for|&)){0,8} (?:Limited|Ltd|LLP|Inc|Plc|PLC|Corporation)\b\.?"

# the bank's own name followed by a country is a foreign subsidiary ("X Bank Canada")
COUNTRIES = r"Canada|UK|USA|US|California|America|Mauritius|Indonesia|Nepal|Bhutan|Botswana|Kenya|Uganda|Tanzania|Ghana|Guyana|Zambia|Fiji|New Zealand|Australia|Malaysia|Singapore|Hong Kong|China|Japan|Korea|Thailand|Vietnam|Philippines|Taiwan|Sri Lanka|Bangladesh|Oman|Bahrain|Germany|France|Eurasia|Russia|Turkey|T[üu]rkiye|Egypt|Nigeria|South Africa|Brazil|Mexico"

# ------------------------------------------------------------------ sentences that are no information
FILTERS = [
    ("meeting or voting procedure", r"\b(members?|shareholders?)\b.{0,60}\b(requested|may (cast|note|send|contact|attend)|who (have|has|wish)|are entitled|holding shares|desirous|can (cast|vote|access|join))|e-?voting|\b(ordinary|special) resolution|resolved that|\bproxy\b|cut-?off date|scrutini[sz]er|book closure|\bagm\b.{0,40}\b(notice|venue|held through|vc)\b|registrar (and|&) (share )?transfer|explanatory statement|\bitem no|\bfolio\b"),
    ("standard wording of an audit report", r"we (have|also|conducted|believe|communicate|identified|further report|report that)\b.{0,60}\b(audit|audited|opinion|evidence|disclosures|misstatement)|\bour (audit|opinion|responsibilit\w+|examination|objectives are)\b|material misstatement|true and fair view|going concern basis|limited assurance|assurance (engagement|procedures)|identified sustainability (indicators|information)|professional (judg|skeptic|sceptic)|those charged with governance|standards on auditing|\bicai\b|\budin\b|chartered accountants?\b|\btest check|in our opinion"
                                            r"|\b(on a (sample|test) basis|recomputed|walk-?through|audit procedures?|(tested|evaluated|verified|assessed) (the|management|and|on)\b.{0,40}\b(design|operating|controls|appropriateness|adequacy|accuracy|date))"),
    ("form text", r"^\W*(\(?[a-z\d]{1,3}[.)]\s*)*(describe|briefly|provide|specify|disclose|indicate|whether|state (the|whether)|mention|details? (of|on|regarding)|particulars|statement by|names? (of|and)|list of|with respect to the|in case (of|the)|if (yes|no|there|the)|has (the|any)|is the|are (the|there)|do(es)? the|of the above|\(?y(es)?/no?|amount (spent|transferred|of|required|available)|surplus arising|number of|no\. of|percentage of|% (of|increase)|of (\(?\w+\)?, )|less\b|add\b|total\b(?=.{0,80}(\(|$))|all exposures|exposures? to|advances (for|to)|loans sanctioned|direct investment|notional principal|mark-to-market value|average (number|value)|value of|opening|closing)\b(?!.{5,}\b(is|are|was|were|has|have|had|will|stood|increased|decreased|grew|declined|rose)\b)"),
    ("introduces a table", r"\b(following|above|below|accompanying) (tables?|charts?|graphs?|figures?|chart|statement) \w+|\b(shown|given|set out|provided|presented|detailed|listed|mentioned) (in the (table|chart|statement|following)|below|hereunder|as under)|\bas (under|below|follows)\W*$|tables? (below|sets? (forth|out))"),
    ("accounting wording", r"\b(is|are|was|were|has been|have been) (recogni[sz]ed(?! (as|by|for|with) (the|a|an|one|its|india\w*|(?-i:\W?[A-Z])))|amorti[sz]ed|depreciated|stated at|carried at|measured|accounted( for)?|classified as|capitali[sz]ed|debited|credited|charged to|valued at|derecogni[sz]ed|translated|disclosed (in|under|as)|presented (in|under|at|net|as)|computed|netted|reckoned|accrued)|straight[- ]line|accounting standard|\b(?-i:AS)[- ]?\d{1,2}\b|weighted average number|carrying (amount|value|cost)|actuarial|(profit and loss|revenue) account (as|on|in|over|when)|in accordance with (the )?(generally|accounting|companies \(acc)|deferred tax|for the purpose of disclosure|no provision or disclosure|previous year['’]?s? figures|regrouped|figures (in|within) (brackets|parenthes)|not applicable|nil\b.{0,20}\(previous year|rounded off|amortisation"),
    ("profile of a person", r"^\W*(he|she) (is|was|has|had|holds?|joined|started|began|worked|served|also|completed|graduated|brings)|\b(his|her) (career|experience|tenure (with|at|as)|qualification|expertise|current|last|previous|professional)|(years|decades) of experience|\bb\.? ?(com|sc|tech)\b|\bm\.? ?(com|sc|tech|b\.?a)\b|(bachelor|master|post-?graduate|graduate|degree|diploma|alumn\w+|fellow) (of|in|from|member)|chartered accountant|directorships?|relationship between directors|other listed (entit|compan)"),
    ("contact, address or link", r"https?://|www\.|@\w+\.|\btel(ephone)?\b ?:|\bphone\b ?(no|:)|pin ?(code)? ?:?\s*\d{6}|\be-?mail\b ?(:|id|address)|registered office|corporate identity number|\bcin\b|scan (the|this)|\bclick\b|available on (the|our) (bank['’]s )?website|on the (bank['’]s )?website|web-?link|hosted on"),
    ("definition or reference", r"^\W*(source|definitions?|refer|please|kindly|for (more|further|additional) (details|information)|details? (of|are|is) .{0,40}(given|provided|in)|see|the (above|following|figures|table|details)|as (mentioned|stated|defined|explained)|this (section|report|chapter|table))\b|\bshall (mean|be deemed)|has the meaning|\b(is|are) (calculated|computed|defined|arrived at) (by|as)\b|forms? (an integral )?part of (this|the) (annual )?report|(is|are|been) (given|provided|furnished|annexed|enclosed|included separately|detailed) (in|at|below|as|under|herein)|(is|are) (covered|disclosed|elucidated|elaborated) in (the|various)|page (no\.?|number)|\bannexure\b|forward-looking statements?|safe harbou?r"),
    ("greeting or thanks", r"\b(thank|gratitude|sincere|sincerely|grateful|appreciat(e|ion) (to|for|the|of)|place on record|dear (shareholders|stakeholders)|warm regards|heartfelt|privilege|pleased to (present|share|submit))\b"),
    ("legal statement of duties", r"\b(terms of reference|the (role|functions|responsibilities) of the (committee|board|director)|(committee|directors?|board|company|bank) (shall|must)|quorum)\b"),
    ("legal reference", r"\b(pursuant to|in terms of (section|regulation|the provisions)|provisions of (the )?(section|companies act|regulation)|read with|rules, \d{4}|regulations?, \d{4})\b"),
]
# a sentence with one of these facts is dropped only by the filters for meetings, audit reports, form text and greetings
KEEP_ANYWAY = r"penalt|discrepanc(y|ies)\b|irregularit|forensic|override of|fix(ing)? accountability|misappropriat|\bfines? (of|imposed|levied)|(levied|imposed) (a |an )?(\w+ )?fine|(administrative|cautionary) (warning|letter)|\bfrauds?\b.{0,80}(crore|lakh|number|cases)|divergence|amalgamat|merger|dividend of|raised|allotted|appointed as|resigned|ceased to|retired from|elevated as|designated (him |her )?as|exceptional|key audit matter|emphasis of matter|change in accounting policy|transition(ed|al)? (impact|gain|loss|to|adjust)|wholly[- ]owned subsidiary (of|with effect|w\.e\.f)"
STRICT = ("meeting or voting procedure", "standard wording of an audit report", "form text", "introduces a table", "greeting or thanks", "profile of a person")
# a legal reference is dropped only if the sentence reports no change

# promotion without a fact: rejected if the sentence has none of the FACTS
PROMOTION = r"\b(committed to|commitment|excellence|world[- ]class|best[- ]in[- ]class|delight\w*|passion\w*|trusted|proud\w*|empower\w*|inspir\w+|strive\w*|endeavou?r\w*|holistic|vibrant|unwavering|steadfast|cornerstone|testament|dream\w*|believes?|philosophy|ethos|culture of|dedicated to|transformative|value creation)\b"
NUMBER = r"(₹|`|\brs\.?|\binr|us ?\$|usd|\$) ?\d|\d[\d,.]* ?(%|per ?cent|bps|basis points|crores?|lakhs?|lacs?|million|billion|trillion|mn\b|bn\b|times\b|x\b)|\b\d{1,3}(,\d{2,3})+\b|\b\d{2,}\+?\s+[a-z]{3,}"
DATE = r"\b(january|february|march|april|may|june|july|august|september|october|november|december) \d{1,2}|\b\d{1,2}(st|nd|rd|th)? (january|february|march|april|may|june|july|august|september|october|november|december)|\b(fy|fiscal|financial year|f\.y\.) ?'?\d{2,4}"
CHANGE = r"\b(increas\w+|decreas\w+|declin\w+|grew|growth|rose|fell|improv\w+|reduc\w+|expand\w+|launch\w+|introduc\w+|roll(ed|ing) out|open(ed|ing)|clos(ed|ure)|acquir\w+|merg\w+|raised|issued|appoint\w+|resign\w+|retir\w+|impos\w+|approv\w+|complet\w+|implement\w+|deploy\w+|upgrad\w+|migrat\w+|adopt\w+|establish\w+|set up|constitut\w+|sign(ed|ing)|partner\w+|tied up|achiev\w+|cross\w+|sanction\w+|disburs\w+|develop\w+|strengthen\w+|discontinu\w+|sold|divest\w+|invest(ed|ing)|integrat\w+|automat\w+|centrali[sz]\w+|digiti[sz]\w+|enhanc\w+|onboard\w+)\b"
RISK_WORDS = r"\b(risks?|exposed to|vulnerab\w+|challenges?|headwinds?|uncertaint\w+|adverse(ly)?|threats?|volatil\w+|pressure|slowdown|stress|deteriorat\w+|concerns?)\b"

# ------------------------------------------------------------------ status, first match counts
STATUS = [
    ("planned", r"\b(will|plans? to|planning to|intends? to|proposes? to|proposed to|(?<!the )(?<!an )aims? to|aiming to|targets? (to|of|a)|targeting|expects? to|expected to|is set to|are set to|to be (launched|rolled out|implemented|opened|completed|introduced)|envisages?|on track to|in the pipeline|aspires? to|looking to|seeks? to)\b|\bby (fy ?|fiscal |the year )?20(2[6-9]|[3-9]\d)\b"),
    ("risk", r"\b(may|might|could|can)\b.{0,60}\b(adverse\w*|impact|affect|result in|lead to|loss(es)?|impair|default|disrupt\w*|pressure)\b|\b(exposed to|susceptible|vulnerable to|subject to .{0,30}risks?|headwinds?|downside risks?|key (risks?|challenges?)|(remains?|poses?|posing) an? (risk|challenge|threat)|uncertaint(y|ies))\b"),
    ("opportunity", r"\b(opportunit(y|ies)|tailwinds?|potential (for|to)|well[- ](positioned|placed)|poised to|headroom)\b"),
    ("completed", r"\b(has|have|had) (been |also |further |successfully |already |since |now )?\w+(ed|en|un|wn|ilt|old|ade|et|ut|aid|eld|own)\b|\b(was|were)\b|\b(during (the year|fy|fiscal|the financial year)|in fy ?\d{2,4})\b.{0,80}\w+ed\b|^\W*(awarded|recogni[sz]ed|ranked|winner|won)\b"),
]
# otherwise the first verb decides: past -> completed, present -> ongoing
PAST_VERBS = r"(?<![-‑])\b(launched|commissioned|integrated|collaborated|celebrated|surpassed|exceeded|witnessed|registered|saw|resolved|recovered|secured|garnered|clocked|closed|merged|retired|assumed|demitted|financed|granted|automated|migrated|transformed|revamped|digitised|digitized|deepened|extended|scaled|maintained|delivered|created|obtained|undertook|undertaken|commenced|initiated|started|joined|introduced|opened|completed|increased|decreased|declined|grew|rose|fell|stood|improved|reduced|expanded|raised|issued|appointed|resigned|imposed|approved|implemented|crossed|achieved|sanctioned|disbursed|added|acquired|partnered|signed|conducted|organised|organized|received|recorded|reported|registered|contributed|planted|trained|awarded|won|attended|met|visited|participated|audited|inspected|processed|installed|inaugurated|engaged|invested|repaid|redeemed|reviewed|revised|renamed|paid|became|began|led|held|made|took|sold|set up|rolled out|tied up|reached|remained|continued|strengthened|enhanced|upgraded|developed|generated|supported|provided|served|earned|deployed|onboarded|established|adopted|hired|recruited|recommended|declared|covered|facilitated|enabled)\b"
# mined from "the Bank ...", "which ..." in the reports of SBI, ICICI and HDFC and completed; used only to tell a statement from a bare label
PRESENT_VERBS = """accelerate accept accrue advise attract contain deliberate exclude focus focusse foster signal underscore achieve acknowledge acquire act address adhere administer adopt align allow amount appear apply approve arise articulate assess automate
avail bear become benefit bring build buy calculate capture carry cater change classify combine communicate complement complete comply comprise
conduct conform consider consist consolidate constitute continue contribute coordinate cover create cultivate cut deal define delegate deliver
demonstrate depend deploy design determine develop display distribute drive earn emphasise empower enable encompass encourage endeavour endeavor
engage enhance ensure entail enter establish estimate evaluate exceed execute exist expand extend face facilitate follow form foster function gauge
generate give go govern grant guide handle harness have help highlight hold host identify implement improve include incorporate increase indicate
initiate integrate interpret invest involve issue keep lay lead leverage maintain make manage mandate mark measure meet monitor need observe occupy
offer operate organise outline oversee own participate partner pay perform permit place play position possess prepare prescribe present prevent
prioritise process procure promote protect provide publish pursue raise range rank receive recognise recommend record recruit reduce reflect reinforce
relate rely remain represent require respond result retain review reward run safeguard see seek segregate sell serve set showcase signify source stand
start stay streamline strengthen strive submit support take target track train transfer translate undertake underpin undergo uphold use utilise
witness work"""
AUXILIARIES = r"\b(is|are|am|be|being|has|have|does|do|can|cannot|must|shall|would|should|may|might|could)\b"

# ------------------------------------------------------------------ named things
INSTITUTIONS = {
    "Reserve Bank of India": r"\bRBI\b|Reserve Bank of India", "Securities and Exchange Board of India": r"\bSEBI\b|Securities and Exchange Board of India",
    "Insurance Regulatory and Development Authority of India": r"\bIRDAI?\b|Insurance Regulatory and Development Authority", "Government of India": r"\bGovernment of India\b|\bGOI\b|\bGoI\b|Central Government|Union Government",
    "Ministry of Finance": r"Ministry of Finance", "National Company Law Tribunal": r"\bNCLT\b|National Company Law Tribunal", "Competition Commission of India": r"Competition Commission of India|\bCCI\b",
    "National Payments Corporation of India": r"\bNPCI\b|National Payments Corporation", "NABARD": r"\bNABARD\b", "SIDBI": r"\bSIDBI\b", "Banking Ombudsman": r"Banking Ombudsman|Office of the Ombudsman|\bOBOs?\b",
    "Pension Fund Regulatory and Development Authority": r"\bPFRDA\b", "International Monetary Fund": r"\bIMF\b|International Monetary Fund", "World Bank": r"World Bank\b", "Financial Intelligence Unit": r"\bFIU(-IND)?\b|Financial Intelligence Unit",
}
# capitalised words that are no names
NO_NAME = set("""the a an in on at of for to and or our your we it its this that these those during as with by from bank board committee group company management director directors chairman managing chief officer
annual report financial year fiscal crore crores lakh lakhs million billion march april may june july august september october november december january february monday number total net gross table note india indian
section act regulations rules schedule annexure page point key other all new also further while however through under over into both each they their there he she his her mr mrs ms dr shri smt no not yes policy department""".split())

# an award is a fact, although its name may sound like promotion
AWARD = r"\bawards?\b|\bawarded\b"

# these name the topic for certain, whatever other words the sentence has
PRIORITY = [
    ("awards and recognition", r"\b(won|awarded|recogni[sz]ed|winner|ranked|adjudged|conferred|honou?red|felicitated)\b.{0,120}\baward|\bawards?\b.{0,60}\b(by|at|from) (the )?(?-i:[A-Z])"),
    ("irregularities and investigations", r"(accounting|alleged|identified|provisioning) discrepanc|override of (key |internal )*controls|forensic|misappropriat|fix(ing)? accountability|prior[- ]period error"),
    ("penalties and enforcement", r"penalt(y|ies)\b.{0,60}\b(imposed|levied|paid)|(imposed|levied)\b.{0,60}\b(penalt|fine)"),
]
# under "key audit matters": what the auditor did
AUDITOR_WORK = r"^\W*(\w+ly )?(tested|obtained|verified|evaluated|assessed|reassessed|reviewed|understood|performed|inspected|checked|examined|perused|considered|read|traced|compared|ascertained|involved|engaged|enquired|discussed|based on|basis perusal)\b|audit (procedures?|risks?|report|evidence|approach)|\bkey audit matters? (was|were|is|are)\b"
# words in front of a company name that make it a body or a document, not the company
NOT_A_COMPANY = r"(?i)^(On|Through|Annual|Policy|Board|Directors?|Promoter|Members?|Shareholders?|Auditors?|Committee|Statements?|Reports?|Schedules?|Annexure|Certificate|Subsidiary|Name|Other|Assets?|Liabilities|Employees?|Shares?)\b.*\b(?:of|to|on) "

# a line or heading that is only a figure with its unit ("₹10 Lakh", "4,000+", "24.8 lakh"): the big number of a card, read together with its text
FIGURE_LINE = r"^\W*(?:~|>|<|over|more than|nearly|around|about|crossed)?\s*(?:(?:₹|rs\.?|inr|us ?\$|usd|\$)\s*\d[\d,.]*\s*(?:lakhs?|crores?|cr\.?|million|billion|trillion|mn|bn|thousand)?(?: (?:lakh )?crores?)?|\d[\d,.]*\s*(?:%|per ?cent|x|times|bps|basis points|lakhs?|crores?|cr\.?|million|billion|trillion|mn|bn|thousand)(?: crores?)?|\d{1,3}(?:,\d{2,3})+|\d[\d,.]*(?=\+))\s*\+?\W*$"
REPEATED_LINE = 5       # a line printed this often is a page header or footer