"""
KPI dictionary for investor-focused fields.  One entry per metric.

Keys
  kind      "amount" (money, converted to crore) | "ratio" (percent) | "per_share" (rupees)
  scope     a statement name ("profit_loss", "balance_sheet", "cash_flow") = search only the
            tables autodetect chose for that statement; "any" = search every table of the basis
  variants  label phrases (lowercase, no punctuation). Matched as whole words inside the row label
  exclude   if any of these words/phrases is in the label, the row is rejected
  hints     words expected in the heading/context of the RIGHT table (adds to its score)
  range     plausible (low, high) for the CURRENT-year value; rows outside it are demoted.
            This is what stops "CET1 capital" (an amount) being mistaken for "CET1 ratio".
  mode      "exact" = label must equal a variant (default "contains")
  nested    (header_words, label_starts) for rows like  'Earnings per share' -> 'Basic'
  only_for  company names this metric applies to (e.g. AUCA exists only for SBI)
  probe     words used by --diagnose to list nearby rows when the metric is not found
"""

METRICS = {
    # ---------------- statement-table fields (extra to extract.py) ----------------
    "total_assets":     dict(kind="amount", scope="balance_sheet", mode="exact",
                             variants=["total assets", "total assets of the bank"]),   # liabilities total == assets total
    "capital":          dict(kind="amount", scope="balance_sheet", mode="exact",
                             variants=["capital", "share capital", "equity share capital"]),
    "reserves_surplus": dict(kind="amount", scope="balance_sheet", mode="exact",
                             variants=["reserves and surplus", "reserves surplus"]),
    "eps_basic":   dict(kind="per_share", scope="profit_loss", range=(-100, 500),
                        variants=["basic earnings per share", "basic eps", "earnings per share basic",
                                  "earnings per equity share basic"],
                        nested=(["earnings per"], ["basic"])),
    "eps_diluted": dict(kind="per_share", scope="profit_loss", range=(-100, 500),
                        variants=["diluted earnings per share", "diluted eps", "earnings per share diluted",
                                  "earnings per equity share diluted"],
                        nested=(["earnings per"], ["diluted"])),

    # ---------------- asset quality ----------------
    "gross_npa_amount": dict(kind="amount", scope="any",
                             variants=["gross npas", "gross npa", "gross non performing assets",
                                       "gross npas as on", "gross npas at the end", "closing balance of gross npas"],
                             exclude=["ratio", "net", " to ", "opening", "addition", "reduction", "april",
                                      "written off", "slippage", "provision", "percent", "per cent"],
                             hints=["gross npa", "non performing", "asset quality", "movement"],
                             probe=["gross npa", "closing balance"]),
    "net_npa_amount":   dict(kind="amount", scope="any",
                             variants=["net npas", "net npa", "net non performing assets", "net npas as on", "net npas at the end"],
                             exclude=["ratio", " to ", "percent", "per cent", "april"],
                             hints=["net npa", "non performing", "asset quality", "movement"],
                             probe=["net npa"]),
    "gross_npa_ratio": dict(kind="ratio", scope="any", range=(0, 15),
                            variants=["gross npa ratio", "gross npas to gross advances",
                                      "gross npa to gross advances", "gnpa ratio",
                                      "gross non performing assets to gross advances"],
                            hints=["asset quality", "npa", "key ratios", "financial performance"]),
    "net_npa_ratio":   dict(kind="ratio", scope="any", range=(0, 8),
                            variants=["net npa ratio", "net npas to net advances", "net npa to net advances",
                                      "nnpa ratio", "net non performing assets to net advances"],
                            hints=["asset quality", "npa", "key ratios", "financial performance"]),
    "pcr_excl_auca":   dict(kind="ratio", scope="any", range=(30, 100),
                            variants=["provision coverage ratio", "pcr", "provision coverage ratio excluding auca",
                                      "pcr excluding auca"],
                            exclude=["including auca", "incl auca", "with auca"],
                            hints=["asset quality", "npa", "key ratios", "provision coverage"]),
    "pcr_incl_auca":   dict(probe=["auca"], kind="ratio", scope="any", range=(30, 100), only_for=["SBI"],
                            variants=["provision coverage ratio including auca", "pcr including auca",
                                      "provision coverage ratio incl auca", "pcr incl auca"],
                            hints=["asset quality", "npa", "key ratios", "provision coverage"]),
    "slippage_ratio":  dict(probe=["slippage"], kind="ratio", scope="any", range=(0, 6),
                            variants=["slippage ratio", "gross slippage ratio",
                                      "slippages to opening standard advances", "slippage ratio gross"],
                            exclude=["net slippage"],
                            hints=["slippage", "asset quality", "key ratios"]),
    "credit_cost":     dict(probe=["credit cost"], kind="ratio", scope="any", range=(0, 5),
                            variants=["credit cost", "credit cost ratio"],
                            hints=["key ratios", "financial performance", "asset quality"]),

    # ---------------- capital ----------------
    "crar":  dict(kind="ratio", scope="any", range=(8, 35),
                  variants=["capital adequacy ratio", "total capital ratio", "crar",
                            "capital to risk weighted assets ratio", "total capital adequacy ratio",
                            "total capital as a percentage of risk weighted assets"],
                  exclude=["tier", "cet", "common equity", "additional", "leverage", "buffer", "minimum",
                           "requirement"],
                  hints=["basel", "capital adequacy", "pillar 3", "capital"]),
    "cet1":  dict(kind="ratio", scope="any", range=(5, 30),
                  variants=["common equity tier 1 capital ratio", "common equity tier 1 ratio", "cet 1 ratio",
                            "cet1 ratio", "cet 1 capital ratio",
                            "common equity tier 1 as a percentage of risk weighted assets"],
                  exclude=["leverage", "buffer", "available", "minimum", "requirement", "national", "cap on",
                           "excluded", "phase"],
                  nested=(["capital adequacy", "capital ratio", "basel"],
                          ["cet 1", "cet1", "common equity tier 1", "common equity tier i"]),
                  hints=["basel", "capital adequacy", "pillar 3", "capital"], probe=["cet", "common equity"]),
    "tier1": dict(kind="ratio", scope="any", range=(6, 30),
                  variants=["tier 1 capital ratio", "tier i capital ratio", "tier 1 ratio", "tier i ratio",
                            "tier 1 capital adequacy ratio", "tier i capital adequacy ratio",
                            "tier 1 as a percentage of risk weighted assets"],
                  exclude=["common equity", "cet", "additional", "tier 2", "tier ii", "buffer", "available",
                           "minimum", "requirement"],
                  nested=(["capital adequacy", "capital ratio", "basel"], ["tier 1", "tier i"]),
                  hints=["basel", "capital adequacy", "pillar 3", "capital"], probe=["tier"]),
    "leverage_ratio": dict(kind="ratio", scope="any", range=(2, 15),
                           variants=["leverage ratio", "basel iii leverage ratio"],
                           hints=["leverage", "basel", "pillar 3"]),

    # ---------------- liquidity / funding ----------------
    "lcr":  dict(kind="ratio", scope="any", range=(80, 500),
                 variants=["liquidity coverage ratio", "lcr"],
                 hints=["liquidity coverage", "liquidity", "pillar 3"]),
    "nsfr": dict(probe=["stable funding", "nsfr"], kind="ratio", scope="any", range=(90, 300),
                 variants=["net stable funding ratio", "nsfr"],
                 hints=["net stable funding", "liquidity", "pillar 3"]),
    "casa_ratio": dict(probe=["casa"], kind="ratio", scope="any", range=(15, 75),
                       variants=["casa ratio", "casa deposits to total deposits", "casa to total deposits",
                                 "casa"],
                       hints=["key ratios", "deposits", "financial performance"]),
    "credit_deposit_ratio_reported": dict(probe=["credit deposit", "cd ratio", "advances to deposits"], kind="ratio", scope="any", range=(40, 120),
                                          variants=["credit deposit ratio", "cd ratio",
                                                    "advances to deposits ratio", "loan to deposit ratio"],
                                          hints=["key ratios", "financial performance"]),

    # ---------------- profitability ----------------
    "nim": dict(probe=["margin"], kind="ratio", scope="any", range=(1, 7),
                variants=["net interest margin", "nim"], exclude=["non interest"],
                hints=["key ratios", "financial performance", "profitab"]),
    "roa": dict(kind="ratio", scope="any", range=(0, 4),
                variants=["return on assets", "return on average assets", "roa"],
                hints=["key ratios", "financial performance", "profitab"]),
    "roe": dict(kind="ratio", scope="any", range=(0, 35),
                variants=["return on equity", "return on average equity", "return on net worth", "roe"],
                hints=["key ratios", "financial performance", "profitab"]),
    "cost_to_income_reported": dict(probe=["cost to income", "cost income"], kind="ratio", scope="any", range=(15, 90),
                                    variants=["cost to income ratio", "cost income ratio", "cost to income"],
                                    hints=["key ratios", "financial performance", "profitab"]),

    # ---------------- shareholder returns ----------------
    "dividend_per_share": dict(kind="per_share", scope="any", range=(0, 100),
                               variants=["dividend per share", "dividend per equity share"],
                               hints=["dividend", "key ratios", "financial performance", "shareholder"]),
    "book_value_per_share": dict(probe=["book value"], kind="per_share", scope="any", range=(10, 5000),
                                 variants=["book value per share", "book value per equity share",
                                           "net asset value per share"],
                                 exclude=["face"],
                                 hints=["key ratios", "financial performance", "shareholder"]),
}

# ---------------- derived metrics (computed from extracted values, in crore / percent) ----------------
# name: (formula text, unit, needed fields, function of dict v)
DERIVED = {
    "net_interest_income": ("interest_earned - interest_expended", "crore",
                            ["interest_earned", "interest_expended"],
                            lambda v: v["interest_earned"] - v["interest_expended"]),
    "operating_profit":    ("net_interest_income + other_income - operating_expenses", "crore",
                            ["net_interest_income", "other_income", "operating_expenses"],
                            lambda v: v["net_interest_income"] + v["other_income"] - v["operating_expenses"]),
    "profit_before_tax":   ("operating_profit - provisions", "crore",
                            ["operating_profit", "provisions"],
                            lambda v: v["operating_profit"] - v["provisions"]),
    "net_worth":           ("capital + reserves_surplus", "crore",
                            ["capital", "reserves_surplus"],
                            lambda v: v["capital"] + v["reserves_surplus"]),
    "cost_to_income":      ("operating_expenses / (net_interest_income + other_income) * 100", "percent",
                            ["operating_expenses", "net_interest_income", "other_income"],
                            lambda v: v["operating_expenses"] / (v["net_interest_income"] + v["other_income"]) * 100),
    "credit_deposit_ratio": ("advances / deposits * 100", "percent",
                             ["advances", "deposits"],
                             lambda v: v["advances"] / v["deposits"] * 100),
}

# derived field -> reported field it should be compared against (validation only)
DERIVED_VS_REPORTED = {
    "cost_to_income": "cost_to_income_reported",
    "credit_deposit_ratio": "credit_deposit_ratio_reported",
}