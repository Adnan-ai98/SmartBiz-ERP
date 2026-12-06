from apps.organizations.permissions import register

VIEW_SUPPLIER = "procurement.view_supplier"
MANAGE_SUPPLIER = "procurement.manage_supplier"
VIEW_ORDER = "procurement.view_order"
CREATE_ORDER = "procurement.create_order"  # create, edit and confirm draft POs
CANCEL_ORDER = "procurement.cancel_order"
VIEW_RECEIPT = "procurement.view_receipt"
RECEIVE_GOODS = "procurement.receive_goods"
VIEW_BILL = "procurement.view_bill"
MANAGE_BILL = "procurement.manage_bill"  # create and edit draft bills
POST_BILL = "procurement.post_bill"
VIEW_PAYMENT = "procurement.view_payment"
RECORD_PAYMENT = "procurement.record_payment"
VIEW_REPORTS = "procurement.view_reports"  # purchases by supplier (Phase 7 reports)
VIEW_REQUEST = "procurement.view_purchase_request"  # all requests (own are always visible)
CREATE_REQUEST = "procurement.create_purchase_request"
APPROVE_REQUEST = "procurement.approve_purchase_request"
# D11: approve a supplier bill whose price variance is above the organization's tolerance.
APPROVE_PRICE_VARIANCE = "procurement.approve_price_variance"

register(
    "procurement",
    {
        VIEW_SUPPLIER: "View suppliers",
        MANAGE_SUPPLIER: "Create and edit suppliers",
        VIEW_ORDER: "View purchase orders",
        CREATE_ORDER: "Create, edit and confirm purchase orders",
        CANCEL_ORDER: "Cancel purchase orders",
        VIEW_RECEIPT: "View goods receipts",
        RECEIVE_GOODS: "Record goods receipts (updates stock and the ledger)",
        VIEW_BILL: "View supplier bills",
        MANAGE_BILL: "Create and edit draft supplier bills",
        POST_BILL: "Post supplier bills to the ledger",
        VIEW_PAYMENT: "View supplier payments",
        RECORD_PAYMENT: "Record supplier payments",
        VIEW_REQUEST: "View all purchase requests",
        CREATE_REQUEST: "Create and submit purchase requests",
        APPROVE_REQUEST: "Approve or reject purchase requests",
        APPROVE_PRICE_VARIANCE: "Approve or reject supplier-bill price variances above tolerance",
        VIEW_REPORTS: "View purchasing reports (purchases by supplier)",
    },
)
