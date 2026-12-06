from apps.organizations.permissions import register

VIEW_ORDER = "sales.view_order"
CREATE_ORDER = "sales.create_order"  # create, edit and confirm draft orders
CANCEL_ORDER = "sales.cancel_order"
VIEW_DELIVERY = "sales.view_delivery"
DELIVER_ORDER = "sales.deliver_order"  # complete deliveries (issues stock, posts COGS)
VIEW_INVOICE = "sales.view_invoice"
MANAGE_INVOICE = "sales.manage_invoice"  # create and edit draft invoices
POST_INVOICE = "sales.post_invoice"
VIEW_PAYMENT = "sales.view_payment"
RECORD_PAYMENT = "sales.record_payment"
VIEW_RETURN = "sales.view_return"
MANAGE_RETURN = "sales.manage_return"  # receive returned goods
MANAGE_CREDIT_NOTE = "sales.manage_credit_note"
VIEW_REPORTS = "sales.view_reports"  # sales summaries, top products, forecasts

register(
    "sales",
    {
        VIEW_ORDER: "View sales orders",
        CREATE_ORDER: "Create, edit and confirm sales orders",
        CANCEL_ORDER: "Cancel sales orders",
        VIEW_DELIVERY: "View deliveries",
        DELIVER_ORDER: "Complete deliveries (issues stock and posts cost of goods sold)",
        VIEW_INVOICE: "View customer invoices and credit notes",
        MANAGE_INVOICE: "Create and edit draft invoices",
        POST_INVOICE: "Post invoices and credit notes to the ledger",
        VIEW_PAYMENT: "View customer payments",
        RECORD_PAYMENT: "Record customer payments",
        VIEW_RETURN: "View sales returns",
        MANAGE_RETURN: "Receive sales returns (puts stock back, reverses cost of goods sold)",
        MANAGE_CREDIT_NOTE: "Create credit notes",
        VIEW_REPORTS: "View sales summaries, top products/customers and forecasts",
    },
)
