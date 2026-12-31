"""The model's line items and the SEC labels that map to each one.

Companies tag the same item differently, so each line lists every label we accept.
Labels are written without their "us-gaap_" prefix.
"""

INCOME = {
    "revenue": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues",
                "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet"],
    "cost_of_sales": ["CostOfGoodsAndServicesSold", "CostOfRevenue", "CostOfGoodsSold"],
    "rnd": ["ResearchAndDevelopmentExpense",
            "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost"],
    "sga": ["SellingGeneralAndAdministrativeExpense"],
    "operating_income": ["OperatingIncomeLoss"],
    "pretax_income": [
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
    ],
    "tax": ["IncomeTaxExpenseBenefit"],
    "net_income": ["NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic", "ProfitLoss"],
    "basic_shares": ["WeightedAverageNumberOfSharesOutstandingBasic"],
    "diluted_shares": ["WeightedAverageNumberOfDilutedSharesOutstanding"],
}

BALANCE = {
    "cash": ["CashAndCashEquivalentsAtCarryingValue"],
    "short_term_investments": ["ShortTermInvestments", "MarketableSecuritiesCurrent",
                               "AvailableForSaleSecuritiesDebtSecuritiesCurrent"],
    "receivables": ["AccountsReceivableNetCurrent", "ReceivablesNetCurrent",
                    "AccountsNotesAndLoansReceivableNetCurrent"],
    "inventory": ["InventoryNet"],
    "held_for_sale_assets": ["AssetsOfDisposalGroupIncludingDiscontinuedOperationCurrent",
                             "AssetsOfDisposalGroupIncludingDiscontinuedOperation",
                             "AssetsHeldForSaleNotPartOfDisposalGroupCurrent"],
    "total_current_assets": ["AssetsCurrent"],
    "ppe": ["PropertyPlantAndEquipmentNet",
            "PropertyPlantAndEquipmentAndFinanceLeaseRightOfUseAssetAfterAccumulatedDepreciationAndAmortization",
            "RealEstateInvestmentPropertyNet", "RealEstateAssetsTotal"],
    "goodwill": ["Goodwill"],
    "intangibles": ["FiniteLivedIntangibleAssetsNet", "IntangibleAssetsNetExcludingGoodwill"],
    "total_assets": ["Assets"],
    "payables": ["AccountsPayableCurrent"],
    "held_for_sale_liabilities": ["LiabilitiesOfDisposalGroupIncludingDiscontinuedOperationCurrent",
                                  "LiabilitiesOfDisposalGroupIncludingDiscontinuedOperation"],
    "total_current_liabilities": ["LiabilitiesCurrent"],
    "total_liabilities": ["Liabilities"],
    "equity": ["StockholdersEquity",
               "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
}

CASH_FLOW = {
    "stock_comp": ["ShareBasedCompensation"],
    "operating_cash_flow": ["NetCashProvidedByUsedInOperatingActivities"],
    "acquisitions": ["PaymentsToAcquireBusinessesNetOfCashAcquired"],
    "investing_cash_flow": ["NetCashProvidedByUsedInInvestingActivities"],
    "stock_issued": ["ProceedsFromIssuanceOfCommonStock", "ProceedsFromStockOptionsExercised"],
    "buybacks": ["PaymentsForRepurchaseOfCommonStock"],
    "dividends": ["PaymentsOfDividends", "PaymentsOfDividendsCommonStock"],
    "financing_cash_flow": ["NetCashProvidedByUsedInFinancingActivities"],
    "fx_on_cash": ["EffectOfExchangeRateOnCashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
                   "EffectOfExchangeRateOnCashAndCashEquivalents"],
    "change_in_cash": [
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalentsPeriodIncreaseDecreaseIncludingExchangeRateEffect",
        "CashAndCashEquivalentsPeriodIncreaseDecrease"],
}

# Patterns, not lists, because companies invent their own labels.
LOOSE_SHARES = r"^WeightedAverageNumberOf(Share|Shares)OutstandingBasicAndDiluted$|^WeightedAverageNumberOfDilutedShares|^WeightedAverageLimitedPartnershipUnitsOutstandingDiluted"
LOOSE_NET_INCOME = r"^NetIncomeLoss|^ProfitLoss"
LOOSE_TAX = r"^(Current|Deferred)?(Federal|State|Foreign)*IncomeTax(es)?ExpenseBenefit|^IncomeTaxExpenseBenefit"
LOOSE_PRETAX = r"^IncomeLoss\w*BeforeIncomeTax|BeforeIncomeTaxes|^IncomeLossIncludingPortion"
AFTER_TAX = r"Noncontrolling|MinorityInterest|Preferred|Discontinued|EquityMethodInvestments|Undistributed|Participating|SubsidiariesNetOfTax"
OPERATING_INCOME_LABEL = (r"^(total )?(consolidated )?(net )?(operating (income|profit|earnings)"
                          r"|(income|earnings|profit)( \(loss(es)?\))? from operations)\b(?!.*(before|per |tax))")
REVENUE_LABEL = r"^(total )?(net )?(operating )?(revenues?|sales)\b(?!.*(cost|expense|other))|^total.*\brevenues?\b(?!.*(cost|expense))"
REVENUE = (r"^(Total)?(Net)?(Operating)?Revenues?(Net|NetOfInterestExpense)?$|^RevenueFrom|^RevenueNot|^SalesRevenue|^RealEstateRevenue"
           r"|(Utility|Utilities|Regulated|Unregulated|Operating|OilAndGas|Natural\w*|Passenger|Cargo|Product|Service|Rental|Premium|Services|Other)Revenues?(?!\w*(Cost|Expense|Tax))"
           r"|^OperatingLeaseLeaseIncome$|^OperatingLeasesIncomeStatementLeaseRevenue$|^PremiumsEarnedNet$|^LeaseIncome$")
COST_OF_SALES = r"^CostOf(Goods|Revenue|Sales|Service|Product|Other)|^DirectCosts|^CostDirect|^FoodAndBeverage"
INTEREST_EXPENSE = r"^Interest(AndDebt|IncomeExpense|Expense)|^FinancingInterestExpense|^FinancingCostsNet"
SPLIT_SGA = r"^(SellingAndMarketing|Marketing|Selling|GeneralAndAdministrative)Expense$"
# Costs and gains that shouldn't be assumed to repeat.
ONE_OFF = r"^(?!\w*Excluding)\w*Impairment|Restructuring|^GainLoss|^GainsLosses|Reorganization|LitigationSettlement|WriteDown|WriteOff|BusinessCombinationAcquisitionRelated|MergerRelated"
INTEREST = r"^Interest(Expense|Income)|^InvestmentIncomeInterest"
DEBT = (r"Debt|Borrowings|CommercialPaper|NotesPayable|SeniorNotes|SubordinatedNotes|ConvertibleNotes|LinesOfCredit|LineOfCredit"
        r"|LoansPayable|^FinanceLeaseLiability|MortgageNotes|MediumTermNotes|TermLoan|UnsecuredNotes|SecuredNotes|CapitalLeaseObligations|^NotesAndLoans(?!\w*Receivable)|^LongTermNotes|LongTermNotes(Current|Noncurrent)?$|^[Ll]ongtermdebt|BankOverdrafts")
NOT_DEBT = r"Receivable|^Capitalization|OtherThan|^Deferred|^Liabilities|Excluding\w*Debt|IssuanceCost|DisposalGroup|Discontinued|HeldForSale"
MINORITY = r"^(?!StockholdersEquity|NetIncome|ProfitLoss)\w*NoncontrollingInterest|^MinorityInterest|^RedeemableNoncontrolling|^TemporaryEquity|^Noncontrolling|^OtherMinorityInterests"
PREFERRED = r"^PreferredStock(Value|IncludingAdditional)"
LOOSE_EQUITY = r"^PartnersCapital|^MembersEquity|^StockholdersEquity|^(?!Liabilities)\w*(Share|Stock)(holders|owners)Equity"
EQUITY_PIECE = r"^(PreferredStock|CommonStock|TreasuryStock|AdditionalPaid|RetainedEarnings|AccumulatedOther|CommitmentsAnd)"
DA = r"Depreciation|Amortization|Depletion"
NOT_DA = (r"Debt|Discount|Premium|RightOfUse|RightofUse|OperatingLease|LeaseCost|StepUp|IssuanceCost|Financing|^Gain"
          r"|NuclearFuel|ShareBased|Pension|Regulatory|Investment|Content|Contract|Deferred(?!\w*Depreciation)|Programming|Incentive|Client|OfCustomer")
CAPEX = (r"^PaymentToAcquireProductiveAssets|^PaymentsForProceedsFrom(PropertyPlant|ProductiveAssets)|PlantAndEquipmentExpenditures|^IndependentPowerInvestments|"
         r"^PaymentsToAcquire\w*(PropertyPlantAndEquipment|ProductiveAssets|IntangibleAssets|Software|RealEstate|OilAndGas|OilGas"
         r"|MachineryAndEquipment|EquipmentOnLease|WaterAndWaste|FlightEquipment|MiningAssets)|^PaymentForPatentRegistration"
         r"|^PaymentsToDevelop|^PaymentsForCapitalImprovements|CapitalExpenditure|^PaymentsForConstruction|^PaymentsForNuclearFuel"
         r"|^PaymentsFor(Purchase|Acquisition)Of(Property|Fixed)|^PaymentsToExplore|PropertyPlantAndEquipmentAdditions")
BORROWING = (r"Debt|Borrowings|CommercialPaper|LinesOfCredit|LineOfCredit|NotesPayable|SeniorNotes|ConvertibleNotes|TermLoan"
             r"|MortgageNotes|MediumTermNotes|UnsecuredNotes|SecuredNotes|CapitalLeaseObligations|FinanceLease")
NOT_BORROWING = r"IssuanceCost|Extinguishment|Financing(Costs|Fees)"

# (line, pattern, pattern to leave out), tried in order.
LOOSE_INCOME = [("revenue", REVENUE, r"Cost|Expense"), ("cost_of_sales", COST_OF_SALES, r"Depreciation|Amortization"),
                ("rnd", r"^Research\w*Development|^DevelopmentCosts", None), ("sga", SPLIT_SGA, None)]
LOOSE_ASSETS = [
    ("cash", r"^Cash(AndCashEquivalents|CashEquivalents)?(?!\w*Restricted(?!\w*Including))|^Cash$|^CashCashEquivalents", r"^CashSurrender|SegregatedUnder"),
    ("short_term_investments", r"^(ShortTermInvestments|MarketableSecuritiesCurrent|OtherShortTermInvestments)$", None),
    ("long_term_investments", r"^(MarketableSecurities|AvailableForSaleSecurities|HeldToMaturitySecurities|DebtSecurities)\w*Noncurrent$", None),
    ("held_for_sale_assets", r"^AssetsHeldForSale|^AssetsOfDisposalGroup", r"Noncurrent"),
    ("receivables", r"^(Accounts|Trade|Receivables|NotesAndLoans)\w*Receivable|^Receivables|^UnbilledReceivables", r"Noncurrent|Allowance"),
    ("inventory", r"^Inventor(y|ies)|^RetailRelatedInventory|^EnergyRelatedInventory|^OtherInventory|^PublicUtilitiesInventory", r"Reserve|Noncurrent|RealEstate"),
    ("intangibles", r"^(IndefiniteLived|FiniteLived|Other)?IntangibleAssets", None),
    ("ppe", r"^(PropertyPlant|PublicUtilitiesPropertyPlant|RealEstateInvestment|OilAndGasProperty|NoncurrentAssetsPropertyPlant)\w*(Net|Depreciation\w*)$"
            r"|^RealEstateInvestmentPropertyNet|^FlightEquipment|^PropertyPlantAndEquipment", r"Gross|^Accumulated|HeldForSale|EquityMethod"),
]
LOOSE_LIABILITIES = [("minority", MINORITY, None), ("debt", DEBT, NOT_DEBT),
                     ("payables", r"^AccountsPayable", r"RelatedPart|Noncurrent"),
                     ("held_for_sale_liabilities", r"^LiabilitiesOfDisposalGroup|^LiabilitiesHeldForSale", r"Noncurrent")]
LOOSE_CASH_TOTAL = {"operating_cash_flow": r"^NetCashProvidedByUsedInOperatingActivities",
                    "investing_cash_flow": r"^NetCashProvidedByUsedInInvestingActivities",
                    "financing_cash_flow": r"^NetCashProvidedByUsedInFinancingActivities"}
LOOSE_OPERATING_CASH = [
    ("start", r"^(NetIncomeLoss|ProfitLoss|IncomeLossFromContinuingOperations|IncomeLossIncluding|IncomeLossBefore)", r"Discontinued|EquityMethod"),
    ("stock_comp", r"ShareBasedCompensation|StockBasedCompensation|EquityBasedCompensation|ShareBasedPayment|^RestrictedStockExpense", r"Tax"),
    ("da", r"^Depreciation(Depletion)?(And)?(Amortization|Depletion)|^DepreciationAmortization", None),
    ("da", DA, NOT_DA), ("working_capital_change", r"^IncreaseDecreaseIn(?!DeferredIncomeTaxes)", None)]
LOOSE_INVESTING = [("capex", CAPEX, r"NotYetPaid|Businesses"),
                   ("acquisitions", r"^PaymentsToAcquireBusiness|^PaymentsForAcquisitionOfBusiness|^AcquisitionsNetOfCash", None)]
LOOSE_FINANCING = [
    ("buybacks", r"^PaymentsForRepurchaseOf(?!\w*(Debt|Notes|Preferred|Redeemable))|^(Payments|Purchase)\w*TreasuryStock", None),
    ("dividends", r"^PaymentsOf(Ordinary)?Dividends|^PaymentsOfCapitalDistribution|^DistributionsMadeTo", r"MinorityInterest|Noncontrolling"),
    ("stock_issued", r"^ProceedsFromIssuance(OrSale)?Of(CommonStock|SharesUnder|Equity)|^ProceedsFrom\w*StockOptions|^ProceedsFromStockPlans", None),
    ("net_borrowing", BORROWING, NOT_BORROWING)]

# The words printed on the page, for tags a company made up. (line, pattern, pattern to leave out)
LABELS_ASSETS = [
    ("short_term_investments", r"^(total )?(current |short-term |investments in )?marketable (debt |equity )?securities|^short-term investments", r"restricted|long-term|non-?current|pledged"),
    ("long_term_investments", r"^(long-term|non-?current) marketable (debt |equity )?securities", r"restricted"),
    ("inventory", r"^(total )?(merchandise |net )?inventor(y|ies)\b", None),
    ("ppe", r"^(total )?(net )?(property|properties|real estate)\b.*\bnet\b|^(total )?net (property|real estate|utility plant)|^total (net )?(property, plant|utility plant).*net", r"held for sale|liabilit|intangible|held under"),
]
LABELS_LIABILITIES = [
    ("debt", r"\b(long-term debt|short-term debt|senior notes|notes payable|borrowings?|commercial paper|term loans?|credit facilit(y|ies)|debentures)\b",
     r"receivable|accrued|interest|other than|deferred|deposits|issuance|held for sale|and other liabilities")]

# Totals a stray row may belong to, by statement, and rows that never belong to one.
TOTALS = {
    "income": r"^OperatingIncomeLoss$|BeforeIncomeTax|^IncomeLossIncludingPortion|^NetIncomeLoss(?!\w*(Noncontrolling|Minority))|^ProfitLoss$|^IncomeLossFromContinuingOperations",
    "balance": r"^AssetsCurrent$|^Assets$|^LiabilitiesCurrent$|^Liabilities$|^LiabilitiesAndStockholdersEquity",
    "cash_flow": r"^NetCashProvidedByUsedIn|PeriodIncreaseDecrease",
}
NEVER_ATTACH = (r"^Assets$|^LiabilitiesAndStockholdersEquity|PerShare|PerBasic|PerDiluted|SharesOutstanding|PeriodIncreaseDecrease"
                r"|^NetIncomeLoss(AvailableToCommonStockholdersBasic)?$|^ComprehensiveIncome")

# Without these there is no model, so a missing one is always a gap.
REQUIRED = {"revenue", "cost_of_sales", "operating_income", "pretax_income", "tax", "net_income",
            "diluted_shares", "cash", "total_current_assets", "total_assets",
            "total_current_liabilities", "total_liabilities", "equity", "da", "capex",
            "operating_cash_flow", "investing_cash_flow", "financing_cash_flow", "change_in_cash"}

# (name, lines that add up, reported total, signs)
SECTIONS = [
    ("Operating income",
     {"revenue": 1, "cost_of_sales": -1, "rnd": -1, "sga": -1, "other_operating": -1},
     "operating_income"),
    ("Pre-tax income", {"operating_income": 1, "net_interest": 1, "other_nonoperating": 1},
     "pretax_income"),
    ("Net income", {"pretax_income": 1, "tax": -1, "after_tax_items": 1}, "net_income"),
    ("Current assets",
     {"cash": 1, "short_term_investments": 1, "receivables": 1, "inventory": 1,
      "held_for_sale_assets": 1, "other_current_assets": 1}, "total_current_assets"),
    ("Total assets",
     {"total_current_assets": 1, "long_term_investments": 1, "ppe": 1, "goodwill": 1, "intangibles": 1,
      "other_noncurrent_assets": 1}, "total_assets"),
    ("Current liabilities",
     {"payables": 1, "short_term_debt": 1, "held_for_sale_liabilities": 1,
      "other_current_liabilities": 1}, "total_current_liabilities"),
    ("Total liabilities",
     {"total_current_liabilities": 1, "long_term_debt": 1, "other_noncurrent_liabilities": 1},
     "total_liabilities"),
    ("Balance sheet", {"total_liabilities": 1, "minority_interest": 1, "equity": 1}, "total_assets"),
    ("Operating cash flow",
     {"net_income": 1, "da": 1, "stock_comp": 1, "working_capital_change": 1,
      "other_operating_cash": 1}, "operating_cash_flow"),
    ("Investing cash flow", {"capex": 1, "acquisitions": 1, "other_investing_cash": 1},
     "investing_cash_flow"),
    ("Financing cash flow",
     {"net_borrowing": 1, "stock_issued": 1, "buybacks": 1, "dividends": 1,
      "other_financing_cash": 1}, "financing_cash_flow"),
    ("Change in cash",
     {"operating_cash_flow": 1, "investing_cash_flow": 1, "financing_cash_flow": 1,
      "fx_on_cash": 1}, "change_in_cash"),
]

# Without these there's no operating model, however the rest is filled in.
ESSENTIAL = {"revenue", "operating_income", "net_income", "pretax_income", "total_assets", "equity",
             "total_current_assets", "total_current_liabilities", "total_liabilities", "operating_cash_flow"}
# Where a section's unexplained difference goes.
CATCH_ALL = {"Operating income": "other_operating", "Pre-tax income": "other_nonoperating",
             "Net income": "after_tax_items", "Current assets": "other_current_assets",
             "Total assets": "other_noncurrent_assets", "Current liabilities": "other_current_liabilities",
             "Total liabilities": "other_noncurrent_liabilities", "Operating cash flow": "other_operating_cash",
             "Investing cash flow": "other_investing_cash", "Financing cash flow": "other_financing_cash",
             "Change in cash": "fx_on_cash"}
BALANCE_TOTALS = {"total_current_assets", "total_assets", "total_current_liabilities", "total_liabilities"}
