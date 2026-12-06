from apps.organizations.permissions import register

VIEW_ACCOUNTS = "finance.view_accounts"
MANAGE_ACCOUNTS = "finance.manage_accounts"
MANAGE_PERIODS = "finance.manage_periods"
VIEW_JOURNAL = "finance.view_journal"
CREATE_JOURNAL_ENTRY = "finance.create_journal_entry"
POST_JOURNAL_ENTRY = "finance.post_journal_entry"
MANAGE_TAX = "finance.manage_tax"
MANAGE_PAYMENT_METHODS = "finance.manage_payment_methods"
VIEW_REPORTS = "finance.view_reports"
VIEW_RECEIVABLES = "finance.view_receivables"
VIEW_PAYABLES = "finance.view_payables"

register(
    "finance",
    {
        VIEW_ACCOUNTS: "View the chart of accounts",
        MANAGE_ACCOUNTS: "Create and edit accounts and posting settings",
        MANAGE_PERIODS: "Manage fiscal years and close/reopen periods",
        VIEW_JOURNAL: "View journal entries",
        CREATE_JOURNAL_ENTRY: "Create draft manual journal entries",
        POST_JOURNAL_ENTRY: "Post and reverse journal entries",
        MANAGE_TAX: "Manage tax rates",
        MANAGE_PAYMENT_METHODS: "Manage payment methods",
        VIEW_REPORTS: "View financial reports",
        VIEW_RECEIVABLES: "View receivables and AR aging",
        VIEW_PAYABLES: "View payables and AP aging",
    },
)
