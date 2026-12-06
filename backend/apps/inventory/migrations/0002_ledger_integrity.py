"""
Stock ledger guarantees:

1. stock movements are append-only. The only update allowed is linking the
   journal entry once (journal_entry_id NULL -> value).
2. Movements and stock levels reference products and warehouses of the same
   organization (composite FKs).
"""

from django.db import migrations

FORWARD = r"""
CREATE OR REPLACE FUNCTION inventory_movement_append_only() RETURNS trigger AS $$
DECLARE
    probe inventory_stockmovement%ROWTYPE;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'stock movements are append-only (DELETE blocked)' USING ERRCODE = 'restrict_violation';
    END IF;
    probe := NEW;
    IF OLD.journal_entry_id IS NULL THEN
        probe.journal_entry_id := NULL;
    END IF;
    probe.updated_at := OLD.updated_at;
    IF probe IS DISTINCT FROM OLD THEN
        RAISE EXCEPTION 'stock movements are append-only (UPDATE blocked)' USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER inventory_stockmovement_append_only
    BEFORE UPDATE OR DELETE ON inventory_stockmovement
    FOR EACH ROW EXECUTE FUNCTION inventory_movement_append_only();

ALTER TABLE inventory_stockmovement
    ADD CONSTRAINT inventory_movement_product_same_org
    FOREIGN KEY (organization_id, product_id) REFERENCES inventory_product (organization_id, id)
    DEFERRABLE INITIALLY DEFERRED;
ALTER TABLE inventory_stockmovement
    ADD CONSTRAINT inventory_movement_warehouse_same_org
    FOREIGN KEY (organization_id, warehouse_id) REFERENCES inventory_warehouse (organization_id, id)
    DEFERRABLE INITIALLY DEFERRED;
ALTER TABLE inventory_stocklevel
    ADD CONSTRAINT inventory_level_product_same_org
    FOREIGN KEY (organization_id, product_id) REFERENCES inventory_product (organization_id, id)
    DEFERRABLE INITIALLY DEFERRED;
ALTER TABLE inventory_stocklevel
    ADD CONSTRAINT inventory_level_warehouse_same_org
    FOREIGN KEY (organization_id, warehouse_id) REFERENCES inventory_warehouse (organization_id, id)
    DEFERRABLE INITIALLY DEFERRED;
"""

BACKWARD = r"""
ALTER TABLE inventory_stocklevel DROP CONSTRAINT IF EXISTS inventory_level_warehouse_same_org;
ALTER TABLE inventory_stocklevel DROP CONSTRAINT IF EXISTS inventory_level_product_same_org;
ALTER TABLE inventory_stockmovement DROP CONSTRAINT IF EXISTS inventory_movement_warehouse_same_org;
ALTER TABLE inventory_stockmovement DROP CONSTRAINT IF EXISTS inventory_movement_product_same_org;
DROP TRIGGER IF EXISTS inventory_stockmovement_append_only ON inventory_stockmovement;
DROP FUNCTION IF EXISTS inventory_movement_append_only();
"""


class Migration(migrations.Migration):
    dependencies = [("inventory", "0001_initial")]
    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
