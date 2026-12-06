"""
Default chart of accounts and setup seeded for every new organization
(DATABASE_SCHEMA §8.3). Names are generic; nothing here assumes a country.
Organizations rename, add or archive accounts afterwards.
"""

# code, name, type, subtype, posting role (or None)
DEFAULT_ACCOUNTS: list[tuple[str, str, str, str, str | None]] = [
    ("1000", "Cash", "asset", "bank", "cash"),
    ("1010", "Bank", "asset", "bank", "bank"),
    ("1200", "Accounts Receivable", "asset", "receivable", "receivable"),
    ("1300", "Inventory", "asset", "inventory", "inventory"),
    ("1400", "Tax Receivable (Input Tax)", "asset", "tax", "input_tax"),
    ("2000", "Accounts Payable", "liability", "payable", "payable"),
    ("2050", "Goods Received Not Invoiced (GRNI)", "liability", "grni", "grni"),
    ("2100", "Salaries Payable", "liability", "payroll", "salaries_payable"),
    ("2150", "Payroll Deductions Payable", "liability", "payroll", "deductions_payable"),
    ("2200", "Tax Payable (Output Tax)", "liability", "tax", "output_tax"),
    ("3000", "Owner's Equity", "equity", "", "owner_equity"),
    ("3050", "Opening Balance Equity", "equity", "", "opening_balance_equity"),
    ("3900", "Retained Earnings", "equity", "", "retained_earnings"),
    ("4000", "Sales Revenue", "income", "", "sales_revenue"),
    ("4100", "Service Revenue", "income", "", "service_revenue"),
    ("5000", "Cost of Goods Sold", "expense", "cogs", "cogs"),
    ("5100", "Purchase Price Variance", "expense", "cogs", "price_variance"),
    ("6000", "Salaries Expense", "expense", "payroll", "salaries_expense"),
    ("6100", "Rent Expense", "expense", "", None),
    ("6900", "Inventory Adjustment Expense", "expense", "", "inventory_adjustment"),
]

DEFAULT_JOURNALS = [
    ("GEN", "General"),
    ("SAL", "Sales"),
    ("PUR", "Purchases"),
    ("BNK", "Bank & Cash"),
    ("PAY", "Payroll"),
    ("STK", "Inventory"),
]

# name, category, posting role of the default account
DEFAULT_PAYMENT_METHODS = [
    ("Cash", "cash", "cash"),
    ("Bank transfer", "bank_transfer", "bank"),
    ("Card", "card", "bank"),
    ("Cheque", "cheque", "bank"),
]
