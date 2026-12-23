"""
All manual definitions of the quantitative extraction V2 (metric names, row labels, ranges, source order).

Nothing here is specific to one bank or year or contains a value: a rule only says how a metric's row is worded and in
which kind of table it may be read. The wording follows the formats the Reserve Bank of India prescribes for the
statements and notes of every bank, in the present form and in the one used before 2021, plus common variants and the
main terms of international statements. Labels are regular expressions tested on the normalised row label: lower case,
no punctuation, no numbering ("III", "A. (i)"), no "(refer note 18.42)" or "(I - II)", "&" as "and", "Tier I" as "tier 1".
If a rule has several labels, the first that is found wins. A label that starts with "> " is tested on the last sub-heading
and the row label together.

where   pl | bs | cf   only the primary statement of that kind (more than one can be given)
        npa            only the "classification of advances" table (sub-heading and column are checked too)
        dep            only the deposits schedule
        adv            only the advances schedule
        cap            only the regulatory capital table
        any            every table
kind    amount (crore) | ratio (percent) | per_share (rupees) | count

GROUPS (below) puts related fields together: group > metric > field. A field keeps its own name because two fields of
one metric are different measurements (gross NPA as an amount and as a ratio), and adding them up would be wrong.
"""

UNIT_TO_CRORE = {"thousand": 1e-4, "lakh": 1e-2, "million": 0.1, "crore": 1.0, "billion": 100.0, "trillion": 1e5}


def r(where, kind, *labels, rng=None, exclude=None, also=None, full=None, about=None, definition=""):
    """also: a label that may be read from a multi-year highlights table (five or more years). It confirms the statement
    value, and supplies the year before the first one, which growth rates and averages need.
    full: a pattern for sub-heading + label together, accepted in any dated table (older note formats).
    about: the heading over the table must not say this (complaints of shareholders are not complaints of customers)."""
    return {"where": (where,) if isinstance(where, str) else where, "kind": kind, "labels": labels, "range": rng, "exclude": exclude, "also": also, "full": full, "about": about, "definition": definition}


# headings of tables that count complaints of owners of the bank, not of customers
NOT_CUSTOMERS = r"share ?holders?|investors?"

METRICS = {
    # ---- profit and loss account
    "interest_earned":    r("pl", "amount", r"interest earned", r"(total )?interest( and similar| and dividend| and discount)? income"),
    "interest_expended":  r("pl", "amount", r"interest expended", r"(total )?interest( and similar)? (expenses?|paid|charges|payable)"),
    "net_interest_income": r("pl", "amount", r"net interest( and similar)? income", also=r"net interest income( in crore)?"),
    "other_income":       r("pl", "amount", r"(total )?non interest income", r"(total )?other income"),
    "operating_expenses": r("pl", "amount", r"(total )?operating (expenses?|costs?|expenditure)", r"(total )?non interest expenses?", r"total (expenses|costs)"),
    "provisions":         r("pl", "amount", r"provisions and contingencies( net)?",
                            definition="provisions and contingencies as printed in the profit and loss account; INCLUDES tax"),
    "net_profit":         r("pl", "amount",
                            r"(consolidated )?(net )?profit( loss)?( for the year)? attributable to (the )?(group|(equity |ordinary )?(share|stock)?(holders|owners)( of the (parent|bank|company|group))?|bank|parent)",
                            r"net profit for the group", r"> .*attributable to (the )?(equity |ordinary |common )?(shareholders|stockholders|owners|equity holders|parent)( of the .*)?( \1.*)?",
                            r"(consolidated )?net profit( loss)?( after tax(ation)?)? for the (year|period)( after tax(ation)?)?",
                            r"(net )?profit( loss)? (for the (year|period)|after tax(ation)?)", r"net (profit|income)( loss)?",
                            exclude=r"before|minority|associates|brought|comprehensive|per ", also=r"net profit( in crore)?|profit after tax",
                            definition="profit after tax; for the consolidated basis, the part attributable to the group"),
    "net_profit_before_minority": r("pl", "amount", r"(consolidated )?(net )?profit( loss)? for the year before (deducting )?(minority|non controlling).*",
                            definition="consolidated profit after associates, before minority interest"),
    "net_profit_before_associates_and_minority": r("pl", "amount",
                            r"(consolidated )?(net )?profit( loss)? for the year before (adjustment for )?share (in|of) .*",
                            definition="consolidated profit before the share of associates and before minority interest"),
    "eps_basic":          r("pl", "per_share", r"basic( eps| in|( and diluted)?( earnings per (equity |ordinary )?share)?)?( rs| rupees)?",
                            r"earnings per (equity |ordinary )?share basic( and diluted)?", rng=(-5000, 5000), also=r"(basic )?earnings per share( basic)?"),
    "eps_diluted":        r("pl", "per_share", r"diluted( eps| in|( earnings per (equity |ordinary )?share)?)?( rs| rupees)?",
                            r"earnings per (equity |ordinary )?share diluted", rng=(-5000, 5000)),

    # ---- balance sheet
    "capital":          r("bs", "amount", r"(share |equity |equity share |paid up )?capital"),
    "reserves_surplus": r("bs", "amount", r"reserves and surplus|reserves surplus|reserves"),
    "net_worth":        r("bs", "amount", r"total (shareholders |stockholders |share holders |owners )?(equity|funds)"),
    "deposits":         r("bs", "amount", r"(total )?deposits", r"(total )?(customers? (deposits|accounts|balances)|deposits (and balances )?(from|of|by) (non bank )?customers|due to (non bank )?customers|amounts? (due|owed) to customers)",
                          also=r"(total )?deposits( in crore)?"),
    "borrowings":       r("bs", "amount", r"(total )?borrowings"),
    "investments":      r("bs", "amount", r"(total )?investments"),
    "advances":         r("bs", "amount", r"(net |total )?advances( net)?", r"(net )?loans and advances( to customers)?( net)?",
                          r"(net |total )?loans( and leases| and financing)?( to customers| and advances)?( net.*)?|(net )?loans and bills receivable", also=r"((net|total) )?advances( in crore)?|loans"),
    "total_assets":     r("bs", "amount", r"total assets", r"total", also=r"total assets|total in crore|working funds",
                          full=r"assets total( in crore)?"),

    # ---- cash flow statement
    "profit_before_tax":    r(("cf", "pl"), "amount", r"(consolidated )?(net )?(profit|income|earnings)( loss)?( for the year)? before (income |provision for )?tax(es|ation)?.*",
                              definition="from the cash flow statement; for the consolidated basis, after associates and minority interest"),
    "cash_from_operations": r("cf", "amount", r"net cash.* operating activities.*"),
    "cash_from_investing":  r("cf", "amount", r"net cash.* investing activities.*"),
    "cash_from_financing":  r("cf", "amount", r"net cash.* financing activities.*"),

    # ---- asset quality
    "gross_npa_amount":    r("npa", "amount", r"(closing|opening) balance.*", also=r"gross npas?",
                             full=r"movement (of|in) (gross npas?|npas? gross|gross non performing (assets|advances))( during the year)? closing balance.*",
                             definition="gross non-performing advances (table 'classification of advances'); text that includes other customer assets gives a higher figure"),
    "net_npa_amount":      r("npa", "amount", r"(closing|opening) balance.*", also=r"net npas?",
                             full=r"movement (of|in) (net npas?|npas? net|net non performing (assets|advances))( during the year)? closing balance.*",
                             definition="net non-performing advances (table 'classification of advances')"),
    "gross_npa_additions": r("npa", "amount", r"(add )?(additions|fresh npas)( during the year)?.*",
                             full=r"movement (of|in) (gross npas?|npas? gross|gross non performing (assets|advances))( during the year)? additions.*",
                             definition="additions to gross non-performing advances during the year"),
    "gross_npa_ratio": r("any", "ratio", r"(percentage of )?gross (npas?|non performing (assets|advances|loans))( ratio)?( (to|as a percentage of|as percentage of) gross (advances|loans))?", rng=(0, 60)),
    "net_npa_ratio":   r("any", "ratio", r"(percentage of )?net (npas?|non performing (assets|advances|loans))( ratio)?( (to|as a percentage of|as percentage of) net (advances|loans))?", rng=(0, 40)),
    "pcr_excl_auca":   r("any", "ratio", r"provision(ing)? coverage ratio( pcr)?( npa provisions? (to )?gross npas?)?( (excluding|without|excl).*)?", rng=(5, 100),
                         definition="provision coverage without technically written-off accounts, or as the bank prints it if it gives only one"),
    "pcr_incl_auca":   r("any", "ratio", r"provision(ing)? coverage ratio( pcr)?( for non performing (assets|advances))? (including|with|incl).*", rng=(5, 100),
                         definition="provision coverage including technically written-off accounts"),

    # ---- capital and liquidity
    "crar":  r("any", "ratio", r"(basel (2|3|ii|iii) )?capital to risk weighted assets ratio.*", r"(total )?crar( basel.*| total.*)?", r"total capital ratio.*",
               r"(total |consolidated )*capital adequacy ratio.*", r"> capital adequacy ratios?.* total( capital)?", rng=(-20, 90), exclude=r"tier|cet|minimum|requir"),
    "cet1":  r("any", "ratio", r"(cet 1|common equity tier 1)( cet 1)?( capital)?( adequacy)?( ratio| crar).*", r"> capital( adequacy)? ratios?.* (cet 1|common equity tier 1)( capital)?", r"cet 1",
               rng=(-20, 90), exclude=r"minimum|requir"),
    "tier1": r("any", "ratio", r"tier 1( capital)?( adequacy)?( ratio| crar).*", r"> capital( adequacy)? ratios?.* tier 1( capital)?", rng=(-20, 90),
               exclude=r"common|cet|additional|minimum|requir"),
    "leverage_ratio": r("any", "ratio", r"(basel iii )?leverage ratio.*", rng=(0, 40)),
    "lcr":   r("any", "ratio", r"liquidity coverage ratio.*", rng=(40, 2000), definition="average of the last quarter of the fiscal year"),
    "nsfr":  r("any", "ratio", r"net stable funding ratio.*", rng=(40, 1000), definition="position at the end of the fiscal year"),

    # ---- profitability and shareholder ratios
    "nim": r("any", "ratio", r"net interest margin( nim)?\d?", r"net interest income as a percentage (to|of) working funds", rng=(-2, 20),
             definition="net interest margin as the bank defines it; if it prints none, net interest income to working funds"),
    "roa": r("any", "ratio", r"return on (average |total )?assets( average| roaa?)?\d?( f)?( on net assets basis| based on working funds)?", rng=(-15, 10)),
    "roe": r("any", "ratio", r"return on (average )?(shareholders )?(equity|net ?worth)( ratio| roe)?\d?", rng=(-200, 80)),
    "cost_to_income_reported": r("any", "ratio", r"cost to income( ratio)?\d?", r"cost income ratio", r"expenses to income.*", rng=(10, 200)),
    "dividend_per_share":   r("any", "per_share", r"dividends? per (equity )?share.*", rng=(0, 5000)),
    "book_value_per_share": r("any", "per_share", r"book value per (equity )?share.*", rng=(0.1, 50000)),

    # ---- where income and cost come from (schedules 13, 14 and 16)
    "interest_on_advances":  r("any", "amount", r"interest discount on advances( and)? bills"),
    "income_on_investments": r("any", "amount", r"(income|interest) on investments( including dividend)?"),
    "fee_income":            r("any", "amount", r"commission exchange and brokerage", definition="commission, exchange and brokerage"),
    "profit_on_sale_of_investments": r("any", "amount", r"(net )?profit( loss)? on sale of investments( net)?"),
    "employee_expenses":     r("any", "amount", r"payments? to and provisions? for employees"),
    "interest_on_deposits":  r("any", "amount", r"interest on deposits"),
    "employees": r("any", "count", r"(total )?(number|no) of (permanent )?employees", rng=(50, 5e6), about=r"bonus|remuneration|award|training|options"),
    "atms": r("any", "count", r"(total )?(number|no) of atms?"),
    "credit_deposit_ratio_reported": r("any", "ratio", r"(credit|advances?|loans?|cd)( to)? (deposits? )?ratio( cd)?( global| overall| total)?", r"(domestic )?(credit|advances?|loans?|cd)( to)? (deposits? )?ratio( domestic)?", rng=(10, 250)),
    "casa_ratio_reported": r("any", "ratio", r"(domestic )?casa( ratio| share)?", rng=(2, 95)),
    "slippage_ratio": r("any", "ratio", r"slippage ratio", rng=(0, 40)),
    "credit_cost": r("any", "ratio", r"credit cost( ratio)?", rng=(-5, 30)),
    "branches": r("any", "count", r"(total )?(number|no) of (domestic )?branches"),
    "contingent_liabilities": r("bs", "amount", r"contingent liabilities"),

    # ---- business ratios every bank prints (RBI format)
    "cost_of_deposits": r("any", "ratio", r"cost of deposits( domestic)?", rng=(1, 12), definition="as the bank defines it; some banks print domestic deposits only"),
    "interest_income_to_working_funds": r("any", "ratio", r"interest income (as a percentage )?(to|of) (average )?working funds( [a-f])?", rng=(1, 25)),
    "other_income_to_working_funds":    r("any", "ratio", r"non interest income (as a percentage )?(to|of) (average )?working funds( [a-f])?", rng=(-2, 15)),
    "operating_profit_to_working_funds": r("any", "ratio", r"operating profit (as a percentage )?(to|of) (average )?working funds( ?1 ?3)?( b)?( and)?( f)?", rng=(-10, 15)),
    "business_per_employee": r("any", "amount", r"business( (average )?deposits?( less inter ?bank deposits)? (plus|and) (average )?advances?)? per employee.*",
                               definition="as the bank defines it: year-end balances or yearly averages"),
    "profit_per_employee":   r("any", "amount", r"(net )?profit( loss)? per employee.*"),
    "market_price_per_share": r("any", "per_share", r"market price per share.*", r"share price on nse.*", rng=(1, 100000), definition="closing price at the end of the fiscal year"),

    # ---- movement of bad loans during the year
    "opening_standard_advances": r("npa", "amount", r"opening balance.*", definition="standard (performing) advances at the start of the year"),
    "npa_moved_from_investments": r("npa", "amount", r"int(er|ra) category transfers?.*", definition="transfer between advances and investments; negative = moved out of advances"),
    "npa_added_by_merger": r("npa", "amount", r"(add )?additions? on amalgamation.*"),
    "npa_upgradations":  r("npa", "amount", r"(up ?gradations?|upgraded accounts)"),
    "npa_recoveries":    r("npa", "amount", r"recoveries( excluding recoveries.*)?"),
    "npa_technical_write_offs": r("npa", "amount", r"technical( and)? prudential write offs?"),
    "npa_other_write_offs":     r("npa", "amount", r"write offs? other than.*"),

    # ---- capital amounts
    "cet1_capital":  r("cap", "amount", r"common equity tier 1( capital)?( cet 1)?", r"cet 1( capital)?"),
    "total_capital_funds": r("cap", "amount", r"total capital( funds)?( tier 1 tier 2)?", definition="regulatory capital (Tier 1 + Tier 2)"),
    "risk_weighted_assets": r("cap", "amount", r"(total )?risk weighted assets( rwas?)?"),

    # ---- concentration: share of the twenty largest customers (RBI format)
    "top20_depositors_share": r("any", "ratio", r"(percentage of )?deposits of (twenty|20) largest depositors.* (to|of|as a percentage of) (the )?total deposits.*"),
    "top20_borrowers_share":  r("any", "ratio", r"(percentage of )?advances (of|to) (twenty|20) largest borrowers.* (to|of|as a percentage of) (the )?total (gross )?advances.*"),
    "top20_exposure_share":   r("any", "ratio", r"(percentage of )?exposures? (of|to) (twenty|20) largest borrowers( and)?( customers)?.* (to|of|as a percentage of) (the )?total exposure.*"),
    "top20_npa_share":        r("any", "ratio", r"(percentage (of )?)?exposures? (of|to) (the )?(top )?(twenty|20) (largest )?npas?( accounts| exposures?)?.* (to|of|as a percentage of) (the )?(total )?gross npas?"),

    # ---- exposure to sensitive sectors, security and lending mix
    "real_estate_exposure":    r("any", "amount", r"total (exposure to )?real estate( sector)?( exposure)?"),
    "capital_market_exposure": r("any", "amount", r"total (exposure to )?capital market( exposure)?( total of .*)?"),
    "unsecured_advances":       r("adv", "amount", r"unsecured"),
    "priority_sector_advances": r("adv", "amount", r"priority sectors?"),

    # ---- conduct
    "fraud_count":  r("any", "count", r"(number|no) of (cases of )?frauds? (cases )?reported.*"),
    "fraud_amount": r("any", "amount", r"amounts? involved in (such )?frauds?( in crore| crore)?"),
    "complaints_received": r("any", "count", r"(number |no |total )?(of )?complaints received during the year", about=NOT_CUSTOMERS,
                             definition="RBI format; some banks state that complaints solved within one working day are left out"),
    "complaints_total": r("any", "count", r"total number of complaints", definition="including complaints solved within one working day"),
    "ombudsman_complaints": r("any", "count", r"(number|no) of maintainable complaints received by the bank from.*",
                              definition="maintainable complaints from the RBI Ombudsman; the same definition for every bank"),
    "complaints_pending":  r("any", "count", r"(number |no )?(of )?complaints pending at (the )?end of the year", about=NOT_CUSTOMERS),

    # ---- parts of the deposits schedule, used for a CASA ratio that is calculated the same way for every bank
    "demand_deposits":        r("dep", "amount", r"(total )?demand deposits"),
    "demand_deposits_banks":  r("dep", "amount", r"> demand deposits from banks"),
    "demand_deposits_others": r("dep", "amount", r"> demand deposits from others"),
    "savings_deposits":       r("dep", "amount", r"savings? banks? deposits|savings? deposits"),
}

# ratios that may be read from a sentence when no table has them: phrase in the text -> field
TEXT_METRICS = {
    "nsfr": r"(?:NSFR|net stable funding ratio)(?: \(NSFR\))?(?: of the Bank)? (?:stood|was|is|comes|as)",
    "lcr": r"average LCR",
    "crar": r"consolidated total capital adequacy ratio",
    "tier1": r"consolidated Tier[- ](?:1|I) capital adequacy ratio",
    "slippage_ratio": r"slippage ratio",
    "pcr_excl_auca": r"provision(?:ing)? coverage ratio(?: \(PCR\))? (?:excluding|without)",
    "pcr_incl_auca": r"provision(?:ing)? coverage ratio[^.%]{0,60}(?:including|considering)[^.%]{0,20}(?:technical|prudential|written|write|AUCA)",
    "roa": r"consolidated return on (?:average )?assets(?: \(ROA\))?",
    "roe": r"consolidated .{0,60}?return on equity(?: \(ROE\))?",
    "dividend_per_share": r"(?:recommended|proposed)(?: a| the| payment of)*(?: final)? dividend of",
    "credit_cost": r"credit cost(?: ratio)?",
    "casa_ratio_reported": r"CASA ratio|CASA deposits accounted for",
    "credit_deposit_ratio_reported": r"(?:domestic )?(?:\(CD\)|CD|credit[- ]deposit) ratio",
    "cost_to_income_reported": r"cost[- ]to[- ]income ratio",
    "book_value_per_share": r"book value per share",
}
TEXT_RANGE = {"slippage_ratio": (0, 40), "credit_cost": (0, 30), "casa_ratio_reported": (2, 95),
              "credit_deposit_ratio_reported": (15, 200)}

# Counts read from sentences. Reports are full of similar counts (branches with a kiosk, staff trained), so a number is
# accepted only if it stands next to the word, occurs in at least two places, is not round and is not called an
# approximation. The one found most often next to the word is taken. A table that names the count goes first.
TEXT_COUNTS = {
    "branches":  (r"\b(\d[\d,]{2,})\s+(?:branches|business cent(?:re|er)s)\b", r"branches to (\d[\d,]{2,})\b"),
    "atms":      (r"\b(\d[\d,]{2,})\s+ATMs?\b",),
    "employees": (r"\bemployees\b[^.\d]{0,60}\b(\d[\d,]{3,})\b", r"\b(\d[\d,]{3,})\s+employees\b"),
}
# The most reliable sentence: it gives the count of the whole bank at the end of the year ("As on 31 March 2026, the Bank had
# a network of 6,265 branches"). It goes before the sentences above and needs no second place. A count of last year may follow.
DATED_COUNTS = {
    "branches":  r"\bbank\b.{0,90}?\b(\d[\d,]{1,})\s+(?:banking )?branches\b",
    "atms":      r"\bbank\b.{0,160}?\b(\d[\d,]{1,})\s+(?:ATMs?\b|automated teller machines)",
    "employees": r"\bemployee (?:strength|count|base)\b.{0,60}?\b(\d{1,3}(?:,\d{2,3})+)\b",
}
# the staff table of the Business Responsibility and Sustainability Report, prescribed by SEBI for every listed company
STAFF_TABLE = (r"permanent d", r"other than permanent e", r"total employees d e")
# RBI note on frauds as a sentence: "reported 706 (Previous year 899 cases) fraud cases ... amounting to 72.40 crore (Previous year 169.55 crore)"
FRAUD_SENTENCE = (r"reported\s+(\d[\d,]*)\s*(?:\((?:previous year)?:?\s*(\d[\d,]*)[^)]*\))?\s*(?:cases of |instances of )?(?:fraud cases|frauds)",
                  r"amounting to\s*(?:₹|Rs\.?|`)\s*([\d,.]+)\s*(crore|lakh|million|thousand|billion)s?\s*(?:\(previous year:?\s*(?:₹|Rs\.?|`)\s*([\d,.]+))?")
COUNT_DEFINITION = {
    "branches": "as the bank counts them: some give domestic branches only",
    "atms": "ATMs and cash recycling machines",
    "employees": "as the bank counts them: permanent or all employees",
}
# one-time items inside operating expenses: amount, unit, and the year (named, or "previous year")
EXCEPTIONAL = (r"exceptional items? of (?:₹|Rs\.?|`)\s*([\d,.]+)\s*(crore|million|billion|thousand|lakh) in (FY\s*\d{2,4})",
               r"exceptional items?\b[^.₹`]{0,80}(?:previous year)[^₹`]{0,30}(?:₹|Rs\.?|`)\s*([\d,.]+)\s*(crore|million|billion|thousand|lakh)()")

# a number is not a reported value if the words before it say it is a change, a limit or a minimum
NOT_A_VALUE = (r"\b(?:above|below|over|under|more than|less than|at least|minimum|requirement|required|stipulat\w*|"
               r"threshold|limit|norm|target\w*|by|about|around|nearly|almost)\s*(?:of\s*)?(?:₹\s*)?$")
# a sentence under such a heading speaks about another company or the whole banking system
OTHER_COMPANY = r"\b(?:limited|ltd|subsidiar\w+|joint ventures?|associates?|economic|economy|banking sector|industry)\b"

# derived metrics: field -> (formula text, unit, inputs, function); "prev:" means the same field one year earlier
DERIVED = {
    "net_interest_income": ("interest_earned - interest_expended", "crore", ["interest_earned", "interest_expended"], lambda a, b: a - b),
    "operating_profit": ("net_interest_income + other_income - operating_expenses", "crore",
                         ["net_interest_income", "other_income", "operating_expenses"], lambda a, b, c: a + b - c),
    "tax_expense": ("profit_before_tax - net_profit", "crore", ["profit_before_tax", "net_profit"], lambda b, n: b - n),
    "provisions_excl_tax": ("provisions - tax_expense", "crore", ["provisions", "tax_expense"], lambda p, t: p - t),
    "demand_deposits": ("demand_deposits_banks + demand_deposits_others", "crore", ["demand_deposits_banks", "demand_deposits_others"], lambda a, b: a + b),
    "net_worth": ("capital + reserves_surplus", "crore", ["capital", "reserves_surplus"], lambda a, b: a + b),
    "cost_to_income": ("operating_expenses / (net_interest_income + other_income) * 100", "percent",
                       ["operating_expenses", "net_interest_income", "other_income"], lambda a, b, c: a / (b + c) * 100),
    "credit_deposit_ratio": ("advances / deposits * 100", "percent", ["advances", "deposits"], lambda a, b: a / b * 100),
    "casa_ratio": ("(demand_deposits + savings_deposits) / deposits * 100", "percent",
                   ["demand_deposits", "savings_deposits", "deposits"], lambda a, b, c: (a + b) / c * 100),
    "npa_addition_rate": ("gross_npa_additions / opening_standard_advances * 100", "percent",
                          ["gross_npa_additions", "opening_standard_advances"], lambda a, b: a / b * 100),
    "cost_of_deposits_calculated": ("interest_on_deposits / average of deposits and the previous year's deposits * 100", "percent",
                                    ["interest_on_deposits", "deposits", "prev:deposits"], lambda i, a, b: i / ((a + b) / 2) * 100),
    "operating_profit_before_exceptional": ("operating_profit + exceptional_items", "crore", ["operating_profit", "exceptional_items"], lambda a, b: a + b),
    "cost_to_income_before_exceptional": ("(operating_expenses - exceptional_items) / (net_interest_income + other_income) * 100", "percent",
                                          ["operating_expenses", "exceptional_items", "net_interest_income", "other_income"],
                                          lambda o, e, n, i: (o - e) / (n + i) * 100),
    "business_per_employee_calculated": ("(deposits + advances) / employees", "crore", ["deposits", "advances", "employees"], lambda a, b, c: (a + b) / c),
    "shares_outstanding": ("capital / face_value", "crore shares", ["capital", "face_value"], lambda a, b: a / b),
    "book_value_per_share_calculated": ("net_worth / shares_outstanding", "rupees", ["net_worth", "shares_outstanding"], lambda a, b: a / b),
    "deposit_growth": ("(deposits / deposits of the previous year - 1) * 100", "percent", ["deposits", "prev:deposits"], lambda a, b: (a / b - 1) * 100),
    "advances_growth": ("(advances / advances of the previous year - 1) * 100", "percent", ["advances", "prev:advances"], lambda a, b: (a / b - 1) * 100),
    "dividend_payout_ratio": ("dividend_per_share / eps_basic * 100", "percent", ["dividend_per_share", "eps_basic"], lambda a, b: a / b * 100),
    "price_to_earnings": ("market_price_per_share / eps_basic", "times", ["market_price_per_share", "eps_basic"], lambda a, b: a / b),
    "price_to_book": ("market_price_per_share / book_value_per_share", "times", ["market_price_per_share", "book_value_per_share"], lambda a, b: a / b),
    "fee_income_share": ("fee_income / (net_interest_income + other_income) * 100", "percent",
                         ["fee_income", "net_interest_income", "other_income"], lambda a, b, c: a / (b + c) * 100),
    "employee_cost_share": ("employee_expenses / operating_expenses * 100", "percent", ["employee_expenses", "operating_expenses"], lambda a, b: a / b * 100),
    "provisions_to_average_advances": ("provisions_excl_tax / average of advances and the previous year's advances * 100", "percent",
                                       ["provisions_excl_tax", "advances", "prev:advances"], lambda p, a, b: p / ((a + b) / 2) * 100),
    "npa_write_offs": ("npa_technical_write_offs + npa_other_write_offs", "crore", ["?npa_technical_write_offs", "npa_other_write_offs"], lambda a, b: a + b),
    "npa_recovery_rate": ("(npa_upgradations + npa_recoveries) / gross_npa_amount of the previous year * 100", "percent",
                          ["npa_upgradations", "npa_recoveries", "prev:gross_npa_amount"], lambda a, b, c: (a + b) / c * 100),
    "net_npa_to_net_worth": ("net_npa_amount / net_worth * 100", "percent", ["net_npa_amount", "net_worth"], lambda a, b: a / b * 100),
    "equity_to_assets": ("net_worth / total_assets * 100", "percent", ["net_worth", "total_assets"], lambda a, b: a / b * 100),
    "rwa_to_assets": ("risk_weighted_assets / total_assets * 100", "percent", ["risk_weighted_assets", "total_assets"], lambda a, b: a / b * 100),
    "unsecured_advances_share": ("unsecured_advances / advances * 100", "percent", ["unsecured_advances", "advances"], lambda a, b: a / b * 100),
    "priority_sector_share": ("priority_sector_advances / advances * 100", "percent", ["priority_sector_advances", "advances"], lambda a, b: a / b * 100),
    "contingent_liabilities_to_assets": ("contingent_liabilities / total_assets * 100", "percent", ["contingent_liabilities", "total_assets"], lambda a, b: a / b * 100),
    "net_interest_income_growth": ("(net_interest_income / net_interest_income of the previous year - 1) * 100", "percent",
                                   ["net_interest_income", "prev:net_interest_income"], lambda a, b: (a / b - 1) * 100),
    "operating_profit_growth": ("(operating_profit / operating_profit of the previous year - 1) * 100", "percent",
                                ["operating_profit", "prev:operating_profit"], lambda a, b: (a / b - 1) * 100),
    "operating_profit_growth_before_exceptional": (
        "(operating_profit / (operating_profit + exceptional_items of the previous year) - 1) * 100", "percent",
        ["operating_profit", "prev:operating_profit", "prev:exceptional_items"], lambda a, b, e: (a / (b + e) - 1) * 100),
    "fee_income_growth": ("(fee_income / fee_income of the previous year - 1) * 100", "percent", ["fee_income", "prev:fee_income"], lambda a, b: (a / b - 1) * 100),
    "total_assets_growth": ("(total_assets / total_assets of the previous year - 1) * 100", "percent", ["total_assets", "prev:total_assets"], lambda a, b: (a / b - 1) * 100),
    "eps_growth": ("(eps_basic / eps_basic of the previous year - 1) * 100", "percent", ["eps_basic", "prev:eps_basic"], lambda a, b: (a / b - 1) * 100),
    "net_profit_growth": ("(net_profit / net_profit of the previous year - 1) * 100", "percent", ["net_profit", "prev:net_profit"], lambda a, b: (a / b - 1) * 100),
}

# what a reader must know before comparing a calculated figure with a printed one
DERIVED_NOTE = {
    "npa_addition_rate": "calculated the same way for every bank; a bank's own slippage ratio can leave out loans recovered within the year",
    "book_value_per_share_calculated": "includes all reserves, also revaluation reserves, so it can be higher than the figure a bank prints",
    "cost_of_deposits_calculated": "uses the average of two year-end balances; banks use daily averages, and some print domestic deposits only",
    "business_per_employee_calculated": "year-end balances and year-end staff for every bank",
    "casa_ratio": "year-end balances, all branches",
}

# group > metric > {what the field measures: field}
GROUPS = {
    "Income and profit": {
        "Interest income": {"total": "interest_earned", "from advances": "interest_on_advances", "from investments": "income_on_investments",
                            "% of working funds": "interest_income_to_working_funds"},
        "Interest expense": {"total": "interest_expended", "on deposits": "interest_on_deposits",
                             "cost of deposits, reported %": "cost_of_deposits", "cost of deposits, calculated %": "cost_of_deposits_calculated"},
        "Net interest income": {"amount": "net_interest_income", "margin % (NIM)": "nim"},
        "Other income": {"total": "other_income", "fees": "fee_income", "sale of investments": "profit_on_sale_of_investments",
                         "fees % of net income": "fee_income_share", "% of working funds": "other_income_to_working_funds"},
        "Operating profit": {"amount": "operating_profit", "before exceptional items": "operating_profit_before_exceptional", "% of working funds": "operating_profit_to_working_funds"},
        "Profit before tax": {"amount": "profit_before_tax"},
        "Tax": {"amount": "tax_expense"},
        "Net profit": {"amount": "net_profit", "before minority interest": "net_profit_before_minority",
                       "before associates and minority interest": "net_profit_before_associates_and_minority"},
        "Return": {"on assets %": "roa", "on equity %": "roe"},
    },
    "Cost and efficiency": {
        "Operating expenses": {"total": "operating_expenses", "employees": "employee_expenses", "employees % of total": "employee_cost_share", "exceptional items": "exceptional_items"},
        "Cost to income": {"calculated %": "cost_to_income", "reported %": "cost_to_income_reported",
                           "calculated, before exceptional items %": "cost_to_income_before_exceptional"},
        "Reach": {"branches": "branches", "ATMs": "atms", "employees": "employees"},
        "Per employee": {"business, reported": "business_per_employee", "business, calculated": "business_per_employee_calculated", "profit": "profit_per_employee"},
    },
    "Growth": {
        "Growth over the previous year": {"deposits %": "deposit_growth", "advances %": "advances_growth", "total assets %": "total_assets_growth",
                   "net interest income %": "net_interest_income_growth", "fee income %": "fee_income_growth",
                   "operating profit %": "operating_profit_growth",
                   "operating profit before exceptional items %": "operating_profit_growth_before_exceptional", "net profit %": "net_profit_growth", "EPS %": "eps_growth"},
    },
    "Balance sheet": {
        "Total assets": {"amount": "total_assets"},
        "Advances": {"total": "advances", "unsecured": "unsecured_advances", "unsecured %": "unsecured_advances_share",
                     "priority sector": "priority_sector_advances", "priority sector %": "priority_sector_share"},
        "Investments": {"amount": "investments"},
        "Borrowings": {"amount": "borrowings"},
        "Net worth": {"total": "net_worth", "share capital": "capital", "reserves": "reserves_surplus", "% of total assets": "equity_to_assets"},
        "Contingent liabilities": {"amount": "contingent_liabilities", "% of total assets": "contingent_liabilities_to_assets"},
    },
    "Deposits and funding": {
        "Deposits": {"total": "deposits", "demand": "demand_deposits", "demand, from banks": "demand_deposits_banks", "demand, from others": "demand_deposits_others",
                     "savings": "savings_deposits"},
        "CASA ratio": {"calculated %": "casa_ratio", "reported, year end %": "casa_ratio_reported", "reported, average %": "casa_ratio_average_reported"},
        "Credit to deposit ratio": {"calculated %": "credit_deposit_ratio", "reported %": "credit_deposit_ratio_reported"},
    },
    "Asset quality": {
        "Gross NPA": {"amount": "gross_npa_amount", "ratio %": "gross_npa_ratio"},
        "Net NPA": {"amount": "net_npa_amount", "ratio %": "net_npa_ratio", "% of net worth": "net_npa_to_net_worth"},
        "New NPAs": {"amount": "gross_npa_additions", "added by a merger": "npa_added_by_merger", "moved from investments": "npa_moved_from_investments",
                     "standard advances at the start of the year": "opening_standard_advances", "% of those advances, calculated": "npa_addition_rate", "slippage ratio, reported %": "slippage_ratio"},
        "NPA reductions": {"upgraded": "npa_upgradations", "recovered": "npa_recoveries", "written off": "npa_write_offs",
                           "written off, technical": "npa_technical_write_offs", "written off, other": "npa_other_write_offs",
                           "upgraded and recovered, % of opening gross NPA": "npa_recovery_rate"},
        "Provision coverage": {"without written-off accounts %": "pcr_excl_auca", "with written-off accounts %": "pcr_incl_auca"},
        "Provisions": {"as printed, with tax": "provisions", "without tax": "provisions_excl_tax",
                       "without tax, % of average advances": "provisions_to_average_advances", "credit cost, reported %": "credit_cost"},
    },
    "Capital": {
        "Capital ratio": {"total (CRAR) %": "crar", "Tier 1 %": "tier1", "CET 1 %": "cet1"},
        "Regulatory capital": {"total": "total_capital_funds", "CET 1": "cet1_capital"},
        "Risk weighted assets": {"amount": "risk_weighted_assets", "% of total assets": "rwa_to_assets"},
        "Leverage ratio": {"%": "leverage_ratio"},
    },
    "Liquidity": {
        "Liquidity ratio": {"LCR %": "lcr", "NSFR %": "nsfr"},
        "Cash flow": {"operating": "cash_from_operations", "investing": "cash_from_investing", "financing": "cash_from_financing"},
    },
    "Concentration and exposure": {
        "Share of the 20 largest": {"depositors %": "top20_depositors_share", "borrowers %": "top20_borrowers_share",
                                    "exposures %": "top20_exposure_share", "NPA accounts %": "top20_npa_share"},
        "Sensitive sectors": {"real estate": "real_estate_exposure", "capital market": "capital_market_exposure"},
    },
    "Shareholder returns and valuation": {
        "Earnings per share": {"basic": "eps_basic", "diluted": "eps_diluted"},
        "Dividend": {"per share": "dividend_per_share", "% of EPS": "dividend_payout_ratio"},
        "Book value per share": {"reported": "book_value_per_share", "calculated": "book_value_per_share_calculated"},
        "Shares": {"outstanding": "shares_outstanding", "face value": "face_value"},
        "Share price": {"end of the year": "market_price_per_share", "price to earnings": "price_to_earnings", "price to book": "price_to_book"},
    },
    "Conduct and customers": {
        "Frauds": {"number reported": "fraud_count", "amount": "fraud_amount"},
        "Complaints": {"received": "complaints_received", "pending at year end": "complaints_pending", "total": "complaints_total",
                       "from the RBI Ombudsman": "ombudsman_complaints"},
    },
}
FIELD_GROUP = {f: (g, m, v) for g, ms in GROUPS.items() for m, fs in ms.items() for v, f in fs.items()}

# words that identify the two main statements when the RBI format is not used (rows of a table, all must be found)
LOOSE_PL = (r"interest( and similar)? income|interest earned", r"net interest( and similar)? income|interest (expense|expended|paid)",
            r"(operating|non interest|total) (expenses?|costs)|(staff|personnel|employee).*(costs?|expenses?|benefits)", r"(profit|income|earnings).*before.*tax|profit( loss)? after tax", r"net (profit|income)|profit( loss)? (for the|after)")
LOOSE_BS = (r"deposits|customer accounts|due to customers", r"loans|advances", r"total assets|assets total", r"total (liabilities|equity|shareholders|funds)|reserves")