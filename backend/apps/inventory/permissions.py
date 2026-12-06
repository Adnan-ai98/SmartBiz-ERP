from apps.organizations.permissions import register

VIEW_PRODUCT = "inventory.view_product"
MANAGE_PRODUCT = "inventory.manage_product"
VIEW_STOCK = "inventory.view_stock"
MANAGE_WAREHOUSE = "inventory.manage_warehouse"
ADJUST_STOCK = "inventory.adjust_stock"
TRANSFER_STOCK = "inventory.transfer_stock"
RECORD_OPENING = "inventory.record_opening_stock"
VIEW_VALUATION = "inventory.view_valuation"

register(
    "inventory",
    {
        VIEW_PRODUCT: "View products, categories and units",
        MANAGE_PRODUCT: "Create and edit products, categories and units",
        VIEW_STOCK: "View stock levels and stock ledger",
        MANAGE_WAREHOUSE: "Create and edit warehouses",
        ADJUST_STOCK: "Post stock adjustments",
        TRANSFER_STOCK: "Transfer stock between warehouses",
        RECORD_OPENING: "Record opening stock balances",
        VIEW_VALUATION: "View stock valuation",
    },
)
